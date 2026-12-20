import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gpus

GIB = 1 << 30
SMI = ('GPU-aaaa, 00000000:01:00.0, 24564, 8000, 16200, NVIDIA GeForce RTX 4090\n'
       'GPU-bbbb, 00000000:02:00.0, 12288, 100, 12000, NVIDIA GeForce RTX 3060\n')


class Machine(unittest.TestCase):
    """A fake /sys/class/drm and /proc: an AMD card at 03:00.0 and an NVIDIA card at 01:00.0."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.drm, self.proc, pci = root / 'drm', root / 'proc', root / 'pci'
        self.card('card0', pci / '0000:03:00.0', '0x1002', total=16 * GIB, used=2 * GIB)
        self.card('card1', pci / '0000:01:00.0', '0x10de')
        (self.drm / 'card0-DP-1').mkdir()
        for name, value in (('SYS_DRM', self.drm), ('PROC', self.proc)):
            override = patch.object(gpus, name, value)
            override.start()
            self.addCleanup(override.stop)
        which = patch.object(gpus.shutil, 'which', side_effect=lambda n: '/usr/bin/' + n if n in self.tools else None)
        which.start()
        self.addCleanup(which.stop)
        self.tools = {'nvidia-smi'}

    def card(self, name, device, vendor, total=None, used=None):
        device.mkdir(parents=True)
        (device / 'vendor').write_text(vendor + '\n')
        if total is not None:
            (device / 'mem_info_vram_total').write_text(str(total))
            (device / 'mem_info_vram_used').write_text(str(used))
        (self.drm / name).mkdir(parents=True)
        (self.drm / name / 'device').symlink_to(device)

    def fd(self, pid, number, text):
        folder = self.proc / str(pid) / 'fdinfo'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / str(number)).write_text(text)

    def test_cards_and_both_vendors(self):
        self.assertEqual([(v, a) for v, a, _ in gpus.cards()], [('amd', '0000:03:00.0'), ('nvidia', '0000:01:00.0')])
        with patch.object(gpus, 'run', return_value=SMI):
            found, note = gpus.detect()
        self.assertEqual(note, '')
        self.assertEqual([g['id'] for g in found], ['nvidia:GPU-aaaa', 'nvidia:GPU-bbbb', 'amd:0000:03:00.0'])
        amd = found[2]
        self.assertEqual((amd['name'], amd['total'], amd['used'], amd['free']), ('AMD GPU', 16384, 2048, 14336))
        self.assertEqual(found[0]['address'], '0000:01:00.0')
        self.assertEqual(gpus.pick(found)['id'], 'nvidia:GPU-aaaa')
        self.assertEqual(gpus.pick(found, 'amd:0000:03:00.0'), amd)
        self.assertEqual(gpus.pick(found, 'nvidia:GPU-gone')['id'], 'nvidia:GPU-aaaa')
        self.assertEqual(gpus.label(found[0]), 'NVIDIA GeForce RTX 4090 · 24 GiB')

    def test_unreadable_nvidia_explains_why(self):
        failed = subprocess.CalledProcessError(9, 'nvidia-smi')
        with patch.object(gpus, 'run', side_effect=failed):
            found, note = gpus.detect()
            self.assertEqual([g['vendor'] for g in found], ['amd'])
            self.assertIn('could not reach', note)
            self.tools = set()
            self.assertIn('Install nvidia-smi', gpus.detect()[1])
        # The card still decides what to build for.
        self.assertEqual(gpus.vendor([]), 'nvidia')

    def test_amd_name_from_lspci(self):
        self.tools = {'lspci'}
        line = '03:00.0 "VGA compatible controller" "Advanced Micro Devices, Inc. [AMD/ATI]" "Navi 31 [Radeon RX 7900 XTX]" -rc8\n'
        with patch.object(gpus, 'run', return_value=line):
            found, _ = gpus.detect()
        self.assertEqual(found[0]['name'], 'AMD Navi 31 [Radeon RX 7900 XTX]')

    def test_fdinfo_counts_each_client_once(self):
        card = '0000:03:00.0'
        self.fd(10, 3, f'drm-driver:\tamdgpu\ndrm-pdev:\t{card}\ndrm-client-id:\t7\ndrm-memory-vram:\t1048576 KiB\n')
        self.fd(10, 4, f'drm-driver:\tamdgpu\ndrm-pdev:\t{card}\ndrm-client-id:\t7\ndrm-memory-vram:\t1048576 KiB\n')
        self.fd(10, 5, f'drm-pdev:\t{card}\ndrm-client-id:\t8\ndrm-resident-vram:\t512 MiB\ndrm-memory-vram:\t9 MiB\n')
        self.fd(10, 6, 'drm-pdev:\t0000:01:00.0\ndrm-client-id:\t9\ndrm-memory-vram:\t4 GiB\n')
        self.fd(10, 7, 'pos:\t0\nflags:\t02\n')
        self.assertEqual(gpus.fdinfo_vram(10, card), GIB + 512 * (1 << 20))
        amd = dict(vendor='amd', address=card)
        self.assertEqual(gpus.held(amd, [10, 11]), {10: 1536})

    def test_nvidia_held_by_card(self):
        apps = 'GPU-aaaa, 5, 100\nGPU-aaaa, 5, 50\nGPU-bbbb, 6, 70\n[N/A], x, y\n'
        with patch.object(gpus, 'run', return_value=apps):
            self.assertEqual(gpus.held(dict(vendor='nvidia', uuid='GPU-aaaa'), ()), {5: 150})


if __name__ == '__main__':
    unittest.main()
