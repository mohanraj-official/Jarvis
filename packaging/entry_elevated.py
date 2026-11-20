"""jarvis-elevated.exe: the per-operation administrator helper
(``python -m jarvis.security.elevation.helper``). Started only through UAC by the app."""

import ctypes
import sys

if __name__ == "__main__":
    # No DLL search in the current directory or PATH for an elevated process (prompt 18 §10).
    ctypes.windll.kernel32.SetDllDirectoryW("")
    from jarvis.security.elevation.helper.__main__ import main

    sys.exit(main(sys.argv[1:]))
