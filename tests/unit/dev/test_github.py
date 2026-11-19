"""GitHub client (FR-DEV-007) against a mock server: the token stays in the secret store, is sent
only as the Authorization header to api.github.com, and errors are explained."""

from __future__ import annotations

import json

import httpx
import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.dev.github import TOKEN_NAME, GitHub

pytestmark = pytest.mark.unit
TOKEN = "ghp_" + "a" * 36


class MemSecrets:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def set(self, name, value):
        self.data[name] = value

    async def get(self, name):
        return self.data.get(name)

    async def has(self, name):
        return name in self.data

    async def delete(self, name):
        self.data.pop(name, None)


def server(seen: list):
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        assert req.url.host == "api.github.com"
        if req.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if req.url.path == "/user":
            return httpx.Response(200, json={"login": "mohan"})
        if req.url.path == "/user/repos":
            body = json.loads(req.content)
            return httpx.Response(201, json={"full_name": f"mohan/{body['name']}", "html_url": "https://github.com/x",
                                             "clone_url": "https://github.com/x.git", "private": body["private"]})  # fmt: skip
        if req.url.path.endswith("/issues"):
            return httpx.Response(
                201, json={"number": 7, "html_url": "https://github.com/x/issues/7"}
            )
        if req.url.path.endswith("/pulls"):
            return httpx.Response(422, json={"message": "No commits between main and main"})
        return httpx.Response(404, json={"message": "Not Found"})

    return httpx.MockTransport(handler)


async def test_not_connected_explains() -> None:
    gh = GitHub(MemSecrets(), server([]))
    assert not await gh.configured()
    with pytest.raises(JarvisError) as ei:
        await gh.create_issue("mohan/repo", "Bug")
    assert ei.value.info.code == ErrorCode.UNAVAILABLE and "token" in (ei.value.info.hint or "")


async def test_token_round_trip_and_calls() -> None:
    seen: list = []
    secrets = MemSecrets()
    gh = GitHub(secrets, server(seen))
    with pytest.raises(JarvisError):
        await gh.set_token("not-a-token")
    assert await gh.set_token(TOKEN) == "mohan" and secrets.data[TOKEN_NAME] == TOKEN
    repo = await gh.create_repo("notes-api")
    assert repo == {"full_name": "mohan/notes-api", "url": "https://github.com/x",
                    "clone_url": "https://github.com/x.git", "private": True}  # fmt: skip
    assert (await gh.create_issue("mohan/notes-api", "Bug", "details"))["number"] == 7
    with pytest.raises(JarvisError) as ei:
        await gh.create_pr("mohan/notes-api", "main", "main", "PR")
    assert "No commits" in ei.value.info.message
    for bad in ("../etc", "a/b/c", "x"):
        with pytest.raises(JarvisError):
            await gh.create_issue(bad, "t")
    assert all(TOKEN not in str(r.url) for r in seen)  # token only in the header


async def test_rejected_token_is_not_kept() -> None:
    secrets = MemSecrets()
    gh = GitHub(secrets, server([]))
    with pytest.raises(JarvisError) as ei:
        await gh.set_token("ghp_" + "b" * 36)
    assert ei.value.info.code == ErrorCode.PERMISSION_DENIED and TOKEN_NAME not in secrets.data
