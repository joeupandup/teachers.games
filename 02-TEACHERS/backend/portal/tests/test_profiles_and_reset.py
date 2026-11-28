"""Account recovery and profile image integration, with real multipart decoding."""
import io
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from werkzeug.datastructures import FileStorage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_suite import _fresh_env


class ProfileAndResetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _fresh_env(self.tmp.name, DATABASE_URL="", CBG_ENVIRONMENT="production", PLAYER_BASE_URL="",
                   PUBLIC_BASE_URL="https://portal.classboardgames.com",
                   PORTAL_ORIGIN="")
        from app import create_app, config
        from app.db import get_db, execute
        from app.services.security import iso, hash_password
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()
        self.cfg = config
        self.password = 'Profile-test-password!84'
        with get_db() as db:
            self.uid = execute(db, """INSERT INTO users(username,email,password_hash,display_name,status,
                    email_verified_at,created_at,updated_at) VALUES (?,?,?,?,'active',?,?,?)""",
                    ('test_teacher', 'test@example.test', hash_password(self.password), 'Test Teacher', iso(), iso(), iso())).lastrowid
        self.sign_in(self.client)

    def sign_in(self, client):
        from app.services.auth_service import persist_login_session

        with client.session_transaction() as session:
            persist_login_session(session, self.uid, auth_version=1, csrf='profile-test-csrf')

    def post(self, data, client=None):
        payload = {'display_name': 'Test Teacher', 'bio': 'I teach games.\nTogether!', 'csrf_token': 'profile-test-csrf'}
        payload.update(data)
        return (client or self.client).post('/settings/profile', data=payload, content_type='multipart/form-data')

    def user(self):
        from app.db import get_db, fetchone
        with get_db() as db:
            return dict(fetchone(db, 'SELECT * FROM users WHERE id = ?', (self.uid,)))

    def picture(self, fmt='PNG', size=(480, 320), noisy=False, exif=False):
        image = Image.frombytes('RGB', size, os.urandom(size[0]*size[1]*3)) if noisy else Image.new('RGB', size, '#1266a8')
        out = io.BytesIO()
        options = {}
        if exif:
            metadata = Image.Exif()
            metadata[270] = 'PRIVATE METADATA'
            metadata[274] = 6
            options['exif'] = metadata
        image.save(out, format=fmt, **options)
        return out.getvalue()

    def test_real_large_multipart_upload_is_optimised_and_metadata_removed(self):
        raw = self.picture('JPEG', (1024,768), noisy=True, exif=True)
        self.assertGreater(len(raw), 65536)
        response = self.post({'avatar_action':'upload', 'avatar':(io.BytesIO(raw),'camera.jpg','image/jpeg')})
        self.assertEqual(response.status_code, 302)
        from app.services.avatars import photo_path
        path = photo_path(self.uid, self.user()['avatar_path'])
        self.assertLess(path.stat().st_size, len(raw))
        with Image.open(path) as image:
            self.assertEqual(image.size, (256,256))
            self.assertEqual(image.format, 'WEBP')
            self.assertFalse(image.getexif())
            self.assertFalse(set(image.info) & {'exif','icc_profile','xmp'})
        self.assertNotIn(b'PRIVATE METADATA', path.read_bytes())

    def test_photo_serving_is_cookie_free_and_replacement_revokes_old_url(self):
        self.assertEqual(self.post({'avatar_action':'upload','avatar':(io.BytesIO(self.picture()),'one.png','image/png')}).status_code,302)
        photo=self.user()['avatar_path']
        path=f'/avatars/test_teacher/{photo}'
        response=self.client.get(path)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.mimetype,'image/webp')
        self.assertNotIn('Set-Cookie',response.headers)
        self.addCleanup(response.close)
        self.assertIn('no-store',response.headers['Cache-Control'])
        self.assertEqual(self.client.get(f'/avatars/someone_else/{photo}').status_code,404)
        self.assertEqual(self.post({'avatar_action':'choose','avatar_choice':'fox'}).status_code,302)
        self.assertEqual(self.client.get(path).status_code,404)
        self.assertFalse((Path(self.tmp.name)/'profiles'/str(self.uid)/photo).exists())

    def test_defaults_are_stable_and_random_choice_is_saved(self):
        from app.services.avatars import selected_avatar, avatar_url
        before=selected_avatar(self.user())
        self.assertEqual(before,selected_avatar(self.user()))
        self.assertEqual(self.post({'avatar_action':'generate'}).status_code,302)
        selected=self.user()['avatar_key']
        self.assertNotEqual(selected,before)
        self.assertEqual(selected_avatar(self.user()),selected)
        with self.app.test_request_context('/',environ_overrides={'SCRIPT_NAME':'/upload'}):
            self.assertTrue(avatar_url(self.user()).startswith('/upload/static/img/avatars/'))
        response=self.client.get('/static/img/avatars/'+selected+'.webp')
        self.assertEqual(response.status_code,200)
        self.assertNotIn('Set-Cookie',response.headers)
        self.addCleanup(response.close)

    def test_invalid_uploads_do_not_change_profile(self):
        fixtures=[('bad.png','image/png',b'\x89PNG\r\n\x1a\n'),
                  ('active.svg','image/svg+xml',b'<svg onload="alert(1)"/>'),
                  ('wrong.jpg','image/jpeg',self.picture()),
                  ('wrong.png','text/html',self.picture()),
                  ('large.png','image/png',b'x'*(2*1024*1024+1))]
        for filename,mime,raw in fixtures:
            with self.subTest(filename=filename,mime=mime):
                r=self.post({'display_name':'Must not save','avatar_action':'upload','avatar':(io.BytesIO(raw),filename,mime)})
                self.assertIn(r.status_code,(400,413))
                self.assertEqual(self.user()['display_name'],'Test Teacher')
                self.assertEqual(self.user()['avatar_path'],'')

    def test_exact_two_megabytes_accepted_but_one_more_rejected(self):
        from app.services.avatars import optimise_photo, AvatarError, MAX_AVATAR_BYTES
        raw=self.picture()
        padded=raw+b'\0'*(MAX_AVATAR_BYTES-len(raw))
        self.assertTrue(optimise_photo(FileStorage(io.BytesIO(padded),filename='image.png',content_type='image/png')))
        with self.assertRaises(AvatarError):
            optimise_photo(FileStorage(io.BytesIO(padded+b'x'),filename='image.png',content_type='image/png'))

    def test_pixel_bomb_and_animation_are_rejected(self):
        from app.services.avatars import optimise_photo, AvatarError
        bomb=self.picture(size=(4000,3001))
        frames=[Image.new('RGB',(40,40),c) for c in ('blue','red')]
        out=io.BytesIO(); frames[0].save(out,format='WEBP',save_all=True,append_images=frames[1:],duration=100,loop=0)
        for filename,mime,raw in [('bomb.png','image/png',bomb),('moving.webp','image/webp',out.getvalue())]:
            with self.subTest(filename=filename), self.assertRaises(AvatarError):
                optimise_photo(FileStorage(io.BytesIO(raw),filename=filename,content_type=mime))

    def test_profile_form_requires_auth_csrf_and_valid_choices(self):
        self.assertEqual(self.app.test_client().get('/settings/profile').status_code,302)
        self.assertEqual(self.client.post('/settings/profile',data={'display_name':'Oops'}).status_code,400)
        self.assertEqual(self.post({'avatar_action':'choose','avatar_choice':'../../secret'}).status_code,400)
        self.assertEqual(self.post({'avatar_action':'oops'}).status_code,400)

    def test_bio_preserves_newlines_escapes_html_and_rejects_silent_truncation(self):
        bio='Line one\n<script>alert(1)</script>'
        self.assertEqual(self.post({'bio':bio}).status_code,302)
        response=self.client.get('/teachers/test_teacher')
        self.assertIn(b'Line one\n&lt;script&gt;',response.data)
        self.assertNotIn(b'<script>alert(1)</script>',response.data)
        self.assertIn(b'avatar-hero',response.data)
        self.assertEqual(self.post({'bio':'z'*801}).status_code,400)
        self.assertEqual(self.user()['bio'],bio)
        self.assertEqual(self.post({'display_name':'x'*81}).status_code,400)

    def test_idempotent_upgrade_preserves_existing_bio(self):
        from app.migrations import _m010_profile_avatars
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, bio TEXT)")
        db.execute("INSERT INTO users VALUES (1, 'Existing teacher')")
        _m010_profile_avatars(db); _m010_profile_avatars(db)
        self.assertEqual(db.execute('SELECT bio, avatar_key, avatar_path FROM users').fetchone(),('Existing teacher','',''))

    def test_token_pages_are_private_and_do_not_leak_referrers(self):
        for path in ['/login','/forgot-password','/reset-password?token=bad','/settings/profile','/teachers/test_teacher']:
            response=self.client.get(path)
            self.assertIn('no-store',response.headers['Cache-Control'])
        response=self.client.get('/reset-password?token=bad')
        self.assertEqual(response.headers['Referrer-Policy'],'no-referrer')
        self.assertIn(b'Request a new reset link',response.data)
        self.assertNotIn(b'name="password"',response.data)

    def test_reset_revokes_a_second_browser_and_cannot_be_replayed(self):
        from app.services import auth_service
        other=self.app.test_client(); self.sign_in(other)
        with patch('app.services.mailer.reset_email',return_value={'ok':True}) as send:
            with self.app.test_request_context('/'):
                auth_service.request_password_reset('test@example.test')
            link=send.call_args.args[2]
            self.assertTrue(link.startswith('https://portal.classboardgames.com/reset-password?token='))
            token=link.split('token=')[1]
        response=self.client.get('/reset-password?token='+token)
        self.assertIn(b'name="password"',response.data)
        with self.app.test_request_context('/'):
            self.assertTrue(auth_service.reset_password(token,'New-password!88')['ok'])
            self.assertFalse(auth_service.reset_password(token,'Again-password!89')['ok'])
        self.assertEqual(other.get('/settings/profile').status_code,302)
        self.assertEqual(self.user()['auth_version'],2)

    def test_expired_wrong_purpose_and_suspended_reset_tokens_fail(self):
        from app.db import get_db, execute
        from app.services import auth_service
        from app.services.security import iso, utcnow, hash_token
        for purpose,expiry,status in [('password_reset',-1,'active'),('email_verify',1,'active'),('password_reset',1,'suspended')]:
            token=f'test-{purpose}-{expiry}-{status}'
            with get_db() as db:
                execute(db,'UPDATE users SET status = ? WHERE id = ?',(status,self.uid))
                execute(db,'INSERT INTO auth_tokens(user_id,purpose,token_hash,expires_at,created_at) VALUES (?,?,?,?,?)',
                        (self.uid,purpose,hash_token(token),iso(utcnow()+timedelta(hours=expiry)),iso()))
            with self.app.test_request_context('/'):
                self.assertFalse(auth_service.reset_password(token,'Not-allowed!84')['ok'])

    def test_unknown_account_and_mail_failure_keep_same_response(self):
        from app.services import auth_service
        with self.app.test_request_context('/'),patch('app.services.mailer.reset_email',return_value={'ok':False}):
            unknown=auth_service.request_password_reset('absent@example.test')
            failed=auth_service.request_password_reset('test@example.test')
        self.assertEqual(unknown,failed)
        from app.db import get_db, fetchone
        with get_db() as db:
            self.assertEqual(fetchone(db,"SELECT COUNT(*) AS n FROM auth_tokens WHERE purpose='password_reset' AND used_at IS NULL")['n'],0)

    def test_failed_database_write_preserves_old_photo_and_removes_new_file(self):
        from app.services.avatars import update_profile
        raw=self.picture()
        self.assertEqual(self.post({'avatar_action':'upload','avatar':(io.BytesIO(raw),'old.png','image/png')}).status_code,302)
        previous=self.user()['avatar_path']
        files_before=set((Path(self.tmp.name)/'profiles'/str(self.uid)).iterdir())
        with self.app.test_request_context('/'),patch('app.services.avatars.audit',side_effect=RuntimeError('injected rollback')):
            with self.assertRaises(RuntimeError):
                update_profile(self.uid,'New name','New bio','upload',upload=FileStorage(io.BytesIO(raw),filename='new.png',content_type='image/png'))
        self.assertEqual(self.user()['avatar_path'],previous)
        self.assertEqual(self.user()['display_name'],'Test Teacher')
        self.assertEqual(set((Path(self.tmp.name)/'profiles'/str(self.uid)).iterdir()),files_before)
