"""Advisory memory plans. Never load weights or execute model code.

For a model and launch profile, estimate where the memory goes: VRAM, RAM, and
what the OS must read back from the SSD because RAM cannot hold it. Strata
also gets an automatic context and KV residency that fit the free memory.
"""
import json
from pathlib import Path
import re
import struct

GIB = 1 << 30
# Strata's numbers for Qwen4 Q4-lite (terminal/strata_control/qwen4_fit.py):
# K/V bytes per token of the 10 attention layers by format, the sparse
# indexer's cache, the 30 GDN layers' fixed state per sequence, the engine's
# working memory and the vision encoder on the card.
STRATA_KV = {'fp16': 20480, 'int8': 10560, 'fp8': 10560, 'k8v4': 8160, 'q4_0': 5760}
INDEXER = 1280
GDN_STATE = 30 * 32 * 128 * 128 * 4
WORK = 1.5
VISION_GPU = 1.2
# Beside the draft layer's own file: the draft head over its vocabulary and the
# verify windows' buffers (170 + 73 MiB in the engine log of 2026-12-20).
DRAFT_BUFFERS = 0.25
# --expert-cache auto sizes the cache after the reserve and keeps 256 MiB for
# what is allocated after it (the log's "expert cache auto" line).
CACHE_MARGIN = 0.25
CONTEXTS = [8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576]
# Strata measured that K/V cells in VRAM barely change speed (4K to 64K
# resident within 3% at 64K context) while experts in VRAM do, so the
# automatic plan keeps a modest resident window and spends VRAM on experts.
RESIDENT_CHOICES = (32768, 16384, 8192)
# Host RAM the engine and its server hold beyond the parts the config names:
# page-locked transfer buffers, staging and the CUDA context. Measured, not
# derived: Qwen4-35B-A3B IQ3_XXS at 256K on a 24 GB card (2026-12-20) held
# 4.7 GiB beside the full expert copy and 7.6 GiB with --resident-experts.
# The plan's "running now" mark shows when a launch drifts from these.
HOST_WORK = {'pinned': 4.7, 'resident': 7.6, 'budget': 7.6, 'mmap': 7.6}
# Where Strata reads the PLE (n-gram) table: unbuffered from the SSD unless
# --ple-io says otherwise (docs/DETAILS.md, --ple-io).
PLE_IO = ('direct', 'ram', 'mmap')


def gguf_fields(path):
    """Read scalar metadata from a bounded GGUF v2/v3 header."""
    fields = {}
    with path.open('rb') as f:
        def number(fmt):
            return struct.unpack('<' + fmt, f.read(struct.calcsize('<' + fmt)))[0]

        def string():
            length = number('Q')
            if length > 4096:
                raise ValueError('Oversized key')
            return f.read(length).decode()

        if f.read(4) != b'GGUF' or number('I') not in (2, 3):
            return fields
        number('Q')
        for _ in range(min(number('Q'), 4096)):
            if f.tell() > 8 * 1024**2:
                break
            name, kind = string(), number('I')
            if name.startswith('tokenizer.'):
                break  # the vocabulary follows the architecture's keys
            if kind == 8:
                length = number('Q')
                f.seek(length, 1)
            elif kind == 9:
                item, count = number('I'), number('Q')
                if item == 9 or item > 12:
                    break
                if item == 8:
                    # String lists such as general.tags can come before the
                    # architecture's keys: skip them within the header budget.
                    for _ in range(count):
                        f.seek(number('Q'), 1)
                        if f.tell() > 8 * 1024**2:
                            return fields
                else:
                    f.seek(count * (1, 1, 2, 2, 4, 4, 4, 1, 0, 0, 8, 8, 8)[item], 1)
            elif kind <= 12:
                fields[name] = number('BbHhIif???Qqd'[kind])
            else:
                break
    return fields


