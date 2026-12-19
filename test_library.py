import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import inference as app
import library


def write(path, size=0, text=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if text is not None:
        path.write_text(text)
    else:
        with path.open('wb') as f:
            f.truncate(size)
    return path


def link(path, target):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, path)
    return path


SHA_A = 'a' * 64
SHA_B = 'b' * 64
SHA_P = 'c' * 64


class Tree:
    """A small home with a Hugging Face cache, ~/Models, Strata and ComfyUI."""

    def __init__(self, root):
        self.root = Path(root)
        hub = self.hub = self.root / 'hub'
        repo = hub / 'models--org--Model-7B-GGUF'
        write(repo / 'refs/main', text='rev2')
        # xet-style: repo blob links to a global blob.
        write(hub / 'blobs/aa/xa', 4000)
        link(repo / f'blobs/{SHA_A}', '../../blobs/aa/xa')
        write(repo / f'blobs/{SHA_B}', 3000)
        write(repo / f'blobs/{SHA_P}', 500)
        for rev in ('rev1', 'rev2'):
            snap = repo / 'snapshots' / rev
            link(snap / 'Model-7B-Q4_K_M.gguf', f'../../blobs/{SHA_A}')
            link(snap / 'mmproj-F16.gguf', f'../../blobs/{SHA_P}')
        link(repo / 'snapshots/rev2/Q8_0/Model-7B-Q8_0-00001-of-00002.gguf', f'../../../blobs/{SHA_B}')
        link(repo / 'snapshots/rev2/Q8_0/Model-7B-Q8_0-00002-of-00002.gguf', f'../../../blobs/{SHA_B}')
        partial = write(repo / f'blobs/{"d" * 64}.incomplete', 100)
        old = time.time() - 7200
        os.utime(partial, (old, old))
        # A second repository with the same real file.
        other = hub / 'models--org2--Model-7B-abliterated-GGUF'
        link(other / f'blobs/{SHA_A}', '../../blobs/aa/xa')
        link(other / 'snapshots/r/Model-7B-abliterated-Q4_K_M.gguf', f'../../blobs/{SHA_A}')
        # ~/Models from hf download --local-dir.
        self.models = self.root / 'Models'
        write(self.models / 'org3/Tiny-GGUF/Tiny-Q4_0.gguf', 700)
        write(self.models / 'org3/Tiny-GGUF/.cache/huggingface/download/Tiny-Q4_0.gguf.metadata', text=f'rev9\n{SHA_A}\n1\n')
        # Strata: two configs share the PLE table and the vision projector.
        self.source = self.root / 'Strata'
        data = self.data = self.root / 'Strata-data'
        fam = data / 'models/qwen4-35b-a3b'
        write(fam / 'Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf', 2000)
        write(fam / 'mmproj-BF16.gguf', 300)
        for build, pack in (('GSQ-RCO-IQ3_XXS', 'one'), ('UD-IQ4_XS', 'two')):
            write(fam / f'trunk40-{build}.gguf', 1000)
            write(fam / f'Qwen4-35B-A3B-{build}-00001-of-00002.gguf', 1500)
            write(fam / f'Qwen4-35B-A3B-{build}-00001-of-00002.gguf.done', text='ok')
            write(data / f'packs/{pack}/experts.bin', 800)
            cfg = dict(arch='qwen4exp_q4_lite', shape_title='Qwen Qwen4-35B-A3B', model_name=f'qwen4-{build.lower()}',
                       args=['--pack', str(data / f'packs/{pack}'), '--native', str(fam / f'trunk40-{build}.gguf'),
                             '--ple-gguf', str(fam / 'Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf')],
                       vision={'mmproj': str(fam / 'mmproj-BF16.gguf')},
                       log=str(self.source / f'terminal/strata-{pack}.log'))
            write(self.source / f'terminal/strata-{pack}.json', text=json.dumps(cfg))
        write(self.source / 'terminal/strata-one.log',
              text='strata serve: prompt 9 tokens, 100 generated in 500 ms (200.0 tok/s)\n'
                   'strata serve: prompt 9 tokens, 100 generated in 400 ms (250.0 tok/s)\n')
        write(self.source / 'terminal/strata-shared-settings.json', text='{}')
        # ComfyUI.
        self.comfy = self.root / 'ComfyUI/models'
        write(self.comfy / 'checkpoints/sdxl.safetensors', 900)
        write(self.comfy / 'checkpoints/readme.txt', text='x')

    def ctx(self, **extra):
        return dict(models=self.models, hub=self.hub, llama_cache=self.root / 'llama-cache', strata_source=self.source,
                    strata_data=self.data, media=[('comfy', 'ComfyUI', self.comfy, ['checkpoints', 'loras'])],
                    profiles=dict(llama='', strata=str(self.source / 'terminal/strata-one.json'), muse=''),
                    running=dict(llama=False, strata=False, muse=False), state=self.root / 'state.json',
                    updates=self.root / 'updates.json', journal=lambda key: '',
                    delete_roots=[self.models, self.hub, self.data, self.source / 'terminal', self.comfy]) | extra


