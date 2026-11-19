"""ProcessSupervisor and ExternalsRegistry with real child processes."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.externals import ExternalSpec, ExternalsRegistry
from jarvis.core.procs import ProcessSupervisor

pytestmark = pytest.mark.integration
PY = sys.executable


async def test_run_captures_output_and_exit_code() -> None:
    sup = ProcessSupervisor()
    res = await sup.run(
        [PY, "-c", "import sys; print('hello'); print('err', file=sys.stderr); sys.exit(3)"]
    )
    assert res.returncode == 3 and not res.ok
    assert res.stdout == "hello" and res.stderr == "err"


async def test_arguments_are_not_interpreted_by_a_shell(tmp_path: Path) -> None:
    sup = ProcessSupervisor()
    marker = tmp_path / "pwned.txt"
    evil = f'x & echo hacked > "{marker}" | calc ; $(whoami)'
    res = await sup.run([PY, "-c", "import sys; print(sys.argv[1])", evil])
    assert res.stdout == evil
    assert not marker.exists()


async def test_output_is_capped() -> None:
    sup = ProcessSupervisor()
    res = await sup.run([PY, "-c", "for i in range(5000): print('x'*50)"], max_output_bytes=10_000)
    assert res.stdout_truncated
    assert len(res.stdout) <= 10_100


async def test_missing_executable_is_unavailable() -> None:
    sup = ProcessSupervisor()
    with pytest.raises(JarvisError) as err:
        await sup.run(["definitely-not-a-real-program-xyz"])
    assert err.value.code is ErrorCode.UNAVAILABLE


@pytest.mark.parametrize("argv", ["python -c print(1)", [], [PY, None]])
async def test_invalid_argv_rejected(argv) -> None:
    with pytest.raises(JarvisError) as err:
        await ProcessSupervisor().run(argv)
    assert err.value.code is ErrorCode.VALIDATION


GRANDCHILD = (
    "import subprocess, sys, time;"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
    "print(p.pid, flush=True); time.sleep(60)"
)


async def test_timeout_kills_whole_tree() -> None:
    sup = ProcessSupervisor()
    pids: list[int] = []
    t0 = time.monotonic()
    with pytest.raises(JarvisError) as err:
        await sup.run(
            [PY, "-c", GRANDCHILD],
            timeout=1.5,
            on_line=lambda _s, line: pids.append(int(line)) if line.isdigit() else None,
        )
    assert err.value.code is ErrorCode.TIMEOUT
    assert time.monotonic() - t0 < 6
    assert pids
    await asyncio.sleep(0.3)
    assert not psutil.pid_exists(pids[0])


async def test_cancellation_kills_whole_tree() -> None:
    sup = ProcessSupervisor()
    pids: list[int] = []
    task = asyncio.create_task(
        sup.run(
            [PY, "-c", GRANDCHILD],
            timeout=60,
            on_line=lambda _s, line: pids.append(int(line)) if line.isdigit() else None,
        )
    )
    for _ in range(200):
        if pids:
            break
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.3)
    assert pids and not psutil.pid_exists(pids[0])


async def test_priority_is_below_normal() -> None:
    sup = ProcessSupervisor()
    res = await sup.run(
        [PY, "-c", "import psutil, os; print(int(psutil.Process(os.getpid()).nice()))"]
    )
    assert int(res.stdout.strip().splitlines()[-1]) == psutil.BELOW_NORMAL_PRIORITY_CLASS


async def test_service_lifecycle() -> None:
    sup = ProcessSupervisor()
    lines: list[str] = []
    svc = await sup.start_service(
        "echo",
        [PY, "-u", "-c", "import time; print('up'); time.sleep(60)"],
        on_line=lambda _s, line: lines.append(line),
    )
    for _ in range(100):
        if lines:
            break
        await asyncio.sleep(0.05)
    assert lines == ["up"] and svc.running
    with pytest.raises(JarvisError):
        await sup.start_service("echo", [PY, "-c", "pass"])
    pid = svc.pid
    await sup.shutdown()
    await asyncio.sleep(0.2)
    assert not psutil.pid_exists(pid)


def test_job_object_kills_children_when_parent_dies(tmp_path: Path) -> None:
    """A JARVIS-like parent is hard-killed; the Job Object must take its child down."""
    script = tmp_path / "parent.py"
    script.write_text(
        "import asyncio, sys\n"
        "from jarvis.core.procs import ProcessSupervisor\n"
        "async def main():\n"
        "    sup = ProcessSupervisor()\n"
        "    argv = [sys.executable, '-c', 'import time; time.sleep(60)']\n"
        "    svc = await sup.start_service('sleeper', argv)\n"
        "    print(svc.pid, sup.job_enabled, flush=True)\n"
        "    await asyncio.sleep(60)\n"
        "asyncio.run(main())\n"
    )
    parent = subprocess.Popen(
        [PY, str(script)], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONUTF8": "1"}
    )
    try:
        line = parent.stdout.readline().split()
        child_pid, job_enabled = int(line[0]), line[1] == "True"
        assert job_enabled
        assert psutil.pid_exists(child_pid)
        # Kill only the Python interpreter that owns the job handle (not its tree).
        owners = [parent.pid, *[c.pid for c in psutil.Process(parent.pid).children()]]
        for pid in owners:
            if pid != child_pid and psutil.pid_exists(pid):
                psutil.Process(pid).kill()
        deadline = time.monotonic() + 5
        while psutil.pid_exists(child_pid) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not psutil.pid_exists(child_pid), (
            "child survived its parent: job object not effective"
        )
    finally:
        parent.kill()


async def test_externals_detection_and_parsing(tmp_path: Path) -> None:
    specs = {
        "fakepy": ExternalSpec("fakepy", PY, ("--version",), r"Python (\S+)"),
        "missing": ExternalSpec("missing", "no-such-tool-xyz", ("--version",), r"(\S+)"),
    }
    reg = ExternalsRegistry(ProcessSupervisor(), specs=specs)
    info = await reg.detect("fakepy")
    assert info.found and info.version and info.version.startswith("3.13")
    missing = await reg.detect("missing")
    assert not missing.found and missing.error
    assert (await reg.detect("fakepy")) is info  # cached


async def test_external_override_path_must_exist(tmp_path: Path) -> None:
    reg = ExternalsRegistry(ProcessSupervisor(), overrides={"git": str(tmp_path / "nope.exe")})
    info = await reg.detect("git")
    assert not info.found


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="git not installed")
async def test_git_is_detected_on_this_machine() -> None:
    info = await ExternalsRegistry(ProcessSupervisor()).detect("git")
    assert info.found and info.version
