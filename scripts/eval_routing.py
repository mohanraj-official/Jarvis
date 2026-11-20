"""Routing evaluation (prompt 14 §8.10, docs/15 §4): a fixed set of requests with the expected
route, scored for the keyword router (instant, offline) and optionally for the LLM router on the
local models.

    uv run python scripts/eval_routing.py                    # keyword router only
    uv run python scripts/eval_routing.py --live fast,balanced   # also the model router (Ollama)

Expected route per case:
- ``answer``: plain chat, no tools
- an agent id: one specialist handles it
- ``main+``: several agents' tools, one turn (no plan); the LLM router may delegate to any of them
- ``plan``: work for two or more agents, one after another
The score is the share of cases routed as expected. Results are written to
``data/eval/routing-<date>.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from jarvis.agents.registry import AgentRegistry, load_agents  # noqa: E402
from jarvis.agents.router import GROUPS, classify, llm_route  # noqa: E402

# (request, expected, agents involved for main+)
CASES: list[tuple[str, str, tuple[str, ...]]] = [
    # plain chat
    ("What is a CPU?", "answer", ()),
    ("Tell me a joke about cats", "answer", ()),
    ("Explain recursion with a short example", "answer", ()),
    ("Summarise the causes of the French revolution", "answer", ()),
    ("Translate 'good morning' into Tamil", "answer", ()),
    ("Write a short poem about the monsoon", "answer", ()),
    ("How do I reverse a list in Python?", "answer", ()),
    ("What's the difference between RAM and ROM?", "answer", ()),
    ("Give me three ideas for a birthday gift", "answer", ()),
    ("Who wrote Thirukkural?", "answer", ()),
    ("Write a detailed 1500-word essay on the history of the printing press", "answer", ()),
    ("Write a cover letter for a junior Python developer job", "answer", ()),
    ("Write the meeting notes to notes.txt on my desktop", "files", ()),
    ("Press the Enter key in the open window", "system", ()),
    # files
    ("Organise my Downloads folder by file type", "files", ()),
    ("Find the PDF files in my Documents", "files", ()),
    ("Rename report.docx in Documents to report-final.docx", "files", ()),
    ("Delete the temp files in my Downloads folder", "files", ()),
    ("Create a folder called Tax 2026 in Documents", "files", ()),
    ("Move all the zip files from Downloads to Documents", "files", ()),
    ("Undo the last file move", "files", ()),
    ("Read notes.txt on my desktop", "files", ()),
    # system
    ("Open VS Code and Chrome", "system", ()),
    ("How much disk space and RAM am I using?", "system", ()),
    ("Close Notepad", "system", ()),
    ("Install 7-Zip", "system", ()),
    ("Which programs are using the most memory right now?", "system", ()),
    ("Type hello into the Notepad window", "system", ()),
    # research
    ("Search the web for the latest PySide6 release notes and summarise them", "research", ()),
    ("What's the weather like in Chennai today?", "research", ()),
    ("Look up reviews of the Lenovo IdeaPad Slim 5", "research", ()),
    ("Find the latest news about the Chandrayaan mission online", "research", ()),
    # browser
    ("Fill in the search box on the open page with 'laptops' and submit it", "browser", ()),
    # coding
    (r"Create a FastAPI project in M:\Projects\notes-api with tests and run them", "coding", ()),
    ("Fix the failing tests in my notes-api project", "coding", ()),
    ("Show me the git status of my project", "coding", ()),
    ("Commit my changes with the message 'add login'", "coding", ()),
    ("Explain the traceback in my project's test output", "coding", ()),
    # memory
    ("Remember that I prefer pandas over polars", "memory", ()),
    ("What do you remember about me?", "memory", ()),
    ("Forget that I have a Pixel 6", "memory", ()),
    # vision
    ("What's on my screen right now?", "vision", ()),
    ("Read the error message in this window", "vision", ()),
    ("Take a screenshot of my screen", "vision", ()),
    # creative (images, audio, video)
    ("Remove the background from these 10 product photos", "creative", ()),
    ("Resize these photos to 1080 pixels wide", "creative", ()),
    ("Convert this video to MP3", "creative", ()),
    ("Make English subtitles for lecture.mp4", "creative", ()),
    ("Compress the video so it fits WhatsApp", "creative", ()),
    ("The podcast is too quiet, normalise it", "creative", ()),
    ("Cut the clip from 1:20 to 2:05", "creative", ()),
    # several agents in one turn (no plan)
    ("Transcribe the meeting recording in Downloads", "main+", ("files", "creative")),
    ("Open the PDF in my Downloads folder", "main+", ("files", "system")),
    ("Find the photos in my Pictures folder and make them smaller", "plan", ()),
    ("Summarise the lecture video in my Downloads", "main+", ("files", "creative")),
    # plans
    ("Search the web for the latest PySide6 release and save a summary to notes.txt", "plan", ()),
    ("Transcribe lecture.mp4 and then save the transcript to my Documents folder", "plan", ()),
    ("Take a screenshot and then remember what is on it", "plan", ()),
    (
        "Search online for the best Python book and then save the title to a file on my desktop",
        "plan",
        (),
    ),
    ("Download the PySide6 logo from the web and then remove its background", "plan", ()),
    ("Find the meeting recordings in Downloads, then transcribe them", "plan", ()),
    ("Look up today's weather in Chennai and then remember it", "plan", ()),
    (
        "Create a Python package project called tools and then commit it with git",
        "main+",
        ("coding",),
    ),
    ("Organise my Downloads folder and then open it in Explorer", "plan", ()),
    ("Search the web for a PySide6 tutorial, then open it in Chrome", "plan", ()),
    ("Resize the photos in Pictures and then move them to Documents", "plan", ()),
    ("Read notes.txt and then search the web for the topics in it", "plan", ()),
    ("Convert interview.mp4 to MP3 and then save it in my Music folder", "plan", ()),
]


def score_keyword(route, expected: str, involved: tuple[str, ...]) -> bool:
    if expected == "answer":
        return not route.groups
    if expected == "plan":
        return route.needs_plan
    if expected == "main+":
        return not route.needs_plan and (route.agent == "main" or route.agent in involved)
    return not route.needs_plan and route.agent == expected


def score_llm(r, expected: str, involved: tuple[str, ...]) -> bool:
    if expected == "answer":
        return r.kind == "answer"
    if expected == "plan":
        return r.kind == "plan"
    if expected == "main+":
        return (r.kind == "delegate" and r.agent in involved) or r.kind == "plan"
    return r.kind == "delegate" and r.agent == expected


def registry() -> tuple[AgentRegistry, set[str]]:
    from jarvis.tools.builtin import builtin_tools
    from jarvis.tools.builtin.dev import dev_tools
    from jarvis.tools.builtin.image import image_tools
    from jarvis.tools.builtin.media import media_tools
    from jarvis.tools.builtin.memory import memory_tools
    from jarvis.tools.builtin.vision import vision_tools
    from jarvis.tools.builtin.web import web_tools
    from jarvis.tools.limits import Limits
    from jarvis.tools.undo import UndoStore

    specs = [t.spec for t in [
        *builtin_tools(Limits(), undo=UndoStore(None), guard=object(), procs=object(), templates={}, elevation=object()),
        *web_tools(None, Path(), Path()), *memory_tools(None), *vision_tools(None), *dev_tools(None),
        *image_tools(None, None), *media_tools(None)]]  # fmt: skip
    agents = load_agents(ROOT / "config" / "agents.toml", {s.name for s in specs}, set(GROUPS))
    reg = AgentRegistry(agents, tool_levels={s.name: s.level for s in specs},
                        tool_capability={s.name: s.capability for s in specs},
                        policy_allows=lambda n: True, capability_usable=lambda c: (True, ""))  # fmt: skip
    return reg, {s.name for s in specs}


async def live(profile_tag: str, reg: AgentRegistry) -> dict:
    from jarvis.brain.providers.ollama import OllamaProvider
    from jarvis.contracts.llm import ChatMessage, ChatRequest

    provider = OllamaProvider()
    agents = {a: reg.specs[a].description for a in reg.specs if a != "main"}

    async def structured(system, user, schema):
        req = ChatRequest(model=profile_tag, messages=[ChatMessage(role="system", content=system),
                                                       ChatMessage(role="user", content=user)],
                          options={"temperature": 0.0, "num_predict": 80, "num_ctx": 4096}, keep_alive="10m",
                          think=False if profile_tag == "qwen3:1.7b" else None)  # fmt: skip
        return await provider.structured(req, schema, repairs=0)

    rows, ok, times = [], 0, []
    try:
        for text, expected, involved in CASES:
            t0 = time.perf_counter()
            r = await llm_route(text, agents, structured)
            dt = time.perf_counter() - t0
            good = score_llm(r, expected, involved)
            ok += good
            times.append(dt)
            rows.append({"text": text, "expected": expected, "kind": r.kind, "agent": r.agent, "ok": good,
                         "seconds": round(dt, 2), "repaired": r.repaired})  # fmt: skip
            print(
                f"  {'ok' if good else 'XX'} {dt:5.1f}s {r.kind:9} {r.agent:9} | {expected:9} | {text[:60]}"
            )
    finally:
        await provider.aclose()
    times_sorted = sorted(times[1:]) or times  # first call includes model load
    return {"model": profile_tag, "accuracy": round(ok / len(CASES), 3), "correct": ok, "cases": len(CASES),
            "median_s": round(times_sorted[len(times_sorted) // 2], 2), "first_call_s": round(times[0], 2),
            "rows": rows}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--live", default="", help="comma-separated model tags or profiles (fast, balanced)"
    )
    args = ap.parse_args()
    reg, tools = registry()
    enabled = set(reg.specs)
    rows, ok = [], 0
    t0 = time.perf_counter()
    for text, expected, involved in CASES:
        r = classify(text, tools, reg.by_route(), enabled)
        good = score_keyword(r, expected, involved)
        ok += good
        got = "plan" if r.needs_plan else ("answer" if not r.groups else r.agent)
        rows.append(
            {"text": text, "expected": expected, "got": got, "agents": r.agents, "ok": good}
        )
        if not good:
            print(f"  XX keyword: expected {expected:9} got {got:9} {r.agents} | {text}")
    elapsed_ms = (time.perf_counter() - t0) * 1000 / len(CASES)
    result = {"date": datetime.now(UTC).isoformat(timespec="seconds"), "cases": len(CASES),
              "keyword": {"accuracy": round(ok / len(CASES), 3), "correct": ok, "ms_per_request": round(elapsed_ms, 3),
                          "rows": rows}}  # fmt: skip
    print(
        f"Keyword router: {ok}/{len(CASES)} = {ok / len(CASES):.1%} ({elapsed_ms:.2f} ms per request)"
    )
    profiles = {"fast": "qwen3:1.7b", "balanced": "qwen3:4b-instruct"}
    for p in [x.strip() for x in args.live.split(",") if x.strip()]:
        tag = profiles.get(p, p)
        print(f"LLM router on {tag}:")
        res = asyncio.run(live(tag, reg))
        result[f"llm:{tag}"] = res
        print(
            f"LLM router {tag}: {res['correct']}/{res['cases']} = {res['accuracy']:.1%}, median {res['median_s']} s"
        )
    out = ROOT / "data" / "eval" / f"routing-{datetime.now(UTC):%Y%m%d-%H%M}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
