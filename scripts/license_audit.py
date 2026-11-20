"""Licence audit (prompt 16 §8.9): every Python package (runtime or dev-only), the external
programs JARVIS uses, and the models and voices it downloads. Flags copyleft (GPL/AGPL/LGPL) and
non-commercial terms. Writes THIRD_PARTY_LICENSES.md.

    uv run python scripts/license_audit.py

Standard library only: package licences come from the installed metadata; models and voices from
the manifests in config/ (the same licence text the app shows before a download).
"""

from __future__ import annotations

import re
import sqlite3
import sys
import tomllib
from datetime import date
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "THIRD_PARTY_LICENSES.md"

# External programs (not bundled; found on this PC or installed by the owner with approval)
EXTERNAL = [
    ("Python (CPython 3.13, via uv)", "PSF-2.0", "runtime"),
    ("Ollama (model server)", "MIT", "owner-installed (Phase 3); separate process"),
    (
        "FFmpeg 9.0.2 essentials build (gyan.dev)",
        "GPL-3.0",
        "owner-installed (Phase 13); separate process, not linked",
    ),
    ("Git for Windows", "GPL-2.0", "pre-installed; separate process"),
    (
        "PyInstaller bootloader (inside each JARVIS .exe)",
        "GPL-2.0-or-later WITH Bootloader-exception",
        "packaged build (Phase 18); the exception allows any licence for the built program",
    ),
    (
        "Inno Setup 6.7.3 installer stub (inside the setup .exe)",
        "Inno Setup License (free, commercial use allowed)",
        "packaged build (Phase 18)",
    ),
    (
        "Google Chrome / Microsoft Edge",
        "proprietary (vendor terms)",
        "pre-installed; driven by Playwright",
    ),
    ("Windows OCR, Windows voices (incl. Tamil)", "part of Windows", "operating system APIs"),
]

