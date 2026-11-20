"""Secrets in Windows Credential Manager via ``keyring`` (FR-SEC-013, NFR-SEC-005).

Stored as service ``jarvis:<name>``. Values are never logged, never put in the database, the
settings file or a prompt; callers get them only when they need to use them. Names are limited
to a safe character set so a name can never smuggle a different service.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # keyring loads on first use: ~0.13 s of start-up (Phase 18)
    import keyring

from jarvis.contracts.errors import ErrorCode, JarvisError

log = logging.getLogger(__name__)
NAME = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
USERNAME = "jarvis"


def _service(name: str) -> str:
    if not NAME.match(name):
        raise JarvisError.of(
            ErrorCode.VALIDATION, "Secret names use lowercase letters, digits, '.', '_' or '-'."
        )
    return f"jarvis:{name}"


class SecretStore:
    def __init__(self, backend: keyring.backend.KeyringBackend | None = None) -> None:
        self._given = backend

    @property
    def _backend(self) -> keyring.backend.KeyringBackend:
        if self._given is None:
            import keyring

            self._given = keyring.get_keyring()
        return self._given

    @property
    def backend_name(self) -> str:
        return type(self._backend).__name__

    def _call(self, fn, *args):
        from keyring.errors import KeyringError, PasswordDeleteError

        try:
            return fn(*args)
        except PasswordDeleteError:
            return None
        except KeyringError as exc:
            # The message never contains the secret value; it can contain the service name.
            log.warning("credential store error", extra={"error": type(exc).__name__})
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE,
                "Windows Credential Manager is not available.",
                hint="Check that you are signed in to Windows normally.",
            ) from exc

    async def set(self, name: str, value: str) -> None:
        if not value:
            raise JarvisError.of(ErrorCode.VALIDATION, "A secret cannot be empty.")
        await asyncio.to_thread(
            self._call, self._backend.set_password, _service(name), USERNAME, value
        )
        log.info("secret stored", extra={"secret": name})

    async def get(self, name: str) -> str | None:
        return await asyncio.to_thread(
            self._call, self._backend.get_password, _service(name), USERNAME
        )

    async def has(self, name: str) -> bool:
        return await self.get(name) is not None

    async def delete(self, name: str) -> None:
        await asyncio.to_thread(self._call, self._backend.delete_password, _service(name), USERNAME)
        log.info("secret deleted", extra={"secret": name})
