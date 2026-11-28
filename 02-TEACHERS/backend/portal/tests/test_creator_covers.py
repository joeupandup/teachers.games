"""Covers preserve profile identity, bound image decoding and share atomic saves."""
import io
import sqlite3
import unittest
from unittest.mock import patch
from PIL import Image
from werkzeug.datastructures import FileStorage
from tests import test_security_remediation as remediation


class CreatorCoverTests(unittest.TestCase):
    def setUp(self):
        self.fx = remediation.SecurityRemediationTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def user(self):
        with self.fx.db() as db:
            return dict(self.fx.fetchone(db, 'SELECT * FROM users WHERE id=?', (self.fx.ids['creator'],)))

    def post(self, **extra):
        return self.fx.post(self.fx.owner, '/settings/profile', {'display_name':'Sample teacher', 'bio':'Teaching together.', **extra})

    def image(self, fmt='PNG', size=(1800, 900)):
        out=io.BytesIO()
        image=Image.new('RGB',size,'#235747')
        exif=Image.Exif(); exif[270]='PRIVATE CAMERA METADATA'
        image.save(out,format=fmt,exif=exif)
        return out.getvalue()

    def upload(self, **extra):
        return self.post(cover_action='upload', cover=(io.BytesIO(self.image()),'board.png','image/png'), **extra)

    def test_default_board_and_additive_migration_preserve_identity(self):
        before=self.user()
        page=self.fx.anon.get('/@creator').data
        self.assertIn(b'creator-cover-board',page)
        self.assertNotIn(b'panel teacher-profile',page)
        self.assertIn(b'Hello, I&#39;m creator.',page)
        from app.migrations import _m012_creator_covers
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE users(id INTEGER PRIMARY KEY, password_hash TEXT, bio TEXT)')
        db.execute("INSERT INTO users VALUES (15,'existing-private-hash','Original bio')")
        _m012_creator_covers(db); _m012_creator_covers(db)
        self.assertEqual(db.execute('SELECT * FROM users').fetchone(),(15,'existing-private-hash','Original bio','board','',''))
        self.assertEqual(self.user(),before)

    def test_board_text_is_escaped_and_legacy_profile_saves_preserve_cover(self):
        text='Welcome!\n<script>bad()</script>'
        self.assertEqual(self.post(cover_action='board',cover_text=text).status_code,302)
        page=self.fx.anon.get('/teachers/creator').data
        self.assertIn(b'Welcome!\n&lt;script&gt;',page)
        self.assertNotIn(b'<script>bad()',page)
        self.assertEqual(self.post(display_name='Changed name').status_code,302)
        self.assertEqual(self.user()['cover_text'],text)
        for data in ({'cover_text':'x'*241},{'cover_text':'\n'.join(['line']*6)},{'cover_text':'bad\0text'},{'cover_action':'../file'},{'cover_action':'photo'}):
            before=self.user()
            self.assertEqual(self.post(**data).status_code,400)
            self.assertEqual(self.user(),before)

    def test_photo_is_decoded_cropped_private_and_cookie_free(self):
        before=self.user()
        self.assertEqual(self.upload(cover_text='Our classroom greenboard.').status_code,302)
        user=self.user()
        for field in ('id','username','password_hash','role','auth_version'):
            self.assertEqual(user[field],before[field])
        self.assertEqual(user['cover_mode'],'photo')
        from app.services.avatars import cover_path
        path=cover_path(user['id'],user['cover_path'])
        with Image.open(path) as image:
            self.assertEqual(image.size,(1600,520))
            self.assertEqual(image.format,'WEBP')
            self.assertFalse(image.getexif())
        self.assertNotIn(b'PRIVATE CAMERA',path.read_bytes())
        url=f"/covers/creator/{user['cover_path']}"
        response=self.fx.anon.get(url)
        self.addCleanup(response.close)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.mimetype,'image/webp')
        self.assertNotIn('Set-Cookie',response.headers)
        self.assertIn('no-store',response.headers['Cache-Control'])
        self.assertEqual(self.fx.anon.get(url.replace('/creator/','/moderator/')).status_code,404)
        self.assertEqual(self.fx.anon.get('/covers/creator/../../private.env').status_code,404)
        self.assertIn(b'alt="Our classroom greenboard."',self.fx.anon.get('/@creator').data)
        with self.fx.db() as db:
            db.execute("UPDATE users SET status='suspended' WHERE id=?",(user['id'],))
        self.assertEqual(self.fx.anon.get(url).status_code,404)

    def test_cover_switch_and_replacement_retain_stored_bytes(self):
        self.assertEqual(self.upload().status_code,302)
        before=self.user()
        from app.services.avatars import cover_path
        old=cover_path(before['id'],before['cover_path'])
        raw=old.read_bytes()
        self.assertEqual(self.post(cover_action='board',cover_text='Hello!').status_code,302)
        self.assertEqual(self.user()['cover_path'],before['cover_path'])
        self.assertEqual(self.post(cover_action='photo').status_code,302)
        self.assertEqual(self.upload().status_code,302)
        self.assertNotEqual(self.user()['cover_path'],before['cover_path'])
        self.assertEqual(old.read_bytes(),raw)
        self.assertEqual(self.fx.anon.get(f"/covers/creator/{before['cover_path']}").status_code,404)

    def test_invalid_cover_does_not_partially_save_avatar_or_theme(self):
        before=self.user()
        for filename,mime,raw in [('bad.svg','image/svg+xml',b'<svg/>'),('wrong.jpg','image/jpeg',self.image()),('broken.png','image/png',b'broken'),('big.png','image/png',b'x'*(5*1024*1024+1))]:
            response=self.post(cover_action='upload',cover=(io.BytesIO(raw),filename,mime),avatar_action='choose',avatar_choice='fox',theme_accent='#ffffff')
            self.assertIn(response.status_code,(400,413))
            self.assertEqual(self.user(),before)
        self.assertEqual(self.post(cover_action='upload').status_code,400)

    def test_cover_upload_boundary_and_atomic_rollback(self):
        from app.services.avatars import optimise_photo, MAX_COVER_BYTES, AvatarError, update_profile
        raw=self.image()
        padded=raw+b'\0'*(MAX_COVER_BYTES-len(raw))
        self.assertTrue(optimise_photo(FileStorage(io.BytesIO(padded),filename='board.png',content_type='image/png'),is_cover=True))
        with self.assertRaises(AvatarError):
            optimise_photo(FileStorage(io.BytesIO(padded+b'x'),filename='board.png',content_type='image/png'),is_cover=True)
        self.assertEqual(self.upload().status_code,302)
        before=self.user()
        files={p for p in self.fx.config.STORAGE.rglob('*') if p.is_file()}
        with patch('app.services.avatars.audit',side_effect=RuntimeError('rollback')):
            with self.assertRaises(RuntimeError):
                update_profile(before['id'],'Must not save','No',action='upload',
                    upload=FileStorage(io.BytesIO(raw),filename='avatar.png',content_type='image/png'),
                    cover_action='upload',cover_text='New',cover_upload=FileStorage(io.BytesIO(raw),filename='cover.png',content_type='image/png'))
        self.assertEqual(self.user(),before)
        self.assertEqual({p for p in self.fx.config.STORAGE.rglob('*') if p.is_file()},files)

    def test_screenshot_upload_updates_card_without_changing_game_version(self):
        game=self.fx.create_game('Screenshot fixture')
        path=f"/dashboard/games/{game['id']}/edit"
        form=self.fx.owner.get(path).data
        self.assertNotIn(b'Capture game screenshot',form)
        self.assertIn(b'Upload your own screenshot (optional)',form)
        self.assertIn(b'Upload screenshot',form)
        response=self.fx.post(self.fx.owner,path,{'action':'save','title':game['title'],'licence_id':str(self.fx.licence),
            'thumbnail':(io.BytesIO(self.image(size=(1280,720))),'screenshot.png','image/png')})
        self.assertEqual(response.status_code,302)
        after=self.fx.game(game['id'])
        self.assertEqual(after['current_version'],game['current_version'])
        self.assertTrue(after['thumbnail_path'])
        thumb=self.fx.anon.get(f"/game-thumb/{game['slug']}")
        self.addCleanup(thumb.close)
        self.assertEqual(thumb.status_code,200)
        other=self.fx.login('moderator')
        self.assertEqual(self.fx.post(other,path,{'action':'save','title':'Not yours'}).status_code,404)

if __name__ == '__main__':
    unittest.main()
