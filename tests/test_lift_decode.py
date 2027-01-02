"""Synthetic video buffers only. No camera, personal media or network."""
import base64
import tempfile
import unittest
import hashlib
from unittest.mock import patch
from pathlib import Path

from backend import lift_decode as decode
import server

KEY = '11111111-2222-3333-4444-555555555555'
OTHER = '22222222-2222-4444-8888-444444444444'
CONTENT = b'\x00\x00\x00\x18ftypisom' + b'\x00' * 48


class LiftDecode(unittest.TestCase):
    def test_only_bundled_lite_or_exact_review_model_is_served(self):
        lite=(server.WEB/'vendor/pose/pose_landmarker_lite.task').read_bytes()
        with tempfile.TemporaryDirectory() as folder, patch.object(server,'CACHE',Path(folder)):
            self.assertEqual(server.review_landmarker(),lite)
            fake=Path(folder)/'desktop-build/media/pose_landmarker_full.task'
            fake.parent.mkdir(parents=True)
            with fake.open('wb') as file:
                file.truncate(9398198)
            self.assertEqual(server.review_landmarker(),lite)
        digest=hashlib.sha256(server.review_landmarker()).hexdigest()
        self.assertIn(digest,(hashlib.sha256(lite).hexdigest(),
                '5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1'))

    def test_stale_video_and_interleaved_keys(self):
        self.begin()
        self.assertIn('error',self.use('start',len(CONTENT),OTHER))
        self.assertIn('error',self.use('cancel',key=OTHER))
        with patch.object(decode,'monotonic',return_value=self.clip.expires+1):
            self.assertIn('error',self.use('encode'))
            self.assertIsNone(self.clip.raw)
            self.assertIsNone(self.clip.key)

    def setUp(self):
        self.clip = decode.Clip()
        self.active = True

    def use(self, action, data=None, key=KEY):
        return self.clip.command(action, key, data, lambda: self.active)

    def begin(self):
        self.assertTrue(self.use('start', len(CONTENT))['ok'])
        self.assertTrue(self.use('push', base64.b64encode(CONTENT).decode())['ok'])

    def test_only_the_selected_bytes_may_be_decoded(self):
        for invalid in (0, True, -1, 201*1024**2, 'C:/x', '../movie.mp4', {'url':'http://localhost'}):
            self.assertIn('error', self.use('start', invalid))
        self.assertIn('error', self.use('start', 100, key='../movie'))
        self.begin()
        self.assertIn('error', self.use('push', '!!'))
        self.assertIn('error', self.use('encode', key=OTHER))
        self.use('cancel')
        self.assertIn('error', self.use('read'))
        self.assertTrue(self.use('start', len(CONTENT))['ok'])
        self.assertIn('error', self.use('encode'))

    def test_conversion_bound_to_current_window(self):
        self.begin()
        with patch.object(decode, 'convert', return_value=b'mute') as convert:
            result = self.use('encode')
            self.assertEqual(result['bytes'], 4)
            self.assertEqual(bytes(convert.call_args[0][0]), CONTENT)
            self.assertIn('error', self.use('read', key=OTHER))
            self.assertEqual(self.use('read')['chunk'], base64.b64encode(b'mute').decode())
            self.assertIn('error', self.use('read'))
        self.begin()
        self.active = False
        self.assertIn('error', self.use('encode'))
        self.active = True
        self.assertIn('error', self.use('read'))

    def test_broken_or_cancelled_input_leaves_no_preview(self):
        self.begin()
        with patch.object(decode, 'convert', side_effect=ValueError('private source')):
            self.assertNotIn('private', str(self.use('encode')))
        self.assertIn('error', self.use('read'))
        self.begin()
        def cancel(*args):
            self.use('cancel')
            return b'late'
        with patch.object(decode, 'convert', side_effect=cancel):
            self.assertIn('error', self.use('encode'))
        self.assertIn('error', self.use('read'))

    def test_transcoder_is_video_only_and_fixed_to_local_input(self):
        command = decode.arguments()
        self.assertEqual(command[command.index('-protocol_whitelist')+1], 'file')
        self.assertEqual(command[command.index('-i')+1], 'source.mp4')
        self.assertEqual(command[-1], 'preview.mp4')
        for opt in ['-an','-sn','-dn','-nostdin','-map_metadata','-max_pixels','-fs']:
            self.assertIn(opt, command)
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(decode, 'executable', return_value=Path(tmp)/'missing.exe'), \
                 patch.object(decode.tempfile, 'tempdir', tmp):
                with self.assertRaises((ValueError, OSError)):
                    decode.convert(CONTENT, lambda:True)
                self.assertEqual(list(Path(tmp).iterdir()), [])
