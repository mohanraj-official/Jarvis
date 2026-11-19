"""OllamaRuntime against a stand-in `ollama` executable (a real child process serving
/api/version on a free loopback port). Verifies managed start/stop, the environment it
passes, never stopping an external server, and failure handling."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

import psutil
import pytest

from jarvis.brain.providers.ollama import OllamaProvider
from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.config import ModelSettings
from jarvis.core.externals import ExternalSpec, ExternalsRegistry
from jarvis.core.procs import ProcessSupervisor
from jarvis.integrations.ollama_runtime import OllamaRuntime

pytestmark = pytest.mark.integration

SERVER = r"""
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
if "--version" in sys.argv:
    print("ollama version is 9.9.9"); sys.exit(0)
if os.environ.get("FAKE_OLLAMA_CRASH"):
    sys.exit(3)
with open(os.environ["FAKE_OLLAMA_ENV_OUT"], "w") as fh:
    json.dump({k: v for k, v in os.environ.items() if k.startswith("OLLAMA_")}, fh)
host, port = os.environ["OLLAMA_HOST"].split(":")
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"version": "9.9.9"}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer((host, int(port)), H).serve_forever()
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_ollama(tmp_path: Path, monkeypatch) -> dict:
    script = tmp_path / "fake_ollama.py"
    script.write_text(SERVER, encoding="utf-8")
    cmd = tmp_path / "ollama.cmd"
    cmd.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
    env_out = tmp_path / "env.json"
    monkeypatch.setenv("FAKE_OLLAMA_ENV_OUT", str(env_out))
    port = free_port()
    return {"cmd": cmd, "env_out": env_out, "port": port, "url": f"http://127.0.0.1:{port}"}


def make_runtime(fake: dict, tmp_path: Path, **settings) -> tuple[OllamaRuntime, ProcessSupervisor]:
    procs = ProcessSupervisor()
    specs = {
        "ollama": ExternalSpec("ollama", str(fake["cmd"]), ("--version",), r"version(?: is)? (\S+)")
    }
    externals = ExternalsRegistry(procs, specs=specs)
    ms = ModelSettings(provider_url=fake["url"], models_dir=str(tmp_path / "models"), **settings)
    return OllamaRuntime(OllamaProvider(fake["url"]), procs, externals, ms, tmp_path), procs


async def test_managed_start_passes_private_settings_and_stops(fake_ollama, tmp_path) -> None:
    rt, procs = make_runtime(fake_ollama, tmp_path, igpu=True)
    assert (await rt.status()).status == "stopped"
    health = await rt.start()
    assert health.status == "running" and health.managed and health.version == "9.9.9"
    env = json.loads(fake_ollama["env_out"].read_text())
    assert env["OLLAMA_HOST"] == f"127.0.0.1:{fake_ollama['port']}"
    assert env["OLLAMA_MODELS"] == str(tmp_path / "models")
    assert env["OLLAMA_NO_CLOUD"] == "1" and env["OLLAMA_MAX_LOADED_MODELS"] == "1"
    assert env["OLLAMA_IGPU_ENABLE"] == "1" and env["OLLAMA_KEEP_ALIVE"] == "10m"
    pid = rt._managed.pid
    assert (await rt.start()).status == "running"  # idempotent: no second server
    await rt.stop()
    assert not psutil.pid_exists(pid)
    assert (await rt.status()).status == "stopped"
    await procs.shutdown()


async def test_external_server_is_used_and_never_stopped(fake_ollama, tmp_path) -> None:
    # Someone else (e.g. the Ollama tray app) runs the server.
    outside = ProcessSupervisor()
    svc = await outside.start_service(
        "external", [str(fake_ollama["cmd"]), "serve"],
        env_overrides={"OLLAMA_HOST": f"127.0.0.1:{fake_ollama['port']}"},
    )  # fmt: skip
    rt, procs = make_runtime(fake_ollama, tmp_path)
    try:
        for _ in range(100):
            if (await rt.status()).status == "running":
                break
            import asyncio

            await asyncio.sleep(0.1)
        health = await rt.start()
        assert health.status == "running" and health.managed is False
        await rt.stop()
        assert svc.running, "JARVIS must not stop a server it did not start"
    finally:
        await outside.shutdown()
        await procs.shutdown()


async def test_not_installed_and_auto_start_disabled(fake_ollama, tmp_path) -> None:
    rt, procs = make_runtime(fake_ollama, tmp_path, manage_ollama=False)
    with pytest.raises(JarvisError) as err:
        await rt.start()
    assert err.value.code is ErrorCode.UNAVAILABLE and "automatic start" in err.value.info.message

    missing = dict(fake_ollama, cmd=tmp_path / "nope" / "ollama.cmd")
    rt2, procs2 = make_runtime(missing, tmp_path)
    status = await rt2.status()
    assert status.status == "not_installed" and "winget" in status.detail
    with pytest.raises(JarvisError):
        await rt2.start()
    await procs.shutdown()
    await procs2.shutdown()


async def test_server_that_dies_on_start_is_reported(fake_ollama, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FAKE_OLLAMA_CRASH", "1")
    rt, procs = make_runtime(fake_ollama, tmp_path)
    with pytest.raises(JarvisError) as err:
        await rt.start()
    assert err.value.code is ErrorCode.EXTERNAL
    assert not rt.managed
    await procs.shutdown()
