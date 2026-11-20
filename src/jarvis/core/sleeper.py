"""A child process that prints its PID and waits: the self-test's cancellable child.

``python -m jarvis.core.sleeper [seconds]`` in development, ``jarvis-stt.exe --sleep
[seconds]`` in the packaged build (core.launch)."""

from __future__ import annotations

import os
import sys
import time


def main(argv: list[str]) -> int:
    seconds = float(argv[0]) if argv else 60.0
    print(os.getpid(), flush=True)
    time.sleep(seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
