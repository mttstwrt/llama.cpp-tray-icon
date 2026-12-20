"""How llama.cpp is installed, updated and removed on this PC.

Three ways: an AUR package built by paru or yay (Arch and its derivatives),
Homebrew, or a build from source in the AI home. Automatic takes the first
that works here; Settings can choose another. The GPU decides the AUR package
or the build's backend. An existing install is recognised by where its
llama-server lives, whichever way is chosen now, and is updated and removed
the way it was installed.
"""
from pathlib import Path
import re
import shlex
import shutil
import subprocess

import gpus
import preferences

METHODS = {'aur': 'AUR', 'brew': 'Homebrew', 'source': 'Build from source'}
HELPERS = ('paru', 'yay')
REPO = 'https://github.com/ggml-org/llama.cpp'
FORMULA = 'llama.cpp'
AUR = {'cuda': 'llama.cpp-cuda-git', 'hip': 'llama.cpp-hip-git', 'vulkan': 'llama.cpp-vulkan-git', 'cpu': 'llama.cpp-git'}
BACKENDS = {'cuda': 'CUDA', 'hip': 'ROCm', 'vulkan': 'Vulkan', 'cpu': 'CPU'}
WANTED = {'nvidia': 'cuda', 'amd': 'hip', 'intel': 'vulkan'}
# From llama.cpp's docs/build.md. Without GPU_TARGETS a HIP build covers the GPUs present.
FLAGS = {'cuda': '-DGGML_CUDA=ON', 'hip': '-DGGML_HIP=ON', 'vulkan': '-DGGML_VULKAN=ON', 'cpu': ''}
BUILD = 'cmake --build "$1/build" --config Release -j "$(nproc)" --target llama-server'
# Arch's cuda package installs here and adds it to PATH only for login shells.
NVCC = ('nvcc', '/opt/cuda/bin/nvcc', '/usr/local/cuda/bin/nvcc')


def output(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=5).stdout.strip()


def helper():
    return next((h for h in HELPERS if shutil.which(h)), None)


def available():
    return {'aur': bool(shutil.which('pacman') and helper()), 'brew': bool(shutil.which('brew')), 'source': True}


def automatic():
    ready = available()
    return next(m for m in METHODS if ready[m])


def method():
    value, _ = preferences.chosen('installer')
    return value if value in METHODS else automatic()


def nvcc():
    return next((found for name in NVCC if (found := shutil.which(name))), None)


def backend(kind, vendor):
    """The llama.cpp backend for an install method and a GPU vendor (None: no GPU)."""
    want = WANTED.get(vendor, 'cpu')
    if kind == 'source':
        # A build needs the vendor's compiler; Vulkan runs on these cards without one.
        if want == 'cuda' and not nvcc() or want == 'hip' and not shutil.which('hipconfig'):
            want = 'vulkan'
    return want


def source_root():
    """Where a source build lives: an existing one in any AI home, else the current home."""
    return preferences.find('llama.cpp')


def describe(kind, vendor):
    if kind == 'aur':
        return f"AUR · {AUR[backend(kind, vendor)]} · {helper() or 'paru or yay'}"
    if kind == 'brew':
        return 'Homebrew · llama.cpp formula'
    build = backend(kind, vendor)
    return f'Source build · {BACKENDS[build]} · {preferences.short(source_root())}'


def install(vendor):
    kind = method()
    if kind == 'aur':
        if not available()['aur']:
            raise ValueError('Install paru or yay to build AUR packages, or choose another way on Settings.')
        return [helper(), '-S', AUR[backend(kind, vendor)]]
    if kind == 'brew':
        if not shutil.which('brew'):
            raise ValueError('Homebrew is not installed. Choose another way on Settings.')
        return ['brew', 'install', FORMULA]
    build = backend(kind, vendor)
    env = {'hip': 'HIPCXX="$(hipconfig -l)/clang" HIP_PATH="$(hipconfig -R)" ',
           'cuda': f'CUDACXX={shlex.quote(nvcc() or "nvcc")} '}.get(build, '')
    script = (f'set -e; [ -d "$1/.git" ] || git clone --depth 1 {REPO} "$1"; '
              f'{env}cmake -S "$1" -B "$1/build" -DCMAKE_BUILD_TYPE=Release {FLAGS[build]}; {BUILD}')
    return ['sh', '-c', re.sub(' +;', ';', script), 'sh', str(source_root())]


def github(url):
    """https://github.com/org/repo for the https, ssh and scp-like forms of a GitHub URL."""
    url = re.sub(r'^(git@github\.com:|ssh://git@github\.com/)', 'https://github.com/', url.strip())
    return url.removesuffix('/').removesuffix('.git')


def identify(binary):
    """How the llama-server at `binary` was installed: kind, version and package or root."""
    path = Path(binary).resolve()
    parts = path.parts
    if 'Cellar' in parts:
        i = parts.index('Cellar')
        if parts[i + 1:i + 2] == (FORMULA,) and len(parts) > i + 2:
            return dict(kind='brew', version=parts[i + 2])
    if path.parent.name == 'bin' and path.parent.parent.name == 'build':
        root = path.parents[2]
        git = ('git', '-C', str(root))
        if (root / '.git').exists() and github(output(*git, 'remote', 'get-url', 'origin')) == REPO:
            return dict(kind='source', root=str(root), version=output(*git, 'rev-parse', 'HEAD'))
    if shutil.which('pacman'):
        try:
            package = output('pacman', '-Qoq', str(path))
        except subprocess.CalledProcessError:
            package = ''
        if re.fullmatch(r'llama[.-]cpp[\w.-]*', package):
            # A -git package's version ends in its commit, e.g. b13250.r1.261cd49cda-1 or .g4871961-1.
            match = re.search(r'\.g?([0-9a-f]{7,40})-\d+$', output('pacman', '-Q', package))
            return dict(kind='aur', package=package, version=match[1] if match else '')
    raise ValueError('Unrecognized installation')


def update(binary):
    info = identify(binary)
    if info['kind'] == 'brew':
        return ['brew', 'upgrade', FORMULA]
    if info['kind'] == 'source':
        return ['sh', '-c', f'set -e; git -C "$1" pull --ff-only; {BUILD}', 'sh', info['root']]
    if not info['version']:
        raise ValueError(f"{info['package']} is not a Git package. Update it with your package manager.")
    if not helper():
        raise ValueError(f"Install paru or yay to rebuild {info['package']}.")
    return [helper(), '-S', '--rebuild', info['package']]


def remove(binary):
    info = identify(binary)
    if info['kind'] == 'brew':
        return ['brew', 'uninstall', FORMULA]
    if info['kind'] == 'aur':
        return ['sudo', 'pacman', '-R', info['package']]
    root = Path(info['root'])
    archive = root.with_name(root.name + '.disabled')
    if root.is_symlink() or archive.exists():
        raise ValueError(f'Cannot move {root} aside: {archive} exists or the checkout is a link')
    return ['mv', '-T', '--no-clobber', '--', str(root), str(archive)]


def overview(vendor):
    """The Settings page's choices, each with what an install would do."""
    ready = available()
    return dict(default=f'{METHODS[automatic()]}', plan=describe(automatic(), vendor),
                choices=[dict(id=m, name=METHODS[m], plan=describe(m, vendor)) for m in METHODS if ready[m]])
