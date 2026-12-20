import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import inference as app
import library
import storage
from test_library import write

OLD = time.time() - 3 * 86400


def aged(path, when=OLD):
    os.utime(path, (when, when))
    return path


class Home:
    """An AI home, a Hugging Face cache, Strata in ~/dev, ComfyUI and package caches."""

    def __init__(self, root):
        root = self.root = Path(root)
        self.user = root / 'user'
        self.home = self.user / 'Tools/ai-tools'
        self.panel = self.home / 'llama.cpp-tray-icon'
        write(self.panel / 'inference.py', text='')
        write(self.home / 'Hermes/notes.txt', text='x')
        self.hub = self.user / '.cache/huggingface/hub'
        self.models = self.home / 'models'
        self.legacy = self.user / 'Models'
        write(self.legacy / 'org/Tiny-GGUF/Tiny-Q4_0.gguf', 700)
        self.source = self.user / 'dev/Strata'
        write(self.source / 'terminal/strata.py', text='')
        write(self.user / 'dev/Strata-fork/terminal/strata.py', text='')
        self.data = self.user / 'dev/Strata-data'
        self.comfy = self.home / 'ComfyUI'
        write(self.comfy / 'main.py', text='')
        write(self.comfy / 'models/checkpoints/a.safetensors', 900)
        for name in ('pip', 'uv'):
            write(self.user / f'.cache/{name}/x', 10)
        self.state = root / 'state'

    def ctx(self, **extra):
        return dict(home=self.home, panel=self.panel, user_home=self.user, cache=self.user / '.cache',
                    data_home=self.user / '.local/share', hub=self.hub, models=self.models,
                    legacy_models=[self.legacy], folders=[self.models, self.legacy],
                    llama_cache=self.user / '.cache/llama.cpp', strata_source=self.source, strata_data=self.data,
                    media=[('comfy', 'ComfyUI', self.comfy / 'models', ['checkpoints'])],
                    services=[('comfy', 'ComfyUI', self.comfy)], locations=self.root / 'locations.json',
                    state_dir=self.state, profiles=dict(llama='', strata='', muse=''),
                    running=dict(llama=False, strata=False, muse=False), state=self.root / 'models.json',
                    updates=self.root / 'updates.json', journal=lambda key: '',
                    delete_roots=[self.models, self.legacy, self.hub, self.data, self.comfy / 'models']) | extra


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h = Home(tmp.name)
        env = patch.dict(os.environ, {'PIP_CACHE_DIR': '', 'UV_CACHE_DIR': '', 'TRITON_CACHE_DIR': ''})
        env.start()
        self.addCleanup(env.stop)

    def names(self, ctx=None):
        return {r['name']: r for r in storage.locations(ctx or self.h.ctx())}


