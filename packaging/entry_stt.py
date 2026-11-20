"""jarvis-stt.exe: the speech-recognition worker (``python -m jarvis.integrations.stt_worker``);
with ``--sleep`` the self-test's cancellable child (``python -m jarvis.core.sleeper``)."""

import sys

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--sleep":
        from jarvis.core.sleeper import main as sleep_main

        sys.exit(sleep_main(sys.argv[2:]))
    from jarvis.integrations.stt_worker.__main__ import main

    sys.exit(main())