def gguf_tensor_bytes(path, names):
    """Bytes of the named tensors of one GGUF v2/v3 file, from the gaps between
    tensor offsets. Reads only the header; names it does not hold are left out."""
    sizes = (1, 1, 2, 2, 4, 4, 4, 1, 0, 0, 8, 8, 8)
    with path.open('rb') as f:
        def number(fmt):
            return struct.unpack('<' + fmt, f.read(struct.calcsize('<' + fmt)))[0]

        def string():
            length = number('Q')
            if length > 1 << 20:
                raise ValueError('Oversized string')
            return f.read(length).decode('utf-8', 'replace')

        if f.read(4) != b'GGUF' or number('I') not in (2, 3):
            return {}
        count, keys = number('Q'), number('Q')
        if count > 1 << 16 or keys > 1 << 16:
            raise ValueError('Oversized header')
        alignment = 32
        for _ in range(keys):
            name, kind = string(), number('I')
            if kind == 8:
                string()
            elif kind == 9:
                item, items = number('I'), number('Q')
                if item == 8:
                    for _ in range(items):
                        f.seek(number('Q'), 1)
                elif item < 13 and sizes[item]:
                    f.seek(items * sizes[item], 1)
                else:
                    raise ValueError('Unsupported array')
            elif kind < 13 and sizes[kind]:
                value = number('BbHhIif?' [kind] if kind < 8 else {10: 'Q', 11: 'q', 12: 'd'}[kind])
                if name == 'general.alignment':
                    alignment = value
            else:
                raise ValueError('Unsupported value')
            if f.tell() > 64 << 20:
                raise ValueError('Oversized header')
        tensors = []
        for _ in range(count):
            name = string()
            f.seek(number('I') * 8, 1)
            number('I')
            tensors.append((number('Q'), name))
        start = (f.tell() + alignment - 1) // alignment * alignment
        end = path.stat().st_size - start
    tensors.sort()
    ends = [offset for offset, _ in tensors[1:]] + [end]
    return {name: stop - offset for (offset, name), stop in zip(tensors, ends) if name in names}


def weight_size(path):
    split = re.search(r'-00001-of-(\d{5})\.gguf$', path.name)
    if not split:
        return path.stat().st_size
    count = int(split[1])
    if not 1 <= count <= 1024:
        raise ValueError('Invalid shard count')
    return sum(path.with_name(f'{path.name[:split.start()]}-{i:05}-of-{count:05}.gguf').stat().st_size
               for i in range(1, count + 1))


def size_of(value):
    path = Path(value or '')
    if not value:
        return 0
    if path.is_file():
        return path.stat().st_size
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob('*') if f.is_file())
    return 0


def short(n):
    if n >= 1048576 and n % 1048576 == 0:
        return f'{n // 1048576}M'
    return f'{n // 1024}K' if n >= 1024 else str(n)


def part(name, value, tip='', **extra):
    """One named share of a tier. `tip` says where the number comes from; `dim`
    marks memory that duplicates another tier or is kept free, `kind` 'stays'
    an SSD file the engine reads a little of without caching it."""
    return dict(name=name, value=round(max(0.0, value), 2), tip=tip, **extra)


def verdict(gpu_short, ram_short, ssd, detail=''):
    if gpu_short > 0.05:
        return dict(level='danger', text=f'Needs {gpu_short:.1f} GiB more VRAM than is free.')
    if ram_short > 0.05:
        return dict(level='danger', text=f'Needs {ram_short:.1f} GiB more RAM than is free for memory that cannot be paged.')
    if ssd > 0.05:
        return dict(level='warn', text=f'About {ssd:.1f} GiB is read from the SSD as needed. ' + detail)
    return dict(level='ok', text=detail or 'Fits in memory.')


# ---- Strata --------------------------------------------------------------

