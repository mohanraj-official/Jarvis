"""jarvis-piper.exe: Piper text-to-speech (``python -m piper``), used for spoken answers."""

import sys

if __name__ == "__main__":
    from piper.__main__ import main

    sys.exit(main())
