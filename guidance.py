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
CONTEXTS = [8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576]
# Strata measured that K/V cells in VRAM barely change speed (4K to 64K
# resident within 3% at 64K context) while experts in VRAM do, so the
# automatic plan keeps a modest resident window and spends VRAM on experts.
RESIDENT_CHOICES = (32768, 16384, 8192)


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
            if kind == 8:
                length = number('Q')
                f.seek(length, 1)
            elif kind == 9:
                item, count = number('I'), number('Q')
                if item == 8 or item == 9 or item > 12:
                    break  # tokenizer strings normally follow the architecture
                f.seek(count * (1, 1, 2, 2, 4, 4, 4, 1, 0, 0, 8, 8, 8)[item], 1)
            elif kind <= 12:
                fields[name] = number('BbHhIif???Qqd'[kind])
            else:
                break
    return fields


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


def part(name, value):
    return dict(name=name, value=round(max(0.0, value), 2))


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
    vision = cfg.get('vision') if isinstance(cfg.get('vision'), dict) else {}
    on_gpu = '--vision' in args and vision.get('gpu', True)
    if '--mmap-experts' in args or '--resident-budget-gib' in args:
        mode = 'budget' if '--resident-budget-gib' in args else 'mmap'
    else:
        mode = 'resident' if '--resident-experts' in args else 'pinned'
    return dict(
        dense=max(0, total - experts) / GIB, experts=experts / GIB, exact=exact, mode=mode,
        budget=float(flags.get('--resident-budget-gib', 0) or 0),
        ple=size_of(flags.get('--ple-gguf')) / GIB,
        mtp=(size_of(cfg.get('qwen4_mtp')) / GIB or 0.6) if '--spec' in args else 0.0,
        vision_gpu=VISION_GPU if on_gpu else 0.0,
        vision_ram=size_of(vision.get('mmproj')) / GIB if '--vision' in args and not on_gpu else 0.0,
        reserve=int(p.get('reserve') or flags.get('--vram-reserve-mib', 0) or 0) / 1024,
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
    runtime = WORK + m['reserve'] + m['mtp'] + m['vision_gpu']
    fixed = m['dense'] + vram_kv + runtime
    cache = min(m['experts'], max(0.0, gpu - fixed))
    rest = m['experts'] - cache
    pinned_experts = {'pinned': m['experts'], 'resident': rest, 'budget': min(m['budget'], rest), 'mmap': 0.0}[m['mode']]
    paged_experts = rest - pinned_experts if m['mode'] in ('budget', 'mmap') else 0.0
    pinned = pinned_experts + host_kv + m['vision_ram']
    pageable = m['ple'] + paged_experts
    cached = min(pageable, max(0.0, ram - pinned))
    ssd = pageable - cached
    share = cache / m['experts'] if m['experts'] else 1.0
    kv_label = f'KV · {short(resident if streaming else ctx)}'
    gpu_parts = [part('Trunk', m['dense']), part(kv_label, vram_kv), part('Experts', cache),
                 part('Runtime & reserve', runtime)]
    ram_parts = [part('Experts', pinned_experts), part(f'KV copy · {short(ctx)}', host_kv),
                 part('Vision', m['vision_ram']), part('PLE & paged experts', cached)]
    ssd_parts = [part('PLE & paged experts', ssd)]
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
        gpu_short=fixed - gpu, ram_short=pinned - ram, cache=cache, ssd=ssd)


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


def strata_capacity(m, ram, gpu):
    """Most KV tokens VRAM can hold, and most context RAM can hold when streaming."""
    per = m['kv'] * m['parallel'] / GIB
    fixed = (m['dense'] + WORK + m['reserve'] + m['mtp'] + m['vision_gpu']
             + (m['context'] * INDEXER + GDN_STATE) * m['parallel'] / GIB)
    vram = max(0, int((gpu - fixed) / per))
    pinned = {'pinned': m['experts'], 'resident': m['experts'], 'budget': m['budget'], 'mmap': 0.0}[m['mode']]
    room = ram - pinned - m['vision_ram']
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
    vram_fit, ram_fit = strata_capacity(m, ram, gpu)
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
                    parts=[part('Weights', gpu_weights), part(f'KV · {short(ctx)}', kv_gpu), part('Runtime', WORK if on_gpu else 0)]),
               dict(name='RAM', used=round(kv_ram + cached, 2), total=round(ram, 2),
                    parts=[part('Weights', cached), part('KV', kv_ram)]),
               dict(name='SSD', used=round(ssd, 2), total=0, parts=[part('Weights', ssd)])],
        verdict=verdict(used_gpu - gpu, kv_ram - ram, ssd, detail))


def inspect_model(key, p, ram, gpu):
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
