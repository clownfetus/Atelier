# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise Audio Studio's private native bridge and downloadable outputs."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave
from wsgiref.util import setup_testing_defaults
from zipfile import ZipFile

from atelier import config
from atelier.handlers import audio_tools


def upload(filename, contents):
    return SimpleNamespace(raw_filename=filename, filename=filename, file=BytesIO(contents))


class AudioToolsBridge(unittest.TestCase):
    def test_each_staged_addition_reads_its_own_file(self):
        def native(args, *, cwd, input, **kwargs):
            request = json.loads(input)
            self.assertEqual(Path(request['layers'][0]['audio_path']).read_bytes(), b'layer')
            self.assertEqual(Path(request['voices'][0]['audio_path']).read_bytes(), b'voice')
            self.assertEqual(Path(request['stage_dir']).parent, Path(cwd))
            return subprocess.CompletedProcess(args, 0, '{"ok":true,"result":{}}')

        with patch.object(audio_tools, 'available', return_value=True), \
                patch.object(audio_tools.hostos, 'run_exe', side_effect=native):
            result = audio_tools.run('stage_authoring', {
                'layers': [{'audio_key': 'audio_0'}], 'voices': [{'audio_key': 'audio_1'}],
            }, {'audio_0': [upload('same.wav', b'layer')], 'audio_1': [upload('same.wav', b'voice')]})
        self.assertTrue(result['ok'])

    def test_wem_drop_decodes_through_the_audio_http_route(self):
        from bottle import Bottle
        from atelier.handlers import wwise_wem
        from atelier.web.routes_audio import register

        wav = BytesIO()
        with wave.open(wav, 'wb') as writer:
            writer.setparams((1, 2, 48000, 2, 'NONE', 'not compressed'))
            writer.writeframes(b'\x01\x00\x02\x00')
        wem = wwise_wem.encode_wav_to_wem_pcm(wav.getvalue())
        app = Bottle()
        register(app, lambda: None)
        env = {}
        setup_testing_defaults(env)
        env.update(PATH_INFO='/api/audio/wem/decode', REQUEST_METHOD='POST',
                   CONTENT_TYPE='application/octet-stream', CONTENT_LENGTH=str(len(wem)))
        env['wsgi.input'] = BytesIO(wem)
        response = {}

        def respond(status, headers, exc_info=None):
            response.update(status=status, headers=dict(headers))

        payload = b''.join(app(env, respond))
        self.assertTrue(response['status'].startswith('200'))
        self.assertEqual(response['headers']['Content-Type'], 'audio/wav')
        with wave.open(BytesIO(payload), 'rb') as decoded:
            self.assertEqual(decoded.readframes(2), b'\x01\x00\x02\x00')

    def test_merge_uses_private_inputs_and_downloads_only_declared_outputs(self):
        with TemporaryDirectory() as temporary, patch.object(config, '_CACHE', temporary):
            def native(args, *, cwd, input, **kwargs):
                request = json.loads(input)
                work = Path(cwd)
                self.assertEqual(request['action'], 'merge')
                self.assertEqual(request['paks'], str(config.PAKS))
                self.assertNotIn(request.get('aes') or 'missing-secret', args)
                self.assertEqual(Path(request['priority']).read_bytes(), b'first')
                self.assertEqual(Path(request['secondary']).read_bytes(), b'second')
                self.assertTrue(Path(request['priority']).is_relative_to(work))
                (work / 'result.pak').write_bytes(b'merged audio')
                return subprocess.CompletedProcess(args, 0, json.dumps({
                    'ok': True, 'result': {'artifacts': [{'path': 'result.pak', 'role': 'mod'}], 'collisions': []},
                }))

            with patch.object(audio_tools, 'available', return_value=True), \
                    patch.object(audio_tools.hostos, 'run_exe', side_effect=native):
                response = audio_tools.run('merge', {'paks': 'override this'}, {
                    'priority': [upload('a.pak', b'first')], 'secondary': [upload('b.pak', b'second')],
                })
            with ZipFile(audio_tools.download_path(response['download']['id'])) as bundle:
                self.assertEqual(bundle.read('result.pak'), b'merged audio')
                self.assertTrue(json.loads(bundle.read('report.json'))['artifacts'])

    def test_a_file_outside_the_private_workspace_cannot_be_exported(self):
        with TemporaryDirectory() as temporary, patch.object(config, '_CACHE', temporary):
            outside = Path(temporary, 'unrelated.wem')
            outside.write_bytes(b'private')
            reply = subprocess.CompletedProcess([], 0, json.dumps({
                'ok': True, 'result': {'artifacts': [{'path': str(outside), 'role': 'wem'}]},
            }))
            with patch.object(audio_tools, 'available', return_value=True), \
                    patch.object(audio_tools.hostos, 'run_exe', return_value=reply):
                with self.assertRaises(ValueError):
                    audio_tools.run('process', {}, {'source': [upload('fixture.wem', b'fixture')]})


if __name__ == '__main__':
    unittest.main()
