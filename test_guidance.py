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

    def test_gguf_fields_past_string_lists(self):
        import struct
        import guidance
        def text(v):
            return struct.pack('<Q', len(v)) + v.encode()
        with tempfile.TemporaryDirectory() as root:
            # Qwen4's trunk lists general.tags before its context length.
            path = Path(root, 'tagged.gguf')
            path.write_bytes(struct.pack('<4sIQQ', b'GGUF', 3, 0, 3)
                             + text('general.tags') + struct.pack('<IIQ', 9, 8, 2) + text('a') + text('long tag')
                             + text('qwen4exp.context_length') + struct.pack('<II', 4, 1048576)
                             + text('qwen4exp.block_count') + struct.pack('<II', 4, 40))
            self.assertEqual(guidance.gguf_fields(path),
                             {'qwen4exp.context_length': 1048576, 'qwen4exp.block_count': 40})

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
            parts = {x['name']: x for x in ram['parts']}
            self.assertAlmostEqual(parts['KV copy · 128K']['value'], 131072 * 10560 * 2 / (1 << 30), places=2)
            # By default every expert has a pinned RAM copy, here a copy of what the card holds.
            self.assertEqual(parts['Experts · copy of VRAM']['value'], 2.0)
            self.assertTrue(parts['Experts · copy of VRAM']['dim'])
            self.assertEqual(parts['Experts']['value'], 0)
            self.assertEqual(parts['Engine buffers']['value'], guidance.HOST_WORK['pinned'])
            self.assertTrue(all(x['tip'] for x in gpu['parts'] + ram['parts'] + ssd['parts']))
            # The PLE table is read past the page cache: it stays on the SSD and is no warning.
            self.assertEqual(ssd['used'], 0)
            self.assertEqual([(x['name'], x['value'], x['kind']) for x in ssd['parts'] if x.get('kind')],
                             [('PLE table', 4.0, 'stays')])
            self.assertEqual(info['verdict']['level'], 'ok')
            self.assertEqual(guidance.inspect_model('strata', p, 11, 12)['verdict']['level'], 'ok')
            # Not even the pinned experts and KV fit: refuse to suggest a plan.
            short = guidance.inspect_model('strata', p, 2, 12)
            self.assertEqual(short['verdict']['level'], 'danger')
            self.assertIsNone(short['auto'])
            self.assertIsNone(guidance.inspect_model('strata', p, 32, 0)['fit'])

    def test_gguf_tensor_bytes_from_offsets(self):
        import guidance
        import struct
        def text(v):
            return struct.pack('<Q', len(v)) + v.encode()
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, 'trunk.gguf')
            # A string array (the tokenizer) and an int array before the tensor table.
            head = struct.pack('<4sIQQ', b'GGUF', 3, 2, 3)
            head += text('tokenizer.ggml.tokens') + struct.pack('<IIQ', 9, 8, 2) + text('a') + text('bc')
            head += text('rope.sections') + struct.pack('<IIQ', 9, 5, 3) + struct.pack('<3i', 1, 2, 3)
            head += text('general.alignment') + struct.pack('<II', 4, 64)
            head += text('token_embd.weight') + struct.pack('<IQQIQ', 2, 4, 8, 30, 0)
            head += text('output.weight') + struct.pack('<IQIQ', 1, 4, 0, 192)
            start = (len(head) + 63) // 64 * 64
            path.write_bytes(head.ljust(start, b'\0') + bytes(192 + 100))
            self.assertEqual(guidance.gguf_tensor_bytes(path, {'token_embd.weight', 'output.weight', 'x'}),
                             {'token_embd.weight': 192, 'output.weight': 100})
            path.write_bytes(b'GGUF')
            with self.assertRaises(struct.error):
                guidance.gguf_tensor_bytes(path, {'token_embd.weight'})

    def test_strata_token_embedding_in_ram(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root), parallel='1', reserve='', context='', resident='')
            with patch.object(guidance, 'gguf_tensor_bytes', return_value={'token_embd.weight': 1 << 29}):
                gpu, ram = guidance.inspect_model('strata', p, 32, 12)['tiers'][:2]
            self.assertEqual({x['name']: x['value'] for x in gpu['parts']}['Trunk'], 0.5)
            self.assertEqual({x['name']: x['value'] for x in ram['parts']}['Token embedding'], 0.5)

    def test_strata_mapped_ple_spills(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root, user_args=['--ple-io', 'mmap']), parallel='2',
                     reserve='', context='', resident='')
            # Pinned: 2 experts + 2.58 KV copy + buffers; 11 GiB leaves less than the 4 GiB table.
            tight = guidance.inspect_model('strata', p, 11, 12)
            self.assertEqual(tight['verdict']['level'], 'warn')
            ram, ssd = tight['tiers'][1:]
            self.assertAlmostEqual(ram['used'], 11, places=1)
            self.assertAlmostEqual(ssd['used'] + {x['name']: x['value'] for x in ram['parts']}['PLE table · cached'], 4, places=1)

    def test_strata_resident_experts_skip_the_copy(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root, user_args=['--resident-experts']), parallel='1',
                     reserve='', context='', resident='')
            ram = {x['name']: x['value'] for x in guidance.inspect_model('strata', p, 32, 12)['tiers'][1]['parts']}
            self.assertEqual((ram['Experts · copy of VRAM'], ram['Experts']), (0, 0))
            # A card too small for every expert: RAM holds exactly the ones it misses.
            ram = {x['name']: x['value'] for x in guidance.inspect_model('strata', p, 32, 5)['tiers'][1]['parts']}
            self.assertGreater(ram['Experts'], 0)
            self.assertEqual(ram['Experts · copy of VRAM'], 0)

    def test_bars_frame_the_whole_device(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root), parallel='1', reserve='', context='', resident='')
            info = guidance.inspect_model('strata', p, 25, 21, machine=dict(ram=30.5, gpu=24), now=dict(ram=8.6, gpu=18.2))
            gpu, ram, ssd = info['tiers']
            self.assertEqual((ram['total'], ram['other'], ram['budget'], ram['now']), (30.5, 5.5, 25, 8.6))
            self.assertEqual((gpu['total'], gpu['other'], gpu['now']), (24, 3, 18.2))
            self.assertNotIn('other', ssd)
            # No device totals: the bar stays the launch's budget.
            self.assertNotIn('other', guidance.inspect_model('strata', p, 25, 21)['tiers'][1])

    def test_strata_auto_leaves_headroom(self):
        import guidance
        with tempfile.TemporaryDirectory() as root:
            p = dict(model=self.strata_config(root), parallel='1', reserve='', context='', resident='')
            auto = guidance.inspect_model('strata', p, 16, 12)['auto']
            ctx, resident = int(auto['context']), int(auto['resident'])
            self.assertIn(resident, (0, 8192, 16384, 32768))
            m = guidance.strata_model(__import__('json').loads(Path(p['model']).read_text()), p)
            self.assertEqual((ctx, resident), (524288, 32768))
            plan = guidance.strata_place(m, ctx, resident, 16, 12)
            self.assertLess(plan['tiers'][1]['used'], 16 - 3.6)
            # The next larger context would cut into the headroom.
            bigger = guidance.CONTEXTS[guidance.CONTEXTS.index(ctx) + 1]
            self.assertGreater(guidance.strata_place(m, bigger, resident, 16 - 3.6, 12 - 1.1)['ram_short'], 0)
            # Small contexts keep the whole KV cache on the card.
            small = guidance.inspect_model('strata', p, 10, 12)['auto']
            self.assertEqual((small['context'], small['resident']), ('32768', '0'))

    def test_reclaims_running_server_memory(self):
        use = dict(ram=dict(used=20.0, total=30.5), gpu=dict(used=22.0, total=24.0), services={})
        with patch.object(app, 'memory', return_value=(10.0, 2.0)), \
             patch.object(app, 'usage', return_value=use), \
             patch.object(app, 'status', return_value=dict(owned=True)), \
             patch.object(app, 'held', return_value=(8.0, 9.0)), \
             patch.object(app.guidance, 'inspect_model', return_value={}) as inspect:
            self.assertTrue(app.dispatch('guidance', 'strata', {})['reclaimed'])
            self.assertEqual(inspect.call_args.args[2:], (18.0, 11.0, dict(ram=30.5, gpu=24.0), dict(ram=8.0, gpu=9.0)))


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


