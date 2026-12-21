"""Creator-owned prompts. Visibility is derived from the current game and owner.

Schema is installed only by reviewed migration 14, never by route registration.
"""
from flask import Blueprint, abort, g, jsonify, request

from app.db import execute, fetchall, fetchone, get_db
from app.services.security import iso
from app.services.avatars import avatar_url
from app.services.copyright_check import not_quiet_sql
from app.services.public_profile_urls import public_profile_url


SELECT = """SELECT r.*, u.username, u.display_name, u.avatar_key, u.avatar_path, u.status AS owner_status,
    gm.slug AS game_slug, gm.title AS game_title, gm.status AS game_status,
    gm.owner_id AS game_owner_id
    FROM community_recipes r JOIN users u ON u.id=r.owner_id
    LEFT JOIN games gm ON gm.id=r.game_id AND gm.slug=r.source_game_slug"""
PUBLIC = """r.status='published' AND u.status='active' AND
    (r.game_id IS NULL OR (gm.status='published' AND gm.owner_id=r.owner_id))"""
# The lists for everyone (the recipe list and its sitemap) also leave out a quiet game's recipe (D94), as search and the
# home page leave out the game. PUBLIC and is_public() do not: the recipe still opens by its link and is still on its
# teacher's page.
LISTED = PUBLIC + " AND " + not_quiet_sql("gm")
LIMITS = {'title': 120, 'summary': 280, 'prompt': 20000, 'notes': 3000,
          'subject': 120, 'made_with': 100, 'game_language': 80}


class RecipeError(ValueError):
    pass


def is_public(row):
    return bool(row and row['status'] == 'published' and row['owner_status'] == 'active'
                and (row['game_id'] is None or
                     (row['game_status'] == 'published' and row['game_owner_id'] == row['owner_id'])))


def serialize(row, *, detail=False):
    keys = ('id', 'title', 'summary', 'subject', 'made_with', 'game_language',
            'status', 'username', 'display_name', 'updated_at')
    data = {key: row[key] for key in keys}
    data['creator_profile_url'] = public_profile_url(row['username'])
    from app import config
    image = avatar_url(row)
    data['avatar_url'] = config.PUBLIC_BASE_URL.rstrip('/') + image[len(config.BASE_PATH):] if image.startswith('/') else image
    data['owned'] = bool(g.user and g.user['id'] == row['owner_id'])
    data['is_public'] = is_public(row)
    data['kind'] = 'game' if row['game_id'] is not None else 'prompt'
    # A missing/deleted/private game is never silently converted into a public
    # standalone recipe. The author can still recover their private prompt.
    if row['game_id'] is not None:
        data['game'] = ({'slug': row['game_slug'], 'title': row['game_title'],
                         'status': row['game_status']} if row['game_slug'] else None)
    else:
        data['game'] = None
    if detail:
        data.update(prompt=row['prompt'], notes=row['notes'])
    return data


def game_recipe(db, game_id):
    return fetchone(db, SELECT + ' WHERE r.game_id=?', (game_id,))


def require_owner():
    if not g.user:
        abort(401)


def owned_recipe(db, recipe_id):
    require_owner()
    row = fetchone(db, SELECT + ' WHERE r.id=? AND r.owner_id=?', (recipe_id, g.user['id']))
    if not row:
        abort(404)
    return row


def fields(form):
    # Preserve the prompt and instructions exactly as authored, including spaces
    # and line breaks. Validate lengths instead of silently truncating content.
    data = {key: form.get(key, '') for key in LIMITS}
    for key, limit in LIMITS.items():
        if len(data[key]) > limit:
            raise RecipeError(f'{key.replace("_", " ").capitalize()} must be {limit:,} characters or fewer.')
    if not data['title'].strip():
        raise RecipeError('Give your recipe a title.')
    if not data['prompt'].strip():
        raise RecipeError('Add the prompt you want to save or share.')
    if form.get('action') not in ('draft', 'publish'):
        raise RecipeError('Choose Save draft or Publish recipe.')
    data['status'] = 'published' if form.get('action') == 'publish' else 'draft'
    return data


