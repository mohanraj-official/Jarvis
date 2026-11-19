"""sys.info (level 1): a snapshot of this computer — OS, CPU, memory, disks, battery, uptime."""

from __future__ import annotations

import asyncio
import platform
import time

import psutil
from pydantic import BaseModel

from jarvis.contracts.tools import ExecutionContext, PermissionLevel, StrictModel, ToolSpec
from jarvis.tools.base import Tool


class InfoArgs(StrictModel):
    pass


class Disk(BaseModel):
    mount: str
    total_gb: float
    used_gb: float
    free_gb: float
    used_percent: float


class InfoResult(BaseModel):
    os: str
    computer: str
    cpu: str
    cores_physical: int | None
    cores_logical: int | None
    cpu_percent: float
    memory_total_gb: float
    memory_used_gb: float  # explicit: a small model misread "available" as "used" (measured)
    memory_available_gb: float
    memory_used_percent: float
    disks: list[Disk]
    network_connected: bool
    network_adapters_up: list[str]
    battery_percent: float | None
    plugged_in: bool | None
    uptime_hours: float


class SysInfo(Tool):
    spec = ToolSpec(
        name="sys.info",
        title="Check this computer's status",
        description="Operating system, processor, memory, free disk space, network, battery and "
        "uptime.",
        input_model=InfoArgs,
        output_model=InfoResult,
        level=PermissionLevel.READ,
        timeout_s=10,
    )

    async def run(self, args: InfoArgs, ctx: ExecutionContext) -> InfoResult:
        return await asyncio.to_thread(self._info)

    @staticmethod
    def _info() -> InfoResult:
        vm = psutil.virtual_memory()
        disks = []
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts or not part.fstype:
                continue
            try:
                u = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            disks.append(
                Disk(
                    mount=part.mountpoint,
                    total_gb=round(u.total / 2**30, 1),
                    used_gb=round(u.used / 2**30, 1),
                    free_gb=round(u.free / 2**30, 1),
                    used_percent=round(u.percent, 1),
                )
            )
        battery = psutil.sensors_battery()
        up = [
            name for name, st in psutil.net_if_stats().items()
            if st.isup and not name.lower().startswith(("loopback", "vethernet", "bluetooth"))
        ]  # fmt: skip
        return InfoResult(
            os=f"{platform.system()} {platform.release()} (build {platform.version()})",
            computer=platform.node(),
            cpu=platform.processor() or platform.machine(),
            cores_physical=psutil.cpu_count(logical=False),
            cores_logical=psutil.cpu_count(),
            cpu_percent=psutil.cpu_percent(interval=0.2),
            memory_total_gb=round(vm.total / 2**30, 1),
            memory_used_gb=round((vm.total - vm.available) / 2**30, 1),
            memory_available_gb=round(vm.available / 2**30, 1),
            memory_used_percent=round((vm.total - vm.available) / vm.total * 100, 1),
            disks=disks,
            network_connected=bool(up),
            network_adapters_up=sorted(up)[:8],
            battery_percent=round(battery.percent, 0) if battery else None,
            plugged_in=battery.power_plugged if battery else None,
            uptime_hours=round((time.time() - psutil.boot_time()) / 3600, 1),
        )
