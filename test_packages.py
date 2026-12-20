import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inference as app
import packages
import preferences


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'ai'
        self.home.mkdir()
        self.tools = set()
        env = patch.dict(os.environ, {'INFERENCE_INSTALLER': '', 'INFERENCE_HOME': str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        del os.environ['INFERENCE_INSTALLER']
        for override in (patch.object(preferences, 'CONFIG', self.root / 'settings.json'),
                         patch.object(preferences, 'DEFAULT_HOME', self.home),
                         patch.object(packages.shutil, 'which',
                                      side_effect=lambda n, **k: f'/usr/bin/{n}' if n in self.tools else None)):
            override.start()
            self.addCleanup(override.stop)

    def have(self, *tools):
        self.tools = set(tools)


class Choosing(Base):
    def test_automatic_order(self):
        self.have('pacman', 'yay', 'brew')
        self.assertEqual((packages.automatic(), packages.helper()), ('aur', 'yay'))
        self.have('pacman', 'brew')  # no AUR helper
        self.assertEqual(packages.automatic(), 'brew')
        self.have()
        self.assertEqual(packages.automatic(), 'source')
        self.have('pacman', 'paru', 'brew')
        preferences.save(dict(installer='brew'))
        self.assertEqual(packages.method(), 'brew')
        with self.assertRaisesRegex(ValueError, 'not available'):
            preferences.save(dict(installer='nix'))

    def test_backend_follows_gpu_and_compilers(self):
        self.assertEqual([packages.backend('aur', v) for v in ('nvidia', 'amd', 'intel', None)],
                         ['cuda', 'hip', 'vulkan', 'cpu'])
        self.assertEqual([packages.backend('source', v) for v in ('nvidia', 'amd')], ['vulkan', 'vulkan'])
        self.have('nvcc', 'hipconfig')
        self.assertEqual([packages.backend('source', v) for v in ('nvidia', 'amd')], ['cuda', 'hip'])

    def test_install_commands(self):
        self.have('pacman', 'paru', 'brew', 'nvcc')
        self.assertEqual(packages.install('nvidia'), ['paru', '-S', 'llama.cpp-cuda-git'])
        self.assertEqual(packages.install('amd'), ['paru', '-S', 'llama.cpp-hip-git'])
        preferences.save(dict(installer='brew'))
        self.assertEqual(packages.install('nvidia'), ['brew', 'install', 'llama.cpp'])
        preferences.save(dict(installer='source'))
        args = packages.install('nvidia')
        self.assertEqual((args[:2], args[-2:]), (['sh', '-c'], ['sh', str(self.home / 'llama.cpp')]))
        self.assertIn('git clone --depth 1 https://github.com/ggml-org/llama.cpp "$1"', args[2])
        self.assertIn('CUDACXX=/usr/bin/nvcc cmake -S "$1" -B "$1/build" -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON;', args[2])
        self.assertIn('--target llama-server', args[2])
        self.assertIn('-DCMAKE_BUILD_TYPE=Release;', packages.install(None)[2])
        self.assertEqual(packages.describe('source', 'nvidia'), f'Source build · CUDA · {self.home / "llama.cpp"}')

    def test_build_script_runs(self):
        """The build script with stand-in git and cmake that record their arguments."""
        bin_dir, log = self.root / 'bin', self.root / 'log'
        bin_dir.mkdir()
        for tool in ('git', 'cmake'):
            script = bin_dir / tool
            script.write_text(f'#!/bin/sh\necho {tool} "$@" >> {log}\n[ "$1" = clone ] && mkdir -p "$5/.git"; true\n')
            script.chmod(0o755)
        preferences.save(dict(installer='source'))
        args = packages.install(None)
        env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}')
        subprocess.run(args, env=env, check=True)
        lines = log.read_text().splitlines()
        self.assertEqual(lines[0], f'git clone --depth 1 https://github.com/ggml-org/llama.cpp {self.home}/llama.cpp')
        self.assertTrue(lines[1].startswith(f'cmake -S {self.home}/llama.cpp -B {self.home}/llama.cpp/build'))
        self.assertIn('--target llama-server', lines[2])
        subprocess.run(args, env=env, check=True)  # an existing checkout is not cloned again
        self.assertEqual(sum(line.startswith('git clone') for line in log.read_text().splitlines()), 1)


class Existing(Base):
    def test_homebrew(self):
        binary = self.root / 'linuxbrew/Cellar/llama.cpp/1.2.0_1/bin/llama-server'
        binary.parent.mkdir(parents=True)
        binary.touch()
        link = self.root / 'linuxbrew/bin/llama-server'
        link.parent.mkdir(parents=True)
        link.symlink_to(binary)
        self.assertEqual(packages.identify(link), dict(kind='brew', version='1.2.0_1'))
        self.assertEqual(packages.update(link), ['brew', 'upgrade', 'llama.cpp'])
        self.assertEqual(packages.remove(link), ['brew', 'uninstall', 'llama.cpp'])

    def test_source_build(self):
        root = self.home / 'llama.cpp'
        binary = root / 'build/bin/llama-server'
        binary.parent.mkdir(parents=True)
        binary.touch()
        (root / '.git').mkdir()
        with patch.object(packages, 'output', side_effect=lambda *a: 'git@github.com:ggml-org/llama.cpp.git'
                          if 'get-url' in a else 'c' * 40):
            self.assertEqual(packages.identify(binary), dict(kind='source', root=str(root), version='c' * 40))
            self.assertEqual(packages.update(binary)[-2:], ['sh', str(root)])
            self.assertEqual(packages.remove(binary), ['mv', '-T', '--no-clobber', '--', str(root), str(root) + '.disabled'])
        with patch.object(packages, 'output', return_value='https://github.com/someone/fork'):
            with self.assertRaisesRegex(ValueError, 'Unrecognized'):
                packages.identify(binary)
        # Not on PATH: the panel still finds the build.
        with patch.object(app.shutil, 'which', return_value=None):
            self.assertEqual(app.binary('llama'), str(binary))

    def test_aur_packages(self):
        self.have('pacman', 'yay')
        for version, expected in [('llama.cpp-hip-git b9881.r1.g4871961-1', '4871961'),
                                  ('llama.cpp-cuda-git b13250.r1.261cd49cda-1', '261cd49cda')]:
            package = version.split()[0]
            with self.subTest(package=package), patch.object(packages, 'output', side_effect=[package, version] * 2):
                self.assertEqual(packages.identify('/usr/bin/llama-server')['version'], expected)
                self.assertEqual(packages.update('/usr/bin/llama-server'), ['yay', '-S', '--rebuild', package])
        with patch.object(packages, 'output', side_effect=['llama.cpp-cuda-bin', 'llama.cpp-cuda-bin b13146-1'] * 2):
            with self.assertRaisesRegex(ValueError, 'not a Git package'):
                packages.update('/usr/bin/llama-server')
            self.assertEqual(packages.remove('/usr/bin/llama-server'), ['sudo', 'pacman', '-R', 'llama.cpp-cuda-bin'])
        failed = subprocess.CalledProcessError(1, 'pacman')
        with patch.object(packages, 'output', side_effect=failed), self.assertRaisesRegex(ValueError, 'Unrecognized'):
            packages.identify('/opt/llama/llama-server')


if __name__ == '__main__':
    unittest.main()
