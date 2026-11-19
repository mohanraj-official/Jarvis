"""PathGuard attack cases (docs/12 §3, prompt 05 §13)."""

from __future__ import annotations

import ctypes
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jarvis.contracts.policy import Workspace
from jarvis.security.paths_guard import PathGuard, PathRejected, canonicalize

pytestmark = [pytest.mark.unit, pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")]

SENSITIVE = ["C:\\Windows", "C:\\Program Files*", "%USERPROFILE%\\.ssh", "{jarvis_data}"]
NAMES = ["*.kdbx", "*.pem", ".env", "id_rsa*"]


def ws(path: Path, access: str = "read") -> Workspace:
    return Workspace(
        id=path.name, path=str(path), label=path.name, access=access, created_at=datetime.now(UTC)
    )  # type: ignore[arg-type]


@pytest.fixture
def area(tmp_path: Path) -> dict[str, Path]:
    docs = tmp_path / "Docs"
    proj = tmp_path / "Proj"
    data = tmp_path / "jarvis-data"
    for d in (docs, proj, data, docs / "sub"):
        d.mkdir(parents=True, exist_ok=True)
    (docs / "notes.txt").write_text("hi", encoding="utf-8")
    (docs / "vault.kdbx").write_bytes(b"x")
    return {"root": tmp_path, "docs": docs, "proj": proj, "data": data}


@pytest.fixture
def guard(area) -> PathGuard:
    return PathGuard(
        SENSITIVE,
        NAMES,
        [ws(area["docs"]), ws(area["proj"], "read_write")],
        placeholders={"jarvis_data": str(area["data"])},
    )


@pytest.mark.parametrize(
    "raw,why",
    [
        ("", "Empty"),
        ("notes.txt", "drive letter"),
        ("C:notes.txt", "drive letter"),  # drive-relative
        ("\\\\server\\share\\x.txt", "UNC"),
        ("//server/share/x.txt", "UNC"),
        ("\\\\?\\C:\\Windows\\win.ini", "Device"),
        ("\\\\.\\PhysicalDrive0", "Device"),
        ("C:\\Users\\x\\file.txt:secret", "data streams"),
        ("C:\\Users\\x\\file.txt::$DATA", "data streams"),
        ("C:\\Users\\x\\..\\..\\Windows", "'..'"),
        ("C:/Users/x/../../Windows", "'..'"),
        ("C:\\Windows.", "dot or a space"),
        ("C:\\Windows \\System32", "dot or a space"),
        ("C:\\x\x00y", "Empty or invalid"),
    ],
)
def test_malformed_and_dangerous_forms_are_rejected(raw: str, why: str) -> None:
    with pytest.raises(PathRejected, match=why):
        canonicalize(raw)


def test_inside_read_and_write_access(guard: PathGuard, area) -> None:
    ok = guard.check(str(area["docs"] / "notes.txt"), "read")
    assert ok.verdict == "inside" and ok.workspace and ok.workspace.label == "Docs"
    assert guard.check(str(area["docs"] / "notes.txt"), "write").verdict == "read_only"
    assert guard.check(str(area["proj"] / "new.txt"), "write").verdict == "inside"
    assert guard.check(str(area["root"] / "elsewhere.txt"), "read").verdict == "outside"


def test_case_variants_and_mixed_separators_match(guard: PathGuard, area) -> None:
    variant = str(area["docs"]).upper().replace("\\", "/") + "/NOTES.TXT"
    assert guard.check(variant, "read").verdict == "inside"


def test_prefix_trick_is_not_inside(guard: PathGuard, area) -> None:
    sibling = area["root"] / "DocsEvil"
    sibling.mkdir()
    assert guard.check(str(sibling / "x.txt"), "read").verdict == "outside"


def test_sensitive_beats_authorised(area) -> None:
    g = PathGuard(SENSITIVE, NAMES, [ws(area["data"], "read_write"), ws(area["docs"])],
                  placeholders={"jarvis_data": str(area["data"])})  # fmt: skip
    assert g.check(str(area["data"] / "jarvis.db"), "read").verdict == "sensitive"
    assert g.check(str(area["docs"] / "vault.kdbx"), "read").verdict == "sensitive"
    assert g.check(str(area["docs"] / "SERVER.PEM"), "read").verdict == "sensitive"
    assert g.check("C:\\Windows\\win.ini", "read").verdict == "sensitive"
    assert g.check("c:\\windows\\SYSTEM32\\drivers\\etc\\hosts", "read").verdict == "sensitive"
    assert g.check("C:\\Program Files (x86)\\x", "read").verdict == "sensitive"
    assert (
        g.check(os.path.expandvars("%USERPROFILE%\\.ssh\\id_ed25519"), "read").verdict
        == "sensitive"
    )


def test_junction_to_protected_folder_is_resolved(tmp_path: Path, area) -> None:
    import _winapi

    link = area["docs"] / "sneaky"
    _winapi.CreateJunction("C:\\Windows", str(link))
    try:
        g = PathGuard(SENSITIVE, NAMES, [ws(area["docs"])])
        check = g.check(str(link / "win.ini"), "read")
        assert check.verdict == "sensitive", check
        assert str(check.path).lower().startswith("c:\\windows")
    finally:
        os.rmdir(link)


def test_short_8_3_names_are_expanded(tmp_path: Path) -> None:
    long_dir = tmp_path / "A very long folder name"
    long_dir.mkdir()
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(long_dir), buf, 1024)
    short = buf.value
    if "~" not in short:
        pytest.skip("8.3 short names are disabled on this drive")
    assert canonicalize(short).name == "A very long folder name"


def test_short_name_of_program_files_is_still_sensitive() -> None:
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW("C:\\Program Files", buf, 1024)
    if "~" not in buf.value:
        pytest.skip("8.3 short names are disabled on C:")
    g = PathGuard(SENSITIVE, NAMES)
    assert g.check(buf.value + "\\x.txt", "read").verdict == "sensitive"


def test_short_name_in_nonexistent_part_is_rejected(guard: PathGuard, area) -> None:
    check = guard.check(str(area["docs"] / "NEWFOL~1" / "x.txt"), "write")
    assert check.verdict == "rejected" and "8.3" in check.reason


def test_nested_workspace_access_wins(area) -> None:
    sub = area["docs"] / "sub"
    g = PathGuard(SENSITIVE, NAMES, [ws(area["docs"]), ws(sub, "read_write")])
    assert g.check(str(sub / "a.txt"), "write").verdict == "inside"
    assert g.check(str(area["docs"] / "a.txt"), "write").verdict == "read_only"


def test_unset_variables_are_skipped_not_crashing(area) -> None:
    g = PathGuard(["%JARVIS_SURELY_UNSET_VAR%\\x"], NAMES, [ws(area["docs"])])
    assert g.check(str(area["docs"] / "notes.txt"), "read").verdict == "inside"