def save(db, data, *, existing=None, game=None):
    now = iso()
    if existing:
        execute(db, '''UPDATE community_recipes SET title=?,summary=?,prompt=?,notes=?,
            subject=?,made_with=?,game_language=?,status=?,updated_at=? WHERE id=? AND owner_id=?''',
            (*[data[k] for k in LIMITS], data['status'], now, existing['id'], g.user['id']))
        recipe_id = existing['id']
    else:
        cursor = execute(db, '''INSERT INTO community_recipes
            (owner_id,game_id,source_game_slug,title,summary,prompt,notes,subject,made_with,
             game_language,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (g.user['id'], game['id'] if game else None, game['slug'] if game else None,
             *[data[k] for k in LIMITS], data['status'], now, now))
        recipe_id = cursor.lastrowid
    return serialize(fetchone(db, SELECT + ' WHERE r.id=?', (recipe_id,)), detail=True)


bp = Blueprint("community", __name__)



@bp.errorhandler(RecipeError)
def recipe_error(error):
    return jsonify(error=str(error)), 400

@bp.get('/api/community/recipes')
def recipe_list():
    clauses = [LISTED]
    values = []
    query = request.args.get('q', '').strip()[:200]
    kind = request.args.get('kind', '')
    if query:
        from app.services.catalogue import literal_like
        pattern = literal_like(query)
        clauses.append("(" + ' OR '.join(f"r.{key} LIKE ? ESCAPE '!'" for key in
                       ('title', 'summary', 'subject', 'prompt', 'made_with')) + ")")
        values.extend([pattern] * 5)
    if kind == 'game':
        clauses.append('r.game_id IS NOT NULL')
    elif kind == 'prompt':
        clauses.append('r.game_id IS NULL')
    try:
        page = max(1, int(request.args.get('page', 1)))
    except ValueError:
        page = 1
    where = ' WHERE ' + ' AND '.join(clauses)
    with get_db() as db:
        total = fetchone(db, 'SELECT COUNT(*) AS n FROM (' + SELECT + where + ') AS recipe_matches', values)['n']
        pages = max(1, (total + 23) // 24)
        page = min(page, pages)
        rows = fetchall(db, SELECT + where + ' ORDER BY r.updated_at DESC,r.id DESC LIMIT 24 OFFSET ?',
                        (*values, (page - 1) * 24))
        return jsonify(recipes=[serialize(row) for row in rows], total=total, page=page, pages=pages)

@bp.get('/api/community/my-recipes')
def my_recipes():
    require_owner()
    with get_db() as db:
        rows = fetchall(db, SELECT + ' WHERE r.owner_id=? ORDER BY r.updated_at DESC,r.id DESC',
                        (g.user['id'],))
        return jsonify(recipes=[serialize(row) for row in rows])

@bp.get('/api/community/recipes/<int:recipe_id>')
def recipe_detail(recipe_id):
    with get_db() as db:
        row = fetchone(db, SELECT + ' WHERE r.id=?', (recipe_id,))
        if not row or not (is_public(row) or (g.user and row['owner_id'] == g.user['id'])):
            abort(404)
        return jsonify(serialize(row, detail=True))

@bp.post('/api/community/recipes')
def recipe_create():
    require_owner()
    data = fields(request.form)
    with get_db() as db:
        return jsonify(save(db, data)), 201

@bp.post('/api/community/recipes/<int:recipe_id>')
def recipe_update(recipe_id):
    require_owner()
    with get_db() as db:
        existing = owned_recipe(db, recipe_id)
        return jsonify(save(db, fields(request.form), existing=existing))

@bp.post('/api/community/recipes/<int:recipe_id>/delete')
def recipe_delete(recipe_id):
    with get_db() as db:
        row = owned_recipe(db, recipe_id)
        if request.form.get('confirm_title') != row['title']:
            raise RecipeError('Type the recipe title exactly to confirm deletion.')
        execute(db, 'DELETE FROM community_recipes WHERE id=? AND owner_id=?', (recipe_id, g.user['id']))
    return jsonify(deleted=True)

@bp.post('/api/community/game/<slug>/recipe')
def save_game_recipe(slug):
    require_owner()
    with get_db() as db:
        game = fetchone(db, 'SELECT * FROM games WHERE slug=? AND owner_id=?', (slug, g.user['id']))
        if not game:
            abort(404)
        existing = game_recipe(db, game['id'])
        if existing and existing['owner_id'] != g.user['id']:
            abort(404)
        # A blank optional field leaves a new game without a recipe. Existing
        # prompts require the separate, explicit recipe deletion control.
        prompt = request.form.get('prompt', '')
        shared = request.form.get('share') == '1'
        if not prompt.strip():
            if shared:
                raise RecipeError('Add a prompt before choosing to share it.')
            if existing:
                raise RecipeError('Use Delete recipe to remove a saved prompt, or keep it private.')
            return jsonify(recipe=None)
        data = fields({
            'title': existing['title'] if existing else game['title'],
            'summary': existing['summary'] if existing else (game['summary'] or ''),
            'prompt': prompt, 'notes': request.form.get('notes', ''),
            'subject': existing['subject'] if existing else (game['language_focus'] or ''),
            'made_with': existing['made_with'] if existing else (game['made_with'] or ''),
            'game_language': request.form.get('game_language', ''),
            'action': 'publish' if shared else 'draft',
        })
        return jsonify(recipe=save(db, data, existing=existing, game=game))

def register(app):
    from app import config
    app.register_blueprint(bp, url_prefix=config.BASE_PATH or None)
