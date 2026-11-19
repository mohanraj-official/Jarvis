"""GitHub REST access (FR-DEV-007, optional). The personal access token is entered by the user
on the Code page and stored in Windows Credential Manager (``SecretStore``); it is never shown
to the model, logged or put in a prompt. Without a token every call explains how to add one.
"""

from __future__ import annotations

import contextlib
import re
from typing import Any

import httpx

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.security.secrets import SecretStore

API = "https://api.github.com"
TOKEN_NAME = "github_token"  # noqa: S105 — the key name, not a secret
REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class GitHub:
    def __init__(
        self, secrets: SecretStore, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.secrets = secrets
        self._transport = transport

    async def configured(self) -> bool:
        return await self.secrets.has(TOKEN_NAME)

    async def set_token(self, token: str) -> str:
        token = token.strip()
        if not re.match(
            r"^(gh[pousr]_[A-Za-z0-9_]{20,255}|github_pat_[A-Za-z0-9_]{20,255})$", token
        ):
            raise JarvisError.of(ErrorCode.VALIDATION, "That does not look like a GitHub token.")
        await self.secrets.set(TOKEN_NAME, token)
        try:
            user = await self.user()
        except JarvisError:
            await self.secrets.delete(TOKEN_NAME)
            raise
        return user

    async def clear_token(self) -> None:
        await self.secrets.delete(TOKEN_NAME)

    async def _request(self, method: str, path: str, json: dict | None = None) -> Any:
        token = await self.secrets.get(TOKEN_NAME)
        if not token:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, "GitHub is not connected.",
                hint="Add a personal access token on the Code page (stored in Windows Credential Manager).",
            )  # fmt: skip
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "JARVIS-local-assistant"}  # fmt: skip
        try:
            async with httpx.AsyncClient(base_url=API, timeout=30, transport=self._transport) as c:
                r = await c.request(method, path, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, f"GitHub could not be reached ({type(exc).__name__})."
            ) from None
        if r.status_code == 401:
            raise JarvisError.of(
                ErrorCode.PERMISSION_DENIED, "GitHub rejected the token (expired or revoked)."
            )
        if r.status_code == 403:
            raise JarvisError.of(ErrorCode.PERMISSION_DENIED, "The token is not allowed to do this.",
                                 hint="Give the token the needed permissions (contents, issues, pull requests).")  # fmt: skip
        if r.status_code >= 400:
            msg = ""
            with contextlib.suppress(ValueError):
                msg = r.json().get("message", "")
            raise JarvisError.of(
                ErrorCode.EXTERNAL, f"GitHub answered {r.status_code}: {msg}"[:300]
            )
        return r.json() if r.content else {}

    async def user(self) -> str:
        return (await self._request("GET", "/user"))["login"]

    async def create_repo(self, name: str, private: bool = True, description: str = "") -> dict:
        if not NAME.match(name):
            raise JarvisError.of(ErrorCode.VALIDATION, "Invalid repository name.")
        r = await self._request("POST", "/user/repos",
                                {"name": name, "private": private, "description": description[:300]})  # fmt: skip
        return {"full_name": r["full_name"], "url": r["html_url"], "clone_url": r["clone_url"],
                "private": r["private"]}  # fmt: skip

    async def create_issue(self, repo: str, title: str, body: str = "") -> dict:
        if not REPO.match(repo):
            raise JarvisError.of(ErrorCode.VALIDATION, "Repository must look like owner/name.")
        r = await self._request(
            "POST", f"/repos/{repo}/issues", {"title": title[:250], "body": body[:20000]}
        )
        return {"number": r["number"], "url": r["html_url"]}

    async def create_pr(self, repo: str, head: str, base: str, title: str, body: str = "") -> dict:
        if (
            not REPO.match(repo)
            or not NAME.match(head.replace("/", "-"))
            or not NAME.match(base.replace("/", "-"))
        ):
            raise JarvisError.of(ErrorCode.VALIDATION, "Invalid repository or branch name.")
        r = await self._request("POST", f"/repos/{repo}/pulls",
                                {"title": title[:250], "head": head, "base": base, "body": body[:20000]})  # fmt: skip
        return {"number": r["number"], "url": r["html_url"]}