def strata_model(cfg, p):
    """Sizes and flags of a Strata run configuration, independent of context."""
    args = cfg['args'] + cfg.get('user_args', [])
    flags = dict(zip(args, args[1:]))
    trunk = Path(flags.get('--native-dense-gguf') or flags.get('--native', ''))
    if not trunk.is_file():
        return None
    total = weight_size(trunk)
    pack = Path(flags.get('--pack', ''))
    experts = None
    try:
        match = re.search(r'total (\d+)', (pack / 'native_experts.txt').read_text()[:1000])
        experts = int(match[1]) if match else None
    except OSError:
        pass
    if experts is None and (pack / 'experts.bin').is_file():
        experts = (pack / 'experts.bin').stat().st_size
        total += experts  # the pack holds the experts outside the trunk
    exact = experts is not None
    experts = experts if exact else int(total * 0.8)  # MoE trunks are mostly experts
    # Strata keeps the token embedding in host memory the card reads directly.
    try:
        embed = gguf_tensor_bytes(trunk, {'token_embd.weight'}).get('token_embd.weight', 0)
    except (OSError, ValueError, struct.error):
        embed = 0
    vision = cfg.get('vision') if isinstance(cfg.get('vision'), dict) else {}
    on_gpu = '--vision' in args and vision.get('gpu', True)
    if '--mmap-experts' in args or '--resident-budget-gib' in args:
        mode = 'budget' if '--resident-budget-gib' in args else 'mmap'
    else:
        mode = 'resident' if '--resident-experts' in args else 'pinned'
    ple_io = flags.get('--ple-io', 'direct')
    mtp = (size_of(cfg.get('qwen4_mtp')) / GIB or 0.6) + DRAFT_BUFFERS if '--spec' in args else 0.0
    reserve = int(p.get('reserve') or flags.get('--vram-reserve-mib', 0) or 0) / 1024
    return dict(
        dense=max(0, total - experts - embed) / GIB, embed=embed / GIB, experts=experts / GIB, exact=exact, mode=mode,
        ple_io=ple_io if ple_io in PLE_IO else 'direct', host_work=HOST_WORK[mode],
        budget=float(flags.get('--resident-budget-gib', 0) or 0),
        ple=size_of(flags.get('--ple-gguf')) / GIB,
        mtp=mtp,
        vision_gpu=VISION_GPU if on_gpu else 0.0,
        vision_ram=size_of(vision.get('mmproj')) / GIB if '--vision' in args and not on_gpu else 0.0,
        reserve=reserve,
        keep=reserve + (CACHE_MARGIN if flags.get('--expert-cache', 'auto') == 'auto' else 0.0),
        kv=STRATA_KV.get(flags.get('--kv', 'fp16'), STRATA_KV['fp16']),
        parallel=max(1, int(p.get('parallel') or 1)),
        context=int(p.get('context') or flags.get('--max-context') or 131072),
        resident=int(p.get('resident') if p.get('resident') not in (None, '') else flags.get('--kv-resident', 0) or 0),
    )


