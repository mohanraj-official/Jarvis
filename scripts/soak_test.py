"""Soak test (prompt 17 §8.4): JARVIS under a mixed workload for hours, with leak tracking.

Builds the real application in this process: every core service and the desktop UI, on Qt's
offscreen platform so no windows appear. It uses a temporary data folder of its own (never your
real one) and a workspace folder that only this run writes to. Then it repeats a workload
cycle until the time is up:

- files: write, list, search, copy (``fs.*``), system info and process list;
- image: convert a small PNG (``image.convert``);
- media: probe a short WAV, convert it to MP3 every 5th cycle (FFmpeg);
- memory: add, search, update, delete;
- tasks: one task that finishes, one cancelled while running;
- chat with the real Balanced model every ``--chat-every`` cycles (needs Ollama running);
- UI: every page shown in turn.

Approvals are answered "allow once" by a scripted user; every call still goes through the
real executor, permission engine and audit log. Files created by a cycle are removed by the
script itself afterwards, so the workspace stays the same size.

Every ``--sample-s`` seconds it records RSS, private memory, handles, threads, child processes,
database + WAL size, the longest GUI-thread stall and workload errors to ``samples.csv``. At the
end (or with ``--analyse DIR`` on an existing run) it fits a line to each series after warm-up
and writes ``summary.json`` with a pass/fail per threshold. A missing ``summary.json`` after the
planned end means the run crashed; ``heartbeat.json`` shows when it was last alive.

Usage:
  uv run python scripts/soak_test.py --hours 8 --out soak_runs/2026-11-20
  uv run python scripts/soak_test.py --analyse soak_runs/2026-11-20
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import faulthandler
import json
import math
import os
import random
import shutil
import sys
import threading
import time
import traceback
import wave
from datetime import UTC, datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import psutil

# Thresholds after warm-up (documented in docs/REPORT_RELEASE_READINESS.md)
LIMITS = {
    "rss_mb_per_hour": 15.0,  # slope of the fitted line
    "rss_net_growth_mb": 150.0,  # last fitted value minus first, after warm-up
    "handles_per_hour": 100.0,
    "threads_per_hour": 5.0,
    "children_above_baseline": 2,  # at the end, compared with the end of warm-up
    "gui_stall_ms": 500.0,  # worst single stall (the 100 ms NFR is measured separately)
    "error_rate": 0.02,  # failed operations / operations
}
FIELDS = ["t_s", "rss_mb", "private_mb", "handles", "threads", "children", "db_mb", "wal_mb",
          "gui_stall_ms", "cycles", "ops", "errors", "chats", "ollama_rss_mb"]  # fmt: skip


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# -- analysis ------------------------------------------------------------------------------------------
def fit(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Least-squares line: (slope, intercept)."""
    n = len(xs)
    if n < 2:
        return 0.0, ys[0] if ys else 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    return slope, my - slope * mx


