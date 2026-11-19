"""Static architecture and safety rules (NFR-MNT-002, NFR-SEC-003, docs/08 §2)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[2] / "src" / "jarvis"

# package -> packages it must never import
FORBIDDEN: dict[str, set[str]] = {
    "contracts": {"ui", "brain", "chat", "agents", "tools", "security", "memory", "voice",
                  "vision", "dev", "media", "integrations", "tasks", "data", "services", "app"},
    "core": {"ui", "brain", "chat", "agents", "tools", "security", "memory", "voice", "vision",
             "dev", "media", "integrations", "tasks", "data", "services", "app", "selftest"},
    "data": {"ui", "brain", "chat", "agents", "tools", "security", "memory", "voice", "vision",
             "dev", "media", "integrations", "tasks", "services", "app"},
    "tasks": {"ui", "brain", "chat", "agents", "tools", "memory", "voice", "vision", "dev",
              "media", "integrations", "services", "app"},
}  # fmt: skip

# The only module allowed to create processes (docs/14 §8).
SUBPROCESS_ALLOWED = {
    SRC / "core" / "procs.py",
    # The UAC helper is its own short-lived program (ADR-011), not part of the running app.
    SRC / "security" / "elevation" / "helper" / "__main__.py",
}


def _py_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _imports(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("path", _py_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_layer_rules(path: Path) -> None:
    rel = path.relative_to(SRC)
    if len(rel.parts) < 2 or rel.parts[0] not in FORBIDDEN:
        return
    forbidden = FORBIDDEN[rel.parts[0]]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for name in _imports(tree):
        parts = name.split(".")
        if parts[0] == "jarvis" and len(parts) > 1:
            assert parts[1] not in forbidden, f"{rel} imports {name} (forbidden by docs/08 §2)"


@pytest.mark.parametrize("path", _py_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_no_shell_and_no_stray_processes(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "shell":
            assert not (isinstance(node.value, ast.Constant) and node.value.value is True), (
                f"shell=True in {path.name}"
            )
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            call = f"{node.value.id}.{node.attr}"
            assert call not in {"os.system", "os.popen", "os.startfile"}, f"{call} in {path.name}"
    if path not in SUBPROCESS_ALLOWED:
        names = _imports(tree)
        assert "subprocess" not in names, f"{path.name} imports subprocess; use core.procs"
        assert not any(
            isinstance(n, ast.Attribute)
            and n.attr in {"create_subprocess_exec", "create_subprocess_shell"}
            for n in ast.walk(tree)
        ), f"{path.name} creates processes directly; use core.procs"


@pytest.mark.parametrize("path", _py_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_single_event_loop(path: Path) -> None:
    """Only the runtime creates an event loop; no asyncio.run() in application code."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "asyncio"
            and node.attr in {"run", "new_event_loop"}
        ):
            assert path == SRC / "core" / "runtime.py", f"asyncio.{node.attr} in {path.name}"


# UI talks to services only through ui.bridge (docs/08 §2). Only the composition root
# (ui/application.py) and the bridge may import runtime/persistence/process modules.
UI_FORBIDDEN = {"jarvis.data", "jarvis.core.runtime", "jarvis.core.procs", "jarvis.tasks.manager"}
UI_ALLOWED_FILES = {"application.py", "bridge.py"}
SERVICE_PACKAGES = ("core", "data", "tasks", "contracts")
SERVICE_FILES = ("services.py", "diagnostics.py", "selftest.py", "app.py")


@pytest.mark.parametrize(
    "path", sorted((SRC / "ui").rglob("*.py")), ids=lambda p: str(p.relative_to(SRC))
)
def test_ui_uses_bridge_not_internals(path: Path) -> None:
    if path.name in UI_ALLOWED_FILES:
        return
    for name in _imports(ast.parse(path.read_text(encoding="utf-8"))):
        assert not any(name == f or name.startswith(f + ".") for f in UI_FORBIDDEN), (
            f"{path.relative_to(SRC)} imports {name}; go through ui.bridge"
        )


@pytest.mark.parametrize("path", _py_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_services_never_import_ui(path: Path) -> None:
    rel = path.relative_to(SRC)
    in_service_pkg = len(rel.parts) > 1 and rel.parts[0] in SERVICE_PACKAGES
    is_service_file = len(rel.parts) == 1 and rel.name in SERVICE_FILES and rel.name != "app.py"
    if not (in_service_pkg or is_service_file):
        return
    for name in _imports(ast.parse(path.read_text(encoding="utf-8"))):
        assert not name.startswith("jarvis.ui") and not name.startswith("PySide6"), (
            f"{rel} imports {name}: services must not depend on the UI"
        )


RESERVED_LOG_KEYS = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename", "module",
    "exc_info", "exc_text", "stack_info", "lineno", "funcName", "created", "msecs",
    "relativeCreated", "thread", "threadName", "processName", "process", "message",
    "asctime", "taskName",
}  # fmt: skip


@pytest.mark.parametrize("path", _py_files(), ids=lambda p: str(p.relative_to(SRC)))
def test_log_extra_keys_are_not_reserved(path: Path) -> None:
    """logging raises KeyError at runtime if ``extra`` reuses a LogRecord attribute."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.keyword)
            and node.arg == "extra"
            and isinstance(node.value, ast.Dict)
        ):
            for key in node.value.keys:
                if isinstance(key, ast.Constant):
                    assert key.value not in RESERVED_LOG_KEYS, (
                        f"{path.name}: extra key {key.value!r} is reserved by logging"
                    )