def strata_place(m, ctx, resident, ram, gpu):
    """Place one Strata launch: what sits in VRAM, RAM and on the SSD (GiB)."""
    par = m['parallel']
    streaming = 0 < resident < ctx
    # Streaming keeps the whole K/V in pinned RAM and `resident` cells per
    # layer in VRAM; the indexer cache and GDN state stay on the card.
    vram_kv = ((resident if streaming else ctx) * m['kv'] + ctx * INDEXER + GDN_STATE) * par / GIB
    host_kv = ctx * m['kv'] * par / GIB if streaming else 0.0
    work = WORK + m['mtp'] + m['vision_gpu']
    fixed = m['dense'] + vram_kv + work + m['keep']
    cache = min(m['experts'], max(0.0, gpu - fixed))
    rest = m['experts'] - cache
    # The default keeps every expert in pinned RAM, those the card holds too.
    ram_experts = {'pinned': m['experts'], 'resident': rest, 'budget': min(m['budget'], rest), 'mmap': 0.0}[m['mode']]
    copy = min(cache, ram_experts) if m['mode'] == 'pinned' else 0.0
    paged_experts = rest - ram_experts if m['mode'] in ('budget', 'mmap') else 0.0
    ple_locked = m['ple'] if m['ple_io'] == 'ram' else 0.0
    ple_mapped = m['ple'] if m['ple_io'] == 'mmap' else 0.0
    ple_direct = m['ple'] if m['ple_io'] == 'direct' else 0.0
    pinned = ram_experts + host_kv + m['vision_ram'] + ple_locked + m['embed'] + m['host_work']
    # The page cache serves paged experts first (read every token), then the PLE.
    room = max(0.0, ram - pinned)
    cached_experts = min(paged_experts, room)
    cached_ple = min(ple_mapped, room - cached_experts)
    cached = cached_experts + cached_ple
    ssd = paged_experts + ple_mapped - cached
    share = cache / m['experts'] if m['experts'] else 1.0
    kv_label = f'KV · {short(resident if streaming else ctx)}'
    gpu_parts = [
        part('Trunk', m['dense'], 'Dense weights (attention, shared experts, output head) from the trunk GGUF, always on the card.'),
        part(kv_label, vram_kv, 'K/V cells in VRAM plus the sparse indexer cache and the GDN layers\' state.'),
        part('Experts', cache, 'Routed experts in the VRAM expert cache, which takes the VRAM left after everything else.'),
        part('Runtime', work, 'Engine working memory (1.5 GiB estimate), the draft layer with its head and verify '
             'buffers, and a GPU picture reader.'),
        part('Reserve', m['keep'], 'VRAM the engine leaves free: --vram-reserve-mib for other programs, and with '
             '--expert-cache auto 256 MiB for what it allocates after the cache.', dim=True)]
    ram_parts = [
        part('Experts · copy of VRAM', copy, 'A pinned RAM copy of experts the card already holds: Strata keeps every expert in '
             'RAM by default. --resident-experts copies only those the card does not hold.', dim=True),
        part('Experts', ram_experts - copy, 'Experts the card does not hold, computed by the CPU from pinned RAM.'),
        part(f'KV copy · {short(ctx)}', host_kv, 'With KV streaming the whole K/V lives in pinned RAM; VRAM keeps the resident window.'),
        part('Vision', m['vision_ram'], 'The picture reader runs on the CPU: its mmproj file in RAM.'),
        part('Token embedding', m['embed'], 'Mapped from the trunk file into host memory the card reads one row per '
             'token from. File-backed, so the running-now mark does not count it.'),
        part('PLE table', ple_locked, '--ple-io ram keeps the PLE (n-gram) table locked in RAM.'),
        part('Engine buffers', m['host_work'], 'Transfer and staging buffers of the engine and its server. Measured on one '
             'machine, not derived from the config: compare with the running-now mark.'),
        part('Paged experts', cached_experts, 'Experts read from the model files through the page cache (--mmap-experts, '
             'or beyond --resident-budget-gib). The OS keeps what fits.'),
        part('PLE table · cached', cached_ple, '--ple-io mmap reads the PLE table through the page cache. The OS keeps what fits.')]
    ssd_parts = [
        part('Paged experts', paged_experts - cached_experts, 'Experts the page cache cannot keep: read again when routed to.'),
        part('PLE table', ple_mapped - cached_ple, 'PLE rows the page cache cannot keep.'),
        part('PLE table', ple_direct, 'a few rows read per token, past the OS cache (--ple-io direct)', kind='stays')]
    detail = (f'{share:.0%} of experts in VRAM' if share < 0.995 else 'All experts in VRAM')
    if streaming:
        detail += f'; {short(resident)} of {short(ctx)} KV tokens in VRAM, the rest in RAM.'
    else:
        detail += '; the whole KV cache in VRAM.'
    return dict(
        tiers=[dict(name='GPU', used=round(fixed + cache, 2), total=round(gpu, 2), parts=gpu_parts),
               dict(name='RAM', used=round(pinned + cached, 2), total=round(ram, 2), parts=ram_parts),
               dict(name='SSD', used=round(ssd, 2), total=0, parts=ssd_parts)],
        verdict=verdict(fixed - gpu, pinned - ram, ssd, detail),
        gpu_short=fixed - gpu, ram_short=pinned - ram, cache=cache, ssd=ssd, ram_experts=ram_experts)


def strata_auto(m, ram, gpu, maximum):
    """The largest context, with a modest VRAM KV window, that leaves headroom."""
    head_ram, head_gpu = 2.0 + 0.1 * ram, 0.5 + 0.05 * gpu
    budget_ram, budget_gpu = ram - head_ram, gpu - head_gpu
    floor = min(1.0, m['experts'])  # keep at least some experts on the card
    best = None
    for ctx in CONTEXTS:
        if maximum and ctx > maximum:
            break
        options = [0] if ctx <= RESIDENT_CHOICES[0] else []
        options += [r for r in RESIDENT_CHOICES if r < ctx]
        for resident in options:
            plan = strata_place(m, ctx, resident, budget_ram, budget_gpu)
            if plan['gpu_short'] <= 0 and plan['ram_short'] <= 0 and plan['cache'] >= floor:
                best = (ctx, resident)
                break
    if not best:
        return None
    ctx, resident = best
    kv = 'the whole KV cache in VRAM' if not resident else f'{short(resident)} KV tokens in VRAM'
    return dict(context=str(ctx), resident=str(resident),
                note=f'{short(ctx)} context, {kv}. Leaves {head_ram:.1f} GiB RAM and {head_gpu:.1f} GiB VRAM free.')


