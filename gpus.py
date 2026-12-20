"""The GPUs on this PC, their memory, and the VRAM each process holds.

NVIDIA cards are read through nvidia-smi. AMD cards are read from the amdgpu
driver's sysfs files, and a process's VRAM from its DRM file descriptors
(/proc/<pid>/fdinfo). Other cards are listed by vendor only: the panel then
shows RAM alone. Memory is in MiB.
"""
from pathlib import Path
import re
import shlex
import shutil
import subprocess

SYS_DRM = Path('/sys/class/drm')
PROC = Path('/proc')
VENDORS = {'0x10de': 'nvidia', '0x1002': 'amd', '0x8086': 'intel'}
NAMES = {'nvidia': 'NVIDIA', 'amd': 'AMD', 'intel': 'Intel'}
NVIDIA_SMI = ['nvidia-smi', '--format=csv,noheader,nounits']
MIB = 1 << 20


def run(args):
    return subprocess.run(args, capture_output=True, text=True, timeout=3, check=True).stdout


def cards():
    """(vendor, PCI address, device folder) of each display card the kernel knows."""
    found = {}
    for card in sorted(SYS_DRM.glob('card[0-9]*')):
        if not re.fullmatch(r'card\d+', card.name):
            continue  # connectors such as card1-DP-1
        device = card / 'device'
        try:
            vendor = VENDORS.get((device / 'vendor').read_text().strip())
            address = device.resolve().name
        except OSError:
            continue
        if vendor and address not in found:
            found[address] = (vendor, device)
    return [(vendor, address, device) for address, (vendor, device) in found.items()]


def nvidia():
    rows = run([*NVIDIA_SMI, '--query-gpu=uuid,pci.bus_id,memory.total,memory.used,memory.free,name']).splitlines()
    found = []
    for row in rows:
        uuid, bus, total, used, free, name = (part.strip() for part in row.split(',', 5))
        found.append(dict(id='nvidia:' + uuid, vendor='nvidia', name=name, total=int(total), used=int(used),
                          free=int(free), address=bus.lower()[-12:], uuid=uuid))
    return found


def pci_name(address):
    """lspci's device name, such as "Navi 31 [Radeon RX 7900 XT/7900 XTX]", if lspci is installed."""
    if not shutil.which('lspci'):
        return ''
    try:
        fields = shlex.split(run(['lspci', '-mm', '-s', address]).splitlines()[0])
    except (IndexError, ValueError, OSError, subprocess.SubprocessError):
        return ''
    return fields[3] if len(fields) > 3 else ''


def amd(address, device):
    try:
        total = int((device / 'mem_info_vram_total').read_text())
        used = int((device / 'mem_info_vram_used').read_text())
    except (OSError, ValueError):
        return None
    try:
        name = (device / 'product_name').read_text().strip()
    except OSError:
        name = ''
    name = name or pci_name(address) or 'AMD GPU'
    if not name.startswith('AMD'):
        name = 'AMD ' + name
    return dict(id='amd:' + address, vendor='amd', name=name, total=total // MIB, used=used // MIB,
                free=(total - used) // MIB, address=address)


def detect():
    """(GPUs with readable memory, a note about cards that could not be read)."""
    found, missing = [], []
    present = cards()
    if any(vendor == 'nvidia' for vendor, _, _ in present) or shutil.which('nvidia-smi'):
        try:
            found += nvidia()
        except (ValueError, OSError, subprocess.SubprocessError):
            missing.append('NVIDIA')
    for vendor, address, device in present:
        if vendor == 'amd':
            gpu = amd(address, device)
            if gpu:
                found.append(gpu)
            else:
                missing.append('AMD')
        elif vendor == 'intel' and not any(v != 'intel' for v, _, _ in present):
            missing.append('Intel')
    note = ''
    if 'NVIDIA' in missing and not shutil.which('nvidia-smi'):
        note = 'NVIDIA GPU found. Install nvidia-smi (with the NVIDIA driver utilities) to measure it.'
    elif 'NVIDIA' in missing:
        note = 'nvidia-smi could not reach the NVIDIA driver.'
    elif missing:
        note = f'{missing[0]} GPU memory is not readable here.'
    elif not found:
        note = 'No GPU found.'
    return found, note


def pick(found, choice=''):
    """The chosen GPU if it is present, else the one with the most memory."""
    return next((g for g in found if g['id'] == choice), None) or max(found, key=lambda g: g['total'], default=None)


def vendor(found=None):
    """The vendor llama.cpp should be built for: the largest GPU's, or any card the kernel lists."""
    gpu = pick(found if found is not None else detect()[0])
    if gpu:
        return gpu['vendor']
    vendors = {v for v, _, _ in cards()}
    return next((v for v in ('nvidia', 'amd', 'intel') if v in vendors), None)


def size(value, unit):
    return int(value) * {'': 1, 'KiB': 1 << 10, 'MiB': 1 << 20, 'GiB': 1 << 30}.get(unit, 1)


def fdinfo_vram(pid, address):
    """VRAM in bytes a process holds on the card at `address`, counting each DRM client once."""
    clients = {}
    try:
        entries = list((PROC / str(pid) / 'fdinfo').iterdir())
    except OSError:
        return 0
    for entry in entries:
        try:
            text = entry.read_text()
        except OSError:
            continue
        if 'drm-client-id' not in text:
            continue
        fields = dict(line.split(':', 1) for line in text.splitlines() if ':' in line)
        if fields.get('drm-pdev', '').strip() != address:
            continue
        # Newer kernels report resident memory; older amdgpu only drm-memory-vram.
        for key in ('drm-resident-vram', 'drm-memory-vram'):
            match = re.fullmatch(r'\s*(\d+)\s*(KiB|MiB|GiB)?\s*', fields.get(key, ''))
            if match:
                clients[fields['drm-client-id'].strip()] = size(match[1], match[2] or '')
                break
    return sum(clients.values())


def held(gpu, candidates=()):
    """{pid: MiB} of processes holding memory on `gpu`. nvidia-smi lists them all;
    for other cards only `candidates` are read, since that means opening every descriptor."""
    found = {}
    if gpu['vendor'] == 'nvidia':
        for row in run([*NVIDIA_SMI, '--query-compute-apps=gpu_uuid,pid,used_memory']).splitlines():
            try:
                uuid, pid, mib = (part.strip() for part in row.split(','))
                pid, mib = int(pid), int(mib)
            except ValueError:
                continue
            if uuid == gpu['uuid']:
                found[pid] = found.get(pid, 0) + mib
        return found
    for pid in candidates:
        mib = fdinfo_vram(pid, gpu['address']) // MIB
        if mib:
            found[pid] = mib
    return found


def label(gpu):
    return f"{gpu['name']} · {gpu['total'] / 1024:.0f} GiB"
