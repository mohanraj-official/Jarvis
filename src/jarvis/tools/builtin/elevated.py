"""Level-3 tools (FR-SYS-011): winget install/uninstall by exact package ID, and start/stop of
an allowlisted Windows service, each through the UAC helper (ElevationClient).

Always asked, never remembered (policy + PermissionManager). The approval preview shows the
package as winget describes it (``winget show``, run normally, not elevated) and states that
approving accepts the package's licence and the winget source terms, because the helper
installs non-interactively.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolSpec,
)
from jarvis.security.elevation.protocol import PACKAGE_ID, SERVICES
from jarvis.tools.base import Tool

LICENSE_NOTICE = (
    "Approving accepts this package's licence and the winget source terms on your behalf "
    "(the install runs without questions). Windows will then ask for administrator permission."
)


class PackageArgs(StrictModel):
    package_id: str = Field(
        description="Exact winget package ID, e.g. 7zip.7zip (see winget_search)"
    )

    @field_validator("package_id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not PACKAGE_ID.match(v):
            raise ValueError("package IDs look like Publisher.Name, e.g. 7zip.7zip")
        return v


class ElevatedResult(BaseModel):
    ok: bool
    exit_code: int
    output: str = ""


def _to_result(res: dict) -> ElevatedResult:
    if not res.get("ok"):
        detail = res.get("output") or res.get("error") or ""
        raise JarvisError.of(
            ErrorCode.EXTERNAL,
            f"The operation failed (exit code {res.get('exit_code')}).",
            hint=detail[-300:] or None,
        )
    return ElevatedResult(
        ok=True, exit_code=int(res.get("exit_code", 0)), output=str(res.get("output", ""))[-4000:]
    )


class _Winget(Tool):
    op = "winget_install"

    def __init__(self, client, procs=None) -> None:
        self.client = client
        self.procs = procs

    async def _describe(self, package_id: str) -> list[PreviewItem]:
        if self.procs is None:
            return []
        try:
            r = await self.procs.run(
                [
                    "winget",
                    "show",
                    "--id",
                    package_id,
                    "--exact",
                    "--source",
                    "winget",
                    "--disable-interactivity",
                ],
                timeout=60,
                max_output_bytes=20_000,
            )
        except JarvisError:
            return [PreviewItem(action="details", warning="winget could not describe this package")]
        keep = ("Found ", "Version:", "Publisher:", "License:", "Installer Url:", "Homepage:")
        lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().startswith(keep)]
        if r.returncode != 0 or not lines:
            return [
                PreviewItem(action="details", warning=f"winget found no exact package {package_id}")
            ]
        return [PreviewItem(action="details", source=ln[:200]) for ln in lines[:8]]

    async def run(self, args: PackageArgs, ctx: ExecutionContext) -> ElevatedResult:
        return _to_result(await self.client.perform(self.op, {"package_id": args.package_id}))


class ElevatedWingetInstall(_Winget):
    op = "winget_install"
    spec = ToolSpec(
        name="elevated.winget_install",
        title="Install an app (administrator)",
        description="Install an app with winget by its exact package ID (find it with the "
        "winget_search template). Shows the package first; always asks; Windows UAC follows.",
        input_model=PackageArgs,
        output_model=ElevatedResult,
        level=PermissionLevel.ELEVATED,
        risks=frozenset({RiskFlag.SYSTEM_CHANGE, RiskFlag.NETWORK}),
        supports_preview=True,
        timeout_s=900,
        resource_class="elevated",
    )

    async def preview(self, args: PackageArgs, ctx: ExecutionContext) -> ActionPreview:
        items = [PreviewItem(action="install", target=args.package_id, warning=LICENSE_NOTICE)]
        return ActionPreview(
            summary=f"Install {args.package_id} with winget (administrator)",
            items=items + await self._describe(args.package_id),
            reversible=True,
        )


class ElevatedWingetUninstall(_Winget):
    op = "winget_uninstall"
    spec = ToolSpec(
        name="elevated.winget_uninstall",
        title="Uninstall an app (administrator)",
        description="Uninstall an app installed with winget by its exact package ID. Always asks; "
        "Windows UAC follows.",
        input_model=PackageArgs,
        output_model=ElevatedResult,
        level=PermissionLevel.ELEVATED,
        risks=frozenset({RiskFlag.SYSTEM_CHANGE, RiskFlag.DESTRUCTIVE}),
        supports_preview=True,
        timeout_s=900,
        resource_class="elevated",
    )

    async def preview(self, args: PackageArgs, ctx: ExecutionContext) -> ActionPreview:
        return ActionPreview(
            summary=f"Uninstall {args.package_id} (administrator)",
            items=[
                PreviewItem(
                    action="uninstall",
                    target=args.package_id,
                    warning="Settings and data the app keeps may be removed too.",
                )
            ],
            reversible=False,
        )


class ServiceArgs(StrictModel):
    name: str
    action: Literal["start", "stop", "restart"]

    @field_validator("name")
    @classmethod
    def _allowed(cls, v: str) -> str:
        if v not in SERVICES:
            raise ValueError(f"only these services can be controlled: {', '.join(SERVICES)}")
        return v


class ElevatedServiceControl(Tool):
    spec = ToolSpec(
        name="elevated.service_control",
        title="Start or stop a Windows service (administrator)",
        description=f"Start, stop or restart one of these Windows services: {', '.join(SERVICES)}. "
        "Always asks; Windows UAC follows.",
        input_model=ServiceArgs,
        output_model=ElevatedResult,
        level=PermissionLevel.ELEVATED,
        risks=frozenset({RiskFlag.SYSTEM_CHANGE}),
        supports_preview=True,
        timeout_s=180,
        resource_class="elevated",
    )

    def __init__(self, client) -> None:
        self.client = client

    async def preview(self, args: ServiceArgs, ctx: ExecutionContext) -> ActionPreview:
        return ActionPreview(
            summary=f"{args.action.capitalize()} the {SERVICES[args.name]} service",
            items=[PreviewItem(action=args.action, target=f"{args.name} ({SERVICES[args.name]})")],
        )

    async def run(self, args: ServiceArgs, ctx: ExecutionContext) -> ElevatedResult:
        return _to_result(
            await self.client.perform("service_control", {"name": args.name, "action": args.action})
        )
