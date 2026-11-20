"""ConversationService (docs/09 M04): conversations, streaming turns, stop/regenerate/edit,
auto-titles, rolling summaries, search, export and prompt transparency.

Every assistant answer runs as a ``chat.turn`` task (resource class ``llm``, priority 80) so it
is cancellable, visible in Tasks and never runs concurrently with another model job.
Events: ``chat.message.created``, ``chat.token`` (batched), ``chat.message.completed``,
``chat.error``, ``chat.conversation.updated``, ``chat.conversation.deleted``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from jarvis.agents.single_loop import MAX_CALLS, MAX_STEPS, ToolLoop, TurnState, tool_schema
from jarvis.agents.trace import Trace
from jarvis.brain.model_manager import ModelManager
from jarvis.brain.tokens import CHARS_PER_TOKEN
from jarvis.chat.attachments import read_attachment
from jarvis.chat.context import build_context
from jarvis.contracts.chat import (
    Conversation,
    ConversationSummary,
    MessageRecord,
    PromptView,
    TokenDelta,
    TurnStarted,
)
from jarvis.contracts.errors import ErrorCode, ErrorInfo, JarvisError
from jarvis.contracts.events import Event
from jarvis.contracts.llm import ChatMessage
from jarvis.contracts.memory import MemorySource
from jarvis.contracts.tasks import TaskSpec
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.clock import utc_now
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.ids import new_trace_id
from jarvis.data.repos.conversations import ConversationRepository
from jarvis.memory.suggestions import classify, make_title, remember_request
from jarvis.tasks.context import TaskContext
from jarvis.tasks.manager import TaskManager

if TYPE_CHECKING:
    from jarvis.memory.service import MemoryService
    from jarvis.vision.service import VisionService

log = logging.getLogger(__name__)
CHAT_PROFILES = ("fast", "balanced", "quality")
TITLE_PROMPT = "You write short titles for chat conversations. Reply with JSON only."
# One worked example plus a JSON schema: with a plain instruction qwen3:1.7b answered in
# kebab-case or CamelCase, or copied list items from the answer ("update settings > update
# windows and driver"). With the example and schema it titled every probe sensibly.
TITLE_EXAMPLE = (
    "Request: How do I make my Python script run faster?",
    '{"title": "Speeding Up a Python Script"}',
)
PREWARM_EVERY_S = 120.0
IDLE_DELAY_S = 15.0
SUMMARY_PROMPT = (
    "Summarise the conversation below in at most 120 words for your own later reference. "
    "Keep facts, decisions, names, numbers and open questions. Write plain sentences."
)


def fallback_title(text: str) -> str:
    words = re.sub(r"\s+", " ", text).strip().split(" ")
    title = " ".join(words[:6]).strip(" .,:;!?")
    return (title[:60] or "New conversation").capitalize() if title else "New conversation"


def clean_title(raw: str) -> str:
    line = raw.strip().splitlines()[0] if raw.strip() else ""
    line = re.sub(r"^(title\s*:\s*)", "", line, flags=re.I).strip(" \"'`*#.:;!")
    boundary = r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])"
    if " " not in line and line[:1].isupper() and len(re.findall(boundary, line)) >= 2:
        # Small models sometimes answer in CamelCase ("SpeedUpWindowsLaptop"); brand names
        # with one inner capital ("YouTube", "iPhone") are left alone.
        line = re.sub(boundary, " ", line)
    if len(line) > 60 or len(line.split()) > 8 or re.search(r"[<>|{}=\[\]]", line):
        return ""  # looks copied from the answer, not a title: the caller uses the fallback
    return line


class _Title(BaseModel):
    title: str = Field(description="3 to 6 plain words in Title Case")


def _view(m: ChatMessage) -> dict[str, str]:
    """A message as shown in the prompt viewer (tool calls written out)."""
    content = m.content
    if m.tool_calls:
        calls = "; ".join(
            f"{c.name}({json.dumps(c.arguments, ensure_ascii=False)[:300]})" for c in m.tool_calls
        )
        content = (content + "\n" if content else "") + f"[calls tools: {calls}]"
    role = f"tool {m.tool_name}" if m.role == "tool" else m.role
    return {"role": role, "content": content}


class ConversationService:
    def __init__(
        self,
        repo: ConversationRepository,
        models: ModelManager,
        tasks: TaskManager,
        bus: EventBus,
        store: SettingsStore,
        capabilities: CapabilityRegistry,
    ) -> None:
        self.repo = repo
        self.models = models
        self.tasks = tasks
        self.bus = bus
        self.store = store
        self.capabilities = capabilities
        self.tools: ToolLoop | None = None  # set by services once the tool engine is ready
        self.orchestrator = None  # agents.Orchestrator (Phase 14), set by services
        self.memory: MemoryService | None = None  # set by services (Phase 8)
        self.vision: VisionService | None = None  # set by services (Phase 10)
        # conversation id -> memories saved by an explicit "remember …" (shown in the answer)
        self._saved_now: dict[str, list[dict[str, Any]]] = {}
        self._active: dict[str, str] = {}  # conversation id -> chat.turn task id
        self._last_prompt: dict[str, PromptView] = {}
        self._prewarmed: dict[str, float] = {}  # conversation id -> monotonic time
        self._last_activity: dict[str, float] = {}  # conversation id -> last send (monotonic)
        self._background: set[asyncio.Task[None]] = set()
        self.idle_delay_s = IDLE_DELAY_S
        self._unsub = bus.subscribe("capability.changed", self._on_capability)

    @property
    def settings(self):
        return self.store.current.chat

    # -- lifecycle -------------------------------------------------------------------------
    async def start(self) -> None:
        fixed = await self.repo.mark_interrupted_streams()
        if fixed:
            log.info("marked %d interrupted answer(s) as cancelled", fixed)
        self._sync_capability()

    def close(self) -> None:
        self._unsub()
        for task in list(self._background):
            task.cancel()

    def _on_capability(self, event: Event) -> None:
        if event.payload.get("id") == "llm":
            self._sync_capability()

    def _sync_capability(self) -> None:
        llm = self.capabilities.get("llm")
        if llm is not None and llm.status is CapabilityStatus.AVAILABLE:
            self.capabilities.set("chat", CapabilityStatus.AVAILABLE, f"Chat with {llm.detail}.")
        else:
            detail = llm.detail if llm else "The AI engine is not set up."
            self.capabilities.set(
                "chat", CapabilityStatus.NOT_INSTALLED, f"Chat needs the AI engine: {detail}"
            )

    def _require_chat(self) -> None:
        cap = self.capabilities.get("chat")
        if cap is None or not cap.usable:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE,
                "Chat is not available yet.",
                hint=(cap.detail if cap else "Set up the AI engine on the Models page."),
            )

    # -- conversations ---------------------------------------------------------------------
    async def create(self, title: str | None = None) -> Conversation:
        conv = await self.repo.create(title, self.settings.default_profile)
        self._publish_conv(conv)
        return conv

    async def get(self, cid: str) -> Conversation:
        conv = await self.repo.get(cid)
        if conv is None:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "That conversation no longer exists.")
        return conv

    async def list(
        self, query: str | None = None, *, include_archived: bool = False
    ) -> list[ConversationSummary]:
        if query and query.strip():
            return await self.repo.search(query)
        return await self.repo.list(include_archived=include_archived)

    async def messages(self, cid: str) -> list[MessageRecord]:
        return await self.repo.messages(cid)

    async def rename(self, cid: str, title: str) -> Conversation:
        title = title.strip()[:120]
        if not title:
            raise JarvisError.of(ErrorCode.VALIDATION, "A title cannot be empty.")
        await self.repo.update(cid, title=title, title_auto=False)
        conv = await self.get(cid)
        self._publish_conv(conv)
        return conv

    async def archive(self, cid: str, archived: bool = True) -> Conversation:
        await self.repo.update(cid, archived=archived)
        conv = await self.get(cid)
        self._publish_conv(conv)
        return conv

    async def delete(self, cid: str) -> None:
        await self.stop(cid)
        await self.repo.delete(cid)
        self._last_prompt.pop(cid, None)
        self.bus.publish("chat.conversation.deleted", {"id": cid})

    async def set_profile(self, cid: str, profile: str) -> Conversation:
        if profile not in CHAT_PROFILES:
            raise JarvisError.of(ErrorCode.VALIDATION, f"{profile} is not a chat profile.")
        self.models.model_for(profile)  # type: ignore[arg-type]  # raises if none assigned
        await self.repo.update(cid, profile=profile)
        conv = await self.get(cid)
        self._publish_conv(conv)
        return conv

    def _publish_conv(self, conv: Conversation) -> None:
        self.bus.publish(
            "chat.conversation.updated",
            ConversationSummary(
                id=conv.id, title=conv.title, updated_at=conv.updated_at, archived=conv.archived
            ),
        )

    def is_busy(self, cid: str) -> bool:
        return cid in self._active

    # -- turns -----------------------------------------------------------------------------
    async def send(self, cid: str, text: str, attachments: list[Path] | None = None) -> TurnStarted:
        self._require_chat()
        conv = await self.get(cid)
        if cid in self._active:
            raise JarvisError.of(
                ErrorCode.CONFLICT, "JARVIS is still answering. Stop it or wait for it to finish."
            )
        text = text.strip()
        if not text and not attachments:
            raise JarvisError.of(ErrorCode.VALIDATION, "Type a message first.")
        if len(text) > self.settings.max_input_chars:
            raise JarvisError.of(
                ErrorCode.RESOURCE_LIMIT,
                f"The message is {len(text):,} characters; "
                f"the limit is {self.settings.max_input_chars:,}.",
                hint="Attach long text as a file instead.",
            )
        metadata = await self._read_attachments(attachments or [])
        if not text:
            text = "Please look at the attached file(s)."
        user = await self.repo.add_message(cid, "user", text, metadata=metadata)
        self.bus.publish("chat.message.created", user)
        self._last_activity[cid] = time.monotonic()
        await self._remember_if_asked(cid, text)
        return await self._start_turn(conv, user)

    async def _remember_if_asked(self, cid: str, text: str) -> None:
        """An explicit "remember …" from the user is saved directly (user-originated, prompt 08
        §8.2) and shown under the answer with Edit and Forget."""
        if self.memory is None or not self.memory.settings.enabled:
            return
        what = remember_request(text)
        if not what:
            return
        try:
            item = await self.memory.add(
                {"kind": classify(what), "title": make_title(what), "content": what[:8000]},
                source=MemorySource.USER,
            )
        except JarvisError as exc:
            log.warning("could not save memory: %s", exc.info.message)
            return
        self._saved_now.setdefault(cid, []).append(
            {"id": item.id, "kind": item.kind.value, "title": item.title, "content": item.content}
        )

    async def _read_attachments(self, paths: list[Path]) -> dict[str, Any]:
        if not paths:
            return {}
        if len(paths) > 5:
            raise JarvisError.of(ErrorCode.RESOURCE_LIMIT, "Attach at most 5 files per message.")
        # Share ~45 % of the context window between attachments (rest: persona, history, answer).
        budget_chars = int(self.models.settings.num_ctx * 0.45 * CHARS_PER_TOKEN)
        per_file = max(1000, budget_chars // len(paths))
        metas, texts = [], []
        for p in paths:
            att, text = await asyncio.to_thread(
                read_attachment,
                Path(p),
                max_bytes=int(self.settings.max_attachment_mb * 2**20),
                max_pdf_pages=self.settings.max_pdf_pages,
                max_chars=per_file,
            )
            metas.append(att.model_dump())
            texts.append(text)
        return {"attachments": metas, "attachment_texts": texts}

    async def _start_turn(self, conv: Conversation, user: MessageRecord | None) -> TurnStarted:
        assistant = await self.repo.add_message(
            conv.id, "assistant", "", status="streaming", metadata={"profile": conv.profile}
        )
        self.bus.publish("chat.message.created", assistant)
        spec = TaskSpec(
            kind="chat.turn",
            title=f"Answer in “{conv.title}”"[:120],
            resource_class="llm",
            priority=80,
            notify="never",
            timeout_s=900,
            input={"conversation_id": conv.id, "message_id": assistant.id},
        )
        handle = await self.tasks.submit(spec, self._turn(conv.id, assistant.id))
        self._active[conv.id] = handle.id
        return TurnStarted(
            conversation_id=conv.id,
            user_message_id=user.id if user else None,
            assistant_message_id=assistant.id,
            task_id=handle.id,
        )

    def _turn(self, cid: str, aid: str):
        async def run(ctx: TaskContext) -> dict[str, Any]:
            parts: list[str] = []
            pending: list[str] = []
            usage = None
            done_reason = None
            model = None
            first_token_ms = None
            started = time.perf_counter()
            conv = await self.get(cid)
            try:
                history = [m for m in await self.repo.messages(cid) if m.id != aid]
                await self._describe_images(history, ctx)
                user_text = next((m.content for m in reversed(history) if m.role == "user"), "")
                saved_now = self._saved_now.pop(cid, [])
                memory_text, memory_ids = await self._memory_section(user_text, saved_now)
                built = build_context(
                    history=history,
                    caps=self.capabilities,
                    now=utc_now().astimezone(),
                    num_ctx=self.models.settings.num_ctx,
                    summary=conv.summary,
                    summary_upto=conv.summary_upto,
                    instructions=memory_text or None,
                )
                messages = list(built.messages)
                suggested: list[str] = []
                specs = []
                scope = None
                trace = Trace(ctx)
                profile = conv.profile  # type: ignore[assignment]
                if (
                    self.tools is not None
                    and user_text
                    and await self.models.supports_tools(profile)
                ):
                    if self.orchestrator is not None:
                        route = await self.orchestrator.decide(user_text)
                        trace.add("route", agent=route.agent, agents=route.agents,
                                  groups=route.groups, plan=route.needs_plan)  # fmt: skip
                        if route.needs_plan and self.orchestrator.planning_enabled:
                            return await self._plan_turn(
                                cid, aid, conv, user_text, route, trace, ctx
                            )
                        scope = self.orchestrator.scope_for_turn(route)
                        specs = scope.specs
                        if scope.agent_id != "main":
                            trace.add(
                                "handoff",
                                to=scope.agent_id,
                                step=None,
                                context_items=0,
                                untrusted=False,
                            )
                    else:
                        specs = self.tools.select(user_text)
                    if saved_now:  # already saved: no memory tools, so no duplicate suggestion
                        specs = [s for s in specs if not s.name.startswith("memory.")]
                if specs:
                    messages.insert(1, await self.tools.system_note())
                schemas = [tool_schema(s) for s in specs]
                state = TurnState(user_text, trace=trace)
                if scope is not None:
                    state.agent_id = scope.agent_id
                    state.allowed_tools = frozenset(
                        s.name for s in specs
                    )  # exactly what is offered
                    state.max_level = scope.max_level
                    state.max_steps = min(scope.max_steps, MAX_STEPS)
                    state.max_calls = min(scope.max_calls, MAX_CALLS)
                options = {
                    "temperature": self.settings.temperature,
                    "num_predict": self.settings.max_answer_tokens,
                }
                last_emit = time.perf_counter()
                batch_s = self.settings.stream_batch_ms / 1000
                while True:
                    req = await self.models.build_request(
                        profile, messages, options=options, tools=schemas
                    )
                    model = req.model
                    self._last_prompt[cid] = PromptView(
                        conversation_id=cid,
                        model=model,
                        messages=[_view(m) for m in messages],
                        estimated_tokens=built.estimated_tokens,
                        num_ctx=req.options.num_ctx or 0,
                        dropped_messages=len(built.dropped),
                        used_summary=built.used_summary,
                        tools=[s.name for s in specs] if schemas else [],
                        memory_ids=memory_ids,
                    )
                    ctx.progress(None, f"Thinking with {model}")
                    step_parts: list[str] = []
                    tool_calls = []
                    async for chunk in self.models.provider.stream(req):
                        if chunk.content:
                            if first_token_ms is None:
                                first_token_ms = (time.perf_counter() - started) * 1000
                                ctx.progress(None, "Answering")
                            parts.append(chunk.content)
                            step_parts.append(chunk.content)
                            pending.append(chunk.content)
                            now = time.perf_counter()
                            if now - last_emit >= batch_s:
                                self._emit_delta(cid, aid, pending, parts)
                                pending = []
                                last_emit = now
                        tool_calls += chunk.tool_calls
                        if chunk.done:
                            usage, done_reason = chunk.usage, chunk.done_reason
                    if not tool_calls or not schemas or self.tools is None:
                        break
                    messages.append(
                        ChatMessage(
                            role="assistant", content="".join(step_parts), tool_calls=tool_calls
                        )
                    )
                    for tc in tool_calls:
                        if state.calls_left <= 0:
                            messages.append(ToolLoop.skipped_message(tc))
                            continue
                        ctx.progress(None, f"Using {tc.name}")
                        result = await self.tools.execute_call(tc, state, cid, ctx.task_id)
                        messages.append(ToolLoop.result_message(tc, result))
                        if tc.name == "memory.suggest" and result.status == "ok":
                            sid = (result.output or {}).get("suggestion_id")
                            if sid:
                                suggested.append(sid)
                    state.end_step()
                    if state.stop_reason:
                        trace.add("limit", agent=state.agent_id, reason=state.stop_reason)
                        messages.append(ToolLoop.limit_message(state))
                        schemas = []  # the final step answers without tools
                    if parts and not "".join(parts).endswith("\n"):
                        parts.append("\n\n")
                        pending.append("\n\n")
                footer = ToolLoop.sources_footer(state, "".join(parts))
                if footer:
                    parts.append(footer)
                    pending.append(footer)
                if pending:
                    self._emit_delta(cid, aid, pending, parts)
                content = "".join(parts).strip()
                meta = {
                    "profile": conv.profile,
                    "done_reason": done_reason,
                    "first_token_ms": round(first_token_ms or 0),
                    "tokens_per_second": round(usage.tokens_per_second, 1) if usage else None,
                    "truncated": done_reason == "length",
                }
                if state.actions:
                    meta["actions"] = state.actions
                if saved_now or suggested:
                    meta["memory"] = {
                        "saved": saved_now,
                        "suggestions": await self._suggestion_cards(suggested),
                    }
                await self.repo.finish_message(
                    aid, content=content, status="complete", model=model,
                    prompt_tokens=usage.prompt_tokens if usage else None,
                    completion_tokens=usage.completion_tokens if usage else None,
                    metadata=meta,
                )  # fmt: skip
                await self.repo.touch(cid)
                await self.models.repo.touch(model)
                await self._publish_completed(cid, aid)
                await self._after_turn(cid, history, content, built.dropped)
                return {"message_id": aid, "tokens": usage.completion_tokens if usage else None}
            except asyncio.CancelledError:
                await asyncio.shield(
                    self.repo.finish_message(
                        aid,
                        content="".join(parts).strip(),
                        status="cancelled",
                        model=model,
                        metadata={
                            "profile": conv.profile,
                            "first_token_ms": round(first_token_ms or 0),
                        },
                    )
                )
                await asyncio.shield(self._publish_completed(cid, aid))
                raise
            except JarvisError as exc:
                await self.repo.finish_message(
                    aid, content="".join(parts).strip(), status="error", model=model,
                    metadata={"profile": conv.profile, "error": exc.info.model_dump(mode="json")},
                )  # fmt: skip
                self.bus.publish(
                    "chat.error",
                    {
                        "conversation_id": cid,
                        "message_id": aid,
                        "error": exc.info.model_dump(mode="json"),
                    },
                )
                await self._publish_completed(cid, aid)
                raise
            except Exception as exc:  # a bug: never leave the answer "streaming" forever
                trace = new_trace_id()
                log.exception("chat turn crashed", extra={"trace_id": trace})
                info = ErrorInfo(
                    code=ErrorCode.INTERNAL,
                    message=f"Something went wrong while answering ({type(exc).__name__}).",
                    hint="Details are in the log file.",
                    trace_id=trace,
                )
                await asyncio.shield(
                    self.repo.finish_message(
                        aid, content="".join(parts).strip(), status="error", model=model,
                        metadata={"profile": conv.profile, "error": info.model_dump(mode="json")},
                    )
                )  # fmt: skip
                self.bus.publish(
                    "chat.error",
                    {
                        "conversation_id": cid,
                        "message_id": aid,
                        "error": info.model_dump(mode="json"),
                    },
                )
                await asyncio.shield(self._publish_completed(cid, aid))
                raise
            finally:
                if self._active.get(cid) == ctx.task_id:
                    self._active.pop(cid, None)

        return run

    async def _describe_images(self, history: list[MessageRecord], ctx: TaskContext) -> None:
        """Attached images are looked at by the vision model once, during the first answer
        (FR-VIS-003); the description is stored with the message as untrusted content."""
        user = next((m for m in reversed(history) if m.role == "user"), None)
        if user is None:
            return
        atts = user.metadata.get("attachments") or []
        texts = list(user.metadata.get("attachment_texts") or [""] * len(atts))
        todo = [i for i, a in enumerate(atts) if a.get("kind") == "image" and not texts[i]]
        if not todo:
            return
        from PIL import Image

        for i in todo:
            a = atts[i]
            ctx.progress(None, f"Looking at {a['name']} (about a minute)")
            try:
                if self.vision is None:
                    raise JarvisError.of(
                        ErrorCode.UNAVAILABLE, "Image understanding is not set up."
                    )
                image = await asyncio.to_thread(_open_rgb, Path(a["path"]), Image)
                d = await self.vision.describe(image, user.content)
                texts[i] = f"{d.text}\n[described by {d.model} in {d.seconds:.0f} s]"
            except JarvisError as exc:
                texts[i] = f"[JARVIS could not look at this image: {exc.info.message}]"
            except OSError as exc:
                texts[i] = f"[JARVIS could not open this image: {exc.strerror or exc}]"
        meta = {**user.metadata, "attachment_texts": texts}
        await self.repo.set_metadata(user.id, meta)
        user.metadata = meta

    async def _suggestion_cards(self, ids: list[str]) -> list[dict[str, Any]]:
        out = []
        for sid in ids:
            with contextlib.suppress(JarvisError):
                s = await self.memory.get_suggestion(sid)  # type: ignore[union-attr]
                out.append({"id": s.id, "kind": s.kind.value, "title": s.title,
                            "content": s.content})  # fmt: skip
        return out

    async def _memory_section(
        self, user_text: str, saved_now: list[dict[str, Any]]
    ) -> tuple[str, list[str]]:
        if self.memory is None:
            return "", []
        try:
            text, ids = await self.memory.prompt_text(user_text)
        except Exception:
            log.exception("memory lookup failed; answering without memory")
            return "", []
        if saved_now:
            names = "; ".join(f"[{s['id'][:8]}] {s['content']}" for s in saved_now)
            text += (
                ("\n\n" if text else "")
                + f"Just saved to JARVIS memory at the user's request: {names}. Confirm it in "
                "one short sentence; the user can edit or forget it from the card under your "
                "answer or on the Memory page."
            )
        return text, ids

    def _emit_delta(self, cid: str, aid: str, pending: list[str], parts: list[str]) -> None:
        self.bus.publish(
            "chat.token",
            TokenDelta(
                conversation_id=cid,
                message_id=aid,
                delta="".join(pending),
                content_length=sum(map(len, parts)),
            ),
        )

    async def _plan_turn(
        self, cid: str, aid: str, conv, user_text: str, route, trace, ctx
    ) -> dict[str, Any]:
        """A multi-agent request: write a plan and show it; nothing runs until the user presses
        Run on the plan card (FR-ORC-003)."""
        ctx.progress(None, "Planning")
        started = time.perf_counter()
        plan, problems = await self.orchestrator.make_plan(user_text, route, trace)
        meta: dict[str, Any] = {
            "profile": conv.profile,
            "first_token_ms": round((time.perf_counter() - started) * 1000),
        }
        if plan is None:
            content = (
                "I could not make a reliable plan for that. Could you ask for one part first, "
                "or split it into separate requests?"
            )
            meta["plan_problems"] = problems
        else:
            content = self.orchestrator.plan_text(plan)
            meta["plan"] = plan.model_dump(mode="json")
            meta["plan_state"] = {
                "status": "proposed",
                "steps": {s.id: {"status": "pending"} for s in plan.steps},
            }
        self._emit_delta(cid, aid, [content], [content])
        await self.repo.finish_message(
            aid, content=content, status="complete", model=None, metadata=meta
        )
        await self.repo.touch(cid)
        await self._publish_completed(cid, aid)
        return {"message_id": aid, "plan": plan is not None}

    async def _publish_completed(self, cid: str, aid: str) -> None:
        msg = await self.repo.get_message(aid)
        if msg is not None:
            self.bus.publish("chat.message.completed", msg)

    async def prewarm(self, cid: str | None) -> bool:
        """Load the conversation's model and let it pre-read the persona and history while the
        user is still typing (low priority, at most every ``PREWARM_EVERY_S`` per chat). The
        server's prompt cache then lets the real answer start almost immediately."""
        cap = self.capabilities.get("chat")
        key = cid or "<new>"
        if cap is None or not cap.usable or (cid is not None and cid in self._active):
            return False
        now = time.monotonic()
        if now - self._prewarmed.get(key, -1e9) < PREWARM_EVERY_S:
            return False
        self._prewarmed[key] = now

        async def run(_ctx: TaskContext) -> dict[str, Any]:
            conv = await self.get(cid) if cid else None
            standing, _ids = await self._memory_section("", [])  # same prefix as the real turn
            built = build_context(
                history=await self.repo.messages(cid) if cid else [],
                caps=self.capabilities,
                now=utc_now().astimezone(),
                num_ctx=self.models.settings.num_ctx,
                summary=conv.summary if conv else None,
                summary_upto=conv.summary_upto if conv else None,
                instructions=standing or None,
            )
            profile = conv.profile if conv else self.settings.default_profile
            req = await self.models.build_request(
                profile,  # type: ignore[arg-type]
                built.messages,
                options={"temperature": self.settings.temperature, "num_predict": 1},
            )
            resp = await self.models.provider.chat(req)
            return {
                "model": req.model,
                "load_ms": round(resp.usage.load_ms),
                "prompt_tokens": resp.usage.prompt_tokens,
            }

        await self._spawn("chat.prewarm", "Preparing the model", run, 30)
        return True

    async def stop(self, cid: str) -> bool:
        task_id = self._active.get(cid)
        if task_id is None:
            return False
        await self.tasks.cancel(task_id)
        return True

    async def regenerate(self, cid: str) -> TurnStarted:
        """Replace the last answer with a new one (the old one is kept as superseded)."""
        self._require_chat()
        if cid in self._active:
            raise JarvisError.of(ErrorCode.CONFLICT, "JARVIS is still answering.")
        conv = await self.get(cid)
        msgs = await self.repo.messages(cid)
        if not msgs or msgs[-1].role != "assistant":
            raise JarvisError.of(ErrorCode.CONFLICT, "There is no answer to regenerate.")
        await self.repo.supersede([msgs[-1].id])
        return await self._start_turn(conv, None)

    async def edit_last(self, cid: str, new_text: str) -> TurnStarted:
        """Replace the last user message (and its answer) and ask again."""
        self._require_chat()
        if cid in self._active:
            raise JarvisError.of(ErrorCode.CONFLICT, "JARVIS is still answering.")
        msgs = await self.repo.messages(cid)
        last_user = next((i for i in range(len(msgs) - 1, -1, -1) if msgs[i].role == "user"), None)
        if last_user is None:
            raise JarvisError.of(ErrorCode.CONFLICT, "There is no message to edit.")
        original = msgs[last_user]
        new_text = new_text.strip()
        if not new_text:
            raise JarvisError.of(ErrorCode.VALIDATION, "Type a message first.")
        await self.repo.supersede([m.id for m in msgs[last_user:]])
        user = await self.repo.add_message(cid, "user", new_text, metadata=original.metadata)
        self.bus.publish("chat.message.created", user)
        return await self._start_turn(await self.get(cid), user)

    async def prompt_view(self, cid: str) -> PromptView | None:
        return self._last_prompt.get(cid)

    async def export_markdown(self, cid: str, dest: Path) -> Path:
        conv = await self.get(cid)
        lines = [
            f"# {conv.title}",
            "",
            f"_Exported from JARVIS on {utc_now().astimezone():%d %B %Y %H:%M}_",
            "",
        ]
        for m in await self.repo.messages(cid):
            if m.role not in ("user", "assistant") or not m.content:
                continue
            who = "You" if m.role == "user" else f"JARVIS ({m.model or 'model'})"
            lines += [f"## {who} · {m.created_at.astimezone():%d %b %H:%M}", "", m.content, ""]
            for att in m.attachments:
                lines.append(f"> Attached: {att.name}")
            if m.status == "cancelled":
                lines.append("> (answer stopped)")
        text = "\n".join(lines).rstrip() + "\n"
        await asyncio.to_thread(dest.write_text, text, encoding="utf-8")
        return dest

    # -- after a turn: titles and summaries ----------------------------------------------------
    async def _after_turn(
        self, cid: str, history: list[MessageRecord], answer: str, dropped: list[MessageRecord]
    ) -> None:
        conv = await self.get(cid)
        answered = [
            m for m in history if m.role == "assistant" and m.status == "complete" and m.content
        ]
        if conv.title_auto and conv.title == "New conversation" and not answered:
            first_user = next((m.content for m in history if m.role == "user"), "")
            self._when_idle(
                cid,
                "chat.title",
                "Title the conversation",
                self._title(cid, first_user, answer),
                20,
            )
        if dropped and (not conv.summary_upto or conv.summary_upto != dropped[-1].id):
            self._when_idle(
                cid, "chat.summary", "Summarise earlier messages", self._summarise(cid, dropped), 10
            )

    def _when_idle(self, cid: str, kind: str, title: str, fn, priority: int) -> None:
        """Background model jobs (titles, summaries) wait until the conversation has been quiet
        for ``IDLE_DELAY_S``: started between turns, they held the single model slot and made
        the user's next question wait (measured +3 s)."""

        async def waiter() -> None:
            while True:
                await asyncio.sleep(self.idle_delay_s)
                if (
                    cid not in self._active
                    and time.monotonic() - self._last_activity.get(cid, 0) >= self.idle_delay_s
                ):
                    break
            await self._spawn(kind, title, fn, priority)

        task = asyncio.get_running_loop().create_task(waiter(), name=f"idle:{kind}")
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _spawn(self, kind: str, title: str, fn, priority: int) -> None:
        with contextlib.suppress(JarvisError):
            await self.tasks.submit(
                TaskSpec(
                    kind=kind, title=title, resource_class="llm", priority=priority, notify="never"
                ),
                fn,
            )

    def _title(self, cid: str, user_text: str, answer: str):
        async def run(_ctx: TaskContext) -> dict[str, Any]:
            title = ""
            if self.settings.auto_title and self.store.current.models.profiles.fast:
                try:
                    # The request alone: given the answer too, the model copied from it.
                    request = user_text.strip()[:600] or answer.strip()[:300]
                    resp = await self.models.structured(
                        "fast",
                        [
                            ChatMessage(role="system", content=TITLE_PROMPT),
                            ChatMessage(role="user", content=TITLE_EXAMPLE[0]),
                            ChatMessage(role="assistant", content=TITLE_EXAMPLE[1]),
                            ChatMessage(role="user", content=f"Request: {request}"),
                        ],
                        _Title,
                        options={"num_predict": 30, "temperature": 0.2},
                    )
                    title = clean_title(resp.title)
                except JarvisError as exc:
                    log.info("title generation failed, using fallback: %s", exc.info.message)
            title = title or fallback_title(user_text)
            conv = await self.repo.get(cid)
            if conv is not None and conv.title_auto:
                await self.repo.update(cid, title=title)
                self._publish_conv(await self.get(cid))
            return {"title": title}

        return run

    def _summarise(self, cid: str, dropped: list[MessageRecord]):
        async def run(_ctx: TaskContext) -> dict[str, Any]:
            conv = await self.get(cid)
            transcript = "\n".join(f"{m.role.upper()}: {m.content[:1500]}" for m in dropped)
            prior = f"Earlier summary:\n{conv.summary}\n\n" if conv.summary else ""
            profile = "fast" if self.store.current.models.profiles.fast else "balanced"
            resp = await self.models.chat(
                profile,  # type: ignore[arg-type]
                [
                    ChatMessage(role="system", content=SUMMARY_PROMPT),
                    ChatMessage(role="user", content=f"{prior}Conversation:\n{transcript}"),
                ],
                options={"num_predict": 220, "temperature": 0.2},
            )
            summary = resp.message.content.strip()
            if summary:
                await self.repo.update(cid, summary=summary, summary_upto=dropped[-1].id)
            return {"chars": len(summary)}

        return run


def _open_rgb(path: Path, image_mod):
    with image_mod.open(path) as im:
        im.load()
        return im.convert("RGB")
