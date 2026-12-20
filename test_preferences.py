import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inference as app
import media
import preferences as prefs

QUIET = {name: '' for name in ('INFERENCE_HOME', 'INFERENCE_MODELS', 'INFERENCE_TERMINAL', 'STRATA_SOURCE', 'TERMINAL')}


class Base(unittest.TestCase):
    """A user home holding the default AI home (the checkout's parent) and another folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.user = Path(tmp.name)
        self.default = self.user / 'Tools/ai-tools'
        self.other = self.user / 'AI'
        for folder in (self.default, self.other):
            folder.mkdir(parents=True)
        self.config = self.user / '.config/inference-panel/settings.json'
        env = patch.dict(os.environ, QUIET)
        env.start()
        self.addCleanup(env.stop)
        for name in QUIET:
            del os.environ[name]
        override = patch.multiple(prefs, CONFIG=self.config, HOME=self.user, DEFAULT_HOME=self.default,
                                  LEGACY_STRATA=self.user / 'dev/Strata')
        override.start()
        self.addCleanup(override.stop)

    def stored(self):
        return json.loads(self.config.read_text())


class Folders(Base):
    def test_defaults_follow_the_checkout(self):
        self.assertEqual(prefs.ai_home(), self.default)
        self.assertEqual(prefs.models_folder(), self.default / 'models')
        self.assertEqual(prefs.homes(), [self.default])
        info = prefs.overview()
        self.assertEqual((info['home']['value'], info['home']['stored'], info['home']['env']), (str(self.default), '', ''))
        self.assertEqual(info['former'], [])

    def test_settings_then_environment(self):
        prefs.save(dict(home=str(self.other)))
        self.assertEqual(prefs.ai_home(), self.other)
        self.assertEqual(prefs.models_folder(), self.other / 'models')
        with patch.dict(os.environ, INFERENCE_HOME=str(self.user / 'Env')):
            self.assertEqual(prefs.ai_home(), self.user / 'Env')
            self.assertEqual(prefs.overview()['home']['env'], 'INFERENCE_HOME')
            self.assertIn('INFERENCE_HOME still overrides it', prefs.save(dict(home=str(self.other))))
        models = self.user / 'Downloads/models'
        models.mkdir(parents=True)
        prefs.save(dict(models=str(models) + '/'))
        self.assertEqual(prefs.models_folder(), models)

    def test_rejects_bad_folders(self):
        for value, message in [('relative/path', 'absolute'), (str(self.user / 'missing'), 'not a folder'),
                               (str(self.user), 'home folder itself'), ('/', 'home folder itself')]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                prefs.save(dict(home=value))
        with self.assertRaisesRegex(ValueError, 'Unknown setting'):
            prefs.save(dict(port='8080'))
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            prefs.save(dict(home='/x\n'))
        self.assertFalse(self.config.exists())

    def test_earlier_homes_keep_working(self):
        # ComfyUI and Strata were installed in the default home; then the home moves.
        (self.default / 'ComfyUI').mkdir()
        (self.default / 'Strata/terminal').mkdir(parents=True)
        prefs.save(dict(home=str(self.other)))
        self.assertEqual(prefs.homes(), [self.other, self.default])
        spec = dict(source='ComfyUI')
        self.assertEqual(media.root(spec), self.default / 'ComfyUI')
        self.assertEqual(media.root(dict(source='Haru')), self.other / 'Haru')
        self.assertEqual(prefs.strata_source(), self.default / 'Strata')
        # A third home remembers both earlier ones; blank goes back to the default.
        third = self.user / 'Third'
        third.mkdir()
        prefs.save(dict(home=str(third)))
        self.assertEqual(prefs.homes(), [third, self.other, self.default])
        prefs.save(dict(home=''))
        self.assertEqual(prefs.homes(), [self.default, third, self.other])
        self.assertNotIn('home', self.stored()['preferences'])
        self.assertEqual(prefs.overview()['former'], [str(third), str(self.other)])

    def test_strata_lookup_order(self):
        self.assertEqual(prefs.strata_source(), self.default / 'Strata')
        (self.user / 'dev/Strata/terminal').mkdir(parents=True)
        self.assertEqual(prefs.strata_source(), self.user / 'dev/Strata')
        (self.default / 'Strata/terminal').mkdir(parents=True)
        self.assertEqual(prefs.strata_source(), self.default / 'Strata')
        with patch.dict(os.environ, STRATA_SOURCE='~/elsewhere'):
            self.assertEqual(prefs.strata_source(), Path('~/elsewhere').expanduser())

    def test_writes_keep_other_settings(self):
        with patch.object(app, 'CONFIG', self.config):
            app.save('llama', dict(port='9000'))
            prefs.save(dict(home=str(self.other)))
            app.save_ui(dict(page='settings'))
            data = self.stored()
        self.assertEqual(data['llama']['port'], '9000')
        self.assertEqual(data['preferences']['home'], str(self.other))
        self.assertEqual(data['ui'], dict(page='settings'))

    def test_broken_file_is_not_replaced(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text('{"llama": {"port": "9000"},}')
        self.assertEqual(prefs.ai_home(), self.default)
        with self.assertRaisesRegex(ValueError, 'not valid JSON'):
            prefs.save(dict(home=str(self.other)))
        self.assertEqual(self.config.read_text(), '{"llama": {"port": "9000"},}')

    def test_earlier_model_folders_are_scanned(self):
        old, new = self.default / 'models', self.other / 'models'
        old.mkdir()
        with patch.multiple(app, MODELS=new, LEGACY_MODELS=[new, old, self.user / 'Models']):
            self.assertEqual(app.legacy_models(), [old])

    def test_script_lookup(self):
        env = dict(os.environ, STRATA_SOURCE=str(self.other))
        result = subprocess.run([sys.executable, str(Path(prefs.__file__)), 'strata-source'],
                                capture_output=True, text=True, env=env, check=True)
        self.assertEqual(result.stdout.strip(), str(self.other))


class Terminals(Base):
    def which(self, *installed):
        return patch.object(prefs.shutil, 'which', side_effect=lambda name: f'/usr/bin/{name}' if name in installed else None)

    def test_automatic_prefers_terminal_variable(self):
        with self.which('kitty', 'konsole'):
            self.assertEqual(prefs.terminal_prefix(), ['kitty', '--hold'])
            with patch.dict(os.environ, TERMINAL='/usr/bin/konsole'):
                self.assertEqual(prefs.detected(), ['konsole', 'kitty'])
                self.assertEqual(prefs.terminal_prefix(), ['konsole', '--hold', '-e'])
        with self.which(), self.assertRaisesRegex(ValueError, 'No terminal found'):
            prefs.terminal_prefix()

    def test_chosen_and_custom(self):
        with self.which('kitty', 'foot', 'gnome-terminal'):
            prefs.save(dict(terminal='foot'))
            self.assertEqual(prefs.terminal_prefix(), ['foot', '--hold'])
            self.assertEqual(prefs.terminal_prefix('gnome-terminal')[:3], ['gnome-terminal', '--', 'sh'])
            prefs.save(dict(terminal='kitty --single-instance --hold'))
            self.assertEqual(prefs.terminal_prefix(), ['kitty', '--single-instance', '--hold'])
            with patch.dict(os.environ, INFERENCE_TERMINAL='foot --hold'):
                self.assertEqual(prefs.terminal_prefix(), ['foot', '--hold'])
            for value, message in [('nope --hold', 'not installed'), ('kitty "open', 'Terminal command')]:
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                    prefs.save(dict(terminal=value))
            info = prefs.overview()['terminal']
            self.assertEqual(info['command'], 'kitty --single-instance --hold')
            self.assertEqual([c['id'] for c in info['choices']], ['kitty', 'foot', 'gnome-terminal'])

    def test_wait_wrapper_reports_status(self):
        result = subprocess.run([*prefs.WAIT, 'sh', '-c', 'echo hi; exit 3'], capture_output=True, text=True,
                                stdin=subprocess.DEVNULL)
        self.assertIn('hi', result.stdout)
        self.assertIn('Finished with status 3', result.stdout)

    def test_panel_uses_the_choice(self):
        with self.which('kitty', 'alacritty'), patch.object(app.subprocess, 'Popen') as start:
            app.terminal(['echo', 'x'])
            self.assertEqual(start.call_args.args[0], ['kitty', '--hold', 'echo', 'x'])
            app.dispatch('terminal-test', 'strata', dict(terminal='alacritty'))
            self.assertEqual(start.call_args.args[0][:3], ['alacritty', '--hold', '-e'])
            prefs.save(dict(terminal='alacritty'))
            app.dispatch('terminal-test', 'strata', dict(terminal=''))
            self.assertEqual(start.call_args.args[0][:2], ['kitty', '--hold'])


if __name__ == '__main__':
    unittest.main()