class LocationTests(Base):
    def test_builtin_locations(self):
        rows = self.names()
        self.assertEqual(rows['Strata · Strata']['note'], 'Used by the panel')
        self.assertEqual(rows['Strata · Strata-fork']['note'], 'Another Strata checkout')
        self.assertTrue(rows['ComfyUI']['in_home'] and rows['ComfyUI models']['in_home'])
        self.assertFalse(rows['Model folder']['in_home'])
        self.assertEqual(rows['Hermes']['note'], 'In the AI home')
        self.assertNotIn('llama.cpp-tray-icon', rows)
        self.assertNotIn('Model downloads', rows)  # not created until the first download
        self.assertEqual({r['kind'] for n, r in rows.items() if 'cache' in n}, {'cache'})
        self.assertTrue(rows['uv cache']['clean'] and not rows['ComfyUI']['clean'])
        self.assertIsNone(rows['ComfyUI']['size'])

    def test_add_and_remove_user_locations(self):
        ctx = self.h.ctx()
        extra = self.h.user / 'Documents/llm-notes'
        extra.mkdir(parents=True)
        for path, error in [('relative/path', 'absolute'), (str(self.h.user / 'nope'), 'No folder'),
                            (str(self.h.user), 'whole home'), ('/', 'whole home'),
                            (str(self.h.comfy / 'models/checkpoints'), 'Inside ComfyUI'),
                            (str(self.h.user / 'dev'), 'Contains Strata'), (str(self.h.comfy), 'Already listed')]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, error):
                storage.add_location(ctx, path, 'engine')
        with self.assertRaisesRegex(ValueError, 'Kind'):
            storage.add_location(ctx, str(extra), 'outputs')
        storage.add_location(ctx, str(extra), 'models', 'Notes')
        row = self.names()['Notes']
        self.assertFalse(row['builtin'])
        self.assertEqual(storage.user_model_folders(ctx), [extra])
        with self.assertRaisesRegex(ValueError, 'Only folders you added'):
            storage.remove_location(ctx, self.names()['ComfyUI']['id'])
        storage.remove_location(ctx, row['id'])
        self.assertNotIn('Notes', self.names())
        self.assertTrue(extra.is_dir())

    def test_total_counts_nested_locations_once(self):
        rows = [dict(path='/a', size=10), dict(path='/a/b', size=4), dict(path='/c', size=1), dict(path='/d', size=None)]
        self.assertEqual(storage.total(rows), 11)

    def test_scan_measures_sizes(self):
        with patch.object(storage, 'measure', return_value=1234), patch.object(storage, 'owners', return_value={}):
            message = storage.scan(self.h.ctx())
        self.assertIn('nothing to clean up', message)
        self.assertEqual(self.names()['ComfyUI']['size'], 1234)


class PartialTests(Base):
    def test_hub_partials(self):
        repo = self.h.hub / 'models--org--Old-GGUF/blobs'
        aged(write(repo / f'{"a" * 64}.incomplete', 100))
        write(repo / ('a' * 64), 100)
        aged(write(repo / f'{"b" * 64}.downloadInProgress', 50))
        busy = self.h.hub / 'models--org--Busy-GGUF/blobs'
        aged(write(busy / f'{"c" * 64}.incomplete', 10))
        write(busy / f'{"d" * 64}.incomplete', 10)  # written just now: a download may be running
        found = storage.partials(self.h.ctx())
        self.assertEqual([s['title'] for s in found], ['Unfinished download · org/Old-GGUF'])
        self.assertEqual(found[0]['size'], 150)
        self.assertFalse(found[0]['leftover'])

    def test_local_dir_partials(self):
        folder = self.h.comfy / 'models/checkpoints'
        download = folder / '.cache/huggingface/download'
        sha = 'e' * 64
        write(download / 'a.safetensors.metadata', text=f'rev\n{sha}\n1\n')
        aged(write(download / f'XYZ.{sha}.1234.incomplete', 30))
        aged(write(download / f'XYZ.{"f" * 64}.9.incomplete', 30))
        aged(write(self.h.comfy / 'models/checkpoints/b.safetensors.part', 5))
        write(self.h.comfy / 'models/checkpoints/c.safetensors.part', 5)
        found = {s['paths'][0].rsplit('/', 1)[-1]: s for s in storage.partials(self.h.ctx())}
        self.assertEqual(set(found), {f'XYZ.{sha}.1234.incomplete', f'XYZ.{"f" * 64}.9.incomplete', 'b.safetensors.part'})
        self.assertTrue(found[f'XYZ.{sha}.1234.incomplete']['leftover'])
        self.assertIn('a.safetensors', found[f'XYZ.{sha}.1234.incomplete']['title'])
        self.assertFalse(found[f'XYZ.{"f" * 64}.9.incomplete']['leftover'])
        self.assertFalse(found['b.safetensors.part']['leftover'])
        command = storage.recipe(self.h.ctx(), 'cleanup', found['b.safetensors.part']['id'])
        self.assertEqual(command, ['rm', '-f', '--', str(self.h.comfy / 'models/checkpoints/b.safetensors.part')])


