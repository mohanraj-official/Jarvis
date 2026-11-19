"""Load and validate config/permission_policy.toml (docs/12 §2).

If the file is missing or invalid, JARVIS starts in **safe mode**: a built-in policy that allows
only level-1 (read-only) tools inside authorised locations, with a banner explaining why.
"""

from __future__ import annotations

import fnmatch
import hashlib
import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from jarvis.contracts.policy import PolicyFile, ToolRule

log = logging.getLogger(__name__)

SAFE_MODE_POLICY = PolicyFile(
    version=1,
    max_level_trusted=1,
    max_level_untrusted=1,
    approval_timeout_s=300,
    tools={
        "fs.list": ToolRule(default="allow"),
        "fs.stat": ToolRule(default="allow"),
        "fs.read_text": ToolRule(default="allow"),
        "sys.info": ToolRule(default="allow"),
    },
    sensitive_paths=[
        "C:\\Windows",
        "C:\\Program Files*",
        "C:\\ProgramData",
        "%APPDATA%",
        "%LOCALAPPDATA%",
        "%USERPROFILE%\\.ssh",
        "{jarvis_data}",
        "{jarvis_logs}",
    ],
    sensitive_names=["*.kdbx", "*.pem", "*.key", ".env", ".env.*", "id_rsa*", "id_ed25519*"],
)


@dataclass(frozen=True)
class LoadedPolicy:
    policy: PolicyFile
    path: Path
    checksum: str  # sha256 of the file bytes ("" when the file could not be read)
    safe_mode: bool
    error: str | None = None  # why safe mode is active

    def rule_for(self, tool: str) -> tuple[str, ToolRule] | None:
        """Most specific matching pattern: exact name first, then the longest glob."""
        rules = self.policy.tools
        if tool in rules:
            return tool, rules[tool]
        matches = [p for p in rules if fnmatch.fnmatchcase(tool, p)]
        if not matches:
            return None
        best = max(matches, key=lambda p: (len(p.rstrip("*")), len(p)))
        return best, rules[best]


def load_policy(path: Path) -> LoadedPolicy:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        log.error("permission policy unreadable, starting in safe mode: %s", exc)
        return LoadedPolicy(
            SAFE_MODE_POLICY,
            path,
            "",
            True,
            f"The policy file could not be read ({exc.strerror or exc}).",
        )
    checksum = hashlib.sha256(raw).hexdigest()
    try:
        data = tomllib.loads(raw.decode("utf-8"))
        policy = PolicyFile.model_validate(data)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, ValidationError) as exc:
        first = str(exc).splitlines()[0][:200]
        log.error("permission policy invalid, starting in safe mode: %s", first)
        return LoadedPolicy(
            SAFE_MODE_POLICY, path, checksum, True, f"The policy file is invalid: {first}"
        )
    if policy.max_level_untrusted > policy.max_level_trusted:
        return LoadedPolicy(
            SAFE_MODE_POLICY,
            path,
            checksum,
            True,
            "The policy file allows untrusted content a higher level than the user.",
        )
    return LoadedPolicy(policy, path, checksum, False)
