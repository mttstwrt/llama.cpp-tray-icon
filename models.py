"""Turn a pasted model name into ranked install options across the backends.

Hugging Face model cards name a base model, not a file. This module finds the
base model, then lists what each backend can install for it: Strata's own
catalog first (fastest), then Muse's, then the most downloaded GGUF
quantizations for llama.cpp, with a fit verdict for this PC. It only reads
metadata; downloads stay in the panel's review-then-run flow.
"""
import json
import re
import subprocess

GIB = 1 << 30
REPO = re.compile(r'^[A-Za-z0-9][\w.-]{0,95}/[\w.-]{1,96}$')
# Fine-tunes that change behavior, which people usually want to choose on purpose.
MODIFIED = re.compile(r'abliterat|uncensor|heretic|decensor|unalign|\bnsfw\b|fine-tune|finetune|ukisai', re.I)
QUANT = re.compile(r'^(?:UD-)?(?:I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32|MXFP4(?:_[A-Z0-9]+)*|TQ\d_\d)$', re.I)
SHARD = re.compile(r'-(\d{5})-of-(\d{5})\.gguf$')
POPULAR_REPOS = 3
STRATA_DEFAULT_ROWS = 6


def compact(text):
    return re.sub(r'[^a-z0-9]', '', text.lower())


def downloads(n):
    n = n or 0
    return f'{n / 1e6:.1f}M' if n >= 1e6 else f'{n / 1e3:.0f}K' if n >= 1e3 else str(n)


def parse(query):
    """Accept org/repo, a Hugging Face URL, or org/repo:QUANT. Returns (repo, quant, search)."""
    text = query.strip()
    text = re.sub(r'^(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/', '', text)
    text = re.sub(r'^(?:models/)?', '', text)
    quant = ''
    if ':' in text:
        text, quant = text.split(':', 1)
        if not QUANT.match(quant):
            raise ValueError('After ":" put a quantization such as Q4_K_M')
    parts = text.split('/')
    if len(parts) >= 2 and REPO.match('/'.join(parts[:2])):
        return '/'.join(parts[:2]), quant.upper(), ''
    if re.fullmatch(r'[\w .-]{2,80}', text) and '/' not in text:
        return '', quant.upper(), text
    raise ValueError('Paste a Hugging Face model such as Qwen/Qwen4-35B-A3B')


class Hub:
    """The few Hugging Face queries the resolver needs, through the hf CLI."""

    def __init__(self, run=subprocess.run):
        self.run = run

    def call(self, args):
        try:
            result = self.run(['hf', 'models', *args, '--json'], capture_output=True, text=True, timeout=45)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f'Could not query Hugging Face: {exc}') from exc
        if result.returncode:
            raise ValueError((result.stderr.strip().splitlines() or ['Could not query Hugging Face'])[-1][-300:])
        return json.loads(result.stdout or 'null')

    def info(self, repo):
        return self.call(['info', repo, '--expand', 'baseModels,cardData,downloads,likes,tags,pipeline_tag'])

    def search(self, text):
        return self.call(['ls', '--search', text, '--sort', 'downloads', '--limit', '8', '--expand', 'downloads,tags'])

    def quantizations(self, base):
        return self.call(['ls', '--filter', f'base_model:quantized:{base}', '--filter', 'gguf', '--sort', 'downloads',
                          '--limit', '12', '--expand', 'downloads,likes,tags'])

    def files(self, repo):
        return self.call(['ls', repo, '-R'])


def lineage(hub, repo):
    """The pasted repo, the model it was made from (origin) and the original (root)."""
    chain, seen = [], set()
    current, relation = repo, ''
    while current and current not in seen and len(chain) < 5:
        seen.add(current)
        info = hub.info(current)
        chain.append(dict(id=info.get('id', current), relation=relation, downloads=info.get('downloads') or 0,
                          tags=info.get('tags') or [], pipeline=info.get('pipeline_tag') or ''))
        base = info.get('base_models') or {}
        models = base.get('models') or []
        relation = base.get('relation') or ''
        current = models[0]['id'] if models and relation in ('quantized', 'finetune', 'merge', 'adapter') else ''
    # The first model in the chain that is not itself a quantization of the next.
    origin = next((c for i, c in enumerate(chain) if i + 1 >= len(chain) or chain[i + 1]['relation'] != 'quantized'), chain[0])
    return chain, origin, chain[-1]


# ---- fit -------------------------------------------------------------------