class DuplicateTests(Base):
    def setUp(self):
        super().setUp()
        small = patch.object(storage, 'DUPLICATE_MIN', 1000)
        small.start()
        self.addCleanup(small.stop)
        fam = self.h.data / 'models/fam'
        self.pack = self.h.data / 'packs/one'
        self.a = write(fam / 'mmproj.gguf', text='m' * 2000)
        self.b = write(self.h.comfy / 'models/checkpoints/mmproj.gguf', text='m' * 2000)
        self.c = write(self.pack / 'dense.bin', text='m' * 2000)
        write(fam / 'other.gguf', text='n' * 2000)  # same size, other content
        self.cfg = write(self.h.source / 'terminal/strata-one.json', text=json.dumps(dict(
            arch='qwen4exp_q4_lite', model_name='one', args=['--pack', str(self.pack), '--native', str(fam / 'trunk.gguf')])))

    def scan(self, **ctx):
        with patch.object(storage, 'measure', return_value=None):
            storage.scan(self.h.ctx(**ctx))
        return {Path(s['paths'][0]): s for s in storage.suggestions(self.h.ctx(**ctx)) if s['kind'] == 'duplicate'}

    def test_unused_copies_are_deleted_and_used_ones_shared(self):
        btrfs = patch.object(storage, 'file_system', return_value='btrfs')
        btrfs.start()
        self.addCleanup(btrfs.stop)
        found = self.scan()
        # The checkpoint is a ComfyUI model, and dense.bin is inside a pack a Strata config uses.
        self.assertEqual(set(found), {self.a, self.c})
        self.assertEqual({s['keep'] for s in found.values()}, {str(self.b)})  # used, and the oldest of those
        self.assertEqual(found[self.a]['action'], 'delete')
        self.assertEqual(found[self.c]['action'], 'reflink')
        self.assertIn('both paths stay', found[self.c]['detail'])
        command = storage.recipe(self.h.ctx(), 'cleanup', found[self.c]['id'])
        self.assertEqual(command[:2], ['bash', '-c'])
        self.assertTrue(command[2].startswith(f'if cmp -s -- {self.b} {self.c}; then'))
        self.assertIn('--reflink=always', command[2])
        command = storage.recipe(self.h.ctx(), 'cleanup', found[self.a]['id'])
        self.assertIn(f'rm -f -- {self.a};', command[2])

    def test_other_file_systems_only_report(self):
        with patch.object(storage, 'file_system', return_value='ext4'):
            found = self.scan()
        self.assertEqual(found[self.c]['action'], '')
        self.assertEqual(found[self.c]['size'], 0)
        with self.assertRaisesRegex(ValueError, 'cannot share storage'):
            storage.recipe(self.h.ctx(), 'cleanup', found[self.c]['id'])

    def test_running_server_blocks_the_change(self):
        profiles = dict(llama='', strata=str(self.cfg), muse='')
        with patch.object(storage, 'file_system', return_value='btrfs'):
            found = self.scan(profiles=profiles, running=dict(llama=False, strata=True, muse=False))
            self.assertTrue(found[self.c]['running'])
            with self.assertRaisesRegex(ValueError, 'Stop the server'):
                storage.recipe(self.h.ctx(profiles=profiles, running=dict(llama=False, strata=True, muse=False)),
                               'cleanup', found[self.c]['id'])

    def test_recorded_hashes_and_changed_files(self):
        # Strata's .done hash stands in for reading the file; the command still compares bytes first.
        sha = 'ab' * 32
        write(f'{self.a}.done', text=f'sha256 {sha}')
        self.assertEqual(storage.sha256(self.a, {}), sha)
        with patch.object(storage, 'file_system', return_value='btrfs'):
            found = self.scan()
        self.assertNotIn(self.a, found)
        write(self.c, text='z' * 2000)  # changed since the scan
        with patch.object(storage, 'file_system', return_value='btrfs'):
            self.assertEqual(storage.duplicate_suggestions(self.h.ctx(), storage.load_state(self.h.ctx())['duplicates']), [])

    def test_already_shared_copies_are_skipped(self):
        with patch.object(storage, 'first_extent', return_value=4096):
            groups = storage.find_duplicates(self.h.ctx(), {})
        self.assertEqual(groups, [])


