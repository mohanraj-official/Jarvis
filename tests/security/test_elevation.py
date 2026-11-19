"""Elevated helper (ADR-011, prompt 06 §10): protocol, the real helper process run NON-elevated
in dry-run mode, the client, the private folder ACL, and executor behaviour for level 3."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.security.elevation.client import ElevationClient
from jarvis.security.elevation.protocol import (
    ProtocolError,
    make_request,
    sign_result,
    verify_request,
    verify_result,
)

pytestmark = pytest.mark.unit
KEY = b"k" * 32


def test_valid_request_verifies() -> None:
    req = make_request(KEY, "winget_install", {"package_id": "7zip.7zip"})
    verify_request(KEY, req, set())


@pytest.mark.parametrize(
    "mutate,reason",
    [
        (lambda r: r.update(op="winget_uninstall"), "bad signature"),
        (lambda r: r["args"].update(package_id="evil.pkg"), "bad signature"),
        (lambda r: r.update(sig="0" * 64), "bad signature"),
        (lambda r: r.update(extra=1), "malformed"),
        (lambda r: r.pop("nonce"), "malformed"),
    ],
)
def test_tampered_requests_are_rejected(mutate, reason) -> None:
    req = make_request(KEY, "winget_install", {"package_id": "7zip.7zip"})
    mutate(req)
    with pytest.raises(ProtocolError, match=reason):
        verify_request(KEY, req, set())


def test_wrong_key_stale_and_replayed_requests_are_rejected() -> None:
    req = make_request(KEY, "winget_install", {"package_id": "7zip.7zip"})
    with pytest.raises(ProtocolError, match="signature"):
        verify_request(b"x" * 32, req, set())
    old = make_request(KEY, "winget_install", {"package_id": "7zip.7zip"}, now=time.time() - 300)
    with pytest.raises(ProtocolError, match="too old"):
        verify_request(KEY, old, set())
    future = make_request(KEY, "winget_install", {"package_id": "7zip.7zip"}, now=time.time() + 600)
    with pytest.raises(ProtocolError, match="too old"):
        verify_request(KEY, future, set())
    with pytest.raises(ProtocolError, match="already used"):
        verify_request(KEY, req, {req["nonce"]})


@pytest.mark.parametrize(
    "op,args",
    [
        ("run_command", {"cmd": "whoami"}),
        ("winget_install", {"package_id": "7zip.7zip & calc"}),
        ("winget_install", {"package_id": "--override"}),
        ("winget_install", {"package_id": "a"}),
        ("winget_install", {"package_id": "7zip.7zip", "version": "1"}),
        ("service_control", {"name": "WinDefend", "action": "stop"}),
        ("service_control", {"name": "Spooler", "action": "delete"}),
    ],
)
def test_unknown_ops_and_invalid_args_are_refused(op, args) -> None:
    with pytest.raises(ProtocolError):
        make_request(KEY, op, args)
    # also when an attacker signs it correctly with a stolen key: the helper still refuses
    body = {"op": op, "args": args, "nonce": "n" * 32, "issued_at": time.time()}
    from jarvis.security.elevation.protocol import sign

    with pytest.raises(ProtocolError):
        verify_request(KEY, {**body, "sig": sign(KEY, body)}, set())


def test_results_must_be_signed_for_this_request() -> None:
    signed = sign_result(KEY, "abc", {"ok": True, "exit_code": 0})
    assert verify_result(KEY, "abc", signed)["ok"] is True
    with pytest.raises(ProtocolError):
        verify_result(KEY, "other", signed)
    forged = {**signed, "result": {"ok": True, "exit_code": 0, "output": "installed!"}}
    with pytest.raises(ProtocolError):
        verify_result(KEY, "abc", forged)


def _helper(folder: Path) -> int:
    env = {**os.environ, "JARVIS_ELEVATION_DRY_RUN": "1"}
    return subprocess.run([sys.executable, "-m", "jarvis.security.elevation.helper", str(folder)],
                          env=env, timeout=60, check=False).returncode  # fmt: skip


@pytest.mark.integration
def test_real_helper_process_verifies_and_rejects_replay(tmp_path: Path) -> None:
    (tmp_path / "key.bin").write_bytes(KEY)
    req = make_request(KEY, "winget_install", {"package_id": "7zip.7zip"})
    (tmp_path / "request.json").write_text(json.dumps(req), encoding="utf-8")
    assert _helper(tmp_path) == 0
    res = verify_result(
        KEY, req["nonce"], json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    )
    assert res["dry_run"] and res["would_run"][1:3] == ["install", "--id"]
    assert res["would_run"][0].lower().endswith("windowsapps\\winget.exe")  # absolute, not PATH
    assert "--accept-package-agreements" in res["would_run"]
    assert _helper(tmp_path) == 1  # same request again: replay
    replay = verify_result(
        KEY, req["nonce"], json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    )
    assert "already used" in replay["rejected"]
    tampered = {
        **make_request(KEY, "winget_install", {"package_id": "7zip.7zip"}),
        "op": "winget_uninstall",
    }
    (tmp_path / "request.json").write_text(json.dumps(tampered), encoding="utf-8")
    assert _helper(tmp_path) == 1
    out = verify_result(
        KEY, tampered["nonce"], json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    )
    assert out["rejected"] == "bad signature"


@pytest.mark.integration
async def test_client_with_dry_run_launcher_and_private_folder(tmp_path: Path) -> None:
    client = ElevationClient(tmp_path, launcher=_helper)
    res = await client.perform("service_control", {"name": "Spooler", "action": "restart"})
    assert res["dry_run"] and res["would_run"] == ["service", "Spooler", "restart"]
    with pytest.raises(JarvisError) as err:
        await client.perform("winget_install", {"package_id": "bad id!"})
    assert err.value.code is ErrorCode.VALIDATION
    folder = next((tmp_path / "elevation").iterdir())
    import win32security

    sd = win32security.GetNamedSecurityInfo(str(folder), win32security.SE_FILE_OBJECT,
                                            win32security.DACL_SECURITY_INFORMATION)  # fmt: skip
    dacl = sd.GetSecurityDescriptorDacl()
    assert dacl.GetAceCount() == 1  # only the current user, nothing inherited
    client.close()
    assert not folder.exists()


@pytest.mark.integration
async def test_forged_result_is_not_trusted(tmp_path: Path) -> None:
    def fake_helper(folder: Path) -> int:
        (folder / "result.json").write_text(
            json.dumps({"nonce": "x", "result": {"ok": True}, "sig": "0" * 64})
        )
        return 0

    with pytest.raises(JarvisError) as err:
        await ElevationClient(tmp_path, launcher=fake_helper).perform(
            "winget_install", {"package_id": "7zip.7zip"}
        )
    assert err.value.code is ErrorCode.EXTERNAL and "no valid result" in err.value.info.message