def fit(size_gib, ram, gpu):
    """A verdict and a score: 0 in VRAM, 1 fills VRAM, 2 partly in RAM, 3 too large, 4 unknown."""
    if not gpu:
        return dict(level='warn', text='VRAM unknown, so fit is not checked', score=4)
    if size_gib + 2 <= gpu:
        return dict(level='ok', text='Fits in VRAM with room for context', score=0)
    if size_gib <= gpu:
        return dict(level='warn', text='Fills VRAM, little room for context', score=1)
    if size_gib <= gpu + ram * 0.8:
        return dict(level='warn', text=f'{size_gib - gpu:.0f} GiB runs from RAM (slower)', score=2)
    return dict(level='danger', text='Larger than free VRAM and RAM', score=3)


SWEET = re.compile(r'Q4_K_(?:M|XL)$', re.I)
FULL = re.compile(r'^(?:BF16|F16|F32)$', re.I)


def bits(quant):
    match = re.search(r'(?:Q|FP)(\d)', quant.upper())
    return int(match[1]) if match else 16


def best(rows):
    """The quant to preselect, quality first: the largest of 4 bits or more that
    sits in VRAM; else a 4-bit K quant that fits with RAM (MoE models run well
    split); else the largest of 3 bits or more that fits; else what fits."""
    usable = [r for r in rows if not FULL.match(r['quant'])] or rows
    score = lambda r: r['fit']['score']
    for test in (lambda r: score(r) == 0 and bits(r['quant']) >= 4,
                 lambda r: score(r) in (0, 1, 2, 4) and SWEET.search(r['quant']),
                 lambda r: score(r) <= 2 and bits(r['quant']) >= 3,
                 lambda r: score(r) <= 2):
        found = [r for r in usable if test(r)]
        if found:
            return found[-1]
    return usable[0]


def quant_name(path):
    stem = SHARD.sub('', path.rsplit('/', 1)[-1]).removesuffix('.gguf')
    tokens = re.split(r'[-.]', stem)
    for i in range(len(tokens) - 1, -1, -1):
        if QUANT.match(tokens[i]):
            return ('UD-' if i and tokens[i - 1].upper() == 'UD' else '') + tokens[i].upper()
    return stem


def gguf_quants(files):
    """One row per complete quantization: single files and full shard sets."""
    sizes = {f['path']: f.get('size') or 0 for f in files if str(f.get('path', '')).endswith('.gguf')
             and not re.search(r'mmproj|[?*\[]|(?:^|/)mtp[-/]|dflash', f['path'], re.I)}
    rows = {}
    for path, size in sizes.items():
        match = SHARD.search(path)
        if match:
            index, count = match.groups()
            if index != '00001':
                continue
            prefix = path[:match.start()]
            shards = [f'{prefix}-{i:05}-of-{count}.gguf' for i in range(1, int(count) + 1)]
            if not all(s in sizes for s in shards):
                continue
            size, path = sum(sizes[s] for s in shards), f'{prefix}-*-of-{count}.gguf'
        if size:
            rows[path] = size
    return sorted(rows.items(), key=lambda item: item[1])


# ---- backends --------------------------------------------------------------

def strata_level(text):
    text = (text or '').lower()
    return 'ok' if text == 'fits' else 'warn' if 'slower' in text or 'may' in text else 'danger'


