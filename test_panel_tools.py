import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inference as app
import panel_tools as tools


class PanelTools(unittest.TestCase):
    def test_launchers(self):
        installed = {'t3code-nightly', 'agy', 'claude', 'claude-desktop'}
        with patch.object(app, 'binary', return_value='/absent'), patch.object(tools.shutil, 'which', side_effect=lambda name: '/bin/'+name if name in installed else None), \
             patch.object(app, 'terminal') as terminal, patch.object(app.subprocess, 'Popen') as start:
            rows = app.catalog()['apps']
            self.assertEqual({row['id'] for row in rows}, {'t3', 'antigravity', 'claude', 'claude-code'})
            app.dispatch('launch-app', 'llama', {'id':'antigravity', 'args':['--evil']})
            terminal.assert_called_once_with(['/bin/agy'])
            app.dispatch('launch-app', 'llama', {'id':'t3'})
            self.assertEqual(start.call_args.args[0], ['/bin/t3code-nightly'])
            for key in ('codex', '/tmp/app'):
                with self.assertRaises(ValueError):
                    app.dispatch('launch-app', 'llama', {'id':key})

    def test_update_checks(self):
        with patch.object(tools, 'remote_json', return_value={'status':'ahead', 'ahead_by':7}):
            self.assertTrue(tools.compare('llama', 'abc1234567')['available'])
        for state in ('identical', 'diverged', 'behind'):
            with patch.object(tools, 'remote_json', return_value={'status':state}):
                self.assertFalse(tools.compare('strata', 'a'*40)['available'])
        # A Homebrew version is compared with the formula, revision included.
        with patch.object(tools, 'remote_json', return_value={'versions': {'stable': '1.2.0'}, 'revision': 1}):
            self.assertTrue(tools.compare('llama', '1.2.0')['available'])
            self.assertEqual(tools.compare('llama', '1.2.0_1'), dict(available=False, message='Up to date'))
        with patch.object(tools, 'remote_json', return_value={'info':{'version':'0.1.0rc10'}}):
            self.assertTrue(tools.compare('muse', '0.1.0rc9')['available'])
            self.assertFalse(tools.compare('muse', '0.1.0')['available'])

    def test_cache_and_failures(self):
        with tempfile.TemporaryDirectory() as d, patch.object(tools, 'installed_version', side_effect=lambda k,*a: k), \
             patch.object(tools, 'compare', side_effect=lambda k,v: self.fake_result(k)) as check:
            cache = Path(d)/'updates.json'
            def run(force=False):
                return tools.updates({'llama':'a','muse':'b'}, cache, force)
            results = run()
            self.assertFalse(results['muse']['available'])
            self.assertIn('failed', results['muse']['message'])
            self.assertTrue(results['llama']['available'])
            run()
            self.assertEqual(check.call_count, 2)
            run(True)
            self.assertEqual(check.call_count, 4)
            with patch.object(tools.time, 'time', return_value=cache.stat().st_mtime+43201):
                run()
            self.assertEqual(check.call_count, 6)

    def fake_result(self, key):
        if key == 'muse':
            raise OSError('offline')
        return dict(available=True, message='Update available')

    def test_review_update(self):
        with patch.object(app, 'status', return_value=dict(state='Listening', owned=True)), \
             patch.object(app, 'terminal') as terminal:
            with self.assertRaises(ValueError):
                app.dispatch('run', 'muse', {'kind':'update','confirmed':'uv tool upgrade muse-inference'})
            terminal.assert_not_called()
        with patch.object(app, 'status', return_value=dict(state='Stopped', owned=False)), \
             patch.object(tools, 'installed_version', return_value='1'), patch.object(app, 'terminal') as terminal:
            data = {'kind':'update'}
            command = app.dispatch('preview', 'muse', data)
            self.assertEqual(command, 'uv tool upgrade muse-inference')
            app.dispatch('run', 'muse', dict(data, confirmed=command))
            terminal.assert_called_once_with(command.split())

    def test_known_installations(self):
        pacman = patch.object(tools.packages.shutil, 'which', side_effect=lambda n: '/usr/bin/' + n if n == 'pacman' else None)
        with pacman, patch.object(tools.packages, 'output', side_effect=[
                'llama.cpp-cuda-git', 'llama.cpp-cuda-git b13250.r1.261cd49cda-1']):
            self.assertEqual(tools.installed_version('llama', '/usr/bin/llama-server'), '261cd49cda')
        with pacman, patch.object(tools.packages, 'output', return_value='unrelated'):
            with self.assertRaises(ValueError):
                tools.installed_version('llama', '/usr/bin/other')
        with patch.object(tools, 'output', side_effect=[
                'https://github.com/Niko1221/Strata.git', 'origin/main', 'a'*40]):
            self.assertEqual(tools.installed_version('strata', '/src/terminal/serve/server.py'), 'a'*40)

    def test_failed_service_with_busy_port(self):
        with patch.object(app, 'service', return_value=('failed', 8081)), \
             patch.object(app, 'listening', return_value=True), \
             patch.object(tools, 'installed_version', return_value='abc'):
            with self.assertRaises(ValueError):
                app.dispatch('preview', 'llama', {'kind':'update'})
