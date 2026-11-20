"""Tool router: which tools a chat turn may use (ADR-027).

Sending every tool definition with every request costs ~3 000 prompt tokens (measured, 29
tools): about a minute of prompt reading on this CPU and three quarters of the 4 096-token
context. Instead the user's words select small groups of related tools (typically 4–11). A
turn that matches no group is plain chat with no tools, so ordinary questions stay as fast as
before. The model still decides whether and how to use the tools it is offered.

Deliberately simple and deterministic (no model call): it can be tested, and a miss only
means the user is asked to rephrase, never that something runs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

GROUPS: dict[str, tuple[str, list[str]]] = {
    "files": (
        # "search", "find" and "read" alone are too common ("search the web"); they select the
        # file tools only together with a file word, which matches on its own anyway.
        r"\b(files?|folders?|directory|downloads?|documents?|desktop|pictures|pdfs?|txt|"
        r"rename|move|copy|delete|remove|organi[sz]e|sort|tidy|clean ?up|"
        r"undo|recycle|trash|zip|extension)\b",
        ["fs.organize", "fs.list", "fs.stat", "fs.search", "fs.read_text", "fs.move", "fs.copy",
         "fs.rename", "fs.delete", "fs.undo"],
    ),
    # Offered only when asked for: a small model otherwise "prepares" folders before fs.move
    # (which creates them itself), costing an approval and ~20 s per extra step (measured).
    "create": (
        # "write" alone is writing in chat ("write an essay"): only with a file word nearby
        r"\b(create|make|new) (a |an |the )?(new )?(folder|directory|file|note|document)|"
        r"\b(save|append)\b|\bnote down\b|"
        r"\bwrite\b.{0,60}\b(files?|folders?|disk|desktop|documents|downloads|[\w-]+\.(txt|md|csv|json|log))\b",
        ["fs.create_dir", "fs.write_text"],
    ),
    "permanent": (r"\bpermanent(ly)?\b|\bshift.?delete\b|\bbypass(ing)? the recycle", ["fs.delete_permanent"]),
    "apps": (
        r"\b(open|launch|start|close|quit|exit|apps?|application|programs?|chrome|edge|"
        r"firefox|vs ?code|visual studio|notepad|calculator|terminal|explorer|browser|"
        r"website|web ?page|url|https?|focus|switch to|bring)\b",
        ["apps.list", "apps.launch", "apps.focus", "apps.close", "sys.open_path", "sys.open_url"],
    ),
    # A system word AND a sign the question is about THIS machine ("What is a CPU?" is chat).
    "system": (
        r"^(?=.*\b(disk|space|storage|ram|memory|cpu|processor|battery|process(es)?|running|slow|"
        r"laptop|computer|pc|system|network|wi-?fi|internet|uptime|kill|task manager|hogging)\b)"
        r"(?=.*\b(my|mine|i'?m|am i|i am|is it|usage|using|used|free|left|how much|how many|check|"
        r"status|currently|right now|this (pc|laptop|computer)|kill|hogging)\b)",
        ["sys.info", "procs.list", "procs.kill"],
    ),
    "commands": (
        r"\b(python version|winget|package)\b",
        ["cmd.run_template"],
    ),
    # Software development (Phase 11): code workspaces, patches, tests, project templates.
    "dev": (
        r"\b(code|codebase|project|repo(sitory)?|function|class|module|bug|fix|failing|tests?|pytest|"
        r"refactor|patch|diff|lint|ruff|readme|docstring|venv|uv|dependenc(y|ies)|fastapi|pyside6?|"
        r"template|scaffold|traceback|exception)\b",
        ["dev.overview", "dev.search_code", "dev.read_files", "dev.propose_patch", "dev.apply_patch",
         "dev.run", "dev.fix_tests", "dev.create_project", "dev.generate"],
    ),
    "git": (
        r"\b(git|commit|push|pull|branch|staged?|merge|checkout|github)\b",
        ["git.status", "git.diff", "git.log", "git.add", "git.commit", "git.branch", "git.push", "git.pull"],
    ),
    "github": (
        r"\b(github|pull request|\bPR\b|issue)\b",
        ["github.create_repo", "github.create_issue", "github.create_pr"],
    ),
    # "type" alone matched "by file type" and added ~1 000 prompt tokens (measured): only
    # phrases about typing *into* something, clicking or buttons select window control.
    # "press" only as a key or button press ("the printing press" is not window control)
    "ui": (r"\b(click|type (it |this |that |text |\S+ )?in(to)?\b|button|press (the )?(\w+ )?(key|button|enter|tab|escape|space)|text ?box|field)", ["uia.list_windows", "uia.inspect", "uia.click", "uia.type_text"]),
    "web": (
        r"\b(search (the )?(web|internet|online)|google|look ?up|online|internet|website|web ?page|"
        r"browse|news|latest|weather|price of|reviews?|wikipedia|https?://)",
        ["web.search", "web.open", "web.read", "web.extract_links", "web.extract_table", "web.screenshot"],
    ),
    "web_act": (
        r"\b(fill( in| out)?|form|submit|sign ?up|register|log ?in|download|on (the|this) (page|site|website))\b",
        ["web.open", "web.read", "web.click", "web.fill", "web.submit", "web.download"],
    ),
    # Memory: talking about memory, or the user sharing a lasting fact about themselves (so
    # JARVIS can *suggest* remembering it; nothing is saved without the user's yes).
    "memory": (
        # "memory" alone is RAM ("how much memory is free?"): only "your/in/from/to memory"
        r"\b(remember|memories|forget|forgot|recall|what do you know about me|"
        r"(your|in|from|to) memory)\b|"
        r"\b(i prefer|i'?d rather|i (really )?(like|love|hate|dislike)|i always|i never|my name is|"
        r"call me|i work (at|as|on|for)|i'?m (a|an) |i am (a|an) |i live in|"
        r"my (wife|husband|partner|son|daughter|birthday|favou?rite))\b",
        ["memory.search", "memory.suggest", "memory.update", "memory.delete"],
    ),
    # Screen and images (Phase 10): looking at the screen needs the user's approval each time
    # (or "Always allow"), is visibly indicated, and never captures excluded windows.
    "screen": (
        r"\b(screen|screenshot|on (my|the) (display|monitor)|this (window|dialog|error message)|"
        r"(read|look at|see) (the|this|that) (window|dialog|error|popup|message)|"
        r"images?|photos?|pictures?|png|jpe?g)\b",
        ["screen.what_is_here", "screen.ocr", "screen.capture", "image.describe"],
    ),
    # Audio and video (Phase 13): FFmpeg presets (edit) and speech: transcripts, subtitles,
    # summaries and speech files.
    "media_speech": (
        r"\b(transcri\w*|subtitles?|captions?|srt|vtt|text.to.speech|tts|voice.?over|read .{1,40} aloud .{0,20}file|"
        r"(summari[sz]e|summary)\b.{0,40}\b(videos?|audio|recordings?|lectures?|podcasts?|meetings?|calls?|mp3|mp4)|"
        r"(videos?|audio|recordings?|lectures?|podcasts?|meetings?|mp3|mp4)\b.{0,40}\b(summari[sz]e|summary))\b",
        ["media.transcribe", "media.subtitles", "media.summarize", "tts.to_file", "media.probe", "fs.search"],
    ),
    "media_edit": (
        r"\b(videos?|audio|sound|music|songs?|mp3|mp4|mkv|mov|avi|wav|m4a|flac|ogg|opus|webm|gifs?|podcasts?|"
        r"recordings?|clips?|trim|ffmpeg|loudness|loud|quiet|normali[sz]e|lectures?)\b",
        ["media.convert", "media.trim", "media.compress", "media.extract_audio", "audio.normalize",
         "media.concat", "media.thumbnail", "media.probe", "fs.list", "fs.search"],
    ),
    # Image tools (Phase 12): editing photos; generation only via a user-run ComfyUI.
    "image_edit": (
        r"\b(resize|crop|rotate|flip|compress|convert|enhance|sharpen|denoise|upscale|enlarge|"
        r"background|bg|transparent|metadata|exif|thumbnails?|jpe?g|png|webp|photos?|images?|pictures?)\b",
        ["image.convert", "image.resize", "image.transform", "image.enhance", "image.remove_background",
         "image.upscale", "fs.list", "fs.search"],
    ),
    "image_gen": (
        r"\b(generate|draw|paint|create|make|render)\b.*\b(image|picture|photo|art|logo|video|clip|animation)\b|"
        r"\b(text-to-(image|video)|stable diffusion|sdxl|midjourney|dall-?e)\b",
        ["image.generate"],
    ),
    "install": (
        r"\b(install|uninstall|setup|service|spooler)\b",
        ["cmd.run_template", "elevated.winget_install", "elevated.winget_uninstall", "elevated.service_control"],
    ),
}  # fmt: skip
_COMPILED = {name: (re.compile(rx, re.I), tools) for name, (rx, tools) in GROUPS.items()}
MAX_TOOLS = 16


def route(text: str, available: set[str]) -> tuple[list[str], list[str]]:
    """Returns (groups matched, tool names offered), limited to ``available`` tools. When
    several groups match, tools are taken from each group in turn (each list is ordered by
    importance), so the limit never crowds one group out entirely."""
    groups = [name for name, (rx, _tools) in _COMPILED.items() if rx.search(text)]
    return groups, tools_for(groups, available)


def tools_for(groups: list[str], available: set[str]) -> list[str]:
    """The tools of ``groups`` that are in ``available``, interleaved and capped. Called again
    with one agent's tools once the turn has an agent: other groups' tools must not use up
    the limit (Phase 17: "Delete the temp files in project X" also matches the dev group, and
    fs.delete fell off the list, so the files agent could not delete)."""
    lists = [[t for t in _COMPILED[g][1] if t in available] for g in groups if g in _COMPILED]
    names: list[str] = []
    for i in range(max((len(x) for x in lists), default=0)):
        for x in lists:
            if i < len(x) and x[i] not in names:
                names.append(x[i])
    return names[:MAX_TOOLS]


# -- agent routing (Phase 14, ADR-037) -------------------------------------------------------------
# A request is planned (explicit plan card, user runs it) only when it clearly asks for work in
# more than one agent's area *and* in sequence; everything else stays a normal chat turn.
_SEQUENCE = re.compile(
    r"\b(then|after that|afterwards|and also|followed by|finally|step by step)\b|\bplan\b", re.I
)
# action verb -> agents that do it (a verb only counts for an agent the request also matched)
ACTION_AGENTS: dict[str, set[str]] = {
    "search": {"research", "files"}, "look up": {"research"}, "find": {"files", "research"},
    "read": {"research", "files"}, "open": {"system", "browser", "files"}, "save": {"files"},
    "write": {"files", "coding"}, "create": {"files", "coding"}, "make": {"files", "coding", "creative"},
    "move": {"files"}, "copy": {"files"}, "rename": {"files"}, "delete": {"files"},
    "organise": {"files"}, "organize": {"files"}, "sort": {"files"}, "zip": {"files"},
    "convert": {"creative"}, "resize": {"creative"}, "compress": {"creative"}, "trim": {"creative"},
    "cut": {"creative"}, "remove": {"creative", "files"}, "transcribe": {"creative"},
    "subtitle": {"creative"}, "download": {"browser", "research"}, "install": {"system"},
    "launch": {"system"}, "close": {"system"}, "run": {"coding", "system"}, "test": {"coding"},
    "commit": {"coding"}, "push": {"coding"}, "remember": {"memory"}, "capture": {"vision"},
    "screenshot": {"vision"}, "describe": {"vision"}, "click": {"browser"}, "fill": {"browser"},
    "submit": {"browser"}, "extract": {"creative", "research"},
}  # fmt: skip
_ACTIONS = re.compile(
    r"\b(" + "|".join(sorted(ACTION_AGENTS, key=len, reverse=True)) + r")\b", re.I
)
PLAN_MIN_AGENTS = 2


@dataclass
class RouteResult:
    groups: list[str]
    tools: list[str]
    agents: list[str]  # specialist agents whose groups matched, in order of first match
    needs_plan: bool
    lead: str | None = None  # the one agent the request's verbs point to, when several matched

    @property
    def agent(self) -> str:
        """Who handles a normal turn: the one specialist (or the one the verbs point to), else
        the main assistant with every matched tool."""
        if len(self.agents) == 1:
            return self.agents[0]
        return self.lead or "main"


def actions_in(text: str) -> list[str]:
    seen: list[str] = []
    for m in _ACTIONS.finditer(text):
        w = m.group(1).lower()
        if w not in seen:
            seen.append(w)
    return seen


def classify(text: str, available: set[str], by_route: dict[str, str],
             enabled: set[str] | None = None) -> RouteResult:  # fmt: skip
    """Keyword routing (instant, deterministic): tools offered, the agents concerned, and
    whether the request needs a plan."""
    groups, tools = route(text, available)
    agents: list[str] = []
    for g in groups:
        a = by_route.get(g)
        if a and a != "main" and (enabled is None or a in enabled) and a not in agents:
            agents.append(a)
    actions = actions_in(text)
    credited = {a for v in actions for a in ACTION_AGENTS[v] if a in agents}
    sequenced = bool(_SEQUENCE.search(text)) or " and " in f" {text.lower()} "
    needs_plan = len(actions) >= 2 and len(credited) >= PLAN_MIN_AGENTS and sequenced
    lead = next(iter(credited)) if len(agents) > 1 and len(credited) == 1 else None
    return RouteResult(groups, tools, agents, needs_plan, lead)


# -- optional LLM router (structured Decision, docs/11 §4.1) -----------------------------------------
LLM_ROUTER_PROMPT = """You route requests for JARVIS, a local assistant. Reply with JSON only:
{{"kind": "answer" | "delegate" | "plan" | "ask_user", "delegate_to": agent id or null, "question": text or null}}
- answer: general knowledge, writing, chat. No tools needed.
- delegate: one agent can do it all; set delegate_to.
- plan: needs two or more agents one after another.
- ask_user: the request is too unclear to act on; set question.
Agents:
{agents}
Examples:
"What is a CPU?" -> {{"kind": "answer"}}
"Organise my Downloads folder by file type" -> {{"kind": "delegate", "delegate_to": "files"}}
"Search the web for the latest PySide6 release and save a summary to notes.txt" -> {{"kind": "plan"}}
"Do the thing" -> {{"kind": "ask_user", "question": "What would you like me to do?"}}"""


class RouteDecision(BaseModel):
    """The routing part of ``Decision`` (docs/11 §4.1). Sending the full schema (with its nested
    plan) as the output format would cost prompt time on every request; plans come from the
    planner separately."""

    kind: Literal["answer", "delegate", "plan", "ask_user"]
    delegate_to: str | None = None
    question: str | None = None


@dataclass
class LLMRoute:
    kind: str
    agent: str
    question: str | None = None
    repaired: bool = False


async def llm_route(text: str, agents: dict[str, str], structured) -> LLMRoute:
    """``structured(system, user, schema)`` → model instance. Invalid output is repaired once;
    after that the main assistant answers (prompt 14 §8.2 fallback)."""
    system = LLM_ROUTER_PROMPT.format(agents="\n".join(f"- {k}: {v}" for k, v in agents.items()))
    for attempt in range(2):
        try:
            d = await structured(
                system,
                text if attempt == 0 else f"{text}\n(Reply with valid JSON only.)",
                RouteDecision,
            )
        except Exception:  # noqa: S112 - any parse/validation failure → repair once
            continue
        if d.kind == "delegate" and d.delegate_to not in agents:
            continue
        agent = d.delegate_to if d.kind == "delegate" else "main"
        return LLMRoute(d.kind, agent or "main", d.question, repaired=attempt > 0)
    return LLMRoute("answer", "main", None, repaired=True)
