"""Memory tools (docs/09 M08, prompt 08 §7).

- ``memory.search`` L1: search what JARVIS remembers (memories, and optionally past chats and
  indexed documents). Document and chat text is untrusted output.
- ``memory.suggest`` L1: *propose* something to remember. Nothing is saved: the suggestion
  appears in chat and on the Memory page for the user to accept, edit or reject (FR-MEM-003).
- ``memory.add`` / ``memory.update`` L2: asked every time (the approval card is the user's
  acceptance).
- ``memory.delete`` L2 destructive: preview shows exactly what is forgotten; asked every time.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from jarvis.contracts.memory import MAX_TITLE, MemoryKind, MemorySource
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolSpec,
    TrustLevel,
)
from jarvis.memory.service import MemoryService
from jarvis.tools.base import Tool

Kind = Literal["preference", "instruction", "fact", "note", "project"]


class SearchArgs(StrictModel):
    query: str = Field(
        default="", max_length=200, description="Words to look for; empty lists recent memories"
    )
    include_chats_and_documents: bool = False


class Hit(BaseModel):
    source: str
    id: str
    title: str
    text: str
    kind: str | None = None
    path: str | None = None


class SearchOut(BaseModel):
    results: list[Hit]
    note: str = ""


class MemorySearch(Tool):
    spec = ToolSpec(
        name="memory.search",
        title="Look through what JARVIS remembers",
        description="Search the user's saved memories (preferences, instructions, facts, notes, "
        "projects). Optionally past chats and indexed documents; empty query lists recent.",
        input_model=SearchArgs,
        output_model=SearchOut,
        level=PermissionLevel.READ,
        timeout_s=10,
        capability="memory",
        output_trust=TrustLevel.UNTRUSTED,  # chat and document text may quote anyone
    )

    def __init__(self, svc: MemoryService) -> None:
        self.svc = svc

    async def run(self, args: SearchArgs, ctx: ExecutionContext) -> SearchOut:
        q = args.query.strip()
        if not q:
            items = await self.svc.list(limit=20)
            return SearchOut(
                results=[Hit(source="memory", id=m.id[:8], title=m.title, text=m.content[:600],
                             kind=m.kind.value) for m in items],
                note="" if items else "Nothing is saved in memory yet.",
            )  # fmt: skip
        sources = (
            {"memory", "message", "document"} if args.include_chats_and_documents else {"memory"}
        )
        hits = await self.svc.search(q, limit=8, sources=sources)
        return SearchOut(
            results=[Hit(source=h.source, id=h.id[:8] if h.source == "memory" else h.id,
                         title=h.title, text=h.snippet[:600], kind=h.kind, path=h.path)
                     for h in hits],
            note="" if hits else "No saved memory matches those words.",
        )  # fmt: skip


class ItemArgs(StrictModel):
    kind: Kind = "fact"
    title: str = Field(max_length=MAX_TITLE, description="Short title")
    content: str = Field(max_length=2000, description="What to remember, in plain words")


class SuggestOut(BaseModel):
    suggestion_id: str | None
    status: str


class MemorySuggest(Tool):
    spec = ToolSpec(
        name="memory.suggest",
        title="Suggest something to remember",
        description="Propose saving a lasting fact, preference or instruction the user shared. "
        "Nothing is saved until the user accepts it. Do not suggest passwords or secrets.",
        input_model=ItemArgs,
        output_model=SuggestOut,
        level=PermissionLevel.READ,  # creates a pending suggestion only
        timeout_s=10,
        capability="memory",
    )

    def __init__(self, svc: MemoryService) -> None:
        self.svc = svc

    async def run(self, args: ItemArgs, ctx: ExecutionContext) -> SuggestOut:
        s = await self.svc.suggest(
            {"kind": args.kind, "title": args.title, "content": args.content},
            conversation_id=ctx.conversation_id,
        )
        if s is None:
            return SuggestOut(suggestion_id=None, status="already remembered or suggested")
        return SuggestOut(
            suggestion_id=s.id,
            status="shown to the user to accept or reject; not saved yet",
        )


class AddOut(BaseModel):
    id: str
    title: str


class MemoryAdd(Tool):
    spec = ToolSpec(
        name="memory.add",
        title="Save to memory",
        description="Save something to the user's memory. Prefer memory.suggest; use this only "
        "when the user explicitly asked to save it.",
        input_model=ItemArgs,
        output_model=AddOut,
        level=PermissionLevel.NORMAL,
        timeout_s=10,
        capability="memory",
    )

    def __init__(self, svc: MemoryService) -> None:
        self.svc = svc

    async def run(self, args: ItemArgs, ctx: ExecutionContext) -> AddOut:
        source = (
            MemorySource.USER
            if ctx.origin is TrustLevel.TRUSTED
            else MemorySource.ASSISTANT_ACCEPTED
        )
        item = await self.svc.add(
            {"kind": args.kind, "title": args.title, "content": args.content}, source=source
        )
        return AddOut(id=item.id[:8], title=item.title)


class UpdateArgs(StrictModel):
    id: str = Field(min_length=4, max_length=40, description="Memory id from memory.search")
    title: str | None = Field(default=None, max_length=MAX_TITLE)
    content: str | None = Field(default=None, max_length=2000)
    kind: Kind | None = None


class MemoryUpdateTool(Tool):
    spec = ToolSpec(
        name="memory.update",
        title="Change a memory",
        description="Correct a saved memory (title, content or kind); id from memory.search.",
        input_model=UpdateArgs,
        output_model=AddOut,
        level=PermissionLevel.NORMAL,
        timeout_s=10,
        capability="memory",
    )

    def __init__(self, svc: MemoryService) -> None:
        self.svc = svc

    async def run(self, args: UpdateArgs, ctx: ExecutionContext) -> AddOut:
        item = await self.svc.update(
            args.id,
            {"title": args.title, "content": args.content,
             "kind": MemoryKind(args.kind) if args.kind else None},
        )  # fmt: skip
        return AddOut(id=item.id[:8], title=item.title)


class DeleteArgs(StrictModel):
    id: str = Field(min_length=4, max_length=40, description="Memory id from memory.search")


class DeleteOut(BaseModel):
    forgotten: str


class MemoryDelete(Tool):
    spec = ToolSpec(
        name="memory.delete",
        title="Forget a memory",
        description="Permanently forget one saved memory. Get the id from memory.search.",
        input_model=DeleteArgs,
        output_model=DeleteOut,
        level=PermissionLevel.NORMAL,
        risks=frozenset({RiskFlag.DESTRUCTIVE}),
        supports_preview=True,
        timeout_s=10,
        capability="memory",
    )

    def __init__(self, svc: MemoryService) -> None:
        self.svc = svc

    async def preview(self, args: DeleteArgs, ctx: ExecutionContext) -> ActionPreview:
        item = await self.svc.get(args.id)
        return ActionPreview(
            summary=f"Forget “{item.title}”",
            items=[PreviewItem(action="forget", source=item.content[:300],
                               warning="This cannot be undone.")],
            reversible=False,
        )  # fmt: skip

    async def run(self, args: DeleteArgs, ctx: ExecutionContext) -> DeleteOut:
        item = await self.svc.delete(args.id)
        return DeleteOut(forgotten=item.title)


def memory_tools(svc: MemoryService) -> list[Tool]:
    return [
        MemorySearch(svc),
        MemorySuggest(svc),
        MemoryAdd(svc),
        MemoryUpdateTool(svc),
        MemoryDelete(svc),
    ]