_NAME = re.compile(r"^\s*([A-Za-z0-9_.\-]+)")


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def licence_of(dist: metadata.Distribution) -> str:
    md = dist.metadata
    expr = md.get("License-Expression")
    if expr:
        return expr.strip()
    lic = (md.get("License") or "").strip()
    classifiers = [
        c.split("::")[-1].strip()
        for c in md.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if lic and len(lic) <= 60 and "\n" not in lic and lic.upper() != "UNKNOWN":
        return lic
    if classifiers:
        return " / ".join(dict.fromkeys(classifiers))
    if lic:
        return lic.splitlines()[0][:60] + " (see package)"
    return "UNKNOWN"


def flag(lic: str) -> str:
    low = lic.lower()
    if re.search(r"\bagpl|affero", low):
        return "strong copyleft (AGPL)"
    if re.search(r"\blgpl|lesser general public", low):
        return "weak copyleft (LGPL)"
    if re.search(r"\bgpl|general public license", low):
        return "copyleft (GPL)"
    if re.search(r"\bnc\b|non-?commercial|research", low):
        return "NON-COMMERCIAL"
    if "by-sa" in low or "share-alike" in low or "sharealike" in low:
        return "share-alike (keep attribution)"
    if "mpl" in low or "mozilla" in low:
        return "weak copyleft (MPL, file-level)"
    if low == "unknown":
        return "UNKNOWN: check"
    return ""


def requirement_names(reqs: list[str] | None) -> list[str]:
    out = []
    for r in reqs or []:
        if "extra ==" in r.replace('"', "'").replace("extra=='", "extra == '"):
            continue
        m = _NAME.match(r)
        if m:
            out.append(norm(m.group(1)))
    return out


def closure(roots: list[str], dists: dict[str, metadata.Distribution]) -> set[str]:
    seen: set[str] = set()
    todo = [norm(r) for r in roots]
    while todo:
        n = todo.pop()
        if n in seen or n not in dists:
            continue
        seen.add(n)
        todo += requirement_names(dists[n].requires)
    return seen


def main() -> int:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dists = {
        norm(d.metadata["Name"]): d for d in metadata.distributions() if d.metadata.get("Name")
    }
    dists.pop("jarvis", None)
    runtime = closure(requirement_names(project["project"]["dependencies"]), dists)
    dev_roots = [
        n
        for group in project.get("dependency-groups", {}).values()
        for n in requirement_names(group)
    ]
    dev = closure(dev_roots, dists) - runtime
    rows, flagged = [], []
    for n in sorted(dists):
        d = dists[n]
        lic = licence_of(d)
        use = "runtime" if n in runtime else "dev-only" if n in dev else "tooling/other"
        f = flag(lic)
        rows.append(f"| {d.metadata['Name']} | {d.version} | {lic} | {use} | {f} |")
        if f:
            flagged.append(f"{d.metadata['Name']} {d.version}: {lic} ({use}) → {f}")

    models = []
    cat = tomllib.loads((ROOT / "config" / "model_catalog.toml").read_text(encoding="utf-8"))
    installed: set[str] = set()
    db = ROOT / "data" / "jarvis.db"
    if db.exists():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            installed = {r[0] for r in con.execute("SELECT name FROM models")}
            con.close()
        except sqlite3.Error:
            pass
    # models pulled outside the app (e.g. with `ollama pull`) are only in Ollama's own manifests
    import os

    lib = (
        Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))
        / "manifests"
        / "registry.ollama.ai"
        / "library"
    )
    if lib.is_dir():
        installed |= {
            f"{m.name}:{t.name}" for m in lib.iterdir() if m.is_dir() for t in m.iterdir()
        }
    for m in cat.get("models", []):
        if m.get("tag") in installed:
            models.append(
                f"| {m['tag']} (Ollama) | {m.get('license', '?')} | installed | {flag(m.get('license', ''))} |"
            )
    for manifest in ("voice_assets.toml", "image_assets.toml"):
        data = tomllib.loads((ROOT / "config" / manifest).read_text(encoding="utf-8"))
        groups: dict[tuple[str, str], int] = {}
        for a in data.get("assets", {}).values():
            key = (a.get("group", "?"), a.get("licence", "?"))
            groups[key] = groups.get(key, 0) + 1
        for (group, lic), n in sorted(groups.items()):
            models.append(
                f"| {manifest.split('_')[0]} model files: {group} ({n} files) | {lic} | download on approval | {flag(lic)} |"
            )
            if flag(lic):
                flagged.append(f"{group} model ({manifest}): {lic} → {flag(lic)}")

    ext_rows = [f"| {n} | {lic} | {how} | {flag(lic)} |" for n, lic, how in EXTERNAL]
    flagged += [f"{n}: {lic} → {flag(lic)}" for n, lic, _h in EXTERNAL if flag(lic)]
    text = "\n".join([
        "# Third-party licences",
        "",
        f"Generated by `scripts/license_audit.py` on {date.today().isoformat()} from installed package metadata and "
        "the model manifests in `config/`. JARVIS is a personal, local tool; nothing below is redistributed by "
        "this repository except through `uv sync` (packages) and the in-app, approval-gated downloads (models).",
        "",
        "## Items that need attention",
        "",
        *(f"- {x}" for x in flagged),
        "",
        "Assessment:",
        "- **GPL programs (FFmpeg, Git)** run as separate processes and are not linked into JARVIS, so their licences do not extend to JARVIS's code. Redistributing them would require shipping their source offer; the installer (Phase 18) does not bundle them.",
        "- **piper-tts (GPL-3.0, with espeak-ng)** is run only as a separate process (`python -m piper`, or `jarvis-piper.exe` in the packaged build), never imported by JARVIS (ADR in Phase 9). **The v1.0 installer distributes it** (owner-approved, Phase 18) together with the GPL-3.0 text and a written source offer in the install folder's `_internal/licenses/` (`packaging/licenses/SOURCE_OFFER.txt`).",
        "- **Packaged build:** PySide6/Qt (LGPL-3.0) ship as unmodified, replaceable DLLs with the LGPL-3.0 text; the PyInstaller bootloader's licence exception permits distributing JARVIS under its own terms.",
        "- **The \"Hey Jarvis\" wake-word models (CC BY-NC-SA 4.0)** allow personal, non-commercial use only. Wake word is off by default; any commercial use would need another model.",
        "- **LGPL / MPL packages** (e.g. PySide6 under LGPL-3.0, certifi/hypothesis under MPL-2.0) are used unmodified as dynamically loaded libraries; hypothesis is dev-only.",
        "",
        "## External programs",
        "",
        "| Program | Licence | How it is used | Flag |",
        "|---|---|---|---|",
        *ext_rows,
        "",
        "## Models and voices",
        "",
        "| Item | Licence | Status | Flag |",
        "|---|---|---|---|",
        *models,
        "",
        "## Python packages",
        "",
        f"{len(runtime)} runtime, {len(dev)} dev-only, {len(dists) - len(runtime) - len(dev)} other (installer/tooling).",
        "",
        "| Package | Version | Licence | Use | Flag |",
        "|---|---|---|---|---|",
        *rows,
        "",
    ])  # fmt: skip
    OUT.write_text(text, encoding="utf-8")
    print(
        f"{len(dists)} packages ({len(runtime)} runtime, {len(dev)} dev-only); {len(flagged)} flagged item(s)"
    )
    for f in flagged:
        print("  -", f)
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
