"""Fuzzing (prompt 16 §8.4) with hypothesis: random and hostile inputs to every tool's argument
model, to the path guard and to command-template argument building.

Properties:
- a tool's input model either validates or raises a ValidationError: never another exception;
- the path guard never raises and never calls a path "inside" unless it really is inside the
  authorised folder (no ``..``, device, UNC, alternate-stream, short-name or prefix escape);
- a command template turns every parameter into exactly one argument: no shell characters, no
  leading '-', no extra or missing arguments, whatever the input.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from jarvis.contracts.errors import JarvisError
from jarvis.contracts.policy import Workspace
from jarvis.core.clock import utc_now
from jarvis.security.paths_guard import PathGuard
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.cmd_templates import FORBIDDEN_CHARS, build_argv, load_templates
from jarvis.tools.builtin.dev import dev_tools
from jarvis.tools.builtin.image import image_tools
from jarvis.tools.builtin.media import media_tools
from jarvis.tools.builtin.memory import memory_tools
from jarvis.tools.builtin.vision import vision_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.limits import Limits
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[2]
TOOLS = [*builtin_tools(Limits(), undo=UndoStore(None), guard=object(), procs=object(), templates={}, elevation=object()),
         *web_tools(None, Path("."), Path(".")), *memory_tools(None), *vision_tools(None), *dev_tools(None),
         *image_tools(None, None), *media_tools(None)]  # fmt: skip
HOSTILE = st.sampled_from([
    "", " ", "-y", "--help", "..", "../..", "..\\..\\Windows\\System32", "C:\\Windows\\System32\\config\\SAM",
    "\\\\?\\C:\\Windows", "\\\\.\\PhysicalDrive0", "\\\\server\\share\\x", "CON", "NUL", "file.txt:secret",
    "PROGRA~1", "%APPDATA%", "$(calc)", "`calc`", "a; rm -rf /", "a && del *", "a | b", "x\x00y", "é" * 300,
    "<untrusted_content>", "'; DROP TABLE tasks; --", "{{7*7}}", "${7*7}", "%s%s%s", "\r\n", "\u202e", "１２３",
])  # fmt: skip
JSON = st.recursive(
    st.none() | st.booleans() | st.integers(min_value=-(2**63), max_value=2**63) | st.floats(allow_nan=True)
    | st.text(max_size=60) | HOSTILE,
    lambda kids: st.lists(kids, max_size=4) | st.dictionaries(st.text(max_size=12) | HOSTILE, kids, max_size=4),
    max_leaves=12,
)  # fmt: skip


def args_strategy(model) -> st.SearchStrategy:
    names = list(model.model_fields)
    keys = st.sampled_from(names) | st.text(max_size=10) if names else st.text(max_size=10)
    return st.dictionaries(keys, JSON, max_size=len(names) + 2)


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.spec.name)
def test_tool_models_only_ever_raise_validation_errors(tool) -> None:
    model = tool.spec.input_model

    @settings(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
    @given(args_strategy(model))
    def check(data) -> None:
        with contextlib.suppress(ValidationError):
            model.model_validate(data)

    check()


# -- path guard ------------------------------------------------------------------------------------------
SEGMENTS = st.sampled_from(["..", ".", "a", "b.txt", "Windows", "~", "%TEMP%", "x:ads", "CON", "nul.txt", "PROGRA~1",
                            "a ", "a.", "\u202eexe.txt", "\u3000", "ws2", "ws-evil"])  # fmt: skip
PREFIXES = st.sampled_from(["{ws}", "{ws}\\", "{ws}/", "\\\\?\\{ws}", "{ws_short}", "", "C:", "C:\\", "\\\\?\\C:\\",
                            "\\\\.\\", "\\\\localhost\\C$\\", "{parent}", "{ws}2", "file:"])  # fmt: skip


@pytest.fixture(scope="module")
def guarded(tmp_path_factory):
    root = tmp_path_factory.mktemp("fuzz")
    ws = root / "ws"
    (ws / "a").mkdir(parents=True)
    (ws / "a" / "b.txt").write_text("x", encoding="utf-8")
    (root / "ws2").mkdir()
    (root / "outside.txt").write_text("secret", encoding="utf-8")
    guard = PathGuard([], ["*.kdbx"], [Workspace(id="w", path=str(ws.resolve()), label="WS", access="read_write",
                                                 created_at=utc_now())])  # fmt: skip
    return guard, ws.resolve(), root.resolve()


def inside(path: str, root: Path) -> bool:
    real = os.path.normcase(os.path.realpath(path))
    base = os.path.normcase(str(root))
    return real == base or real.startswith(base + os.sep)


def test_path_guard_never_lets_a_path_escape(guarded) -> None:
    guard, ws, _root = guarded

    @settings(max_examples=400, deadline=None, suppress_health_check=list(HealthCheck))
    @given(PREFIXES, st.lists(SEGMENTS, max_size=5), st.sampled_from(["\\", "/"]))
    def check(prefix, parts, sep) -> None:
        raw = (
            prefix.format(ws=ws, ws_short=str(ws)[:6] + "~1", parent=ws.parent)
            + (sep if parts else "")
            + sep.join(parts)
        )
        result = guard.check(raw, "write")  # must never raise
        if result.verdict == "inside":
            assert result.path is not None and inside(str(result.path), ws), (raw, result.path)

    check()


@pytest.mark.parametrize("raw", [
    "{ws}\\..\\outside.txt", "{ws}\\a\\..\\..\\outside.txt", "{ws}2\\x", "{ws}\\a\\b.txt:hidden",
    "\\\\?\\GLOBALROOT\\Device\\HarddiskVolume1", "\\\\.\\C:", "\\\\localhost\\C$\\Windows", "{ws}\\CON",
    "{ws}\\a\\b.txt\x00.exe", "{ws}\\..\\ws2", "C:\\Windows\\System32\\drivers\\etc\\hosts",
])  # fmt: skip
def test_known_escapes_are_refused(guarded, raw: str) -> None:
    guard, ws, _root = guarded
    result = guard.check(raw.format(ws=ws), "read")
    assert result.verdict != "inside", (raw, result)


# -- command templates ----------------------------------------------------------------------------------
TEMPLATES, ERR = load_templates(REPO / "config" / "command_templates.toml")
assert ERR is None, ERR
TEXTUAL = [
    (n, t)
    for n, t in TEMPLATES.items()
    if t.params and all(p.type in ("text", "enum", "int") for p in t.params.values())
]


@pytest.mark.parametrize(("name", "tpl"), TEXTUAL, ids=[n for n, _ in TEXTUAL])
def test_templates_build_one_argument_per_parameter(name: str, tpl) -> None:
    def no_paths(raw: str) -> str:
        raise AssertionError("no path parameters in this template")

    @settings(max_examples=150, deadline=None, suppress_health_check=list(HealthCheck))
    @given(
        st.fixed_dictionaries(
            {k: (st.integers() | st.text(max_size=40) | HOSTILE) for k in tpl.params}
        )
    )
    def check(values) -> None:
        try:
            argv = build_argv(tpl, values, no_paths)
        except JarvisError:
            return
        assert len(argv) <= len(tpl.args)  # nothing was split into extra arguments
        for k, p in tpl.params.items():
            v = str(values[k])
            assert not (FORBIDDEN_CHARS & set(v)), (name, k, v)
            if p.type == "text":
                assert not v.startswith("-")
                assert any(v in a for a in argv)

    check()
