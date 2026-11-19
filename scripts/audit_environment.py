"""Read-only environment audit (FR-FND-010).

Writes ``<data>/environment.json`` with OS, CPU, memory, GPU/NPU, disks, Python and external
tools. Uses WMI (via pywin32) and psutil only — nothing is installed or modified.

Usage:  uv run python scripts/audit_environment.py [--print]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import sys
import time
from typing import Any

import psutil

from jarvis.core.clock import to_iso, utc_now
from jarvis.core.config import atomic_write_text
from jarvis.core.externals import ExternalsRegistry
from jarvis.core.paths import resolve_paths
from jarvis.core.procs import ProcessSupervisor


def _wmi(query: str) -> list[Any]:
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        svc = win32com.client.GetObject("winmgmts:\\\\.\\root\\cimv2")
        return list(svc.ExecQuery(query))
    except Exception as exc:  # WMI unavailable: report, don't crash
        print(f"WMI query failed ({query}): {exc}", file=sys.stderr)
        return []


def collect() -> dict[str, Any]:
    os_rows = _wmi("SELECT Caption, Version, BuildNumber FROM Win32_OperatingSystem")
    cpu_rows = _wmi(
        "SELECT Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed FROM Win32_Processor"
    )
    gpu_rows = _wmi("SELECT Name, DriverVersion FROM Win32_VideoController")
    npu_rows = _wmi(
        "SELECT Name, Status FROM Win32_PnPEntity WHERE PNPClass = 'ComputeAccelerator'"
    )
    model_rows = _wmi("SELECT Manufacturer, Model FROM Win32_ComputerSystem")

    vm = psutil.virtual_memory()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "fixed" not in part.opts and part.fstype == "":
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        disks.append(
            {
                "mount": part.mountpoint,
                "fs": part.fstype,
                "total_gb": round(usage.total / 1e9, 1),
                "free_gb": round(usage.free / 1e9, 1),
            }
        )
    battery = psutil.sensors_battery()
    return {
        "audited_at": to_iso(utc_now()),
        "os": {
            "caption": os_rows[0].Caption if os_rows else platform.platform(),
            "version": os_rows[0].Version if os_rows else platform.version(),
            "build": os_rows[0].BuildNumber if os_rows else None,
        },
        "machine": {
            "manufacturer": model_rows[0].Manufacturer if model_rows else None,
            "model": model_rows[0].Model if model_rows else None,
        },
        "cpu": {
            "name": cpu_rows[0].Name.strip() if cpu_rows else platform.processor(),
            "cores": cpu_rows[0].NumberOfCores if cpu_rows else psutil.cpu_count(logical=False),
            "threads": cpu_rows[0].NumberOfLogicalProcessors if cpu_rows else psutil.cpu_count(),
            "max_mhz": cpu_rows[0].MaxClockSpeed if cpu_rows else None,
        },
        "memory": {
            "total_gb": round(vm.total / 2**30, 2),
            "available_gb": round(vm.available / 2**30, 2),
        },
        "gpus": [{"name": g.Name, "driver": g.DriverVersion} for g in gpu_rows],
        "npu": [{"name": n.Name, "status": n.Status} for n in npu_rows],
        "dedicated_gpu": any(
            k in (g.Name or "") for g in gpu_rows for k in ("NVIDIA", "Radeon RX", "Arc A", "Arc B")
        ),
        "disks": disks,
        "battery": (
            {"percent": battery.percent, "plugged_in": battery.power_plugged} if battery else None
        ),
        "python": {"version": platform.python_version(), "executable": sys.executable},
    }


async def _externals() -> dict[str, Any]:
    reg = ExternalsRegistry(ProcessSupervisor())
    return {k: v.model_dump() for k, v in (await reg.detect_all()).items()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="also print the JSON")
    args = parser.parse_args()
    started = time.monotonic()
    data = collect()
    data["externals"] = asyncio.run(_externals())
    data["duration_s"] = round(time.monotonic() - started, 2)
    paths = resolve_paths().ensure()
    out = paths.data / "environment.json"
    atomic_write_text(out, json.dumps(data, indent=2))
    if args.print:
        print(json.dumps(data, indent=2))
    print(f"Wrote {out} in {data['duration_s']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
