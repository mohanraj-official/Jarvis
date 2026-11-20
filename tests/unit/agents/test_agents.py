"""Phase 14 unit tests (prompt 14 §13): agents.toml validation, permission intersection, loop
detection and limits, verifier checks, plan checking/editing, routing."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.agents.limits import MAX_SAME_CALL, LoopDetector, RunLimits
from jarvis.agents.planner import Planner, check_plan, edit_plan
from jarvis.agents.registry import AgentConfigError, AgentRegistry, load_agents
from jarvis.agents.router import GROUPS, RouteDecision, classify, llm_route
from jarvis.agents.verifier import verify
from jarvis.contracts.agents import AgentResult, AgentSpec, AgentStep, Plan, SuccessCheck
from jarvis.contracts.tools import PermissionLevel, ToolCall, ToolResult

pytestmark = pytest.mark.unit
REPO = Path(__file__).resolve().parents[3]

TOOLS = {"fs.list": 1, "fs.write_text": 2, "fs.delete": 2, "web.search": 1, "web.read": 1, "web.click": 2,
         "apps.launch": 2, "elevated.winget_install": 3, "media.convert": 2, "memory.add": 2}  # fmt: skip


def write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "agents.toml"
    p.write_text(body, encoding="utf-8")
    return p


AGENT = """
[[agent]]
id = "{id}"
name = "{id}"
description = "d"
system_prompt = "files.md"
allowed_tools = {tools}
{extra}
"""


def toml(*agents: tuple[str, str, str]) -> str:
    return "".join(AGENT.format(id=i, tools=t, extra=x) for i, t, x in agents)


def registry(specs, *, deny=(), caps_off=(), tool_caps=None) -> AgentRegistry:
    return AgentRegistry(specs, tool_levels={k: PermissionLevel(v) for k, v in TOOLS.items()},
                         tool_capability=tool_caps or {}, policy_allows=lambda n: n not in deny,
                         capability_usable=lambda c: (c not in caps_off, f"{c} is off"))  # fmt: skip


# -- agents.toml ---------------------------------------------------------------------------------------
def shipped_tool_names() -> set[str]:
    from jarvis.tools.builtin import builtin_tools
    from jarvis.tools.builtin.dev import dev_tools
    from jarvis.tools.builtin.image import image_tools
    from jarvis.tools.builtin.media import media_tools
    from jarvis.tools.builtin.memory import memory_tools
    from jarvis.tools.builtin.vision import vision_tools
    from jarvis.tools.builtin.web import web_tools
    from jarvis.tools.limits import Limits
    from jarvis.tools.undo import UndoStore

    tools = [*builtin_tools(Limits(), undo=UndoStore(None), guard=object(), procs=object(), templates={},
                            elevation=object()), *web_tools(None, Path("."), Path(".")), *memory_tools(None),
             *vision_tools(None), *dev_tools(None), *image_tools(None, None), *media_tools(None)]  # fmt: skip
    return {x.spec.name for x in tools}


def test_shipped_config_loads() -> None:
    specs = load_agents(REPO / "config" / "agents.toml", shipped_tool_names(), set(GROUPS))
    ids = [s.id for s in specs]
    assert ids[0] == "main" and {"files", "system", "research", "browser", "coding", "memory", "vision",
                                 "creative"} <= set(ids)  # fmt: skip
    owned = [r for s in specs for r in s.routes]
    assert sorted(owned) == sorted(GROUPS)  # every router group belongs to exactly one agent


@pytest.mark.parametrize(("body", "message"), [
    (toml(("main", '["*"]', ""), ("files", '["fs.lst"]', "")), "matches no registered tool"),
    (toml(("main", '["*"]', ""), ("main", '["fs.*"]', "")), "defined twice"),
    (toml(("files", '["fs.*"]', "")), "'main' agent is required"),
    (toml(("main", '["*"]', 'routes = ["nope"]')), "route group 'nope' does not exist"),
    (toml(("main", '["*"]', 'system_prompt2 = "x"')), "agent #1"),
    (toml(("main", '["*"]', ""), ("Bad-Id", '["fs.*"]', "")), "agent #2"),
    (toml(("main", '["*"]', 'routes = ["files"]'), ("files", '["fs.*"]', 'routes = ["files"]')), "belongs to both"),
    ("", "defines no [[agent]]"),
    ("[[agent]\nid=", "cannot be read"),
])  # fmt: skip
def test_invalid_config_stops_start_up(tmp_path, body: str, message: str) -> None:
    with pytest.raises(AgentConfigError, match=message.replace("[", r"\[").replace("(", r"\(")):
        load_agents(write(tmp_path, body), set(TOOLS), set(GROUPS))


def test_missing_prompt_file(tmp_path) -> None:
    body = toml(("main", '["*"]', "")).replace(
        'system_prompt = "files.md"', 'system_prompt = "nope.md"'
    )
    with pytest.raises(AgentConfigError, match=r"prompt 'nope\.md' not found"):
        load_agents(write(tmp_path, body), set(TOOLS))


# -- permissions --------------------------------------------------------------------------------------------
def spec(id_: str, tools: list[str], level: int = 2, **kw) -> AgentSpec:
    return AgentSpec(id=id_, name=id_, description="d", system_prompt="files.md", allowed_tools=tools,
                     max_level=PermissionLevel(level), **kw)  # fmt: skip


def test_effective_tools_intersect_allowlist_policy_level_and_capability() -> None:
    reg = registry([spec("main", ["*"], 3), spec("files", ["fs.*", "media.convert"], 2)],
                   deny={"fs.delete"}, caps_off={"media"}, tool_caps={"media.convert": "media"})  # fmt: skip
    assert reg.effective_tools("files") == ["fs.list", "fs.write_text"]  # delete denied, media off
    assert reg.effective_tools("files", PermissionLevel.READ) == ["fs.list"]
    assert "elevated.winget_install" in reg.effective_tools("main")
    assert "elevated.winget_install" not in reg.effective_tools("main", PermissionLevel.NORMAL)


def test_status_reasons() -> None:
    reg = registry([spec("main", ["*"], 3), spec("research", ["web.*"], capability="browser"),
                    spec("off", ["fs.list"], enabled=False), spec("empty", ["fs.delete"])],
                   deny={"fs.delete"}, caps_off={"browser"})  # fmt: skip
    assert reg.status("main").enabled
    assert reg.status("research").reason == "browser is off"
    assert reg.status("off").reason == "Disabled in agents.toml."
    assert reg.status("empty").reason == "None of its tools is currently allowed."
    reg.user_disabled = {"main"}
    assert reg.status("main").enabled  # main can never be switched off


def test_delegation_keeps_the_lower_scope() -> None:
    reg = registry([spec("main", ["*"], 3), spec("vision", ["web.search", "fs.list"], 1),
                    spec("files", ["fs.*"], 2)])  # fmt: skip
    tools, level = reg.delegate_scope(reg.specs["vision"], "files")
    assert level is PermissionLevel.READ and tools == {"fs.list"}  # ∩ caller's tools, min level
    tools, level = reg.delegate_scope(
        reg.specs["main"], "files", parent_tools={"fs.list", "fs.write_text"}
    )
    assert level is PermissionLevel.NORMAL and tools == {"fs.list", "fs.write_text"}


# -- limits ---------------------------------------------------------------------------------------------------
def test_loop_detector_same_call_and_idle_steps() -> None:
    d = LoopDetector()
    assert d.record_call("fs.list", {"path": "C:/a"}) is True
    assert d.record_call("fs.list", {"path": "C:/a"}) is False
    assert d.would_repeat("fs.list", {"path": "C:/a"}) and not d.would_repeat(
        "fs.list", {"path": "C:/b"}
    )
    assert not d.stuck
    d.record_call("fs.list", {"path": "C:/a"})
    assert d.stuck and str(MAX_SAME_CALL) in (d.reason or "")
    e = LoopDetector()
    e.end_step(False)
    e.end_step(False)
    e.end_step(True)  # progress resets the count
    e.end_step(False)
    e.end_step(False)
    assert not e.stuck
    e.end_step(False)
    assert e.stuck and "no progress" in (e.reason or "")
    # argument order does not matter
    f = LoopDetector()
    f.record_call("t", {"a": 1, "b": 2})
    assert f.record_call("t", {"b": 2, "a": 1}) is False


def test_run_limits() -> None:
    lim = RunLimits.of(spec("xx", ["*"], max_steps=2, max_tool_calls=3, wall_clock_s=10))
    assert lim.exceeded() is None and lim.calls_left == 3
    lim.calls = 3
    assert lim.exceeded() == "3 tool calls"
    lim.calls, lim.steps = 0, 2
    assert lim.exceeded() == "2 steps"
    lim.steps, lim.started = 0, lim.started - 11
    assert lim.exceeded() == "10 s"


# -- verifier -----------------------------------------------------------------------------------------------------
def result(
    *pairs: tuple[str, dict, str, dict | None], answer: str = "done", status: str = "succeeded"
) -> AgentResult:
    calls = [ToolCall(tool=t, args=a) for t, a, _s, _o in pairs]
    res = [ToolResult(call_id="", tool=t, status=s, output=o) for t, _a, s, o in pairs]  # type: ignore[arg-type]
    return AgentResult(agent_id="x", status=status, answer=answer,  # type: ignore[arg-type]
                       steps=[AgentStep(index=1, tool_calls=calls, results=res)] if pairs else [])  # fmt: skip


async def test_verifier_deterministic_checks(tmp_path) -> None:
    f = tmp_path / "out.txt"
    ok = result(("fs.write_text", {"path": str(f)}, "ok", {"path": str(f)}))
    assert (await verify(SuccessCheck(kind="tool_ok", value="fs.write_text"), ok)).ok
    assert not (await verify(SuccessCheck(kind="tool_ok", value="fs.move"), ok)).ok
    assert not (await verify(SuccessCheck(kind="file_exists", value=str(f)), ok)).ok
    f.write_text("x")
    v = await verify(SuccessCheck(kind="file_exists", value=str(f)), ok)
    assert v.ok and v.method == "file_exists"
    web = result(
        ("web.read", {"url": "https://www.qt.io/blog/x"}, "ok", {"url": "https://www.qt.io/blog/x"})
    )
    assert (await verify(SuccessCheck(kind="url_contains", value="qt.io/blog"), web)).ok
    assert not (await verify(SuccessCheck(kind="url_contains", value="python.org"), web)).ok
    tests_ok = result(("dev.run", {}, "ok", {"exit_code": 0, "tests": "5 passed"}))
    tests_bad = result(("dev.run", {}, "ok", {"exit_code": 1, "tests": "1 failed"}))
    assert (await verify(SuccessCheck(kind="tests_passed"), tests_ok)).detail == "5 passed"
    assert not (await verify(SuccessCheck(kind="tests_passed"), tests_bad)).ok
    assert not (
        await verify(SuccessCheck(kind="tool_ok"), result(("fs.list", {}, "denied", None)))
    ).ok
    assert (
        await verify(SuccessCheck(kind="tool_ok"), result(answer="Paris"))
    ).method == "answer_nonempty"
    assert not (await verify(SuccessCheck(kind="answer_nonempty"), result(answer=" "))).ok
    assert not (await verify(SuccessCheck(kind="tool_ok"), result(status="limit_reached"))).ok


async def test_verifier_llm_check_is_last_resort() -> None:
    asked = []

    async def ask(system, user, n):
        asked.append(user)
        return "NO\nThe summary does not mention the version."

    v = await verify(
        SuccessCheck(kind="llm", value="Summary names the version"), result(answer="A summary"), ask
    )
    assert not v.ok and v.method == "llm" and "Summary names the version" in asked[0]
    v2 = await verify(SuccessCheck(kind="llm", value="x"), result(answer="A summary"), None)
    assert v2.ok and v2.method == "answer_nonempty"


# -- plans ----------------------------------------------------------------------------------------------------------
def plan(*steps: tuple[str, str, list[str]]) -> Plan:
    return Plan(goal="g", steps=[{"id": f"s{i}", "description": d, "agent_id": a, "expected_tools": t}
                                 for i, (a, d, t) in enumerate(steps, 1)])  # fmt: skip


def test_check_and_edit_plan() -> None:
    reg = registry(
        [
            spec("main", ["*"], 3),
            spec("files", ["fs.*"]),
            spec("research", ["web.search", "web.read"]),
        ]
    )
    good = plan(("research", "Search it", ["web.search"]), ("files", "Save it", ["fs.write_text"]))
    assert check_plan(good, reg) == []
    bad = plan(("main", "Do it", []), ("files", "Click it", ["web.click"]), ("ghost", "Boo", []))
    problems = check_plan(bad, reg)
    assert "s1: unknown agent 'main'" in problems and "s2: files cannot use web.click" in problems
    assert "s3: unknown agent 'ghost'" in problems
    reg.user_disabled = {"files"}
    assert any("not available" in p for p in check_plan(good, reg))
    assert [s.id for s in edit_plan(good, ["s2"]).steps] == ["s2"]
    with pytest.raises(ValueError, match="at least one step"):
        edit_plan(good, [])


async def test_planner_renumbers_and_repairs_once() -> None:
    reg = registry([spec("main", ["*"], 3), spec("files", ["fs.*"])])
    replies = [ValueError("not json"),
               Plan(goal="g", steps=[{"id": "s7", "description": "Save it", "agent_id": "files",
                                      "expected_tools": ["fs.write_text"]}])]  # fmt: skip
    seen = []

    async def structured(system, user, schema):
        seen.append(user)
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    p, problems = await Planner(reg, structured).plan("save it", ["files"])
    assert p is not None and p.steps[0].id == "s1" and problems == [] and p.requires_approval
    assert "invalid plan format" in seen[1]


# -- routing --------------------------------------------------------------------------------------------------------
BY_ROUTE = {"files": "files", "create": "files", "web": "research", "apps": "system", "media_speech": "creative",
            "media_edit": "creative", "dev": "coding", "git": "coding", "memory": "memory", "screen": "vision"}  # fmt: skip
AVAILABLE = {"fs.list", "fs.write_text", "fs.organize", "web.search", "web.read", "media.transcribe",
             "apps.launch", "dev.create_project", "dev.run", "screen.ocr", "memory.add"}  # fmt: skip


@pytest.mark.parametrize(("text", "agent", "needs_plan"), [
    ("What is a CPU?", "main", False),
    ("Organise my Downloads folder by file type", "files", False),
    ("Search the web for the latest PySide6 release notes and summarise them", "research", False),
    ("Transcribe the meeting recording in Downloads", "creative", False),
    ("Search the web for the latest PySide6 release and save a summary to notes.txt", "main", True),
    ("Transcribe lecture.mp4 and then save the transcript to my Documents folder", "main", True),
    ("Take a screenshot and then remember what is on it", "main", True),
    (r"Create a FastAPI project in M:\Projects\notes-api with tests and run them", "coding", False),
])  # fmt: skip
def test_classify(text: str, agent: str, needs_plan: bool) -> None:
    r = classify(text, AVAILABLE, BY_ROUTE)
    assert (r.agent, r.needs_plan) == (agent, needs_plan), r


def test_classify_respects_disabled_agents() -> None:
    r = classify(
        "Organise my Downloads folder by file type", AVAILABLE, BY_ROUTE, enabled={"research"}
    )
    assert r.agents == [] and r.agent == "main"


async def test_llm_router_repairs_then_falls_back() -> None:
    agents = {"files": "files", "research": "web"}
    replies = [ValueError("bad"), RouteDecision(kind="delegate", delegate_to="files")]

    async def structured(system, user, schema):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    r = await llm_route("Organise Downloads", agents, structured)
    assert (r.kind, r.agent, r.repaired) == ("delegate", "files", True)
    replies = [RouteDecision(kind="delegate", delegate_to="hacker"), ValueError("bad")]
    r2 = await llm_route("x", agents, structured)
    assert (r2.kind, r2.agent) == ("answer", "main")  # invalid twice → the main assistant answers