def strata_rows(catalog, names, on_disk):
    """Builds from Strata's catalog whose family title matches the model; every build when no name is given."""
    rows = []
    keys = [compact(n.split('/')[-1]) for n in names if n]
    recommended = catalog.get('recommendation') or {}
    for family in catalog.get('families', []):
        title = compact(family.get('title', '')) + ' ' + compact(family.get('family', ''))
        if any(keys) and not any(k and k in title for k in keys):
            continue
        for size in family.get('sizes', []):
            if size.get('offered') is False:
                continue
            build = size.get('qwen4') or {}
            about = size.get('about') or ''
            files = build.get('files') or []
            parts = []
            for name in files:
                kind = ('Vision' if 'mmproj' in name.lower() or 'vision' in name.lower()
                        else 'Draft layer' if 'mtp' in name.lower()
                        else 'PLE table' if 'ple' in name.lower() or '-00002-of-' in name
                        else 'Trunk')
                parts.append(dict(name=kind, file=name, have=name in on_disk))
            if build.get('mtp_available') and not any(p['name'] == 'Draft layer' for p in parts):
                parts.append(dict(name='Draft layer', file='in the trunk' if 'draft layer' in about else 'downloaded at install',
                                  have=bool(parts) and parts[0]['have']))
            is_recommended = bool(build.get('recommended')) or (
                recommended.get('family') == family.get('family') and recommended.get('model') == size.get('model'))
            drafters = ['mtp'] * bool(build.get('mtp_available')) + ['dflash2'] * bool(build.get('dflash2_ready'))
            placement = build.get('placement') or {}
            text = (size.get('on_this_pc') or 'fit unknown').capitalize()
            if placement:
                text += f" · ~{placement.get('vram_gb', 0):.0f} GB VRAM + {placement.get('ram_gb', 0):.0f} GB RAM"
            rows.append(dict(
                id=f"strata:{family['family']}:{size['model']}", backend='strata',
                title=f"{family.get('title', family['family'])} · {size['model']}",
                about=about, name=family['family'], variant=size['model'], family_title=family.get('title', family['family']),
                size=size.get('download_gb') or 0, installed=bool(size.get('installed')),
                recommended=is_recommended, modified=bool(MODIFIED.search(size['model'] + ' ' + about)),
                experimental=bool(family.get('experimental') or size.get('experimental')),
                fit=dict(level=strata_level(size.get('on_this_pc')), text=text),
                parts=parts, warnings=build.get('warnings') or [],
                ple=[dict(id=str(o.get('id', '')).lower(), label=f"{o.get('label') or o.get('id')} · {o.get('kind', '')} {o.get('gb') or 0:.1f} GB",
                          note=o.get('note') or '') for o in build.get('ple_options') or [] if isinstance(o, dict) and o.get('id')],
                drafters=drafters + ['off'] if drafters else []))
    if len({r['name'] for r in rows}) == 1:
        for row in rows:
            row['title'] = row['variant']  # the section names the family
    rank = {'ok': 0, 'warn': 1, 'danger': 2}
    rows.sort(key=lambda r: (not r['recommended'], not r['installed'], r['modified'], rank[r['fit']['level']], r['size']))
    for i, row in enumerate(rows):
        row['popular'] = row['recommended'] or row['installed'] or i < STRATA_DEFAULT_ROWS
    return rows


def muse_rows(listing, names):
    """Muse checkpoints from `muse-inference pull --list` whose name matches the model."""
    keys = [compact(n.split('/')[-1]) for n in names if n]
    rows, family, match = [], '', False
    for line in listing.splitlines():
        head = re.match(r'^  ([\w.-]+) \(aliases:', line)
        if head:
            family = head[1]
            match = any(compact(family) in k for k in keys)
        elif family and match and line.startswith('    ') and line.strip() and '[needs ' not in line:
            variant = line.split()[0]
            tags = re.findall(r'\[([^\]]+)\]', line)
            rows.append(dict(id=f'muse:{family}:{variant}', backend='muse', title=f'{family} · {variant}', about='',
                             name=family, variant=variant, size=0, installed='downloaded' in tags,
                             recommended='recommended' in tags, modified=False, experimental=False,
                             fit=dict(level='ok', text='Muse serving preset' + (' · selected' if 'selected' in tags else '')),
                             popular=True))
    if len({r['name'] for r in rows}) == 1:
        for row in rows:
            row['title'] = row['variant']
    return rows


def llama_rows(repo, files, ram, gpu, quant='', strata_builds=()):
    rows = []
    for path, size in gguf_quants(files):
        name = quant_name(path)
        gib = size / GIB
        verdict = fit(gib, ram, gpu)
        if name in strata_builds:
            verdict = dict(verdict, text=verdict['text'] + ' · Strata has this build')
        rows.append(dict(id=f'llama:{repo}:{path}', backend='llama', title=name, about=path,
                         name=repo, variant=path, size=round(size / 1e9, 1), installed=False, recommended=False,
                         modified=bool(MODIFIED.search(repo)), experimental=False, fit=verdict, quant=name))
    if not rows:
        return rows
    chosen = next((r for r in rows if quant and r['quant'] == quant), None)
    chosen = chosen or best(rows)
    chosen['recommended'] = True
    at = rows.index(chosen)
    for i, row in enumerate(rows):
        row['popular'] = abs(i - at) <= 1
    return rows


def repo_row(model, pinned=False):
    return dict(id=f"repo:{model['id']}", backend='llama', kind='repo', title=model['id'],
                about='', name=model['id'], variant='', size=0, installed=False, recommended=False,
                modified=bool(MODIFIED.search(model['id'])), experimental=False, pinned=pinned,
                fit=dict(level='ok', text=f"{downloads(model.get('downloads'))} downloads · {model.get('likes') or 0} likes"
                         + (' · pasted' if pinned else '')))


# ---- resolve ---------------------------------------------------------------

