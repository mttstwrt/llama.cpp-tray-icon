import unittest
from unittest.mock import patch

import inference as app
import models

GB = 10 ** 9


class FakeHub:
    def __init__(self, infos, quants=(), files=None):
        self.infos, self.quants, self.listing = infos, list(quants), files or {}
        self.calls = []

    def info(self, repo):
        self.calls.append(('info', repo))
        if repo not in self.infos:
            raise ValueError('Repository not found')
        return dict(id=repo, **self.infos[repo])

    def search(self, text):
        return [dict(id=r, tags=self.infos[r].get('tags', [])) for r in self.infos if text.lower() in r.lower()]

    def quantizations(self, base):
        self.calls.append(('quantizations', base))
        return [dict(q) for q in self.quants]

    def files(self, repo):
        return self.listing.get(repo, [])


def base(relation='', parent=None, tags=(), downloads=1000):
    info = dict(downloads=downloads, tags=list(tags))
    if parent:
        info['base_models'] = dict(relation=relation, models=[dict(id=parent)])
    return info


QWEN = {
    'Qwen/Qwen4-35B-A3B': base(downloads=400000),
    'unsloth/Qwen4-35B-A3B-GGUF': base('quantized', 'Qwen/Qwen4-35B-A3B', ['gguf']),
    'huihui-ai/Huihui-Qwen4-35B-A3B-abliterated': base('finetune', 'Qwen/Qwen4-35B-A3B'),
}
REPOS = [dict(id='unsloth/Qwen4-35B-A3B-GGUF', downloads=37_000_000, likes=4000),
         dict(id='AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF', downloads=15_000_000),
         dict(id='strata-engine/Qwen4-35B-A3B-Strata', downloads=2_000_000),
         dict(id='ggml-org/Qwen4-35B-A3B-GGUF', downloads=2_000_000),
         dict(id='lmstudio-community/Qwen4-35B-A3B-GGUF', downloads=1_000_000),
         dict(id='bartowski/Qwen4-35B-A3B-GGUF', downloads=900_000),
         dict(id='someone/Qwen4-35B-A3B-GGUF', downloads=100)]


