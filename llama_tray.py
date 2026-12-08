#!/usr/bin/env python3
"""
Compatibility shim - the tray's old entry point.

The tray grew a second backend (Strata): the code now lives in tray.py,
tray_core.py and backend_llama.py / backend_strata.py. This file stays so
existing launch scripts (llama-start.sh) and autostart entries keep working:
it runs tray.py with --backend llama. Use ./tray.py directly for anything
new - it takes --backend llama|strata and reads tray.conf (see setup.py).
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

os.execv(sys.executable,
          [sys.executable, str(HERE / "tray.py"), "--backend", "llama", *sys.argv[1:]])