def entries(data):
    return {(r['backend'], r['title'], r.get('revision', '')): r for g in data['groups'] for r in g['entries']}


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = Tree(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_groups_and_sizes(self):
        data = library.inventory(self.tree.ctx())
        rows = entries(data)
        titles = {g['title'] for g in data['groups']}
        self.assertIn('Qwen4-35B-A3B', titles)
        self.assertIn('Model-7B', titles)  # both repos, the abliterated one too
        self.assertIn('ComfyUI', titles)
        q4 = rows[('llama', 'Q4_K_M', 'rev2')]
        self.assertEqual(q4['size'], 4000)
        self.assertEqual(q4['shared'], 4000)  # rev1 and org2 link the same blob
        self.assertTrue(rows[('llama', 'Q4_K_M', 'rev1')]['stale'])
        q8 = rows[('llama', 'Q8_0', 'rev2')]
        self.assertEqual(q8['size'], 3000)  # two shards, one real file here
        self.assertTrue(rows[('llama', 'Q4_K_M', 'r')]['modified'])
        self.assertEqual(rows[('llama', 'Q4_0', 'rev9')]['source'], 'org3/Tiny-GGUF')
        partial = rows[('files', 'Unfinished download', '')]
        self.assertFalse(partial['active'])
        self.assertNotIn(('strata', 'shared-settings', ''), rows)
        one = rows[('strata', 'GSQ-RCO-IQ3_XXS', '')]
        self.assertEqual(one['used_by'], ['strata'])
        self.assertEqual(one['shared'], 2300)  # PLE table and mmproj
        own = ['strata-one.json', 'strata-one.log']
        expected = 2300 + 1000 + 1500 + len('ok') + 800 + sum((self.tree.source / 'terminal' / n).stat().st_size for n in own)
        self.assertEqual(one['size'], expected)
        self.assertEqual(one['worked']['speed'], 225.0)
        self.assertEqual([r['title'] for r in data['groups'] if r['title'] == 'ComfyUI'][0], 'ComfyUI')
        comfy = [r for g in data['groups'] for r in g['entries'] if r['backend'] == 'comfy']
        self.assertEqual([r['title'] for r in comfy], ['sdxl.safetensors'])
        # Each real file counts once in the total.
        reals = set()
        for g in data['groups']:
            for r in g['entries']:
                reals.update(library.chain(Path(p))[-1] for p in r['paths'])
        self.assertEqual(data['total'], sum(library.size_of(p) for p in reals))

    def test_delete_keeps_shared_files(self):
        ctx = self.tree.ctx()
        rows = entries(library.inventory(ctx))
        _, paths = library.delete_plan(ctx, rows[('strata', 'UD-IQ4_XS', '')]['id'])
        names = {Path(p).name for p in paths}
        self.assertIn('strata-two.json', names)
        self.assertIn('trunk40-UD-IQ4_XS.gguf', names)
        self.assertIn('Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf.done', names)
        self.assertNotIn('mmproj-BF16.gguf', names)
        self.assertNotIn('Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf', names)
        # rev2's Q4 link goes; the blob behind it stays for rev1 and org2.
        _, paths = library.delete_plan(ctx, rows[('llama', 'Q4_K_M', 'rev2')]['id'])
        self.assertEqual([Path(p).name for p in paths], ['Model-7B-Q4_K_M.gguf'])
        _, paths = library.delete_plan(ctx, rows[('llama', 'Q8_0', 'rev2')]['id'])
        self.assertEqual(len(paths), 3)  # two links and the blob

    def test_delete_refusals(self):
        ctx = self.tree.ctx(running=dict(llama=False, strata=True, muse=False))
        rows = entries(library.inventory(ctx))
        with self.assertRaisesRegex(ValueError, 'Stop strata'):
            library.delete_plan(ctx, rows[('strata', 'GSQ-RCO-IQ3_XXS', '')]['id'])
        with self.assertRaisesRegex(ValueError, 'no longer on disk'):
            library.delete_plan(ctx, 'nope')
        outside = self.tree.ctx(delete_roots=[self.tree.models])
        with self.assertRaisesRegex(ValueError, 'outside'):
            library.delete_plan(outside, rows[('llama', 'Q8_0', 'rev2')]['id'])
        partial = rows[('files', 'Unfinished download', '')]
        os.utime(partial['paths'][0])
        with self.assertRaisesRegex(ValueError, 'still be running'):
            library.delete_plan(ctx, partial['id'])

    def test_update_check(self):
        class Hub:
            def files(self, repo):
                if repo == 'org/Model-7B-GGUF':
                    return [dict(path='Model-7B-Q4_K_M.gguf', lfs=dict(sha256='e' * 64), last_commit=dict(title='Fix template', date='2026-12-07T00:00')),
                            dict(path='mmproj-F16.gguf', lfs=dict(sha256=SHA_P))]
                if repo == 'org3/Tiny-GGUF':
                    return [dict(path='Tiny-Q4_0.gguf', lfs=dict(sha256=SHA_A))]
                raise ValueError('offline')
        ctx = self.tree.ctx()
        results = library.update_check(ctx, Hub())
        rows = entries(library.inventory(ctx))
        q4 = rows[('llama', 'Q4_K_M', 'rev2')]
        self.assertEqual(q4['update']['title'], 'Fix template')
        self.assertEqual(q4['update']['date'], '2026-12-07')
        self.assertFalse(rows[('llama', 'Q4_0', 'rev9')]['update']['available'])
        self.assertIn('error', rows[('llama', 'Q4_K_M', 'r')]['update'])
        self.assertNotIn(rows[('strata', 'UD-IQ4_XS', '')]['id'], results)

    def test_worked_and_sources(self):
        state = self.tree.root / 'state.json'
        library.record_worked(state, '/m/a.gguf')
        library.record_worked(state, '/m/a.gguf')  # within ten minutes: no new start
        self.assertEqual(library.load(state)['worked']['/m/a.gguf']['starts'], 1)
        library.record_source(state, 'org/Model-7B-GGUF', '*Q8_0*', 'llama', 'org/Better-Name-7B')
        rows = entries(library.inventory(self.tree.ctx()))
        self.assertEqual(rows[('llama', 'Q8_0', 'rev2')]['group'], 'Better-Name-7B')

    def test_llama_speeds(self):
        log = ('llama_model_loader: loaded meta data with 30 key-value pairs and 291 tensors from /m/a.gguf (version GGUF V3)\n'
               'prompt eval time =  100 ms /  10 tokens (10 ms per token, 100.00 tokens per second)\n'
               '       eval time =  500 ms /  50 tokens (10 ms per token, 98.50 tokens per second)\n'
               'llama_model_loader: loaded meta data with 30 key-value pairs and 291 tensors from /m/b.gguf (version GGUF V3)\n'
               '       eval time =  500 ms /  50 tokens (10 ms per token, 40.00 tokens per second)\n')
        self.assertEqual(library.llama_speeds(log), {'/m/a.gguf': 98.5, '/m/b.gguf': 40.0})

    def test_base_names(self):
        for name, base in [('Qwen4-35B-A3B-abliterated-GSQ-RCO-GGUF', 'Qwen4-35B-A3B'),
                           ('meta-models/Muse-Glimmer-1.5-30B-ExecuTorch', 'Muse-Glimmer-1.5-30B'),
                           ('Llama-3.1-8B-Instruct-GGUF', 'Llama-3.1-8B-Instruct')]:
            self.assertEqual(library.base_name(name), base)


class PanelTests(unittest.TestCase):
    def test_delete_and_update_commands(self):
        with tempfile.TemporaryDirectory() as root:
            tree = Tree(root)
            with patch.object(app, 'library_context', return_value=tree.ctx()), patch.object(app, 'MODELS', tree.models):
                rows = entries(library.inventory(tree.ctx()))
                command = app.dispatch('preview', 'llama', dict(kind='delete', name=rows[('llama', 'Q8_0', 'rev2')]['id']))
                self.assertTrue(command.startswith('rm -rf --one-file-system -- '))
                self.assertIn('Model-7B-Q8_0-00001-of-00002.gguf', command)
                command = app.dispatch('preview', 'llama', dict(kind='model-update', name=rows[('llama', 'Q4_0', 'rev9')]['id']))
                self.assertEqual(command, f"hf download org3/Tiny-GGUF --include Tiny-Q4_0.gguf --local-dir {tree.models / 'org3/Tiny-GGUF'}")
                command = app.dispatch('preview', 'llama', dict(kind='model-update', name=rows[('llama', 'Q8_0', 'rev2')]['id']))
                self.assertEqual(command, "hf download org/Model-7B-GGUF --include 'Q8_0/Model-7B-Q8_0-*-of-00002.gguf'")
                with self.assertRaisesRegex(ValueError, 'own backend'):
                    app.dispatch('preview', 'llama', dict(kind='model-update', name=rows[('strata', 'UD-IQ4_XS', '')]['id']))

    def test_confirmed_pull_records_its_source(self):
        with tempfile.TemporaryDirectory() as root, patch.object(app, 'MODEL_STATE', Path(root, 'models.json')), \
                patch.object(app, 'terminal') as run:
            data = dict(kind='pull', name='org/Model-7B-GGUF', variant='*Q8_0*', base='org/Model-7B')
            data['confirmed'] = app.dispatch('preview', 'llama', data)
            app.dispatch('run', 'llama', data)
            run.assert_called_once()
            self.assertEqual(library.load(Path(root, 'models.json'))['sources']['org/Model-7B-GGUF']['base'], 'org/Model-7B')

    def test_listening_model_is_recorded(self):
        with tempfile.TemporaryDirectory() as root, patch.object(app, 'MODEL_STATE', Path(root, 'models.json')), \
                patch.object(app, 'status', side_effect=lambda k: dict(state='Listening' if k == 'llama' else 'Stopped', owned=k == 'llama')), \
                patch.object(app, 'profile', return_value=dict(model='/m/a.gguf')):
            app.snapshot()
            self.assertIn('/m/a.gguf', library.load(Path(root, 'models.json'))['worked'])


if __name__ == '__main__':
    unittest.main()
