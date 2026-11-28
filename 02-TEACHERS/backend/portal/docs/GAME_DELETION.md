# Creator game deletion and recovery

Scope: `portal.classboardgames.com` only. Wellesley and every school site are
separate and unchanged. Follow `DATA_PRESERVATION.md` and the site isolation
playbook for every code release or live data operation.

## Creator action

The owner of a game can open **Delete game permanently** from its edit page.
The confirmation requires the exact current title and the normal CSRF token.
Publish, unpublish and archive remain separate actions. Admins and moderators
cannot use a teacher's delete control to remove that teacher's work.

Deletion is refused when another creation references this game as parent/root,
when a Terminal run or snapshot refers to it, or when the stored originals
cannot be verified inside its dedicated game directory. The application does
not alter or cascade into descendants, other teachers' games, or external
creation sites.

On success, the database deletes the game, every version and category link;
existing reports retain their submitted reason/details and `deleted_game_id`
for moderation context. A minimal tombstone reserves the SHA-256 of the former
public slug and tracks private storage cleanup. The original slug cannot be
assigned to a future game. Audit history and retained recovery backups remain
under their existing policies.

The current public privacy/terms copy describes unpublishing and retained
operational records without excluding creator deletion. The deletion screen
explains removal, retained records/backups and pending private file cleanup.
A four-locale [legal copy draft](LEGAL_COPY_DRAFT_2026-09-26.md) is prepared for
owner review and remains outside the runtime locale catalogs. Publishing that
draft requires approval and coordinated effective-date/`TERMS_VERSION` changes;
it is not a prerequisite for the owner-requested deletion feature. The data
preservation and site-isolation release gates still apply.

## Pending file cleanup

The game database deletion commits before any file is moved. If storage
cleanup fails during the request, the portal warns that operator cleanup is
needed. A hard process stop cannot deliver that warning; in either case the
tombstone stays `pending`. The game is absent from public pages, but some
private files may remain under `storage/games/<public_id>` or
`storage/games/.pending-deletion/<public_id>-<nonce>`.

After establishing the live database/storage identity and the required paired
backup and restore evidence, use the exact game ID and public ID from the
tombstone or the `game.delete` audit event. Run the dry run first:

```sh
python3 -B scripts/retry_game_delete_cleanup.py --game-id 123 --public-id abcdef0123456789
```

Then run the same exact target with `--apply` if the dry run identifies the
intended committed deletion:

```sh
python3 -B scripts/retry_game_delete_cleanup.py --game-id 123 --public-id abcdef0123456789 --apply
```

The script rejects a missing/mismatched tombstone, any live game using that
public ID, and unsafe storage aliases. It only completes one existing pending
deletion; it never deletes a live game row. Keep any unexplained files and
investigate rather than removing them manually. It does not purge independent
backups, previous downloads, moderation history, or an external provider's URL.
