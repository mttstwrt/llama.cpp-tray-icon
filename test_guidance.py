import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import inference as app
import media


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
        with tempfile.TemporaryDirectory() as root, comfy_at(root):
            Path(root, 'comfyui_version.py').write_text('__version__ = "0.42.0"')
            with self.assertRaisesRegex(ValueError, '0.47'):
                app.recipe('dust', 'install')

    def test_haru_is_conversation_and_kokoro_is_tts(self):
        kinds = {row['id']: row['kind'] for row in app.catalog()['services']}
        self.assertEqual(kinds['haru'], 'conversation')
        self.assertEqual(kinds['kokoro'], 'tts')
        self.assertEqual(kinds['dust'], '3d')

    def test_service_environment_and_web_path(self):
        with patch.object(app, 'service', return_value=('inactive', None)), patch.object(app, 'listening', return_value=False), \
             patch.object(app, 'checked') as run, patch.object(app, 'binary', return_value=__file__):
            app.dispatch('start', 'kokoro', {})
            args = run.call_args.args[0]
            self.assertIn('--setenv=USE_GPU=true', args)
            self.assertIn('api.src.main:app', args)
        with patch.object(app, 'service', return_value=('active', 8880)), patch.object(app, 'listening', return_value=True):
            self.assertEqual(app.status('kokoro')['web_url'], 'http://127.0.0.1:8880/web/')

    def test_addons_have_no_server(self):
        for action in ('start', 'stop', 'logs'):
            with self.assertRaises(ValueError):
                app.dispatch(action, 'dust', {})


def comfy_at(root):
    Path(root, 'main.py').touch()
    Path(root, '.venv/bin').mkdir(parents=True)
    Path(root, '.venv/bin/python').touch()
    return patch.dict(app.os.environ, {'COMFYUI_SOURCE': root})


class RegistryTests(unittest.TestCase):
    def user_file(self, data):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name, 'inference-panel/services.json')
        path.parent.mkdir()
        path.write_text(media.json.dumps(data))
        return patch.dict(media.os.environ, {'XDG_CONFIG_HOME': folder.name})

    def test_user_services_merge(self):
        whisper = dict(name='Whisper', kind='tts', port='9000', source='/opt/w',
                       launch=['{python}', '-m', 'server', '--port', '{port}'])
        with self.user_file({'whisper': whisper, 'haru': None, 'comfy': {'port': '8190'}}):
            services = media.services(reserved=app.NAMES)
            self.assertNotIn('haru', services)
            self.assertEqual(services['comfy']['port'], '8190')
            self.assertEqual(services['comfy']['name'], 'ComfyUI')
            self.assertEqual(media.argv(services['whisper'], '9000'), ['/opt/w/.venv/bin/python', '-m', 'server', '--port', '9000'])

    def test_invalid_services_rejected(self):
        base = dict(name='X', kind='tts', port='9000', source='x', launch=['x', '--port', '{port}'])
        for key, spec in [('llama', base), ('Bad', base), ('x', dict(base, kind='video')),
                          ('x', dict(base, launch=['x', '--host', '0.0.0.0', '--port', '{port}'])),
                          ('x', dict(base, launch=['x'])), ('x', dict(base, port='80')),
                          ('x', dict(base, exec='rm')), ('x', dict(base, setup=['echo hi'])),
                          ('x', dict(base, host='comfy', node='n')),
                          ('x', dict(name='X', kind='3d', host='missing', node='n'))]:
            with self.subTest(key=key, spec=spec), self.user_file({key: spec}):
                with self.assertRaises(ValueError):
                    media.services(reserved=app.NAMES)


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

    def strata_config(self, root, **extra):
        import json
        GIB = 1 << 30
        trunk, ple, pack = Path(root, 'trunk.gguf'), Path(root, 'ple.gguf'), Path(root, 'pack')
        pack.mkdir()
        with trunk.open('wb') as f:
            f.truncate(3 * GIB)  # sparse: 1 GiB dense + 2 GiB experts
        with ple.open('wb') as f:
            f.truncate(4 * GIB)
        (pack / 'native_experts.txt').write_text(f'# strata native experts v3 (n_expert 256, total {2 * GIB}; offsets)\n')
        args = ['--pack', str(pack), '--native', str(trunk), '--ple-gguf', str(ple), '--kv', 'int8',
                '--expert-cache', 'auto', '--max-context', '131072', '--kv-resident', '32768']
        path = Path(root, 'profile.json')
        path.write_text(json.dumps(dict(arch='qwen4exp_q4_lite', args=args, **extra)))
        return str(path)

    def test_strata_tiers(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root), parallel='2', reserve='', context='', resident='')
            info = guidance.inspect_model('strata', p, 32, 12)
            self.assertEqual(info['maximum'], 1048576)
            self.assertEqual(info['bytes'], (10560 + 1280) * 2)
            gpu, ram, ssd = info['tiers']
            parts = {x['name']: x['value'] for x in ram['parts']}
            self.assertAlmostEqual(parts['KV copy · 128K'], 131072 * 10560 * 2 / (1 << 30), places=2)
            self.assertEqual(parts['Experts'], 2.0)  # pinned copy of every expert
            self.assertEqual(ssd['used'], 0)
            self.assertEqual(info['verdict']['level'], 'ok')
            # Little RAM: the PLE table is read back from the SSD.
            tight = guidance.inspect_model('strata', p, 6, 12)
            self.assertEqual(tight['verdict']['level'], 'warn')
            self.assertGreater(tight['tiers'][2]['used'], 1)
            # Not even the pinned experts and KV fit: refuse to suggest a plan.
            short = guidance.inspect_model('strata', p, 2, 12)
            self.assertEqual(short['verdict']['level'], 'danger')
            self.assertIsNone(short['auto'])
            self.assertIsNone(guidance.inspect_model('strata', p, 32, 0)['fit'])

    def test_strata_auto_leaves_headroom(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root), parallel='1', reserve='', context='', resident='')
            auto = guidance.inspect_model('strata', p, 12, 12)['auto']
            ctx, resident = int(auto['context']), int(auto['resident'])
            self.assertIn(resident, (0, 8192, 16384, 32768))
            m = guidance.strata_model(__import__('json').loads(Path(p['model']).read_text()), p)
            self.assertEqual((ctx, resident), (524288, 32768))
            plan = guidance.strata_place(m, ctx, resident, 12, 12)
            self.assertLess(plan['tiers'][1]['used'] - plan['tiers'][1]['parts'][3]['value'], 12 - 3.2)
            # The next larger context would cut into the headroom.
            bigger = guidance.CONTEXTS[guidance.CONTEXTS.index(ctx) + 1]
            self.assertGreater(guidance.strata_place(m, bigger, resident, 12 - 3.2, 12 - 1.1)['ram_short'], 0)
            # Small contexts keep the whole KV cache on the card.
            small = guidance.inspect_model('strata', p, 4.6, 12)['auto']
            self.assertEqual((small['context'], small['resident']), ('32768', '0'))

    def test_reclaims_running_server_memory(self):
        with patch.object(app, 'memory', return_value=(10.0, 2.0)), \
             patch.object(app, 'status', return_value=dict(owned=True)), \
             patch.object(app, 'held', return_value=(8.0, 9.0)), \
             patch.object(app.guidance, 'inspect_model', return_value={}) as inspect:
            self.assertTrue(app.dispatch('guidance', 'strata', {})['reclaimed'])
            self.assertEqual(inspect.call_args.args[2:], (18.0, 11.0))


