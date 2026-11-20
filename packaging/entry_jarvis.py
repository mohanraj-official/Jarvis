"""jarvis.exe: the desktop app (same as ``python -m jarvis``)."""

import sys

from jarvis.app import main

if __name__ == "__main__":
    sys.exit(main())
