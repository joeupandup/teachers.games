# Unicode filenames on the creator portal

The creator portal supports Unicode game content and original Unicode filenames.
Do not rename teacher files into ASCII or rewrite game references as a workaround.
The general file safety/size rules still apply; there is no language allowlist.

On 28 September 2026, the live LiteSpeed embedded Python 3.12 runtime used ASCII
for filesystem paths. Uploads passed archive validation and then raised
`UnicodeEncodeError` in `extract_zip_to` when `Path.resolve()` received Unicode.
This affected folder and ZIP uploads independently of the selected UI language.

The same host's `/opt/alt/python312/bin/lswsgi` reproduced the failure in a private
temporary directory. `PYTHONUTF8=1` alone did **not** change its filesystem codec.
Starting it with both `LANG=C.UTF-8` and `LC_ALL=C.UTF-8` selected UTF-8 and passed
all 34 folder/ZIP extraction checks, preserving every filename and file byte.

Configure these two variables in the **creator portal application's** CloudLinux
Python Selector environment, preserving every existing setting/environment value.
Restart only that application's workers after taking a configuration backup.
Never change the account-wide/server locale or another school's application.
Changing `os.environ` in WSGI code or the portal dotenv file is too late: Python
has already selected its filesystem codec before application code runs.

Deployment requires the owner's explicit go-ahead under the workspace AGENTS.md.
The local release record states whether this correction has actually been applied.

Before and after changing startup configuration:

1. Verify the exact live app root, environment, database/storage pointers and
   release identity under DATA_PRESERVATION.md. Keep code, accounts and original
   uploads intact. Capture the existing selector configuration and `.htaccess`.
2. Run `scripts/check_runtime_unicode.py` with the **actual web executable** and
   its effective startup environment. The script is read-only and exits before
   accepting requests. A shell virtualenv interpreter is not equivalent to lswsgi.
3. Check the scoped selector/`.htaccess` diff and the newly started portal worker
   environment. Reject any unrelated configuration change. Keep both locale
   variables in the application launcher environment for subsequent releases.
4. Run `tests.test_unicode_upload` on disposable storage/database. It exercises
   17 script/name samples through both upload forms, persistence, UTF-8 player
   HTML, percent-encoded image URLs and exact source-package download. The fixtures
   include two HTML files and two images each; never publish them in production.
5. Verify live existing game responses and arrange a real teacher retry. Local
   fixtures/private probes are not proof that the teacher's live retry succeeded.

For rollback, restore only the saved portal application environment and scoped
configuration, then restart only its workers. Keep all production data and any
uploads created during the change. Never roll a database/storage snapshot back
as part of reverting this configuration-only correction.
