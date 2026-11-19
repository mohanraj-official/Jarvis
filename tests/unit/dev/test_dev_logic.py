"""Phase 11 unit tests (prompt 11 §13): diff parser/validator (path escape, stale hash,
malformed hunks), strict hunk application, edits → diff, apply/revert with backups, pytest
output parsing, template rendering, git status parsing and the absence of unsafe git options."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.dev import git_ops
from jarvis.dev import patches as pt
from jarvis.dev import templates as tpl
from jarvis.dev.pytest_parse import failure_files, parse_pytest

pytestmark = pytest.mark.unit

SRC = "def add(a, b):\n    return a - b\n\n\ndef mul(a, b):\n    return a * b\n"
DIFF = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
"""


# -- parsing ---------------------------------------------------------------------------------------
def test_parse_unified_diff() -> None:
    (fp,) = pt.parse_unified_diff(DIFF)
    assert fp.path == "calc.py" and not fp.create and not fp.delete
    h = fp.hunks[0]
    assert h.old == ["def add(a, b):", "    return a - b"] and h.new[1] == "    return a + b"


def test_parse_new_and_deleted_files() -> None:
    new = "--- /dev/null\n+++ b/docs/a.md\n@@ -0,0 +1,2 @@\n+# A\n+text\n"
    gone = "--- a/old.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-bye\n"
    (n,) = pt.parse_unified_diff(new)
    (g,) = pt.parse_unified_diff(gone)
    assert n.create and n.path == "docs/a.md" and pt.apply_hunks("", n.hunks) == "# A\ntext\n"
    assert g.delete and g.path == "old.txt"


@pytest.mark.parametrize(
    "bad",
    ["just some text", "--- a/x\nno plus line", "--- a/x\n+++ b/x\n@@ bad header @@\n-x\n",
     "--- a/x\n+++ b/x\n@@ -1 +1 @@\n*weird\n", "--- a/x\n+++ b/x\n"],
)  # fmt: skip
def test_malformed_diffs_are_rejected(bad: str) -> None:
    with pytest.raises(JarvisError) as ei:
        pt.parse_unified_diff(bad)
    assert ei.value.info.code == ErrorCode.VALIDATION


@pytest.mark.parametrize(
    "rel",
    [
        "../x.py",
        "a/../../x.py",
        "C:/Windows/x.py",
        "/etc/passwd",
        ".git/config",
        "sub/.git/HEAD",
        "",
    ],
)
def test_paths_must_stay_inside(tmp_path: Path, rel: str) -> None:
    with pytest.raises(JarvisError):
        pt.check_rel_path(tmp_path, rel)


def test_sensitive_files_refused(tmp_path: Path) -> None:
    with pytest.raises(JarvisError) as ei:
        pt.check_rel_path(tmp_path, ".env", lambda p: "a secret file" if p.name == ".env" else None)
    assert "secret" in ei.value.info.message


# -- applying hunks --------------------------------------------------------------------------------
def test_hunks_located_by_content_not_line_numbers() -> None:
    (fp,) = pt.parse_unified_diff(DIFF.replace("@@ -1,2 +1,2 @@", "@@ -40,2 +40,2 @@"))
    assert pt.apply_hunks(SRC, fp.hunks).startswith("def add(a, b):\n    return a + b\n")


def test_missing_or_ambiguous_context_is_an_error() -> None:
    (fp,) = pt.parse_unified_diff(DIFF)
    with pytest.raises(JarvisError) as ei:
        pt.apply_hunks("something else\n", fp.hunks)
    assert ei.value.info.code == ErrorCode.CONFLICT
    twice = "x = 1\ny = 2\nx = 1\n"
    (fp2,) = pt.parse_unified_diff("--- a/f\n+++ b/f\n@@ -5 +5 @@\n-x = 1\n+x = 9\n")
    with pytest.raises(JarvisError) as ei:
        pt.apply_hunks(twice, fp2.hunks)
    assert "several places" in ei.value.info.message
    (fp3,) = pt.parse_unified_diff("--- a/f\n+++ b/f\n@@ -3 +3 @@\n-x = 1\n+x = 9\n")
    assert pt.apply_hunks(twice, fp3.hunks) == "x = 1\ny = 2\nx = 9\n"  # line number breaks the tie


