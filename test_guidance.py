import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import inference as app


class MediaTests(unittest.TestCase):
    def test_local_services(self):
        for key, port in [('haru', '8998'), ('comfy', '8188')]:
            args = app.launch(key, app.profile(key))
            self.assertIn('127.0.0.1', args)
            self.assertIn(port, args)
            with patch.object(app, 'service', return_value=('active', int(port))), patch.object(app, 'listening', return_value=True):
                self.assertEqual(app.status(key)['web_url'], f'http://127.0.0.1:{port}/')
        self.assertIn('higurashi-ai/Haru-4B', app.launch('haru', app.profile('haru')))

    def test_media_does_not_replace_chat_selection(self):
        with patch.object(app, 'service', return_value=('inactive', None)), patch.object(app, 'listening', return_value=False), \
             patch.object(app, 'checked') as run, patch.object(app, 'save') as save, patch.object(app, 'binary', return_value=__file__):
            app.dispatch('start', 'comfy', {})
            self.assertIn('inference-panel-comfy.service', run.call_args.args[0])
            save.assert_not_called()
            with self.assertRaises(ValueError):
                app.dispatch('stop', 'comfy', {})
            with self.assertRaises(ValueError):
                app.dispatch('opencode', 'haru', {})

    def test_dust_needs_recent_comfy(self):
        with tempfile.TemporaryDirectory() as root, patch.object(app, 'COMFY', Path(root)):
            version = Path(root, 'comfyui_version.py')
            version.write_text('__version__ = "0.42.0"')
            with self.assertRaisesRegex(ValueError, '0.47'):
                app.recipe('comfy', 'dust')


class MemoryTests(unittest.TestCase):
    def test_gguf(self):
        import struct
        import guidance
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, 'small.gguf')
            fields = {'context_length': 32768, 'block_count': 32, 'attention.head_count_kv': 8,
                      'embedding_length': 4096, 'attention.head_count': 32}
            with path.open('wb') as out:
                out.write(struct.pack('<4sIQQ', b'GGUF', 3, 0, len(fields)))
                for name, value in fields.items():
                    key = ('llama.'+name).encode()
                    out.write(struct.pack('<Q', len(key))+key+struct.pack('<II', 4, value))
            info = guidance.inspect_model('llama', dict(model=str(path), cache='f16', kv='on'), 8, 4)
            self.assertEqual(info['maximum'], 32768)
            self.assertEqual(info['bytes'], 131072)
            self.assertTrue(8192 < info['fit'] < 32768)
            path.write_bytes(b'GGUF')
            self.assertIsNone(guidance.inspect_model('llama', dict(model=str(path)), 8, 4)['maximum'])

    def test_strata_budget(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, 'profile.json')
            trunk = Path(root, 'trunk.gguf')
            trunk.touch()
            import json
            path.write_text(json.dumps(dict(arch='qwen4exp_q4_lite', args=['--native', str(trunk), '--kv', 'int8', '--max-context', '8192'])))
            p = dict(model=str(path), reserve='512', parallel='2')
            info = guidance.inspect_model('strata', p, 32, 6)
            self.assertEqual(info['maximum'], 1048576)
            self.assertEqual(info['bytes'], 21120)
            self.assertGreater(info['fit'], 8192)
            self.assertIsNone(guidance.inspect_model('strata', p, 32, 0)['fit'])


class SetupTests(unittest.TestCase):
    def test_confirmed_commands_only(self):
        with patch.object(app, 'status', return_value=dict(state='Stopped')), patch.object(app, 'terminal') as terminal:
            data = dict(kind='install')
            command = app.dispatch('preview', 'haru', data)
            self.assertIn('higurashi-ai/Haru', command)
            with self.assertRaises(ValueError):
                app.dispatch('run', 'haru', dict(data, confirmed='different'))
            terminal.assert_not_called()
            app.dispatch('run', 'haru', dict(data, confirmed=command))
            terminal.assert_called_once()

    def test_dust_recipe(self):
        with tempfile.TemporaryDirectory() as root, patch.object(app, 'COMFY', Path(root)), patch.object(app.shutil, 'which', return_value='bwrap'):
            Path(root, 'comfyui_version.py').write_text('__version__ = "0.47.0"')
            command = app.recipe('comfy', 'dust')[-1]
            self.assertIn('Sandflow-ai/comfyui-dust', command)
            self.assertIn('models/text_encoders/' + app.DUST, command)