def strata_capacity(m, ram, gpu, ram_experts):
    """Most KV tokens VRAM can hold, and most context RAM can hold when streaming
    beside `ram_experts` GiB of experts in RAM."""
    per = m['kv'] * m['parallel'] / GIB
    fixed = (m['dense'] + WORK + m['keep'] + m['mtp'] + m['vision_gpu']
             + (m['context'] * INDEXER + GDN_STATE) * m['parallel'] / GIB)
    vram = max(0, int((gpu - fixed) / per))
    room = ram - ram_experts - m['vision_ram'] - m['embed'] - m['host_work'] - (m['ple'] if m['ple_io'] == 'ram' else 0.0)
    return vram, max(0, int(room / per))


def inspect_strata(path, p, ram, gpu, result):
    if path.suffix.lower() != '.json' or path.stat().st_size > 4 * 1024**2:
        return result
    cfg = json.loads(path.read_text(encoding='utf-8-sig'))
    if cfg.get('arch') != 'qwen4exp_q4_lite':
        return result
    m = strata_model(cfg, p)
    if not m:
        return result
    trunk_fields = gguf_fields(Path(dict(zip(cfg['args'], cfg['args'][1:])).get('--native', '')))
    limit = next((v for k, v in trunk_fields.items() if k.endswith('.context_length')), None)
    result['maximum'] = limit if type(limit) is int and 0 < limit <= 2147483647 else 1048576
    result['bytes'] = (m['kv'] + INDEXER) * m['parallel']
    note = 'Strata plan from the run configuration'
    if not m['exact']:
        note += ' · expert size estimated'
    result['note'] = note + '.'
    if not gpu:
        result['note'] += ' VRAM unknown, so placement is not estimated.'
        return result
    plan = strata_place(m, m['context'], m['resident'], ram, gpu)
    vram_fit, ram_fit = strata_capacity(m, ram, gpu, plan['ram_experts'])
    result.update(tiers=plan['tiers'], verdict=plan['verdict'], fit=min(result['maximum'], vram_fit),
                  context_fit=min(result['maximum'], ram_fit), spill=plan['ssd'] > 0.05,
                  auto=strata_auto(m, ram, gpu, result['maximum']))
    window = 32768 * m['kv'] * m['parallel'] / GIB
    streamed = (f'RAM holds ~{short(result["context_fit"])} streamed context' if result['context_fit'] >= 8192
                else 'too little RAM to stream KV')
    result['capacity'] = (f'Model max {short(result["maximum"])} · {streamed}'
                          f' · each 32K of KV in VRAM uses {window:.2f} GiB the expert cache could use')
    return result


# ---- llama.cpp -----------------------------------------------------------

def llama_place(weights, blocks, per_token, ctx, p, ram, gpu):
    """Place a llama.cpp launch. Weights are memory-mapped, KV is not."""
    kv_total = ctx * per_token / GIB
    kv_gpu_full = kv_total if p.get('kv') != 'off' else 0.0
    layers = p.get('layers', 'auto')
    if layers == 'auto':
        # Each GPU layer brings its weights and, with KV offload, its KV.
        room, layer = gpu - WORK, (weights + kv_gpu_full) / blocks if blocks else 0
        on_gpu = blocks if not layer or layer * blocks <= room else max(0, min(blocks, int(room / layer)))
    else:
        on_gpu = min(blocks, int(layers or 0))
    share = on_gpu / blocks if blocks else 1.0
    gpu_weights = weights * share
    kv_gpu = kv_gpu_full * share
    kv_ram = kv_total - kv_gpu
    used_gpu = gpu_weights + kv_gpu + (WORK if on_gpu else 0.0)
    cpu_weights = weights - gpu_weights
    cached = min(cpu_weights, max(0.0, ram - kv_ram))
    ssd = cpu_weights - cached
    detail = (f'{on_gpu} of {blocks} layers on the GPU' if on_gpu < blocks else 'All layers on the GPU')
    detail += '; KV cache in VRAM.' if kv_ram < 0.01 else f'; {kv_ram:.1f} GiB of KV in RAM.'
    return dict(
        tiers=[dict(name='GPU', used=round(used_gpu, 2), total=round(gpu, 2),
                    parts=[part('Weights', gpu_weights, 'Weights of the layers offloaded to the GPU.'),
                           part(f'KV · {short(ctx)}', kv_gpu, 'KV cache of the GPU layers.'),
                           part('Runtime', WORK if on_gpu else 0, 'Compute buffers (1.5 GiB estimate).')]),
               dict(name='RAM', used=round(kv_ram + cached, 2), total=round(ram, 2),
                    parts=[part('Weights', cached, 'CPU layers\' weights, memory-mapped: the page cache keeps what fits.'),
                           part('KV', kv_ram, 'KV cache of the CPU layers, or all of it with KV offload off.')]),
               dict(name='SSD', used=round(ssd, 2), total=0,
                    parts=[part('Weights', ssd, 'CPU layers\' weights the page cache cannot keep: read again every token.')])],
        verdict=verdict(used_gpu - gpu, kv_ram - ram, ssd, detail))