def analyse(out: Path) -> dict:
    rows = []
    with (out / "samples.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({k: float(v) for k, v in r.items()})
    meta = json.loads((out / "run.json").read_text(encoding="utf-8"))
    if len(rows) < 4:
        return {"ok": False, "reason": f"only {len(rows)} samples"}
    span = rows[-1]["t_s"]
    warm = max(span * 0.2, min(900.0, span * 0.5))
    body = [r for r in rows if r["t_s"] >= warm] or rows[len(rows) // 2 :]
    hours = [r["t_s"] / 3600 for r in body]
    res: dict = {
        "samples": len(rows),
        "hours": round(span / 3600, 2),
        "warmup_min": round(warm / 60),
    }
    for key in ("rss_mb", "private_mb", "handles", "threads", "db_mb"):
        slope, icpt = fit(hours, [r[key] for r in body])
        res[key] = {
            "start": round(body[0][key], 1), "end": round(body[-1][key], 1),
            "min": round(min(r[key] for r in body), 1), "max": round(max(r[key] for r in body), 1),
            "slope_per_hour": round(slope, 2),
            "fitted_growth": round(slope * (hours[-1] - hours[0]), 1),
        }  # fmt: skip
        del icpt
    last = rows[-1]
    res["cycles"], res["ops"], res["errors"], res["chats"] = (
        int(last["cycles"]), int(last["ops"]), int(last["errors"]), int(last["chats"]))  # fmt: skip
    res["gui_stall_ms_max"] = max(r["gui_stall_ms"] for r in rows)
    res["gui_stall_ms_p95"] = sorted(r["gui_stall_ms"] for r in rows)[int(0.95 * (len(rows) - 1))]
    res["children_baseline"], res["children_end"] = int(body[0]["children"]), int(last["children"])
    res["ollama_rss_mb_max"] = max(r["ollama_rss_mb"] for r in rows)
    checks = {
        "rss slope": res["rss_mb"]["slope_per_hour"] <= LIMITS["rss_mb_per_hour"],
        "rss growth": res["rss_mb"]["fitted_growth"] <= LIMITS["rss_net_growth_mb"],
        "handles": res["handles"]["slope_per_hour"] <= LIMITS["handles_per_hour"],
        "threads": res["threads"]["slope_per_hour"] <= LIMITS["threads_per_hour"],
        "children": res["children_end"] - res["children_baseline"]
        <= LIMITS["children_above_baseline"],
        "gui stall": res["gui_stall_ms_max"] <= LIMITS["gui_stall_ms"],
        "errors": res["ops"] > 0 and res["errors"] / res["ops"] <= LIMITS["error_rate"],
        "finished": bool(meta.get("finished")),
        "planned duration": span >= meta["planned_s"] * 0.98,
    }
    res["limits"], res["checks"] = LIMITS, checks
    res["ok"] = all(checks.values())
    res["clean_exit"] = meta.get("clean_exit")
    res["audit"] = meta.get("audit")
    res["error_examples"] = meta.get("error_examples", [])[:10]
    return res


# -- the run ---------------------------------------------------------------------------------------------
class Stats:
    def __init__(self) -> None:
        self.cycles = self.ops = self.errors = self.chats = 0
        self.examples: list[str] = []
        self.lock = threading.Lock()

    def fail(self, what: str, detail: str) -> None:
        with self.lock:
            self.errors += 1
            if len(self.examples) < 50:
                self.examples.append(f"{now()} {what}: {detail[:300]}")


def make_fixtures(ws: Path) -> None:
    from PIL import Image

    (ws / "files").mkdir(parents=True, exist_ok=True)
    (ws / "img").mkdir(exist_ok=True)
    (ws / "media").mkdir(exist_ok=True)
    Image.new("RGB", (640, 480), (40, 120, 200)).save(ws / "img" / "photo.png")
    with wave.open(str(ws / "media" / "tone.wav"), "wb") as w:  # 3 s, 440 Hz
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        frames = bytearray()
        for i in range(48000):
            v = int(8000 * math.sin(2 * math.pi * 440 * i / 16000))
            frames += v.to_bytes(2, "little", signed=True)
        w.writeframes(bytes(frames))


CHAT_PROMPTS = [
    "In one sentence, what is a CPU?",
    "How much disk space and RAM am I using?",
    "What's 15 % of 8,450 rupees?",
    "List the files in {ws}\\files",
    "Give me two tips for naming Python variables.",
]


async def workload(services, ws: Path, stats: Stats, stop: threading.Event, chat_every: int,
                   live: bool, pause_s: float) -> None:  # fmt: skip
    from jarvis.contracts.memory import MemoryCreate, MemorySource
    from jarvis.contracts.tasks import TaskSpec
    from jarvis.contracts.tools import ExecutionContext, ToolCall

    ex = services.executor

    async def tool(name: str, **args) -> dict | None:
        stats.ops += 1
        try:
            res = await ex.execute(ToolCall(tool=name, args=args),
                                   ExecutionContext(user_intent=f"soak {name}"))  # fmt: skip
        except Exception as exc:
            stats.fail(name, repr(exc))
            return None
        if res.status != "ok":
            stats.fail(name, f"{res.status}: {res.error.message if res.error else ''}")
            return None
        return res.output

    async def step(what: str, coro) -> None:
        stats.ops += 1
        try:
            await coro
        except Exception as exc:
            stats.fail(what, "".join(traceback.format_exception_only(exc)).strip())

    async def sleeper(ctx) -> dict:
        for _ in range(20):
            await asyncio.sleep(0.1)
            ctx.cancel.raise_if_cancelled()
        return {"slept": 2}

    async def tasks_round() -> None:
        h = await services.tasks.submit(TaskSpec(kind="soak.sleep", title="Soak task"), sleeper)
        snap = await h.wait()
        assert snap.status.value == "succeeded", snap.status
        h2 = await services.tasks.submit(TaskSpec(kind="soak.sleep", title="Soak cancel"), sleeper)
        await asyncio.sleep(0.3)
        snap2 = await h2.cancel()
        assert snap2.status.value in ("cancelled", "succeeded"), snap2.status

    async def memory_round(n: int) -> None:
        m = await services.memory.add(
            MemoryCreate(title=f"Soak note {n}", content=f"Soak cycle {n} at {now()}"),
            source=MemorySource.USER,
        )
        hits = await services.memory.search("soak")
        assert hits, "search found nothing"
        await services.memory.update(m.id, {"content": f"updated {n}"})
        await services.memory.delete(m.id)

    async def chat_round(n: int) -> None:
        text = CHAT_PROMPTS[n % len(CHAT_PROMPTS)].format(ws=ws)
        conv = await services.chat.create()
        await services.chat.send(conv.id, text)
        t0 = time.monotonic()
        while services.chat.is_busy(conv.id):
            if time.monotonic() - t0 > 600:
                await services.chat.stop(conv.id)
                raise TimeoutError("chat turn took over 10 min")
            await asyncio.sleep(0.2)
        msg = (await services.chat.messages(conv.id))[-1]
        stats.chats += 1
        if msg.status != "complete":
            raise RuntimeError(f"chat {msg.status}: {msg.metadata.get('error')}")

    n = 0
    while not stop.is_set():
        n += 1
        files = ws / "files"
        for i in range(5):
            await tool("fs.write_text", path=str(files / f"f{i}.txt"),
                       text=f"cycle {n} line {random.random()}\n" * 50, overwrite=True)  # fmt: skip
        await tool("fs.list", path=str(files))
        await tool("fs.search", path=str(ws), pattern="*.txt")
        await tool("sys.info")
        await tool("procs.list", limit=20)
        await tool("fs.copy", items=[{"source": str(files / "f0.txt"),
                                      "target": str(ws / "copies" / f"c{n}.txt")}], create_folders=True)  # fmt: skip
        await tool("image.convert", paths=[str(ws / "img" / "photo.png")], format="jpeg",
                   output_dir=str(ws / "out"))  # fmt: skip
        await tool("media.probe", path=str(ws / "media" / "tone.wav"))
        if n % 5 == 0:
            await tool("media.convert", paths=[str(ws / "media" / "tone.wav")], preset="mp3_128k",
                       output_dir=str(ws / "out"))  # fmt: skip
        await step("memory", memory_round(n))
        await step("tasks", tasks_round())
        if live and n % chat_every == 0:
            await step("chat", chat_round(n // chat_every))
        for d in ("copies", "out"):  # the script cleans up after itself, not JARVIS
            await asyncio.to_thread(shutil.rmtree, ws / d, True)
        stats.cycles = n
        for _ in range(int(pause_s * 10)):
            if stop.is_set():
                break
            await asyncio.sleep(0.1)


def children_of(proc: psutil.Process) -> int:
    try:
        return len(proc.children(recursive=True))
    except psutil.Error:
        return -1


def ollama_rss() -> float:
    from jarvis.brain.model_manager import _ollama_rss_mb  # server + its llama-server child

    try:
        return round(_ollama_rss_mb(), 1)
    except Exception:
        return -1.0


def run(args: argparse.Namespace) -> int:
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    home = out / "home"
    ws = out / "workspace"
    if home.exists():
        shutil.rmtree(home)
    if ws.exists():
        shutil.rmtree(ws)
    make_fixtures(ws)
    os.environ["JARVIS_HOME"] = str(home)
    crash_log = (out / "faulthandler.log").open("w", encoding="utf-8")
    faulthandler.enable(crash_log, all_threads=True)

    from PySide6.QtCore import QElapsedTimer, QTimer
    from PySide6.QtWidgets import QApplication

    from jarvis.core.config import SettingsStore
    from jarvis.core.events import EventBus
    from jarvis.core.logging import setup_logging, shutdown_logging
    from jarvis.core.paths import resolve_paths
    from jarvis.core.runtime import CoreRuntime
    from jarvis.services import build_services
    from jarvis.ui.application import DesktopApp

    paths = resolve_paths().ensure()
    store = SettingsStore(paths.settings_file)
    settings = store.load()
    store.update({"models": {"profiles": {"balanced": "qwen3:4b-instruct", "fast": "qwen3:1.7b"}},
                  "security": {"locations_onboarded": True}})  # fmt: skip
    setup_logging(paths.log_file, "INFO", console=False)
    planned = args.hours * 3600
    meta = {"started": now(), "planned_s": planned, "args": vars(args), "finished": False,
            "pid": os.getpid(), "home": str(home)}  # fmt: skip
    (out / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    qapp = QApplication.instance() or QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)  # only the soak clock ends this run
    bus = EventBus()
    runtime = CoreRuntime(bus)
    runtime.start()
    services = runtime.call(
        build_services(paths, settings, bus, store, start_engine=False), timeout=90
    )
    runtime.add_shutdown_hook("services", services.close)
    runtime.call(services.security.add_workspace(str(ws), "read_write", "Soak"), timeout=30)
    state = runtime.call(services.models.refresh(), timeout=60)
    live = args.chat_every > 0 and "qwen3:4b-instruct" in json.dumps(state.model_dump(mode="json"))
    meta["live_chat"] = live
    meta["engine"] = getattr(state, "status", None) or str(state)[:200]

    def on_request(ev) -> None:
        runtime.loop.call_soon(services.security.approvals.resolve, ev.payload["id"], "allow_once")

    bus.subscribe("approval.requested", on_request)
    desk = DesktopApp(qapp, runtime, services, store, register_hotkeys=False, show_tray=False,
                      first_run_dialogs=False)  # fmt: skip

    stats = Stats()
    stop = threading.Event()
    stall = {"max": 0.0}
    clock = QElapsedTimer()
    clock.start()
    last = {"t": clock.elapsed()}

    beat = {"t": time.monotonic(), "caught": False}
    gui_ident = threading.get_ident()

    def probe() -> None:  # GUI-thread drift: a 50 ms timer that fires late means a stall
        t = clock.elapsed()
        stall["max"] = max(stall["max"], float(t - last["t"] - 50))
        last["t"] = t
        beat["t"], beat["caught"] = time.monotonic(), False

    stalls_file = (out / "stalls.jsonl").open("w", encoding="utf-8")

    def watchdog() -> None:  # what the GUI thread was doing when it stalled > 300 ms
        seen: dict[str, int] = {}
        while not stop.is_set():
            time.sleep(0.05)
            late = time.monotonic() - beat["t"]
            if late > 0.3 and not beat["caught"]:
                beat["caught"] = True
                frames = sys._current_frames()
                frame = frames.get(gui_ident)
                stack = traceback.format_stack(frame)[-14:] if frame else []
                names = {t.ident: t.name for t in threading.enumerate()}
                others = {  # a thread holding the GIL shows up here, not in the GUI stack
                    names.get(i, str(i)): "".join(traceback.format_stack(f)[-3:])
                    for i, f in frames.items() if i not in (gui_ident, threading.get_ident())
                }  # fmt: skip
                key = "".join(stack[-4:])
                seen[key] = seen.get(key, 0) + 1
                if seen[key] <= 3 and sum(seen.values()) < 300:
                    stalls_file.write(json.dumps({"at": now(), "late_ms": round(late * 1000),
                                                  "stack": stack, "others": others}) + "\n")  # fmt: skip
                    stalls_file.flush()

    threading.Thread(target=watchdog, name="soak-watchdog", daemon=True).start()

    probe_timer = QTimer()
    probe_timer.timeout.connect(probe)
    probe_timer.start(50)
    page_ids = list(desk.window.pages)
    page_idx = {"i": 0}

    def flip_page() -> None:
        desk.window.show_page(page_ids[page_idx["i"] % len(page_ids)])
        page_idx["i"] += 1

    page_timer = QTimer()
    page_timer.timeout.connect(flip_page)
    page_timer.start(20_000)

    fut = runtime.submit(workload(services, ws, stats, stop, args.chat_every, live, args.pause_s))
    me = psutil.Process()
    csv_file = (out / "samples.csv").open("w", newline="", encoding="utf-8")
    writer = csv.DictWriter(csv_file, fieldnames=FIELDS)
    writer.writeheader()
    t_start = time.monotonic()

    def sample() -> None:  # runs on its own thread: sampling must not stall the GUI it measures
        mi = me.memory_info()  # on Windows includes "private" (commit charge), cheap to read
        db = paths.database_file
        wal = Path(str(db) + "-wal")
        row = {
            "t_s": round(time.monotonic() - t_start, 1),
            "rss_mb": round(mi.rss / 2**20, 1),
            "private_mb": round(getattr(mi, "private", mi.rss) / 2**20, 1),
            "handles": me.num_handles(),
            "threads": me.num_threads(),
            "children": children_of(me),
            "db_mb": round(db.stat().st_size / 2**20, 2) if db.exists() else 0,
            "wal_mb": round(wal.stat().st_size / 2**20, 2) if wal.exists() else 0,
            "gui_stall_ms": round(stall["max"], 1),
            "cycles": stats.cycles, "ops": stats.ops, "errors": stats.errors, "chats": stats.chats,
            "ollama_rss_mb": ollama_rss(),
        }  # fmt: skip
        stall["max"] = 0.0
        writer.writerow(row)
        csv_file.flush()
        (out / "heartbeat.json").write_text(json.dumps({"at": now(), **row}), encoding="utf-8")
        if fut.done() and not stop.is_set():  # the workload must never end by itself
            exc = fut.exception()
            stats.fail("workload", f"ended early: {exc!r}")
            stop.set()
        if time.monotonic() - t_start >= planned:
            stop.set()

    def sampler() -> None:
        time.sleep(2)
        while True:
            try:
                sample()
            except Exception as exc:
                stats.fail("sampler", repr(exc))
            if stop.wait(args.sample_s):
                sample()  # final row at the end
                return

    sampler_thread = threading.Thread(target=sampler, name="soak-sampler", daemon=True)
    sampler_thread.start()

    def check_stop() -> None:
        if stop.is_set():
            qapp.quit()

    sample_timer = QTimer()  # GUI side only watches for the end
    sample_timer.timeout.connect(check_stop)
    sample_timer.start(1000)
    import ctypes  # no idle sleep while this process runs; Windows drops it when we exit

    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS|SYSTEM
    print(f"soak running for {args.hours} h, writing to {out}", flush=True)
    qapp.exec()
    sampler_thread.join(30)

    stop.set()
    try:
        fut.result(timeout=900)  # a chat turn in progress may need a few minutes
    except Exception as exc:
        stats.fail("workload", repr(exc))
    for t in (probe_timer, page_timer, sample_timer):
        t.stop()
    try:
        v = runtime.call(services.security.audit.verify(), timeout=120)
        meta["audit"] = v.model_dump(mode="json") if hasattr(v, "model_dump") else dict(vars(v))
    except Exception as exc:
        meta["audit"] = {"error": repr(exc)}
    desk.teardown()
    meta["clean_exit"] = runtime.stop(timeout=30)
    csv_file.close()
    shutdown_logging()
    meta["finished"] = True
    meta["ended"] = now()
    meta["error_examples"] = stats.examples
    (out / "run.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    summary = analyse(out)
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["ok"] else 1


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--hours", type=float, default=8.0)
    p.add_argument("--out", default="soak_runs/latest")
    p.add_argument("--sample-s", type=float, default=60.0)
    p.add_argument("--pause-s", type=float, default=20.0, help="idle time between cycles")
    p.add_argument("--chat-every", type=int, default=6, help="chat every N cycles (0 = never)")
    p.add_argument("--analyse", metavar="DIR", help="only analyse an existing run")
    args = p.parse_args()
    if args.analyse:
        summary = analyse(Path(args.analyse))
        print(json.dumps(summary, indent=2))
        return 0 if summary["ok"] else 1
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
