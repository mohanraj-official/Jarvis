"""Download the voice model files listed in config/voice_assets.toml (owner-approved groups only).

Usage:
    uv run python scripts/voice_setup.py --list
    uv run python scripts/voice_setup.py stt_en piper            # download these groups
    uv run python scripts/voice_setup.py --all

Files are size- and checksum-verified before use (see jarvis/voice/assets.py). The same download
is available from the Voice page.
"""

from __future__ import annotations

import argparse
import asyncio
import sys


def main() -> int:
    from jarvis.core.paths import resolve_paths
    from jarvis.voice.assets import GROUPS, VoiceAssets, load_manifest

    ap = argparse.ArgumentParser()
    ap.add_argument("groups", nargs="*", choices=[*GROUPS, []][:-1] or None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    paths = resolve_paths().ensure()
    assets = VoiceAssets(load_manifest(paths.config / "voice_assets.toml"), paths.models / "voice")
    if args.list or not (args.groups or args.all):
        for g, s in assets.status().items():
            mark = "installed" if s["installed"] else "missing"
            print(
                f"{g:10} {s['size'] / 1e6:7.1f} MB  {mark:9}  {s['title']}  [{', '.join(s['licences'])}]"
            )
        return 0
    groups = list(GROUPS) if args.all else args.groups
    last = [-1]

    def progress(frac, msg):
        pct = int((frac or 0) * 100)
        if pct != last[0]:
            last[0] = pct
            print(f"\r{pct:3d}%  {msg or ''}".ljust(70), end="", flush=True)

    hashes = asyncio.run(assets.download(groups, progress))
    print()
    for aid, digest in hashes.items():
        print(f"{aid} sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
