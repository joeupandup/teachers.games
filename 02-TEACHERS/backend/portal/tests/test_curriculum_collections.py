"""Real HTTP/data regressions for teacher-owned resource organisation."""
import hashlib
import io
from pathlib import Path
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_security_remediation as fixtures


class CurriculumCollectionTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.other = self.fx.login("moderator")

    def post(self, suffix="", data=None, client=None):
        return self.fx.post(client or self.fx.owner, "/api/community/collections" + suffix, data)

    def create(self, title="Grade 1 Maths", **fields):
        response = self.post(data={"title": title, "kind": "curriculum", **fields})
        self.assertEqual(response.status_code, 201, response.data[:500])
        return self.detail(response.json["public_id"])

    def detail(self, key, client=None, public=False):
        response = (client or self.fx.owner).get(("/api/library/collections/" if public else "/api/studio/collections/") + key)
        self.assertEqual(response.status_code, 200, response.data[:400])
        return response.json

    def save(self, folder, **fields):
        response = self.post("/" + folder["public_id"], {"revision": folder["revision"],
            "title": folder["title"], "kind": folder["kind"], "visibility": folder["visibility"], **fields})
        self.assertEqual(response.status_code, 200, response.data[:500])
        return self.detail(folder["public_id"])

    def add(self, folder, kind="note", **fields):
        response = self.post("/" + folder["public_id"] + "/items", {"kind": kind, "title": "Lesson one",
            "body": "  Teacher's exact notes\n漢字 <script>text only</script>  ", "revision": folder["revision"], **fields})
        self.assertEqual(response.status_code, 200, response.data[:500])
        return self.detail(folder["public_id"])

    def action(self, folder, action, **fields):
        return self.post("/" + folder["public_id"] + "/" + action,
                         {"revision": folder["revision"], **fields})

    def test_private_default_real_routes_and_stateless_public_boundary(self):
        folder = self.create()
        key = folder["public_id"]
        self.assertEqual(folder["visibility"], "private")
        self.assertEqual(self.fx.anon.get("/collections/"+key).status_code, 404)
        self.assertEqual(self.fx.owner.get("/api/library/collections/"+key).status_code, 404)
        self.assertEqual(self.other.get("/api/studio/collections/"+key).status_code, 404)
        self.assertEqual(self.fx.owner.get("/collections/"+key).status_code, 200)
        self.assertEqual(self.fx.anon.get("/dashboard/folders").status_code, 302)
        self.assertEqual(self.fx.owner.get("/api/studio/my-folders").json["collections"][0]["title"], folder["title"])
        response = self.fx.owner.get("/api/library/collections")
        self.assertEqual(response.json["collections"], [])
        self.assertNotIn("Set-Cookie", response.headers)

    def test_create_and_edit_require_csrf_owner_and_explicit_public_consent(self):
        self.assertEqual(self.fx.owner.post("/api/community/collections", data={"title":"No CSRF"}).status_code, 400)
        self.assertEqual(self.post(data={"title":"No session"},client=self.fx.anon).status_code, 401)
        self.assertEqual(self.post(data={"title":"Public", "visibility":"public"}).status_code, 400)
        folder = self.create()
        self.assertEqual(self.post("/"+folder["public_id"], {"title":"Taken", "revision":folder["revision"]}, self.other).status_code, 404)
        self.assertEqual(self.action(folder,"archive",confirm_title=folder["title"]).status_code, 200)
        self.assertEqual(self.post("/"+folder["public_id"]+"/restore", {"revision":folder["revision"]+1}, self.other).status_code, 404)

    def test_nested_curriculum_inherits_visibility_and_unsharing_hides_every_descendant(self):
        root = self.create()
        unit = self.create("Unit 1", parent=root["public_id"], revision=root["revision"], kind="unit", visibility="public")
        unit = self.add(unit)
        root = self.detail(root["public_id"])
        root = self.save(root, visibility="public", share_confirm="1")
        public = self.detail(unit["public_id"], public=True)
        self.assertFalse(public["owned"])
        self.assertEqual(public["items"], [])
        self.assertEqual(self.detail(unit["public_id"])["items"][0]["body"], unit["items"][0]["body"])
        self.assertNotIn("destinations", public)
        self.assertNotIn("removed_items", public)
        self.assertNotIn("id", public)
        self.save(root, visibility="private")
        self.assertEqual(self.fx.anon.get("/api/library/collections/"+unit["public_id"]).status_code, 404)
        self.assertEqual(self.fx.owner.get("/collections/"+unit["public_id"]+"?public=1").status_code, 404)

    def test_drafts_and_newly_unpublished_content_never_leak_through_shared_tree(self):
        game = self.fx.create_game("Public original")
        draft = self.fx.create_game("Private secret", action="draft")
        root = self.create(visibility="public", share_confirm="1")
        root = self.add(root,"game",target_id=game["id"], title="")
        root = self.add(root,"game",target_id=draft["id"], title="Secret override")
        public = self.detail(root["public_id"], public=True)
        self.assertEqual([r["title"] for r in public["items"]], [game["title"]])
        self.assertEqual([r["title"] for r in public["sequence"]], [game["title"]])
        self.assertEqual(public["game_count"], 1)
        self.assertEqual(root["game_count"], 2)
        self.assertNotIn("Private secret", str(public))
        self.assertNotIn("Secret override", str(public))
        self.fx.edit(game,"unpublish")
        self.assertEqual(self.detail(root["public_id"],public=True)["items"],[])
        self.assertEqual(self.detail(root["public_id"],public=True)["sequence"],[])
        self.assertEqual(self.detail(root["public_id"],public=True)["game_count"],0)
        self.assertEqual(self.fx.anon.get("/api/library/collections").json["collections"][0]["item_count"],0)

    def test_games_from_other_teachers_keep_credit_and_private_foreign_drafts_are_refused(self):
        game = self.fx.create_game("Creator original")
        draft = self.fx.create_game("Creator private",action="draft")
        response = self.post(data={"title":"Moderator class"},client=self.other)
        key = response.json["public_id"]
        response = self.post("/"+key+"/items", {"revision":1,"kind":"game","target_id":game["id"]},self.other)
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.detail(key,self.other)["items"][0]["game"]["username"],"creator")
        response = self.post("/"+key+"/items", {"revision":2,"kind":"game","target_id":draft["id"]},self.other)
        self.assertEqual(response.status_code,404)
        self.assertEqual(self.fx.game(game["id"])["owner_id"],self.fx.ids["creator"])

    def test_public_projection_is_game_only_for_anonymous_and_other_signed_in_visitors(self):
        game = self.fx.create_game("Visible board game")
        root = self.create(visibility="public", share_confirm="1")
        root = self.add(root, "game", target_id=game["id"], title="", body="Play together.")
        root = self.add(root, "note", title="Older saved note", body="Retain the exact original note.")
        key = root["public_id"]
        for client, prefix in ((self.fx.anon,"/api/library/"), (self.fx.owner,"/api/library/"),
                               (self.fx.anon,"/api/studio/"), (self.other,"/api/studio/")):
            response = client.get(prefix+"collections/"+key)
            self.assertEqual(response.status_code, 200)
            public = response.json
            self.assertFalse(public["owned"])
            self.assertEqual(public["item_count"], 1)
            self.assertEqual([item["kind"] for item in public["items"]], ["game"])
            self.assertEqual(public["items"], public["sequence"])
            self.assertNotIn("Older saved note", str(public))
            self.assertNotIn("owner_id", public["sequence"][0]["game"])
            self.assertNotIn("status", public["sequence"][0]["game"])
        after = self.detail(key)
        self.assertEqual(after["items"], root["items"])
        self.assertEqual(after["item_count"], 2)
        self.assertEqual(after["sequence"][0]["game"]["owner_id"],self.fx.ids["creator"])

    def test_recipe_publication_is_rechecked_without_copying_or_rewriting_prompt(self):
        recipe = self.fx.post(self.fx.owner,"/api/community/recipes", {"title":"Prompt", "prompt":"  Exact prompt\n漢字  ","action":"draft"}).json
        root = self.create(visibility="public",share_confirm="1")
        root = self.add(root,"recipe",target_id=recipe["id"],title="")
        self.assertEqual(self.detail(root["public_id"],public=True)["items"],[])
        self.fx.post(self.fx.owner,"/api/community/recipes/"+str(recipe["id"]), {"title":"Prompt","prompt":"  Exact prompt\n漢字  ","action":"publish"})
        self.assertEqual(self.detail(root["public_id"],public=True)["items"],[])
        self.assertEqual(self.detail(root["public_id"])["items"][0]["recipe"]["id"],recipe["id"])
        with self.fx.db() as db:
            self.assertEqual(self.fx.fetchone(db,"SELECT prompt FROM community_recipes WHERE id=?",(recipe["id"],))["prompt"],"  Exact prompt\n漢字  ")

    def test_reorder_requires_complete_unique_current_ids_and_changes_no_payload(self):
        root = self.add(self.add(self.create(),title="First"),title="Second")
        ids = [r["id"] for r in root["items"]]
        suffix = "/"+root["public_id"]+"/reorder"
        for order in ([ids[0]], [ids[0],ids[0]], [ids[0],99999]):
            response=self.post(suffix,{"revision":root["revision"],"order":order})
            self.assertEqual(response.status_code,409)
        self.assertEqual(self.post(suffix,{"revision":root["revision"],"order":list(reversed(ids))}).status_code,200)
        reordered=self.detail(root["public_id"])
        self.assertEqual([r["id"] for r in reordered["items"]],list(reversed(ids)))
        self.assertEqual(reordered["items"][0]["body"],root["items"][0]["body"])
        self.assertEqual(self.post(suffix,{"revision":root["revision"],"order":ids}).status_code,409)

    def test_game_sequence_and_counts_exclude_legacy_material_without_removing_it(self):
        first = self.fx.create_game("First board game")
        second = self.fx.create_game("Second board game")
        root = self.create(visibility="public", share_confirm="1")
        root = self.add(root, "game", target_id=first["id"], title="", body="Warm up together.")
        root = self.add(root, "note", title="Legacy standalone material", body="Keep these exact bytes.")
        response = self.post("/"+root["public_id"]+"/items", {"revision":root["revision"],
            "kind":"file", "title":"Legacy worksheet download", "file":(io.BytesIO(b"Original saved file"),"saved.txt")})
        self.assertEqual(response.status_code, 200)
        root = self.add(self.detail(root["public_id"]), "game", target_id=second["id"], title="", body="Apply the skill.")
        self.assertEqual(root["game_count"], 2)
        self.assertEqual(root["item_count"], 4)
        self.assertEqual([item["game"]["id"] for item in root["sequence"]], [first["id"], second["id"]])
        self.assertEqual(root["sequence"][0]["body"], "Warm up together.")
        public = self.detail(root["public_id"], public=True)
        self.assertEqual([item["game"]["id"] for item in public["sequence"]], [first["id"], second["id"]])
        self.assertEqual(public["sequence"][0]["body"], root["sequence"][0]["body"])
        self.assertEqual(public["items"], public["sequence"])
        self.assertEqual(public["item_count"], 2)
        self.assertNotIn("Legacy standalone material", str(public))
        self.assertNotIn("Legacy worksheet download", str(public))
        for item in public["sequence"]:
            self.assertNotIn("owner_id", item["game"])
            self.assertNotIn("status", item["game"])
        self.assertEqual(self.fx.anon.get("/api/library/collections").json["collections"][0]["game_count"], 2)
        html = self.fx.anon.get("/collections/"+root["public_id"]).get_data(as_text=True)
        self.assertIn("First board game", html)
        self.assertIn("Second board game", html)
        self.assertNotIn("Legacy standalone material", html)
        self.assertNotIn("Legacy worksheet download", html)
        self.assertNotIn("/collection-files/", html)
        # A game-only reorder still sends the complete set of saved IDs. The
        # older material keeps its position, payload and downloadable bytes.
        before = root["items"]
        order = [before[3]["id"], before[1]["id"], before[2]["id"], before[0]["id"]]
        self.assertEqual(self.action(root,"reorder",scope="items",order=order).status_code,200)
        after = self.detail(root["public_id"])
        self.assertEqual([item["game"]["id"] for item in after["sequence"]], [second["id"], first["id"]])
        self.assertEqual(after["items"][1], before[1])
        self.assertEqual(after["items"][2], before[2])
        response = self.fx.owner.get(after["items"][2]["download"])
        self.assertEqual(response.data, b"Original saved file")
        response.close()

    def test_simultaneous_edits_do_not_overwrite_each_other(self):
        root=self.create()
        clients=[self.fx.login("creator"),self.fx.login("creator")]
        tokens=[self.fx.csrf(c) for c in clients]
        ready=threading.Barrier(2)
        def save(index):
            ready.wait(timeout=10)
            return clients[index].post("/api/community/collections/"+root["public_id"],data={
                "csrf_token":tokens[index],"title":f"Edit {index}","revision":root["revision"]}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(save,range(2))),[200,409])

    def test_cycles_depth_and_cross_owner_destinations_are_refused_atomically(self):
        root=self.create(); chain=[root]
        for n in range(4):
            chain.append(self.create(f"Unit {n}",parent=chain[-1]["public_id"],revision=chain[-1]["revision"]))
        self.assertEqual(self.post(data={"title":"Too deep","parent":chain[-1]["public_id"],"revision":1}).status_code,400)
        root=self.detail(root["public_id"])
        self.assertEqual(self.post("/"+root["public_id"], {"title":"Cycle","revision":root["revision"],"parent":chain[-1]["public_id"]}).status_code,400)
        foreign=self.post(data={"title":"Other"},client=self.other).json["public_id"]
        self.assertEqual(self.post("/"+root["public_id"], {"title":"Taken","revision":root["revision"],"parent":foreign}).status_code,404)
        self.assertEqual(self.detail(root["public_id"])["title"],root["title"])

    def test_moving_resource_requires_public_consent_and_never_transfers_game_ownership(self):
        game=self.fx.create_game()
        source=self.add(self.create(),"game",target_id=game["id"])
        dest=self.create("Shared course",visibility="public",share_confirm="1")
        suffix="items/"+str(source["items"][0]["id"])+"/move"
        self.assertEqual(self.action(source,suffix,destination=dest["public_id"]).status_code,400)
        self.assertEqual(self.action(source,suffix,destination=dest["public_id"],share_confirm="1").status_code,200)
        self.assertEqual(self.detail(source["public_id"])["items"],[])
        self.assertEqual(len(self.detail(dest["public_id"],public=True)["items"]),1)
        self.assertEqual(self.fx.game(game["id"])["owner_id"],self.fx.ids["creator"])

    def test_archive_remove_restore_retain_original_rows_files_and_credentials(self):
        game=self.fx.create_game()
        root=self.add(self.create(),"game",target_id=game["id"])
        unit=self.create("Child",parent=root["public_id"],revision=root["revision"])
        root=self.detail(root["public_id"])
        with self.fx.db() as db:
            before={t:[dict(r) for r in db.execute("SELECT * FROM "+t)] for t in ("users","games","game_versions")}
        files={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in self.fx.config.STORAGE.rglob('*') if p.is_file()}
        item_id=root["items"][0]["id"]
        self.assertEqual(self.action(root,f"items/{item_id}/remove").status_code,200)
        root=self.detail(root["public_id"])
        self.assertEqual(root["items"],[]);self.assertEqual(root["removed_items"][0]["id"],item_id)
        self.assertEqual(self.action(root,f"items/{item_id}/restore").status_code,200)
        root=self.detail(root["public_id"])
        self.assertEqual(self.action(root,"archive",confirm_title="Wrong").status_code,400)
        self.assertEqual(self.action(root,"archive",confirm_title=root["title"]).status_code,200)
        self.assertEqual(self.fx.anon.get("/collections/"+unit["public_id"]).status_code,404)
        root=self.detail(root["public_id"])
        self.assertEqual(self.action(root,"restore").status_code,200)
        with self.fx.db() as db:
            for t,rows in before.items():self.assertEqual([dict(r) for r in db.execute("SELECT * FROM "+t)],rows)
        self.assertEqual({p:hashlib.sha256(p.read_bytes()).hexdigest() for p in files},files)

    def test_resource_downloads_are_opaque_permission_checked_and_retained_on_removal(self):
        root=self.create()
        data={"revision":root["revision"],"kind":"file","title":"Worksheet","file":(io.BytesIO(b'%PDF-synthetic resource'),"worksheet.pdf")}
        self.assertEqual(self.post('/'+root['public_id']+'/items',data).status_code,200)
        root=self.detail(root["public_id"]);item=root["items"][0];path=item["download"]
        self.assertNotIn("file_key",item)
        self.assertEqual(self.fx.anon.get(path).status_code,404)
        self.assertEqual(self.other.get(path).status_code,404)
        response=self.fx.owner.get(path)
        self.assertEqual(response.data,b'%PDF-synthetic resource');self.assertEqual(response.mimetype,'application/octet-stream')
        self.assertIn('attachment',response.headers['Content-Disposition']);self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff');response.close()
        root=self.save(root,visibility='public',share_confirm='1')
        response=self.fx.anon.get(path);self.assertEqual(response.status_code,200);response.close()
        self.assertEqual(self.action(root,f"items/{item['id']}/remove").status_code,200)
        self.assertEqual(self.fx.owner.get(path).status_code,404)
        root=self.detail(root['public_id']);self.assertEqual(self.action(root,f"items/{item['id']}/restore").status_code,200)
        response=self.fx.owner.get(path);self.assertEqual(response.data,b'%PDF-synthetic resource');response.close()
        # The same file must follow an ancestor's sharing changes after a move.
        root=self.detail(root['public_id'])
        parent=self.create('Outer course',kind='course')
        root=self.save(root,parent=parent['public_id'],visibility='private')
        self.assertEqual(self.fx.anon.get(path).status_code,404)
        parent=self.save(self.detail(parent['public_id']),visibility='public',share_confirm='1')
        response=self.fx.anon.get(path);self.assertEqual(response.data,b'%PDF-synthetic resource');response.close()
        self.save(parent,visibility='private')
        self.assertEqual(self.fx.anon.get(path).status_code,404)
        response=self.fx.owner.get(path);self.assertEqual(response.status_code,200);response.close()

    def test_invalid_files_and_unsafe_links_leave_folder_unchanged(self):
        root=self.create();key=root['public_id']
        for link in ('javascript:alert(1)','http://example.com/','https://127.0.0.1/a','https://name.local/a'):
            self.assertEqual(self.action(root,'items',kind='link',title='Bad',url=link).status_code,400)
        self.assertEqual(self.post('/'+key+'/items',{'revision':1,'kind':'file','title':'Bad','file':(io.BytesIO(b'<html>'),'game.html')}).status_code,400)
        self.assertEqual(self.detail(key)['revision'],1)
        self.assertEqual(self.detail(key)['items'],[])

    def test_file_size_boundary_and_tampered_paths_fail_closed(self):
        root=self.create();key=root['public_id']
        from app.services import collections
        from unittest import mock
        with mock.patch.object(collections,'MAX_FILE',16):
            response=self.post('/'+key+'/items',{'revision':1,'kind':'file','title':'Too large',
                'file':(io.BytesIO(b'x'*17),'large.txt')})
        self.assertEqual(response.status_code,400)
        self.assertEqual(self.detail(key)['revision'],1)
        root=self.add(root,'file',file=(io.BytesIO(b'valid resource'),'notes.txt'))
        item=root['items'][0]
        with self.fx.db() as db:
            self.fx.execute(db,"UPDATE curriculum_items SET file_key='../../etc/passwd' WHERE id=?",(item['id'],))
        self.assertEqual(self.fx.owner.get(item['download']).status_code,404)

    def test_item_ids_cannot_edit_remove_or_move_content_from_another_folder(self):
        root=self.add(self.create());other=self.create('Other folder')
        item_id=root['items'][0]['id']
        for action in ('edit','remove','restore','move'):
            response=self.action(other,f'items/{item_id}/{action}',title='Stolen',destination=other['public_id'])
            self.assertEqual(response.status_code,404)
        self.assertEqual(self.detail(root['public_id'])['items'][0]['title'],root['items'][0]['title'])

    def test_moving_folder_subtree_checks_height_and_explicit_sharing(self):
        private=self.create('Private course');child=self.create('Private unit',parent=private['public_id'],revision=1)
        shared=self.create('Public course',visibility='public',share_confirm='1')
        private=self.detail(private['public_id'])
        response=self.post('/'+private['public_id'],{'revision':private['revision'],'title':private['title'],'parent':shared['public_id']})
        self.assertEqual(response.status_code,400)
        moved=self.save(private,parent=shared['public_id'],share_confirm='1')
        self.assertEqual([r['title'] for r in moved['breadcrumbs']],['Public course','Private course'])
        self.assertEqual(self.detail(child['public_id'],public=True)['visibility'],'public')
        # Promotion from an inherited public subtree defaults back to private.
        promoted=self.save(moved,parent='',visibility='private')
        self.assertEqual(promoted['visibility'],'private')
        self.assertEqual(self.fx.anon.get('/api/library/collections/'+child['public_id']).status_code,404)

    def test_activity_type_and_public_html_escaping_use_real_saved_content(self):
        response=self.fx.post(self.fx.owner,'/dashboard/games/new',{'title':'Object activity','ingest_path':'paste',
            'html':fixtures.HTML,'creation_type':'activity','licence_id':str(self.fx.licence),'action':'publish','ownership_attested':'1'})
        self.assertEqual(response.status_code,302)
        with self.fx.db() as db:
            game=dict(self.fx.fetchone(db,"SELECT * FROM games WHERE title='Object activity'"))
        root=self.add(self.create(visibility='public',share_confirm='1'),'game',target_id=game['id'],
            title='<script>Game title</script>',body='<img src=x onerror=alert(1)>')
        root=self.add(root,title='Legacy material title',body='Legacy standalone note')
        self.assertEqual(root['items'][0]['game']['creation_type'],'activity')
        response=self.fx.anon.get('/collections/'+root['public_id'])
        self.assertEqual(response.status_code,200)
        self.assertIn(b'&lt;img src=x onerror=alert(1)&gt;',response.data)
        self.assertNotIn(b'<img src=x onerror=alert(1)>',response.data)
        self.assertIn(b'&lt;script&gt;Game title&lt;/script&gt;',response.data)
        self.assertNotIn(b'Legacy standalone note',response.data)

    def test_public_search_is_literal_and_creator_corner_includes_only_shared_roots(self):
        self.create('Maths 100%',visibility='public',share_confirm='1')
        self.create('Private maths')
        self.assertEqual(self.fx.anon.get('/api/library/collections?q=%25').json['total'],1)
        self.assertEqual(self.fx.anon.get('/api/library/collections?q=missing').json['total'],0)
        corner=self.fx.anon.get('/api/library/creators/creator').json
        self.assertEqual(corner['collection_total'],1)
        self.assertEqual(corner['collections'][0]['title'],'Maths 100%')

    def test_migration16_is_additive_empty_idempotent_and_both_dialects_use_same_columns(self):
        from app.migrations import _m016_curriculum_collections
        with self.fx.db() as db:
            before={t:[dict(r) for r in db.execute('SELECT * FROM '+t)] for t in ('users','games','game_versions')}
            _m016_curriculum_collections(db);_m016_curriculum_collections(db)
            for table,rows in before.items():self.assertEqual([dict(r) for r in db.execute('SELECT * FROM '+table)],rows)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM curriculum_collections').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM curriculum_items').fetchone()[0],0)
        class Result:
            def fetchone(self):return None
        class Mysql:
            dialect_name='mysql'
            def __init__(self):self.sql=[]
            def execute(self,sql,args=()):self.sql.append(sql);return Result()
        mysql=Mysql();_m016_curriculum_collections(mysql)
        creates=[s for s in mysql.sql if s.startswith('CREATE TABLE')]
        self.assertEqual(len(creates),2)
        self.assertTrue(all('ENGINE=InnoDB' in s for s in creates))
        self.assertFalse(any(s.startswith(('UPDATE','DELETE','ALTER','DROP','INSERT')) for s in mysql.sql))


if __name__ == '__main__':
    unittest.main()