def test_crlf_files_keep_their_line_endings() -> None:
    (fp,) = pt.parse_unified_diff(DIFF)
    out = pt.apply_hunks(SRC.replace("\n", "\r\n"), fp.hunks)
    assert "\r\n" in out and "\n" not in out.replace("\r\n", "") and "a + b" in out


def test_edits() -> None:
    assert pt.edit_to_new_text(SRC, "return a - b", "return a + b").count("a + b") == 1
    with pytest.raises(JarvisError):
        pt.edit_to_new_text(SRC, "not there", "x")
    with pytest.raises(JarvisError):
        pt.edit_to_new_text("x\nx\n", "x", "y")  # ambiguous
    with pytest.raises(JarvisError):
        pt.edit_to_new_text(SRC, "", "y")


# -- proposals, apply, revert -------------------------------------------------------------------------
def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    (root / "calc.py").write_bytes(SRC.encode())
    return root


def proposal(root: Path, files) -> pt.PatchProposal:
    return pt.PatchProposal("p1", "ws", str(root), "test", files)


def test_apply_and_revert_with_backup(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    files = pt.build_changes(root, pt.parse_unified_diff(DIFF))
    files += pt.build_changes_from_edits(root, [{"path": "new/notes.md", "content": "hi\n"}])
    prop = proposal(root, files)
    assert prop.risk == "small"
    backup = tmp_path / "backup"
    assert pt.apply(prop, backup) == ["calc.py", "new/notes.md"]
    assert "a + b" in (root / "calc.py").read_text() and (root / "new/notes.md").exists()
    assert (backup / "calc.py").read_bytes() == SRC.encode() and (backup / "proposal.json").exists()
    restored = pt.PatchProposal.from_json((backup / "proposal.json").read_text())
    assert pt.revert(restored, backup) == ["calc.py", "new/notes.md"]
    assert (root / "calc.py").read_bytes() == SRC.encode() and not (root / "new/notes.md").exists()


def test_stale_file_changes_nothing(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    files = pt.build_changes(root, pt.parse_unified_diff(DIFF))
    files += pt.build_changes_from_edits(root, [{"path": "b.txt", "content": "b\n"}])
    (root / "calc.py").write_bytes((SRC + "# edited\n").encode())
    with pytest.raises(JarvisError) as ei:
        pt.apply(proposal(root, files), tmp_path / "bk")
    assert ei.value.info.code == ErrorCode.CONFLICT
    assert not (root / "b.txt").exists()  # all-or-nothing check before writing


def test_revert_refuses_if_changed_again(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    prop = proposal(root, pt.build_changes(root, pt.parse_unified_diff(DIFF)))
    pt.apply(prop, tmp_path / "bk")
    (root / "calc.py").write_bytes(b"user edit\n")
    with pytest.raises(JarvisError) as ei:
        pt.revert(prop, tmp_path / "bk")
    assert (
        ei.value.info.code == ErrorCode.CONFLICT
        and (root / "calc.py").read_bytes() == b"user edit\n"
    )


def test_apply_only_selected_files(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    files = pt.build_changes(root, pt.parse_unified_diff(DIFF))
    files += pt.build_changes_from_edits(root, [{"path": "b.txt", "content": "b\n"}])
    prop = proposal(root, files)
    assert pt.apply(prop, tmp_path / "bk", only={"b.txt"}) == ["b.txt"]
    assert (root / "calc.py").read_bytes() == SRC.encode()


# -- pytest output ------------------------------------------------------------------------------------
PYTEST_OUT = """\x1b[31mF\x1b[0m.                                                                       [100%]
=================================== FAILURES ===================================
___________________________________ test_add ___________________________________

    def test_add():
>       assert add(2, 3) == 5
E       assert -1 == 5
E        +  where -1 = add(2, 3)

tests\\test_calc.py:5: AssertionError
=========================== short test summary info ============================
FAILED tests/test_calc.py::test_add - assert -1 == 5
1 failed, 1 passed in 0.05s
"""


def test_parse_pytest_failures() -> None:
    r = parse_pytest(PYTEST_OUT)
    assert (r.passed, r.failed, r.errors) == (1, 1, 0) and not r.ok
    f = r.failures[0]
    assert f.test == "tests/test_calc.py::test_add" and f.message == "assert -1 == 5"
    assert f.file == "tests/test_calc.py" and f.line == 5
    assert failure_files(r) == ["tests/test_calc.py"]
    assert "1 failed" in r.text()


def test_parse_pytest_other_outcomes() -> None:
    ok = parse_pytest("..                                [100%]\n2 passed in 0.01s\n")
    assert ok.ok and ok.passed == 2
    none = parse_pytest("\nno tests ran in 0.01s\n")
    assert none.collected_nothing and not none.ok
    err = parse_pytest("ERROR tests/test_x.py - ImportError: no module\n1 error in 0.10s\n")
    assert err.errors == 1 and err.failures[0].test == "tests/test_x.py"
    mixed = parse_pytest("==== 2 failed, 5 passed, 1 skipped, 3 warnings in 1.23s ====")
    assert (mixed.failed, mixed.passed, mixed.skipped) == (2, 5, 1)


# -- templates --------------------------------------------------------------------------------------------
def test_templates_render_names() -> None:
    files = tpl.render("python_package", "My Cool-App")
    assert "src/my_cool_app/core.py" in files and 'name = "my-cool-app"' in files["pyproject.toml"]
    assert all("__PACKAGE__" not in k and "__NAME__" not in v for k, v in files.items())
    assert tpl.package_name("123 go") == "app_123_go"
    for bad in ("", "../x", "a;b", "x" * 70, "1abc"):
        with pytest.raises(JarvisError):
            tpl.validate_name(bad)
    with pytest.raises(JarvisError):
        tpl.render("nope", "x")
    for tid in tpl.TEMPLATES:
        rendered = tpl.render(tid, "Demo")
        assert any(k.startswith("tests/") for k in rendered), tid
        for k, v in rendered.items():
            if k.endswith(".py"):
                compile(v, k, "exec")


def test_generate_refuses_non_empty_folder(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(JarvisError):
        tpl.generate("static_site", "Site", tmp_path)


# -- git ------------------------------------------------------------------------------------------------------
def test_parse_git_status() -> None:
    st = git_ops.parse_status(
        "## main...origin/main [ahead 2, behind 1]\n M src/a.py\n?? new.txt\n"
    )
    assert (st.branch, st.upstream, st.ahead, st.behind) == ("main", "origin/main", 2, 1)
    assert st.files == [(" M", "src/a.py"), ("??", "new.txt")] and not st.clean
    fresh = git_ops.parse_status("## No commits yet on main\n")
    assert fresh.branch == "main" and fresh.clean
    detached = git_ops.parse_status("## HEAD (no branch)\n")
    assert detached.branch is None


def test_git_module_never_uses_unsafe_options() -> None:
    src = inspect.getsource(git_ops)
    for unsafe in ('"--force"', '"-f"', "--force-with-lease", '"reset"', '"rebase"', "--amend",
                   '"clean"', "--hard", "push -f", "filter-branch", '"gc"'):  # fmt: skip
        assert unsafe not in src, unsafe
    assert '"--ff-only"' in src


def test_git_hints() -> None:
    assert "never rewrites history" in git_ops._hint(
        "fatal: Not possible to fast-forward, aborting."
    )
    assert "conflict" in git_ops._hint("CONFLICT (content): Merge conflict in a.py")
    assert git_ops._hint("all good") is None
