import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inference as app


class Recipes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        override = patch.multiple(app, SOURCE=self.root, CONFIG=self.root / 'settings.json',
                                  MODELS=self.root, HUB=self.root / 'hub', LEGACY_MODELS=[self.root / 'old-models'])
        override.start()
        self.addCleanup(override.stop)

    def test_connections(self):
        with patch.object(app, 'service', return_value=('active', 9321)), \
             patch.object(app, 'listening', return_value=True):
            for key in app.NAMES:
                self.assertEqual(app.status(key)['web_url'],
                                 None if key == 'muse' else 'http://127.0.0.1:9321/')
        with patch.object(app, 'service', return_value=('inactive', None)), \
             patch.object(app, 'listening', return_value=True):
            self.assertIsNone(app.status('llama')['web_url'])
            with self.assertRaises(ValueError):
                app.dispatch('opencode', 'llama', {})

    def test_opencode(self):
        path = self.root / 'opencode.json'
        original = b'{"model":"custom/a","providers":{"custom":{},"strata":{"models":{"old":{}}}}}'
        path.write_bytes(original)
        row = {'id':'local', 'limit':{'context':32000}}
        with patch.object(app, 'OPENCODE', path), \
             patch.object(app, 'status', return_value=dict(state='Listening', port=9123)), \
             patch.object(app, 'server_json', return_value={'data':[row]}) as get:
            app.dispatch('opencode', 'strata', {})
            get.assert_called_with(9123, '/v1/models')
            app.dispatch('opencode', 'strata', {})
            self.assertEqual(path.with_suffix('.json.bak').read_bytes(), original)
            cfg = json.loads(path.read_text())
            self.assertEqual(cfg['model'], 'custom/a')
            self.assertIn('custom', cfg['providers'])
            provider = cfg['providers']['strata']
            self.assertIn('old', provider['models'])
            self.assertEqual(provider['settings']['baseURL'], 'http://127.0.0.1:9123/v1')
            model = provider['models']['local']
            self.assertEqual(model['limit']['context'], 32000)
            self.assertIn('xhigh', model['capabilities']['reasoning']['effort'])
            for invalid in ('bad', '[]', '{"providers":null}'):
                path.write_text(invalid)
                with self.assertRaises(ValueError):
                    app.dispatch('opencode', 'strata', {})
                self.assertEqual(path.read_text(), invalid)

    def test_new_opencode(self):
        for key in ('llama', 'muse'):
            path = self.root / key / 'opencode.json'
            row = {'id':'model-a'}
            if key == 'muse':
                row['context_length'] = 8192
            with patch.object(app, 'OPENCODE', path), \
                 patch.object(app, 'status', return_value=dict(state='Listening', port=9123)), \
                 patch.object(app, 'server_json', side_effect=[
                     {'data':[row]}, {'default_generation_settings':{'n_ctx':8192}}]):
                app.dispatch('opencode', key, {})
            cfg = json.loads(path.read_text())
            self.assertEqual(cfg['model'], key + '/model-a')
            provider = cfg['providers'][key]
            self.assertEqual(provider['package'], '@opencode/ai/providers/openai-compatible')
            self.assertEqual(provider['models']['model-a']['limit']['context'], 8192)

    def test_opencode_unready_or_invalid(self):
        path = self.root / 'opencode.json'
        with patch.object(app, 'OPENCODE', path), \
             patch.object(app, 'status', return_value=dict(state='Listening', port=9123)):
            for data in ([], [{}], [{'id': 'a', 'limit': 'unknown'}], [{'id': 'a', 'context_length': 0}]):
                with patch.object(app, 'server_json', return_value={'data': data}), self.assertRaises(ValueError):
                    app.configure_opencode('strata')
            self.assertFalse(path.exists())

    def test_llama(self):
        model = self.root / 'a b.gguf'
        model.touch()
        settings = app.profile('llama', {'model': str(model), 'context': '8192'})
        args = app.launch('llama', settings)
        self.assertIn(str(model), args)
        self.assertIn('8192', args)
        self.assertIn('127.0.0.1', args)
        for value in ('-1', '65536', '2.5', '4;ls'):
            with self.assertRaises(ValueError):
                app.profile('llama', {'port': value})

    def test_shards(self):
        first = self.root / 'test-00001-of-00002.gguf'
        first.touch()
        (self.root / 'mmproj-F16.gguf').touch()
        self.assertEqual(app.models('llama'), [])
        (self.root / 'test-00002-of-00002.gguf').touch()
        self.assertEqual(app.models('llama'), [str(first)])

    def test_strata(self):
        folder = self.root / 'terminal'
        folder.mkdir()
        file = folder / 'strata-test.json'
        file.write_text('{"args":[]}')
        self.assertEqual(app.models('strata'), [str(file)])
        args = app.launch('strata', app.profile('strata', {'model': str(file)}))
        self.assertIn('--parallel', args)
        self.assertIn(str(file), args)
        self.assertEqual(file.read_text(), '{"args":[]}')

    def test_strata_lan(self):
        folder = self.root / 'terminal'
        folder.mkdir()
        file = folder / 'strata-test.json'
        file.write_text('{"args":[]}')
        def host(changes):
            args = app.launch('strata', app.profile('strata', {'model': str(file), **changes}))
            return args[args.index('--host') + 1]
        self.assertEqual(host({}), '127.0.0.1')
        self.assertEqual(host({'lan': 'on'}), '0.0.0.0')
        with self.assertRaises(ValueError):
            app.profile('strata', {'lan': 'yes'})
        with self.assertRaises(ValueError):
            app.profile('llama', {'lan': 'on'})
        with patch.object(app, 'service', return_value=('inactive', None)), \
             patch.object(app, 'binary', return_value='/usr/bin/true'), \
             patch.object(app, 'listening', return_value=False), \
             patch.object(app.subprocess, 'run') as run:
            run.return_value.returncode = 0
            app.control('strata', 'start', {'model': str(file), 'lan': 'on'})
            args = run.call_args.args[0]
            self.assertEqual(args[args.index('--description') + 1], 'Inference panel port 8080 on LAN')
        self.assertTrue(app.DESCRIPTION.fullmatch('Inference panel port 8080 on LAN')[2])
        self.assertIsNone(app.DESCRIPTION.fullmatch('Inference panel port 8080')[2])
        with patch.object(app, 'service', return_value=('active', 8080)), \
             patch.object(app, 'listening', return_value=True), \
             patch.object(app, 'on_lan', return_value=True), \
             patch.object(app, 'lan_address', return_value='192.168.1.20'):
            info = app.status('strata')
            self.assertTrue(info['lan'])
            self.assertEqual(info['lan_url'], 'http://192.168.1.20:8080/')
            self.assertEqual(info['web_url'], 'http://127.0.0.1:8080/')

    def test_muse(self):
        args = app.launch('muse', app.profile('muse', {'dflash': 'off'}))
        self.assertEqual(args[1], 'serve')
        self.assertIn('--no-dflash', args)
        self.assertIn('--prefix-cache-entries', args)
        self.assertEqual(app.recipe('muse', 'pull', 'glimmer_1_5', 'cuda-int4-text')[1:],
                         ['pull', 'glimmer_1_5', '--variant', 'cuda-int4-text'])

    def test_download(self):
        args = app.recipe('llama', 'pull', 'org/model', '*Q4*.gguf')
        self.assertIn('*Q4*.gguf', args)
        for bad in ('--help','../foo','org/../../bad','a;ls'):
            with self.assertRaises(ValueError):
                app.recipe('llama', 'pull', bad, '')
        self.assertIn('--no-start', app.recipe('strata', 'pull', 'qwen', 'Q2_0'))

    def test_save_independent(self):
        app.save('llama', {'port': '9001'})
        app.save('strata', {'port': '9002'})
        self.assertEqual(app.profile('llama')['port'], '9001')
        self.assertEqual(app.profile('strata')['port'], '9002')

    def test_external_listener(self):
        with patch.object(app, 'service', return_value=('inactive', None)), \
             patch.object(app, 'listening', return_value=True), \
             patch.object(app.subprocess, 'run') as run:
            self.assertEqual(app.status('strata')['state'], 'Port busy')
            with self.assertRaises(ValueError):
                app.control('strata', 'stop', {})
            run.assert_not_called()

    def test_validate_before_restart(self):
        with patch.object(app, 'service', return_value=('active', 8081)), \
             patch.object(app.subprocess, 'run') as run:
            with self.assertRaises(ValueError):
                app.control('llama', 'restart', {'model': '/missing.gguf'})
            run.assert_not_called()

    def test_start(self):
        with patch.object(app, 'service', return_value=('inactive', None)), \
             patch.object(app, 'binary', return_value='/usr/bin/true'), \
             patch.object(app, 'listening', return_value=False), \
             patch.object(app.subprocess, 'run') as run:
            run.return_value.returncode = 0
            app.control('muse', 'start', {})
            args = run.call_args.args[0]
            self.assertIn('--user', args)
            self.assertIn(app.unit('muse'), args)
            self.assertIn('serve', args)
            self.assertIn('--concurrency', args)

    def test_confirmation_cannot_be_reused(self):
        data = dict(kind='pull', name='glimmer_1_5', variant='')
        preview = app.dispatch('preview', 'muse', data)
        with patch.object(app, 'terminal') as terminal:
            with self.assertRaises(ValueError):
                app.dispatch('run', 'muse', dict(data, name='other', confirmed=preview))
            terminal.assert_not_called()
            app.dispatch('run', 'muse', dict(data, confirmed=preview))
            terminal.assert_called_once()

    def test_unified_setup(self):
        import setup
        self.assertIn('unified', setup.BACKENDS)
        self.assertTrue(setup.exec_line('unified', False).endswith('--backend unified'))

    def test_archive(self):
        (self.root / 'terminal').mkdir()
        (self.root / 'terminal/strata.py').touch()
        self.assertEqual(app.recipe('strata', 'remove')[-1], str(self.root) + '.disabled')

    def test_tray_quit_ends_poller(self):
        from types import SimpleNamespace
        import sys

        class Menu(list):
            SEPARATOR = None

            def __init__(self, *items):
                super().__init__(items)

        class Icon:
            stopped = False

            def __init__(self, *args):
                pass

            def run(self, setup):
                setup(self)

            def stop(self):
                self.stopped = True

            @property
            def menu(self):
                return self.items

            @menu.setter
            def menu(self, items):
                self.items = items
                items[-1][1](self)

        icon = Icon()
        tray = SimpleNamespace(Menu=Menu, MenuItem=lambda *a, **kw: a, Icon=lambda *a: icon)
        core = SimpleNamespace(ICONS={'offline': None})
        with patch.dict(sys.modules, {'pystray': tray, 'tray_core': core}), \
             patch.object(app, 'snapshot', side_effect=[{}]), \
             patch('time.sleep', side_effect=AssertionError('polling after Quit')):
            app.tray()
        self.assertTrue(icon.stopped)

    def test_staged_settings(self):
        import json
        path = self.root / 'strata-test.json'
        original = '{"args":["--ctx","8192","--kv-resident","4096"],"user_args":["--ctx","16384"]}'
        path.write_text(original)
        self.assertEqual(app.strata_values(path)['context'], '16384')
        changes = dict(model=str(path), context='32768', resident='8192', reserve='768')
        with patch.object(app, 'service', return_value=('active', 8080)), \
             patch.object(app, 'binary', return_value='/usr/bin/true'), \
             patch.object(app, 'checked') as run:
            app.save('strata', changes)
            run.assert_not_called()
            app.control('strata', 'restart', {})
            self.assertEqual(run.call_count, 2)
            cmd = run.call_args.args[0]
            cfg = json.loads(Path(cmd[cmd.index('--config') + 1]).read_text())
            self.assertEqual(cfg['args'], ['--ctx','32768','--kv-resident','8192','--vram-reserve-mib','768'])
            self.assertNotIn('16384', cfg['user_args'])
            self.assertEqual(original, path.read_text())
            with self.assertRaises(ValueError):
                app.control('strata', 'restart', {'resident': '65536'})
            self.assertEqual(run.call_count, 2)

    def test_installed_filter(self):
        with patch.object(app, 'binary', side_effect=lambda k: '/usr/bin/true' if k=='llama' else '/absent'):
            self.assertEqual(app.catalog()['installed'], ['llama'])
            self.assertEqual(app.catalog()['selected'], 'llama')

    def test_hf_files(self):
        files = [{'path': f'x-{i:05}-of-00002.gguf', 'size': 2**30} for i in (1,2)]
        self.assertFalse(app.gguf_options(files[:1], 8, 4))
        options = app.gguf_options(files + [{'path':'mmproj.gguf','size':1}], 8, 4)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]['variant'], 'x-*-of-00002.gguf')
        self.assertIn('2.0 GiB', options[0]['detail'])

    def test_invalid_staged_profile_does_not_replace_saved_model(self):
        path = self.root / 'strata.json'
        path.write_text('{"args":["--max-context","4096","--kv-resident","2048"]}')
        app.save('strata', {'model':str(path)})
        with self.assertRaises(ValueError):
            app.save('strata', {'context':'1024'})
        self.assertEqual(app.profile('strata')['context'], '')

    def test_all_resident_override(self):
        import json
        path = self.root / 'strata.json'
        path.write_text('{"args":["--kv-resident","1024"],"user_args":["--kv-resident","2048"]}')
        cfg = app.strata_config(app.profile('strata', {'model':str(path), 'resident':'0'}))
        self.assertEqual(json.loads(Path(cfg).read_text()), {'args': [], 'user_args': []})

    def test_llama_cache(self):
        model = self.root / 'model.gguf'
        model.touch()
        args = app.launch('llama', app.profile('llama', {'model':str(model),'cache':'q8_0','kv':'off'}))
        self.assertEqual(args.count('q8_0'), 2)
        self.assertIn('--no-kv-offload', args)

    def test_muse_catalog(self):
        with patch.object(app.subprocess, 'run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '  glimmer_1_5 (aliases: glimmer)\n    cuda-int4-text [recommended]\n    native-int4 [needs the native backend]'
            rows = app.discover('muse', '')['rows']
        self.assertEqual([r['variant'] for r in rows], ['cuda-int4-text'])

    def test_embedded_panel_first(self):
        with patch.object(app.subprocess, 'run') as run:
            run.return_value.returncode = 0
            app.panel()
            run.assert_called_once_with(['qs','ipc','call','inference','toggle'], capture_output=True)

    def test_theme_binding_upgrade(self):
        import integrate_ml4w as ml
        original = 'AiPanel {\n        id: aiCard\n        script: "' + str(ml.HERE / 'inference.py') + '"\n    }'
        upgraded = ml.patch_bar(original)
        self.assertIn('theme: Theme', upgraded)
        self.assertEqual(ml.patch_bar(upgraded), upgraded)

    def test_installs_every_panel_component(self):
        import integrate_ml4w as ml
        with patch.object(ml, 'patch_bar', side_effect=lambda text: text), \
             patch.multiple(ml, BAR=self.root / 'StatusbarApp', CUSTOM=self.root / 'custom.lua',
                            DESKTOP=self.root / 'ai.desktop'):
            (self.root / 'StatusbarApp').mkdir()
            (self.root / 'StatusbarApp/StatusbarWindow.qml').write_text('x')
            (self.root / 'custom.lua').write_text('')
            names = {path.name for path in ml.planned()}
        self.assertTrue({'AiPanel.qml', 'AiStyle.qml', 'AiHome.qml', 'AiButton.qml'} <= names)
        self.assertNotIn('shell.qml', names)

    def test_panel_update_notifies_quickshell(self):
        import integrate_ml4w as ml
        import os
        shell = self.root / 'shell.qml'
        shell.write_text('ShellRoot {}')
        os.utime(shell, (1, 1))
        with patch.multiple(ml, BAR=self.root / 'StatusbarApp', BACKUP=self.root / 'backup'):
            self.assertTrue(ml.install({ml.BAR / 'AiPanel.qml': 'new'}))
            self.assertFalse(ml.install({ml.BAR / 'AiPanel.qml': 'updated'}))
        self.assertGreater(shell.stat().st_mtime, 1)
        self.assertEqual(shell.read_text(), 'ShellRoot {}')