def resolve(query, ram, gpu, hub=None, strata=None, muse=None, on_disk=frozenset()):
    """Install options for a pasted model. `strata` and `muse` are callables
    returning the Strata catalog and the Muse listing, or None when absent."""
    hub = hub or Hub()
    repo, quant, search = parse(query) if query.strip() else ('', '', '')
    notes, chain = [], []
    origin = root = None
    if search:
        try:
            found = hub.search(search)
        except ValueError as exc:
            found, notes = [], [str(exc)]
        if found:
            plain = [m for m in found if 'gguf' not in (m.get('tags') or [])]
            repo = (plain or found)[0]['id']
    if repo:
        try:
            chain, origin, root = lineage(hub, repo)
        except ValueError as exc:
            notes.append(str(exc))
    names = [m['id'] for m in (origin, root) if m] or [repo or search]
    if not query.strip():
        names = ['']  # browse: every Strata family
    sections = []

    if strata:
        try:
            catalog = strata()
            rows = strata_rows(catalog, names, on_disk)
            if not query.strip():
                for row in rows:
                    row['popular'] = row['recommended'] or row['installed']
        except Exception as exc:  # the catalog is someone else's code
            rows = []
            notes.append(f'Strata catalog unavailable: {exc}')
        if rows:
            sub = 'Fastest on this PC. Strata downloads and prepares the parts it needs.'
            if origin and root and origin['id'] != root['id']:
                sub = f"Builds of the original {root['id']}; Strata does not list this fine-tune."
            families = sorted({r['family_title'] for r in rows})
            title = 'Strata · ' + families[0] if len(families) == 1 else 'Strata'
            sections.append(dict(id='strata', title=title, subtitle=sub, rows=rows))
    if muse and query.strip():
        try:
            rows = muse_rows(muse(), names)
        except Exception as exc:
            rows = []
            notes.append(f'Muse catalog unavailable: {exc}')
        if rows:
            names = {r['name'] for r in rows}
            title = 'Muse · ' + rows[0]['name'] if len(names) == 1 else 'Muse'
            sections.append(dict(id='muse', title=title, subtitle='Native Muse checkpoints.', rows=rows))

    if repo and query.strip():
        strata_builds = {r['variant'] for s in sections if s['id'] == 'strata' for r in s['rows']}
        pasted_gguf = bool(chain) and 'gguf' in chain[0]['tags']
        repos = []
        if origin:
            try:
                repos = hub.quantizations(origin['id'])
            except ValueError as exc:
                notes.append(str(exc))
        # Strata-format repositories are installed through Strata's catalog, not llama.cpp.
        repos = [m for m in repos if not re.search(r'strata', m['id'], re.I)]
        if pasted_gguf and not any(m['id'] == chain[0]['id'] for m in repos):
            repos.insert(0, dict(id=chain[0]['id'], downloads=chain[0]['downloads']))
        if pasted_gguf:
            repos.sort(key=lambda m: m['id'] != chain[0]['id'])
        focus = next((m for m in repos if not (MODIFIED.search(m['id']) and not pasted_gguf)), None)
        rows = []
        if focus:
            try:
                rows = llama_rows(focus['id'], hub.files(focus['id']), ram, gpu, quant, strata_builds)
            except ValueError as exc:
                notes.append(str(exc))
        others = [repo_row(m, pinned=pasted_gguf and m['id'] == chain[0]['id']) for m in repos if not focus or m['id'] != focus['id']]
        shown = 0
        for row in others:
            row['popular'] = not row['modified'] and shown < POPULAR_REPOS
            shown += row['popular']
        if rows or others:
            sub = 'Quantizations in this repository, then other popular repositories.' if focus else 'GGUF repositories'
            sections.append(dict(id='llama', title='llama.cpp · ' + focus['id'] if focus else 'llama.cpp', subtitle=sub,
                                 rows=rows + others))

    model = None
    if chain:
        model = dict(id=chain[0]['id'], downloads=chain[0]['downloads'], origin=origin['id'], root=root['id'],
                     modified=origin['id'] != root['id'], pipeline=chain[0]['pipeline'])
    if query.strip() and not sections:
        notes.append('No backend offers this model. Check the name, or use Enter manually.')
    # Preselect: a named quant (as Strata's build of the same name when there is
    # one), else the first backend's recommended row, Strata first.
    rows = [r for s in sections for r in s['rows'] if r.get('kind') != 'repo']
    named = [r for r in rows if quant and (r.get('quant') == quant or r['backend'] == 'strata' and r['variant'].upper() == quant)]
    choice = (named and min(named, key=lambda r: r['backend'] != 'strata')) or next((r for r in rows if r['recommended']), None) \
        or (rows[0] if rows else None)
    if choice:
        choice['popular'] = True
    hidden = sum(1 for s in sections for r in s['rows'] if not r.get('popular'))
    return dict(query=query.strip(), model=model, sections=sections, notes=notes, hidden=hidden,
                preselect=choice['id'] if choice else '')