class PanelActionTests(unittest.TestCase):
    def test_image_model_pull(self):
        with tempfile.TemporaryDirectory() as root, comfy_at(root):
            args = app.recipe('comfy', 'pull', 'org/repo', '*.safetensors', 'loras')
            self.assertEqual(args[-1], str(Path(root, 'models/loras')))
            for name, pattern, folder in [('org/repo', '*.st', '../x'), ('bad', '*.st', 'loras'),
                                          ('org/repo', '--x', 'loras'), ('org/repo', '../*', 'vae')]:
                with self.assertRaises(ValueError):
                    app.recipe('comfy', 'pull', name, pattern, folder)
            with self.assertRaises(ValueError):
                app.recipe('haru', 'pull', 'org/repo', '*', 'loras')

    def test_page_is_remembered(self):
        with tempfile.TemporaryDirectory() as root, patch.object(app, 'CONFIG', Path(root, 'settings.json')):
            app.dispatch('ui', 'strata', {'page': 'voice'})
            self.assertEqual(app.settings()['ui'], {'page': 'voice'})
            with self.assertRaises(ValueError):
                app.dispatch('ui', 'strata', {'page': '../x'})

    def test_opencode_quick_launch(self):
        with patch.object(app, 'configure_opencode', return_value='OpenCode configured. Restart.') as setup, \
             patch.object(app.panel_tools, 'launch_app') as launch:
            self.assertIn('opening OpenCode', app.dispatch('opencode-launch', 'llama', {}))
            setup.assert_called_once_with('llama')
            self.assertEqual(launch.call_args.args[0], 'opencode')


class UsageTests(unittest.TestCase):
    def test_vram_per_service(self):
        meminfo = 'MemTotal:       67108864 kB\nMemAvailable:   33554432 kB\n'
        outputs = ['8192, 24576\n', '101, 6144\n202, 2048\n']
        groups = {'/proc/meminfo': meminfo, '/proc/101/cgroup': '0::/user.slice/app.slice/inference-panel-comfy.service\n',
                  '/proc/202/cgroup': '0::/user.slice/app.slice/firefox.scope\n'}
        run = lambda *a, **k: type('R', (), {'stdout': outputs.pop(0)})
        with patch.object(app.subprocess, 'run', side_effect=run), \
             patch.object(app.Path, 'read_text', lambda self: groups[str(self)]):
            info = app.usage()
        self.assertEqual(info['ram'], dict(used=32.0, total=64.0))
        self.assertEqual(info['gpu'], dict(used=8.0, total=24.0))
        self.assertEqual(info['services'], {'comfy': 6.0})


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
        with tempfile.TemporaryDirectory() as root, comfy_at(root), patch.object(media.shutil, 'which', return_value='bwrap'):
            Path(root, 'comfyui_version.py').write_text('__version__ = "0.47.0"')
            command = app.recipe('dust', 'install')[-1]
            self.assertIn('Sandflow-ai/comfyui-dust', command)
            self.assertIn('models/text_encoders/dust-research-v1-9b_int8_convrot.safetensors', command)