def shards(prefix, quant, size, count=2):
    return [dict(path=f'{quant}/{prefix}-{quant}-{i:05}-of-{count:05}.gguf', size=size // count) for i in range(1, count + 1)]


FILES = {'unsloth/Qwen4-35B-A3B-GGUF': [
    *shards('Qwen4-35B-A3B', 'UD-IQ1_S', 21 * GB), *shards('Qwen4-35B-A3B', 'UD-Q4_K_XL', 36 * GB),
    *shards('Qwen4-35B-A3B', 'UD-IQ4_XS', 32 * GB), *shards('Qwen4-35B-A3B', 'Q8_0', 60 * GB),
    *shards('Qwen4-35B-A3B', 'BF16', 112 * GB, 3),
    dict(path='mmproj-BF16.gguf', size=GB), dict(path='MTP/mtp-Qwen4-35B-A3B-BF16.gguf', size=GB),
    dict(path='UD-Q5_K_XL/Qwen4-35B-A3B-UD-Q5_K_XL-00001-of-00002.gguf', size=20 * GB),  # incomplete set
]}

CATALOG = dict(recommendation=dict(family='qwen4-35b-a3b', model='Balanced'), families=[
    dict(family='qwen4-35b-a3b', title='Qwen Qwen4-35B-A3B', sizes=[
        dict(model='Compact', download_gb=28.1, on_this_pc='fits', installed=False, about='the smallest build',
             qwen4=dict(files=['Qwen4-35B-A3B-Compact.strata', 'Qwen4-35B-A3B-PLE-Q4.gguf', 'Qwen4-35B-A3B-MTP.strata'],
                        mtp_available=True, dflash2_ready=True, placement=dict(vram_gb=18, ram_gb=31))),
        dict(model='Balanced', download_gb=37.7, on_this_pc='fits', installed=False, about='for 24 GB'),
        dict(model='GSQ-RCO-IQ3_XXS', download_gb=38.2, on_this_pc='may run slower', installed=True,
             about="ISTA-DASLab's GGUF; has its own draft layer",
             qwen4=dict(files=['Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf', 'Qwen4-35B-A3B-UD-Q6_K_XL-00002-of-00002.gguf',
                               'mmproj-BF16.gguf'], mtp_available=True,
                        ple_options=[dict(id='default', label='Standard', kind='Q8_0', gb=21.8), dict(id='bf16', label='Full', kind='BF16', gb=41.0)])),
        dict(model='GSQ-RCO-IQ3_XXS-abliterated', download_gb=38.2, on_this_pc='may run slower', installed=False, about='abliterated'),
        dict(model='UD-IQ4_XS', download_gb=34.7, on_this_pc='fits', installed=False, about=''),
        dict(model='Hidden', offered=False)]),
    dict(family='inkling-2-mini', title='Inkling-2-Mini', sizes=[dict(model='SQ-20', download_gb=20.6, on_this_pc='fits')]),
])
MUSE = ('Available models for linux-x86_64:\n  glimmer_1_0 (aliases: 1.0)\n    old-cuda\n'
        '  glimmer_1_5 (aliases: 1.5, glimmer)\n    cuda-int4-text [recommended] [downloaded] [selected]\n'
        '    cuda-nvfp4-text\n    native-int4 [needs the native backend]\n')


def resolve(query, ram=20.0, gpu=22.5, **hub):
    hub = FakeHub(QWEN, REPOS, FILES) if not hub else FakeHub(**hub)
    disk = frozenset({'Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf', 'mmproj-BF16.gguf'})
    return models.resolve(query, ram, gpu, hub=hub, strata=lambda: CATALOG, muse=lambda: MUSE, on_disk=disk), hub


def section(result, name):
    return next(s for s in result['sections'] if s['id'] == name)


class ParseTests(unittest.TestCase):
    def test_inputs(self):
        self.assertEqual(models.parse('https://huggingface.co/unsloth/X-GGUF/tree/main'), ('unsloth/X-GGUF', '', ''))
        self.assertEqual(models.parse('hf.co/org/repo:q4_k_m'), ('org/repo', 'Q4_K_M', ''))
        self.assertEqual(models.parse('qwen4 35b'), ('', '', 'qwen4 35b'))
        for bad in ('org/repo:latest', 'org/repo; rm -rf', '../../etc'):
            with self.assertRaises(ValueError):
                models.parse(bad)

    def test_quant_names(self):
        self.assertEqual(models.quant_name('UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-*-of-00002.gguf'), 'UD-Q4_K_XL')
        self.assertEqual(models.quant_name('model.Q5_K_M.gguf'), 'Q5_K_M')
        self.assertEqual(models.quant_name('Llama-3-8B-IQ3_XXS.gguf'), 'IQ3_XXS')


class ResolveTests(unittest.TestCase):
    def test_base_model_strata_first(self):
        result, hub = resolve('Qwen/Qwen4-35B-A3B')
        self.assertEqual([s['id'] for s in result['sections']], ['strata', 'llama'])
        strata = section(result, 'strata')
        self.assertEqual(strata['title'], 'Strata · Qwen Qwen4-35B-A3B')
        rows = strata['rows']
        self.assertEqual([r['variant'] for r in rows[:2]], ['Balanced', 'GSQ-RCO-IQ3_XXS'])  # recommended, installed
        self.assertNotIn('Hidden', [r['variant'] for r in rows])
        self.assertTrue(next(r for r in rows if r['variant'].endswith('abliterated'))['modified'])
        installed = rows[1]
        self.assertEqual([(p['name'], p['have']) for p in installed['parts']],
                         [('Trunk', True), ('PLE table', False), ('Vision', True), ('Draft layer', True)])
        self.assertEqual([o['id'] for o in installed['ple']], ['default', 'bf16'])
        compact = next(r for r in rows if r['variant'] == 'Compact')
        self.assertEqual(compact['drafters'], ['mtp', 'dflash2', 'off'])
        self.assertIn('~18 GB VRAM + 31 GB RAM', compact['fit']['text'])
        self.assertIn(('quantizations', 'Qwen/Qwen4-35B-A3B'), hub.calls)
        self.assertEqual(result['preselect'], 'strata:qwen4-35b-a3b:Balanced')

    def test_llama_quants_and_repositories(self):
        result, _ = resolve('Qwen/Qwen4-35B-A3B')
        llama = section(result, 'llama')
        self.assertEqual(llama['title'], 'llama.cpp · unsloth/Qwen4-35B-A3B-GGUF')
        quants = [r for r in llama['rows'] if r.get('kind') != 'repo']
        self.assertEqual([r['quant'] for r in quants], ['UD-IQ1_S', 'UD-IQ4_XS', 'UD-Q4_K_XL', 'Q8_0', 'BF16'])
        best = next(r for r in quants if r['recommended'])
        self.assertEqual(best['quant'], 'UD-Q4_K_XL')  # quality first: a 4-bit K quant split across VRAM and RAM
        self.assertEqual(best['variant'], 'UD-Q4_K_XL/Qwen4-35B-A3B-UD-Q4_K_XL-*-of-00002.gguf')
        self.assertIn('Strata has this build', next(r for r in quants if r['quant'] == 'UD-IQ4_XS')['fit']['text'])
        repos = [r for r in llama['rows'] if r.get('kind') == 'repo']
        self.assertNotIn('strata-engine/Qwen4-35B-A3B-Strata', [r['name'] for r in repos])
        self.assertEqual([r['name'] for r in repos if r['popular']],
                         ['ggml-org/Qwen4-35B-A3B-GGUF', 'lmstudio-community/Qwen4-35B-A3B-GGUF', 'bartowski/Qwen4-35B-A3B-GGUF'])
        self.assertTrue(next(r for r in repos if 'Uncensored' in r['name'])['modified'])
        self.assertEqual(result['hidden'], sum(1 for s in result['sections'] for r in s['rows'] if not r['popular']))

    def test_pasted_quant_repo_and_quant(self):
        result, _ = resolve('unsloth/Qwen4-35B-A3B-GGUF:Q8_0')
        self.assertEqual(result['model']['origin'], 'Qwen/Qwen4-35B-A3B')
        quants = section(result, 'llama')['rows']
        self.assertEqual(next(r for r in quants if r.get('recommended'))['quant'], 'Q8_0')
        self.assertEqual(result['preselect'], 'llama:unsloth/Qwen4-35B-A3B-GGUF:Q8_0/Qwen4-35B-A3B-Q8_0-*-of-00002.gguf')
        # Strata has a build of the same name: prefer it.
        same, _ = resolve('unsloth/Qwen4-35B-A3B-GGUF:UD-IQ4_XS')
        self.assertEqual(same['preselect'], 'strata:qwen4-35b-a3b:UD-IQ4_XS')

    def test_fine_tune_names_the_original(self):
        result, hub = resolve('huihui-ai/Huihui-Qwen4-35B-A3B-abliterated')
        self.assertTrue(result['model']['modified'])
        self.assertIn('original Qwen/Qwen4-35B-A3B', section(result, 'strata')['subtitle'])
        self.assertIn(('quantizations', 'huihui-ai/Huihui-Qwen4-35B-A3B-abliterated'), hub.calls)

    def test_muse_family_match(self):
        infos = {'meta-models/Muse-Glimmer-1.5-30B': base()}
        result, _ = resolve('meta-models/Muse-Glimmer-1.5-30B', infos=infos)
        muse = section(result, 'muse')
        self.assertEqual(muse['title'], 'Muse · glimmer_1_5')
        self.assertEqual([r['variant'] for r in muse['rows']], ['cuda-int4-text', 'cuda-nvfp4-text'])
        self.assertTrue(muse['rows'][0]['installed'] and muse['rows'][0]['recommended'])
        self.assertNotIn('strata', [s['id'] for s in result['sections']])

    def test_hub_failure_still_offers_strata(self):
        result, _ = resolve('Qwen/Qwen4-35B-A3B', infos={})
        self.assertEqual([s['id'] for s in result['sections']], ['strata'])
        self.assertIn('Repository not found', result['notes'])

    def test_browse_lists_every_strata_family(self):
        result, hub = resolve('')
        families = {r['name'] for r in section(result, 'strata')['rows']}
        self.assertEqual(families, {'qwen4-35b-a3b', 'inkling-2-mini'})
        self.assertEqual(hub.calls, [])

    def test_unknown_vram_prefers_a_four_bit_quant(self):
        result, _ = resolve('Qwen/Qwen4-35B-A3B', gpu=0)
        quants = [r for r in section(result, 'llama')['rows'] if r.get('kind') != 'repo']
        self.assertEqual(next(r for r in quants if r['recommended'])['quant'], 'UD-Q4_K_XL')

    def test_small_model_in_vram(self):
        rows = [dict(quant=q, fit=models.fit(size, 20, 22.5)) for q, size in
                [('Q4_K_M', 4.6), ('Q6_K', 6.1), ('Q8_0', 7.9), ('F16', 15)]]
        self.assertEqual(models.best(rows)['quant'], 'Q8_0')


class InstallTests(unittest.TestCase):
    def test_strata_install_options(self):
        args = app.recipe('strata', 'pull', 'qwen4-35b-a3b', 'GSQ-RCO-IQ3_XXS', '', dict(ple='bf16', drafter='dflash2'))
        self.assertEqual(args[1:], ['--family', 'qwen4-35b-a3b', '--model', 'GSQ-RCO-IQ3_XXS', '--ple', 'bf16',
                                    '--drafter', 'dflash2', '--yes', '--no-start'])
        for options in (dict(ple='q16'), dict(drafter='--evil')):
            with self.assertRaises(ValueError):
                app.recipe('strata', 'pull', 'qwen4-35b-a3b', 'Compact', '', options)

    def test_preview_passes_strata_options(self):
        with patch.object(app, 'status', return_value=dict(state='Stopped', owned=False)):
            command = app.dispatch('preview', 'strata', dict(kind='pull', name='qwen4-35b-a3b', variant='Compact', drafter='off'))
        self.assertIn('--drafter off --yes --no-start', command)

    def test_resolve_action(self):
        with patch.object(app, 'memory', return_value=(20.0, 22.5)), \
             patch.object(app.finder, 'resolve', return_value=dict(sections=[])) as found, \
             patch.object(app, 'binary', return_value='/nonexistent'):
            result = app.dispatch('resolve', 'strata', dict(query='Qwen/Qwen4-35B-A3B'))
        self.assertEqual(found.call_args.args[:3], ('Qwen/Qwen4-35B-A3B', 20.0, 22.5))
        self.assertIsNone(found.call_args.kwargs['strata'])
        self.assertIn('22.5 GiB free VRAM', result['memory'])
        with self.assertRaises(ValueError):
            app.dispatch('resolve', 'strata', dict(query='x' * 400))


if __name__ == '__main__':
    unittest.main()