class RecipeTests(Base):
    def test_cache_cleaners(self):
        rows = self.names()
        self.assertEqual(storage.recipe(self.h.ctx(), 'clean', rows['uv cache']['id']), ['uv', 'cache', 'prune'])
        with self.assertRaisesRegex(ValueError, 'Nothing to clean'):
            storage.recipe(self.h.ctx(), 'clean', rows['ComfyUI']['id'])
        with self.assertRaisesRegex(ValueError, 'Scan again'):
            storage.recipe(self.h.ctx(), 'cleanup', 'missing')

    def test_paths_outside_model_folders_are_refused(self):
        bad = dict(id='x', kind='partial', action='delete', paths=[str(self.h.user / 'notes.incomplete')], detail='')
        with patch.object(storage, 'suggestions', return_value=[bad]), self.assertRaisesRegex(ValueError, 'outside'):
            storage.recipe(self.h.ctx(), 'cleanup', 'x')
        bad['paths'] = [str(self.h.models / 'finished.gguf')]
        self.h.models.mkdir()
        with patch.object(storage, 'suggestions', return_value=[bad]), self.assertRaisesRegex(ValueError, 'finished'):
            storage.recipe(self.h.ctx(), 'cleanup', 'x')


class InferenceTests(Base):
    def test_model_folders_and_local_dir_updates(self):
        locations = self.h.root / 'locations.json'
        extra = self.h.user / 'More'
        write(extra / 'org/Big-GGUF/Big-Q4_0.gguf', 300)
        library.store(locations, [dict(path=str(extra), kind='models', name='More')])
        with patch.multiple(app, MODELS=self.h.models, LEGACY_MODELS=[self.h.models, self.h.legacy], CONFIG=self.h.root / 'settings.json'):
            self.assertEqual(app.model_folders(), [self.h.models, self.h.legacy, extra])
            ctx = self.h.ctx(folders=app.model_folders(), delete_roots=app.model_folders())
            rows = {r['source']: r for g in library.inventory(ctx)['groups'] for r in g['entries']}
            self.assertEqual(rows['org/Big-GGUF']['local_dir'], str(extra / 'org/Big-GGUF'))
            with patch.object(app, 'library_context', return_value=ctx):
                command = app.dispatch('preview', 'llama', dict(kind='model-update', name=rows['org/Tiny-GGUF']['id']))
            self.assertTrue(command.endswith(f"--local-dir {self.h.legacy / 'org/Tiny-GGUF'}"))

    def test_dispatch_storage_actions(self):
        with patch.object(app, 'storage_context', return_value=self.h.ctx()):
            data = app.dispatch('storage', 'strata', {})
            self.assertEqual(data['home'], str(self.h.home))
            self.assertIn('Engines & apps', [k['label'] for k in data['kinds']])
            folder = self.h.user / 'Agents'
            folder.mkdir()
            self.assertIn('Added Agents', app.dispatch('location-add', 'strata', dict(path=str(folder), kind='engine')))
            ident = storage.location_id(folder)
            self.assertIn('stay', app.dispatch('location-remove', 'strata', dict(id=ident)))
            uv = storage.location_id(self.h.user / '.cache/uv')
            self.assertEqual(app.dispatch('preview', 'strata', dict(kind='clean', name=uv)), 'uv cache prune')
        self.assertIn('storage', app.PAGES)


if __name__ == '__main__':
    unittest.main()
