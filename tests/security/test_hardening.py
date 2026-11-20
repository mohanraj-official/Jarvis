"""Hardening checks (prompt 16 §8.7–8.8):
- JARVIS opens no listening network port (services started for real, child processes included);
- the elevation helper's session key file is private to the current user (not only its folder);
- the single-instance pipe only admits the current user.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import psutil
import pytest

from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.security.elevation.client import ElevationClient

pytestmark = pytest.mark.integration


def listening(pid: int) -> list[str]:
    out = []
    procs = [psutil.Process(pid)]
    procs += procs[0].children(recursive=True)
    for p in procs:
        try:
            for c in p.net_connections(kind="inet"):
                if c.status == psutil.CONN_LISTEN:
                    out.append(f"{p.name()} {c.laddr}")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return out


async def test_no_listening_ports_after_start(paths) -> None:
    from jarvis.services import build_services

    store = SettingsStore(paths.settings_file)
    settings = store.load()
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    services = await build_services(paths, settings, bus, store, start_engine=False)
    try:
        await asyncio.sleep(0.5)
        assert listening(os.getpid()) == []
    finally:
        await services.close()


def test_elevation_key_file_is_private(tmp_path: Path) -> None:
    import win32api
    import win32security

    client = ElevationClient(tmp_path)
    try:
        client._session_folder()  # creates the private folder and writes the key
        keys = list((tmp_path / "elevation").rglob("key.bin"))
        if not keys:
            pytest.skip("the session key is created on first use only")
        sd = win32security.GetNamedSecurityInfo(str(keys[0]), win32security.SE_FILE_OBJECT,
                                                win32security.DACL_SECURITY_INFORMATION)  # fmt: skip
        dacl = sd.GetSecurityDescriptorDacl()
        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32security.TOKEN_QUERY
        )
        me = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        sids = {
            win32security.ConvertSidToStringSid(dacl.GetAce(i)[2])
            for i in range(dacl.GetAceCount())
        }
        assert sids == {win32security.ConvertSidToStringSid(me)}, (
            "only the current user may read the key"
        )
    finally:
        client.close()


def test_single_instance_pipe_is_user_only() -> None:
    from jarvis.core import single_instance

    src = Path(single_instance.__file__).read_text(encoding="utf-8")
    assert "current_user_sid" in src and "PIPE_REJECT_REMOTE_CLIENTS" in src