def frame(result, machine, now):
    """Draw each bar against the whole device. A plan is made against the
    memory this launch may use (`total`); the rest of the device is what other
    programs hold (`other`). `now` is what the running server uses, measured."""
    for tier in result.get('tiers', []):
        key = tier['name'].lower()
        if key not in ('gpu', 'ram'):
            continue
        budget, whole = tier['total'], (machine or {}).get(key) or 0
        if whole >= budget > 0:
            tier.update(total=round(whole, 2), other=round(whole - budget, 2), budget=budget)
        if now and now.get(key):
            tier['now'] = round(now[key], 2)
    return result


def inspect_model(key, p, ram, gpu, machine=None, now=None):
    """The memory plan of a launch. `ram`/`gpu`: GiB the launch may use;
    `machine`: the devices' totals; `now`: what the running server uses."""
    return frame(plan_model(key, p, ram, gpu), machine, now)


def plan_model(key, p, ram, gpu):
    result = dict(ram=round(ram, 1), gpu=round(gpu, 1), maximum=None, bytes=None, fit=None,
                  note='No reliable memory estimate for this model.')
    path = Path(p.get('model', '')).expanduser()
    if not path.is_file():
        result['note'] = 'Choose a local model to check its limits.'
        return result
    try:
        if key == 'muse':
            if 'models--meta-models--Muse-Glimmer-1.5-30B-ExecuTorch' in path.parts:
                for variant, limit in [('cuda-int4-text', 1048560), ('cuda-nvfp4-text', 876544)]:
                    if path.parent.name in (variant, variant + '-vision'):
                        result.update(maximum=limit, note='Muse serving preset. KV capacity depends on the compiled runtime.')
            return result
        if key == 'strata':
            return inspect_strata(path, p, ram, gpu, result)
        fields = gguf_fields(path)
        prefix = next((k.removesuffix('context_length') for k in fields if k.endswith('.context_length')), '')
        meta = {k[len(prefix):]: v for k, v in fields.items() if k.startswith(prefix)}
        maximum = meta.get('context_length')
        if type(maximum) is int and 0 < maximum <= 2147483647:
            result['maximum'] = maximum
        if prefix not in ('llama.', 'qwen2.', 'qwen3.', 'qwen3moe.', 'mistral.', 'gemma.'):
            return result
        heads = meta['attention.head_count']
        dim = meta['embedding_length'] // heads
        width = meta.get('attention.key_length', dim) + meta.get('attention.value_length', dim)
        elements = meta['block_count'] * meta.get('attention.head_count_kv', heads) * width
        per_token = elements * {'f16': 64, 'q8_0': 34, 'q4_0': 18}[p['cache']] // 32
        weights = weight_size(path) / GIB
        if per_token <= 0:
            return result
        budget, base = gpu, weights + WORK
        note = 'Assumes full GPU offload and 1.5 GiB for runtime'
        if p['kv'] == 'off' or p.get('layers') == '0':
            budget, note = ram, 'RAM estimate · assumes CPU weights and KV'
        result.update(bytes=per_token, note=note + '.')
        if budget:
            capacity = max(0, int((budget - base) * GIB / per_token))
            result['fit'] = min(result['maximum'] or capacity, capacity)
        ctx = int(p.get('context') or 0) or result['maximum'] or 0
        if gpu and ctx:
            result.update(llama_place(weights, meta['block_count'], per_token, ctx, p, ram, gpu))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, ZeroDivisionError, struct.error):
        pass
    return result