def fake_read(files, path):
    if str(path) not in files:
        raise FileNotFoundError(str(path))
    return files[str(path)]


class UsageTests(unittest.TestCase):
    def test_vram_per_service(self):
        meminfo = 'MemTotal:       67108864 kB\nMemAvailable:   33554432 kB\n'
        card = dict(id='nvidia:GPU-1', vendor='nvidia', name='RTX', total=24576, used=8192, free=16384,
                    address='0000:01:00.0', uuid='GPU-1')
        # Process 101 also holds memory on another card, which the meter leaves out.
        apps = 'GPU-1, 101, 6144\nGPU-1, 202, 2048\nGPU-2, 101, 999\n'
        groups = {'/proc/meminfo': meminfo, '/proc/101/cgroup': '0::/user.slice/app.slice/inference-panel-comfy.service\n',
                  '/proc/202/cgroup': '0::/user.slice/app.slice/firefox.scope\n'}
        with patch.object(app.gpus, 'detect', return_value=([card], '')), \
             patch.object(app.gpus, 'run', return_value=apps), \
             patch.object(app.Path, 'read_text', lambda self: fake_read(groups, self)):
            info = app.usage()
        self.assertEqual(info['ram'], dict(used=32.0, total=64.0))
        self.assertEqual(info['gpu'], dict(used=8.0, total=24.0, name='RTX'))
        self.assertEqual(info['services'], {'comfy': 6.0})
        with patch.object(app.gpus, 'detect', return_value=([], 'No GPU found.')), \
             patch.object(app.Path, 'read_text', lambda self: fake_read(groups, self)):
            info = app.usage()
        self.assertEqual((info['gpu'], info['gpu_note']), (None, 'No GPU found.'))


class SetupTests(unittest.TestCase):
    def test_confirmed_commands_only(self):
        # Exercise the initial checkout recipe even when Haru is installed on this PC.
        with tempfile.TemporaryDirectory() as tmp, patch.dict('os.environ', HARU_SOURCE=str(Path(tmp)/'Haru')), \
                patch.object(app, 'status', return_value=dict(state='Stopped')), patch.object(app, 'terminal') as terminal:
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
