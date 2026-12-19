"""Advisory token budgets. Never load weights or execute model code."""
import json
from pathlib import Path
import re
import struct

GIB = 1 << 30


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


def inspect_model(key, p, ram, gpu):
    result = dict(ram=round(ram, 1), gpu=round(gpu, 1), maximum=None, bytes=None, fit=None,
                  note='No reliable KV estimate for this model.')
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
        budget = gpu
        if key == 'strata':
            if path.suffix.lower() != '.json' or path.stat().st_size > 4 * 1024**2:
                return result
            cfg = json.loads(path.read_text(encoding='utf-8-sig'))
            args = cfg['args'] + cfg.get('user_args', [])
            flags = dict(zip(args, args[1:]))
            path = Path(flags.get('--native-dense-gguf') or flags.get('--native', ''))
            if not path.is_file():
                return result
        fields = gguf_fields(path)
        prefix = next((k.removesuffix('context_length') for k in fields if k.endswith('.context_length')), '')
        meta = {k[len(prefix):]: v for k, v in fields.items() if k.startswith(prefix)}
        maximum = meta.get('context_length')
        if type(maximum) is int and 0 < maximum <= 2147483647:
            result['maximum'] = maximum
        if key == 'strata':
            if cfg.get('arch') != 'qwen4exp_q4_lite':
                return result
            # Strata qwen4_fit: 10 attention layers, other layers use fixed state.
            result['maximum'] = result['maximum'] or 1048576
            cell = {'fp16': 20480, 'int8': 10560, 'fp8': 10560, 'k8v4': 8160, 'q4_0': 5760}[flags['--kv']]
            per_token = cell * int(p.get('parallel') or 1)
            reserve = int(p.get('reserve') or flags.get('--vram-reserve-mib', 0)) / 1024
            base = weight_size(path) / GIB + 1.5
            note = 'Full trunk in VRAM'
            if flags.get('--expert-cache') == 'auto' and base > 8:
                ple = Path(flags.get('--ple-gguf', ''))
                host = (ple.stat().st_size / GIB if ple.is_file() else 0) + base - 8
                result['spill'] = host > ram
                base = 8
                note = 'Hybrid estimate · assumes 8 GiB base and expert streaming to RAM'
            base += reserve + int('--vision' in args) + int('--spec' in args)
        else:
            if prefix not in ('llama.', 'qwen2.', 'qwen3.', 'qwen3moe.', 'mistral.', 'gemma.'):
                return result
            heads = meta['attention.head_count']
            dim = meta['embedding_length'] // heads
            width = meta.get('attention.key_length', dim) + meta.get('attention.value_length', dim)
            elements = meta['block_count'] * meta.get('attention.head_count_kv', heads) * width
            per_token = elements * {'f16': 64, 'q8_0': 34, 'q4_0': 18}[p['cache']] // 32
            base = weight_size(path) / GIB + 1.5
            note = 'Assumes full GPU offload and 1.5 GiB for runtime'
            if p['kv'] == 'off' or p.get('layers') == '0':
                budget, note = ram, 'RAM estimate · assumes CPU weights and KV'
        if per_token <= 0:
            return result
        result.update(bytes=per_token, note=note + '.')
        if budget:
            capacity = max(0, int((budget - base) * GIB / per_token))
            result['fit'] = min(result['maximum'] or capacity, capacity)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, ZeroDivisionError, struct.error):
        pass
    return result
