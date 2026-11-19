"""SecretStore (with an in-memory keyring backend) and output truncation."""

from __future__ import annotations

import logging

import keyring.backend
import pytest

from jarvis.contracts.errors import JarvisError
from jarvis.security.secrets import SecretStore
from jarvis.tools.limits import json_size, truncate_output

pytestmark = pytest.mark.unit
SECRET = "ghp_supersecretvalue1234567890"


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        super().__init__()
        self.data: dict[tuple[str, str], str] = {}

    def set_password(self, service, username, password):
        self.data[(service, username)] = password

    def get_password(self, service, username):
        return self.data.get((service, username))

    def delete_password(self, service, username):
        self.data.pop((service, username), None)


async def test_secret_round_trip_is_namespaced_and_never_logged(caplog) -> None:
    backend = MemoryKeyring()
    store = SecretStore(backend)
    caplog.set_level(logging.DEBUG)
    await store.set("github.token", SECRET)
    assert backend.data == {("jarvis:github.token", "jarvis"): SECRET}
    assert await store.get("github.token") == SECRET
    assert await store.has("github.token")
    await store.delete("github.token")
    assert await store.get("github.token") is None
    assert "supersecret" not in caplog.text


@pytest.mark.parametrize("name", ["", "UPPER", "a", "x:y", "../other", "a b", "jarvis:x"])
async def test_secret_names_are_validated(name: str) -> None:
    with pytest.raises(JarvisError):
        await SecretStore(MemoryKeyring()).set(name, "v")


async def test_empty_secret_refused() -> None:
    with pytest.raises(JarvisError):
        await SecretStore(MemoryKeyring()).set("ok.name", "")


def test_truncate_output_shrinks_longest_strings_and_lists() -> None:
    data = {"path": "C:\\x", "text": "a" * 10_000, "entries": [{"n": i} for i in range(500)]}
    out, cut = truncate_output(data, 2000)
    assert cut and json_size(out) <= 2000 and out["path"] == "C:\\x"
    small, cut2 = truncate_output({"a": 1}, 2000)
    assert not cut2 and small == {"a": 1}
