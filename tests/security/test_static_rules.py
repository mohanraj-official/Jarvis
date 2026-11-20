"""Static security rules (prompt 05 §10, NFR-SEC-002/003). They scan the source, so a change
that bypasses the executor or adds a raw-command tool fails the build."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from jarvis.tools.base import COMMAND_FIELD_NAMES
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.limits import Limits

pytestmark = pytest.mark.unit
SRC = Path(__file__).resolve().parents[2] / "src" / "jarvis"
EXECUTOR = SRC / "tools" / "executor.py"
# Other `.run(` receivers that are not tools: the process supervisor and subprocess itself.
NOT_TOOLS = {"_procs", "procs", "subprocess"}
# onnxruntime InferenceSession objects (voice VAD and wake word): model inference, not tools.
NOT_TOOLS |= {"session", "mel_sess", "emb_sess", "ww_sess"}
# agents.base.Agent.run (M14): an agent is not a tool; it reaches tools only through ToolLoop and
# the executor (checked by test_agent_tool_calls_go_through_the_executor below).
NOT_TOOLS |= {"agent"}


def _receiver(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def test_only_the_executor_calls_tool_run() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        if path == EXECUTOR:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "run"
                and _receiver(node.func.value) not in NOT_TOOLS
            ):
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert not offenders, f"Tool.run called outside tools/executor.py: {offenders}"


def test_executor_calls_run_exactly_once() -> None:
    tree = ast.parse(EXECUTOR.read_text(encoding="utf-8"))
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "run"
        and _receiver(n.func.value) == "tool"
    ]
    assert len(calls) == 1


def test_no_tool_accepts_a_raw_command_string() -> None:
    for tool in builtin_tools(Limits()):
        for name, field in tool.spec.input_model.model_fields.items():
            raw_command = name.lower() in COMMAND_FIELD_NAMES and field.annotation in (
                str,
                str | None,
            )
            assert not raw_command, f"{tool.spec.name}.{name} would accept a shell command"


def test_security_and_tools_respect_layers() -> None:
    forbidden = {
        "security": {"ui", "brain", "chat", "tools", "services", "app"},
        "tools": {"ui", "brain", "chat", "services", "app"},
    }
    for pkg, banned in forbidden.items():
        for path in (SRC / pkg).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                mods: list[str] = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                elif isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                for m in mods:
                    parts = m.split(".")
                    bad = parts[0] == "jarvis" and len(parts) > 1 and parts[1] in banned
                    assert not bad, f"{path.relative_to(SRC)} imports {m}"


def test_policy_file_is_never_written_by_code() -> None:
    """The policy can only change by editing the file; the UI shows it read-only."""
    writers = {"write_text", "write_bytes", "open"}
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "permission_policy.toml" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call):
                name = _receiver(node.func)
                assert name not in writers, (
                    f"{path.name}:{node.lineno} writes files near the policy"
                )


def test_shell_execute_is_confined_to_the_apps_module() -> None:
    """Starting user apps/documents bypasses ProcessSupervisor on purpose (they must outlive
    JARVIS); only tools/builtin/apps.py may do it, and only for checked targets."""
    allowed = {
        SRC / "tools" / "builtin" / "apps.py",
        SRC / "security" / "elevation" / "client.py",  # runas → UAC prompt (ADR-011)
    }
    for path in SRC.rglob("*.py"):
        if path in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        assert "ShellExecute" not in text, f"{path.relative_to(SRC)} uses ShellExecute"


def test_no_control_characters_in_source() -> None:
    """A stray backspace (from a bad edit) once turned a regex word boundary into ``\x08`` and
    silently disabled web tools in chat. Source and tests must be plain text."""
    import re

    bad = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
    root = SRC.parents[1]
    offenders = [
        str(p.relative_to(root))
        for folder in (SRC, root / "tests")
        for p in folder.rglob("*.py")
        if bad.search(p.read_text(encoding="utf-8"))
    ]
    assert not offenders, offenders


def test_agent_tool_calls_go_through_the_executor() -> None:
    """The agent and orchestrator modules never call ``executor.execute`` or a tool directly;
    their only path to a tool is ``ToolLoop.execute_call`` (agents/single_loop.py)."""
    for name in ("base.py", "orchestrator.py", "planner.py", "verifier.py"):
        tree = ast.parse((SRC / "agents" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr != "execute", (
                    f"agents/{name}:{node.lineno} calls execute directly"
                )
