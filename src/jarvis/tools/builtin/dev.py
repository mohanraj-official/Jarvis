"""Software development tools (docs/09 M11, FR-DEV-001…010).

Reading and proposing change nothing (allowed); applying patches, creating projects, running
commands and git writes are asked; push/pull and GitHub calls are asked every time
(EXTERNAL_COMMUNICATION). Paths are always relative to a registered code workspace. Command
output and file contents are untrusted.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolCall,
    ToolSpec,
    TrustLevel,
)
from jarvis.dev.service import DevWorkspaceService
from jarvis.tools.base import Tool

WS = Field(
    default=None, max_length=200, description="Project name or folder (optional if only one)"
)
NET_EXT = frozenset({RiskFlag.NETWORK, RiskFlag.EXTERNAL_COMMUNICATION})


class _Dev(Tool):
    def __init__(self, svc: DevWorkspaceService) -> None:
        self.svc = svc


# -- reading -----------------------------------------------------------------------------------
class OverviewArgs(StrictModel):
    workspace: str | None = WS


class OverviewOut(BaseModel):
    workspace: str
    overview: str
    workspaces: list[str]


class DevOverview(_Dev):
    spec = ToolSpec(
        name="dev.overview", title="Look at a code project",
        description="Overview of a registered code project: files, languages, key files, entry "
        "points, tree. Also lists the registered projects.",
        input_model=OverviewArgs, output_model=OverviewOut, level=PermissionLevel.READ, timeout_s=60,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: OverviewArgs, ctx: ExecutionContext) -> OverviewOut:
        ws, _root = await self.svc.resolve(args.workspace)
        o = await self.svc.overview(ws.id)
        return OverviewOut(workspace=ws.label, overview=o.text(),
                           workspaces=[w.label for w in await self.svc.workspaces()])  # fmt: skip


class SearchArgs(StrictModel):
    workspace: str | None = WS
    pattern: str = Field(
        min_length=1,
        max_length=200,
        description="Text or regex to find; or a Python name with symbols=true",
    )
    regex: bool = False
    symbols: bool = Field(
        default=False, description="Find Python class/function definitions by name"
    )
    glob: str | None = Field(
        default=None, max_length=60, description="Only files matching, e.g. *.py"
    )


class SearchOut(BaseModel):
    results: list[str]
    truncated: bool


class DevSearchCode(_Dev):
    spec = ToolSpec(
        name="dev.search_code", title="Search the code",
        description="Search a code project for text/regex, or Python definitions (symbols=true). "
        "Returns path:line: text.",
        input_model=SearchArgs, output_model=SearchOut, level=PermissionLevel.READ, timeout_s=60,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: SearchArgs, ctx: ExecutionContext) -> SearchOut:
        if args.symbols:
            syms = await self.svc.symbols(args.workspace, args.pattern)
            return SearchOut(results=[f"{s.path}:{s.line}: {s.kind} {s.signature}" for s in syms[:100]],
                             truncated=len(syms) > 100)  # fmt: skip
        matches, more = await self.svc.search(
            args.workspace, args.pattern, regex=args.regex, glob=args.glob
        )
        return SearchOut(results=[f"{m.path}:{m.line}: {m.text}" for m in matches], truncated=more)


class ReadArgs(StrictModel):
    workspace: str | None = WS
    paths: list[str] = Field(
        min_length=1, max_length=5, description="Files relative to the project"
    )
    start: int = Field(default=1, ge=1)
    end: int | None = Field(default=None, ge=1)


class ReadOut(BaseModel):
    files: list[dict]


class DevReadFiles(_Dev):
    spec = ToolSpec(
        name="dev.read_files", title="Read project files",
        description="Read up to 5 files of a code project with line numbers (copy exact lines "
        "from here when proposing edits). Secret files (.env, keys) are never read.",
        input_model=ReadArgs, output_model=ReadOut, level=PermissionLevel.READ, timeout_s=30,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: ReadArgs, ctx: ExecutionContext) -> ReadOut:
        out = []
        for p in args.paths:
            try:
                out.append(await self.svc.read(args.workspace, p, args.start, args.end))
            except JarvisError as exc:
                out.append({"path": p, "error": exc.info.message})
        return ReadOut(files=out)


# -- patches -----------------------------------------------------------------------------------
class Edit(StrictModel):
    path: str = Field(max_length=300)
    find: str | None = Field(default=None, description="Exact existing text to replace")
    replace: str | None = None
    content: str | None = Field(default=None, description="Full content for a NEW file")


class ProposeArgs(StrictModel):
    workspace: str | None = WS
    summary: str = Field(max_length=300, description="What the change does")
    edits: list[Edit] | None = Field(
        default=None, max_length=30, description="Preferred: find/replace edits"
    )
    diff: str | None = Field(default=None, max_length=200_000, description="Or a unified diff")


class ProposeOut(BaseModel):
    patch_id: str
    files: list[str]
    added: int
    removed: int
    diff: str
    note: str = "Not applied yet. The user reviews it; apply with dev.apply_patch."


class DevProposePatch(_Dev):
    spec = ToolSpec(
        name="dev.propose_patch", title="Propose a code change",
        description="Prepare a change as a reviewed patch (nothing is written). Use edits "
        "[{path, find, replace}] with exact text from dev.read_files, or {path, content} for new files.",
        input_model=ProposeArgs, output_model=ProposeOut, level=PermissionLevel.READ, timeout_s=60,
        capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: ProposeArgs, ctx: ExecutionContext) -> ProposeOut:
        edits = [e.model_dump(exclude_none=True) for e in args.edits] if args.edits else None
        prop = await self.svc.propose(
            args.workspace, diff=args.diff, edits=edits, summary=args.summary
        )
        diff = "".join(f.diff for f in prop.files)
        return ProposeOut(patch_id=prop.id, files=[f.path for f in prop.files],
                          added=sum(f.added for f in prop.files), removed=sum(f.removed for f in prop.files),
                          diff=diff[:6000])  # fmt: skip


class ApplyArgs(StrictModel):
    patch_id: str = Field(max_length=40)
    files: list[str] | None = Field(default=None, description="Only these files (default: all)")


class ApplyOut(BaseModel):
    applied: list[str]
    note: str = "Originals backed up; the patch can be reverted on the Code page."


class DevApplyPatch(_Dev):
    spec = ToolSpec(
        name="dev.apply_patch", title="Apply a code change",
        description="Apply a proposed patch (after the user approves). Files are backed up first.",
        input_model=ApplyArgs, output_model=ApplyOut, level=PermissionLevel.NORMAL, timeout_s=60,
        capability="dev_agent", supports_preview=True,
    )  # fmt: skip

    async def preview(self, args: ApplyArgs, ctx: ExecutionContext) -> ActionPreview:
        prop = self.svc.proposal(args.patch_id)
        files = [f for f in prop.files if not args.files or f.path in args.files]
        return ActionPreview(
            summary=f"{prop.summary} ({len(files)} file(s), {prop.risk})",
            items=[PreviewItem(action="delete" if f.new_content is None else "create" if f.old_sha is None else "change",
                               target=f.path, warning=f"+{f.added} −{f.removed}") for f in files],
            reversible=True,
        )  # fmt: skip

    async def run(self, args: ApplyArgs, ctx: ExecutionContext) -> ApplyOut:
        actor = "assistant" if ctx.agent_id != "user" else "user"
        return ApplyOut(applied=await self.svc.apply(args.patch_id, args.files, actor=actor))


class RevertArgs(StrictModel):
    patch_id: str = Field(max_length=40)


class RevertOut(BaseModel):
    reverted: list[str]


class DevRevertPatch(_Dev):
    spec = ToolSpec(
        name="dev.revert_patch", title="Undo an applied code change",
        description="Restore the files changed by an applied patch from its backup.",
        input_model=RevertArgs, output_model=RevertOut, level=PermissionLevel.NORMAL, timeout_s=60,
        capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: RevertArgs, ctx: ExecutionContext) -> RevertOut:
        return RevertOut(reverted=await self.svc.revert(args.patch_id))


# -- projects, runs, fixes -----------------------------------------------------------------------
class CreateArgs(StrictModel):
    template: Literal["python_package", "fastapi_service", "static_site", "pyside6_app"]
    name: str = Field(max_length=60)
    parent: str = Field(description="Folder to create the project in (read-and-change location)")


class CreateOut(BaseModel):
    workspace: str
    path: str
    files: list[str]
    next: str = "Install dependencies with dev.run uv_sync, then run tests with dev.run pytest."


class DevCreateProject(_Dev):
    spec = ToolSpec(
        name="dev.create_project", title="Create a code project",
        description="Create a project from a template (python_package, fastapi_service, "
        "static_site, pyside6_app) in a new folder, and register it.",
        input_model=CreateArgs, output_model=CreateOut, level=PermissionLevel.NORMAL, timeout_s=60,
        capability="dev_agent", path_args=(("parent", "write"),), scope_arg="template",
    )  # fmt: skip

    async def run(self, args: CreateArgs, ctx: ExecutionContext) -> CreateOut:
        ws, files = await self.svc.create_project(args.template, args.name, args.parent)
        return CreateOut(workspace=ws.label, path=ws.path, files=files)


class RunArgs(StrictModel):
    workspace: str | None = WS
    template: str = Field(max_length=40, description="pytest, pytest_failed_first, ruff_check, "
                          "ruff_format_check, python_script, uv_venv, uv_sync, uv_add, uv_add_dev")  # fmt: skip
    params: dict[str, int | str] = Field(default_factory=dict)


class RunOut(BaseModel):
    exit_code: int | None
    seconds: float
    status: str
    tests: str | None
    output: str
    truncated: bool


class DevRun(_Dev):
    spec = ToolSpec(
        name="dev.run", title="Run a project command",
        description="Run an approved command in a code project (tests, lint, scripts, uv "
        "environment). Output streams to the Code page; pytest results are summarised.",
        input_model=RunArgs, output_model=RunOut, level=PermissionLevel.NORMAL, timeout_s=3700,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED, scope_arg="template",
    )  # fmt: skip

    def extra_risks(self, args: RunArgs) -> frozenset[RiskFlag]:
        t = self.svc.templates.get(args.template)
        return frozenset({RiskFlag.NETWORK}) if t is not None and t.network else frozenset()

    async def run(self, args: RunArgs, ctx: ExecutionContext) -> RunOut:
        r = await self.svc.run_command(args.workspace, args.template, args.params)
        return RunOut(exit_code=r.exit_code, seconds=r.seconds, status=r.status,
                      tests=r.report.text() if r.report else None, output=r.output, truncated=r.truncated)  # fmt: skip


class FixArgs(StrictModel):
    workspace: str | None = WS
    target: str | None = Field(default=None, description="Test file or folder (default: all)")


class FixOut(BaseModel):
    result: str
    rounds: int
    details: dict


class DevFixTests(_Dev):
    spec = ToolSpec(
        name="dev.fix_tests", title="Fix failing tests",
        description="Debug loop: run the tests, propose a fix for failures, apply it after the "
        "user approves, run again (at most 3 rounds).",
        input_model=FixArgs, output_model=FixOut, level=PermissionLevel.NORMAL, timeout_s=3600,
        resource_class="llm", capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: FixArgs, ctx: ExecutionContext) -> FixOut:
        executor = self.svc.executor
        if executor is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "The tool engine is not ready.")

        async def approve(prop) -> bool:
            # Each patch goes through the normal approval (asked every time: test output is
            # untrusted, so no grants apply).
            from jarvis.contracts.tools import ExecutionContext as Ctx

            res = await executor.execute(
                ToolCall(tool="dev.apply_patch", args={"patch_id": prop.id}),
                Ctx(agent_id="dev.fix_tests", origin=TrustLevel.UNTRUSTED,
                    conversation_id=ctx.conversation_id, task_id=ctx.task_id,
                    untrusted_sources=["test output"], user_intent=ctx.user_intent),
            )  # fmt: skip
            return res.status == "ok"

        r = await self.svc.fix_tests(args.workspace, approve, target=args.target)
        return FixOut(result=r["result"], rounds=r["rounds"], details={k: v for k, v in r.items()
                                                                        if k not in ("result", "rounds")})  # fmt: skip


class GenerateArgs(StrictModel):
    workspace: str | None = WS
    kind: Literal["readme", "tests"]
    paths: list[str] = Field(
        default_factory=list, max_length=4, description="Source files to base it on"
    )


class DevGenerate(_Dev):
    spec = ToolSpec(
        name="dev.generate", title="Draft a README or tests",
        description="Draft a README or a pytest file for given source files, as a proposed patch "
        "(nothing written until applied).",
        input_model=GenerateArgs, output_model=ProposeOut, level=PermissionLevel.READ, timeout_s=900,
        resource_class="llm", capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: GenerateArgs, ctx: ExecutionContext) -> ProposeOut:
        prop = await self.svc.generate(args.workspace, args.kind, args.paths)
        f = prop.files[0]
        return ProposeOut(
            patch_id=prop.id, files=[f.path], added=f.added, removed=f.removed, diff=f.diff[:6000]
        )


# -- git -----------------------------------------------------------------------------------------
class GitArgs(StrictModel):
    workspace: str | None = WS


class TextOut(BaseModel):
    text: str
    truncated: bool = False


class GitStatusTool(_Dev):
    spec = ToolSpec(
        name="git.status", title="Git status", description="Branch, tracking and changed files.",
        input_model=GitArgs, output_model=TextOut, level=PermissionLevel.READ, timeout_s=30,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,  # file names come from outside
    )  # fmt: skip

    async def run(self, args: GitArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        return TextOut(text=(await self.svc.git.status(root)).text())


class GitDiffArgs(StrictModel):
    workspace: str | None = WS
    path: str | None = None
    staged: bool = False


class GitDiffTool(_Dev):
    spec = ToolSpec(
        name="git.diff", title="Git diff", description="Uncommitted (or staged) changes as a diff.",
        input_model=GitDiffArgs, output_model=TextOut, level=PermissionLevel.READ, timeout_s=30,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: GitDiffArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        text, more = await self.svc.git.diff(root, args.path, args.staged)
        return TextOut(text=text or "(no changes)", truncated=more)


class GitLogArgs(StrictModel):
    workspace: str | None = WS
    count: int = Field(default=10, ge=1, le=100)


class GitLogTool(_Dev):
    spec = ToolSpec(
        name="git.log", title="Git history", description="Recent commits (hash, date, author, subject).",
        input_model=GitLogArgs, output_model=TextOut, level=PermissionLevel.READ, timeout_s=30,
        capability="dev_agent", output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: GitLogArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        rows = await self.svc.git.log(root, args.count)
        return TextOut(text="\n".join(" ".join(r) for r in rows) or "(no commits yet)")


class GitAddArgs(StrictModel):
    workspace: str | None = WS
    paths: list[str] = Field(min_length=1, max_length=200, description="Files, or ['.'] for all")


class GitAddTool(_Dev):
    spec = ToolSpec(
        name="git.add", title="Stage changes", description="Stage files for the next commit.",
        input_model=GitAddArgs, output_model=TextOut, level=PermissionLevel.NORMAL, timeout_s=30,
        capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: GitAddArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        await self.svc.git.add(root, args.paths)
        return TextOut(text=(await self.svc.git.status(root)).text())


class GitCommitArgs(StrictModel):
    workspace: str | None = WS
    message: str = Field(min_length=1, max_length=5000)


class GitCommitTool(_Dev):
    spec = ToolSpec(
        name="git.commit", title="Commit", description="Commit the staged changes with a message.",
        input_model=GitCommitArgs, output_model=TextOut, level=PermissionLevel.NORMAL, timeout_s=60,
        capability="dev_agent", supports_preview=True,
    )  # fmt: skip

    async def preview(self, args: GitCommitArgs, ctx: ExecutionContext) -> ActionPreview:
        _ws, root = await self.svc.resolve(args.workspace)
        staged = await self.svc.git.call(root, "diff", "--cached", "--stat")
        return ActionPreview(summary=f"Commit: {args.message.splitlines()[0][:100]}",
                             items=[PreviewItem(action="commit", target=ln.strip())
                                    for ln in staged.stdout.splitlines()[-30:] if ln.strip()])  # fmt: skip

    async def run(self, args: GitCommitArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        return TextOut(text=f"Committed {await self.svc.git.commit(root, args.message)}")


class GitBranchArgs(StrictModel):
    workspace: str | None = WS
    name: str = Field(max_length=100)
    create: bool = Field(default=False, description="Create the branch (and switch to it)")


class GitBranchTool(_Dev):
    spec = ToolSpec(
        name="git.branch", title="Create or switch branch",
        description="Create a new branch (create=true) or switch to an existing one.",
        input_model=GitBranchArgs, output_model=TextOut, level=PermissionLevel.NORMAL, timeout_s=30,
        capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: GitBranchArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        if args.create:
            return TextOut(
                text=f"Created and switched to {await self.svc.git.create_branch(root, args.name)}"
            )
        return TextOut(text=f"Switched to {await self.svc.git.checkout(root, args.name)}")


class GitRemoteArgs(StrictModel):
    workspace: str | None = WS
    remote: str | None = Field(default=None, max_length=50)
    branch: str | None = Field(default=None, max_length=100)


class GitPushTool(_Dev):
    spec = ToolSpec(
        name="git.push", title="Push to the remote",
        description="Send commits to the remote repository (asked every time; never forced).",
        input_model=GitRemoteArgs, output_model=TextOut, level=PermissionLevel.NORMAL, timeout_s=240,
        risks=NET_EXT, capability="dev_agent", supports_preview=True,
    )  # fmt: skip

    async def preview(self, args: GitRemoteArgs, ctx: ExecutionContext) -> ActionPreview:
        _ws, root = await self.svc.resolve(args.workspace)
        info = await self.svc.git.outgoing(root, args.remote, args.branch)
        head = f"Push {info['branch']} to {info['remote']} ({info['url']})"
        if info["new_branch"]:
            head += " as a new branch"
        items = [PreviewItem(action="commit", target=c) for c in info["commits"][:30]]
        if not items:
            items = [PreviewItem(action="nothing", target="No new commits to push")]
        return ActionPreview(summary=head, items=items, reversible=False)

    async def run(self, args: GitRemoteArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        info = await self.svc.git.push(root, args.remote, args.branch)
        return TextOut(
            text=f"Pushed {len(info['commits'])} commit(s) of {info['branch']} to {info['remote']}.\n{info['output']}"
        )


class GitPullTool(_Dev):
    spec = ToolSpec(
        name="git.pull", title="Pull from the remote",
        description="Fetch and fast-forward from the remote (asked every time; never merges or rebases).",
        input_model=GitRemoteArgs, output_model=TextOut, level=PermissionLevel.NORMAL, timeout_s=240,
        risks=frozenset({RiskFlag.NETWORK, RiskFlag.EXTERNAL_COMMUNICATION}), capability="dev_agent",
        output_trust=TrustLevel.UNTRUSTED,
    )  # fmt: skip

    async def run(self, args: GitRemoteArgs, ctx: ExecutionContext) -> TextOut:
        _ws, root = await self.svc.resolve(args.workspace)
        info = await self.svc.git.pull(root, args.remote, args.branch)
        return TextOut(text=f"Pulled {info['branch']} from {info['remote']}.\n{info['output']}")


# -- GitHub (optional) ---------------------------------------------------------------------------------
class RepoArgs(StrictModel):
    name: str = Field(max_length=100)
    private: bool = True
    description: str = Field(default="", max_length=300)


class IssueArgs(StrictModel):
    repo: str = Field(max_length=140, description="owner/name")
    title: str = Field(max_length=250)
    body: str = Field(default="", max_length=20000)


class PrArgs(StrictModel):
    repo: str = Field(max_length=140, description="owner/name")
    head: str = Field(max_length=100)
    base: str = Field(default="main", max_length=100)
    title: str = Field(max_length=250)
    body: str = Field(default="", max_length=20000)


class DictOut(BaseModel):
    result: dict


class _GitHubTool(_Dev):
    def _gh(self):
        if self.svc.github is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "GitHub support is not available.")
        return self.svc.github


class GitHubCreateRepo(_GitHubTool):
    spec = ToolSpec(
        name="github.create_repo", title="Create a GitHub repository",
        description="Create a repository on the user's GitHub account (private by default).",
        input_model=RepoArgs, output_model=DictOut, level=PermissionLevel.NORMAL, timeout_s=60,
        risks=NET_EXT, capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: RepoArgs, ctx: ExecutionContext) -> DictOut:
        return DictOut(
            result=await self._gh().create_repo(args.name, args.private, args.description)
        )


class GitHubCreateIssue(_GitHubTool):
    spec = ToolSpec(
        name="github.create_issue", title="Create a GitHub issue",
        description="Open an issue in owner/name.", input_model=IssueArgs, output_model=DictOut,
        level=PermissionLevel.NORMAL, timeout_s=60, risks=NET_EXT, capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: IssueArgs, ctx: ExecutionContext) -> DictOut:
        return DictOut(result=await self._gh().create_issue(args.repo, args.title, args.body))


class GitHubCreatePr(_GitHubTool):
    spec = ToolSpec(
        name="github.create_pr", title="Open a pull request",
        description="Open a pull request head → base in owner/name.", input_model=PrArgs,
        output_model=DictOut, level=PermissionLevel.NORMAL, timeout_s=60, risks=NET_EXT,
        capability="dev_agent",
    )  # fmt: skip

    async def run(self, args: PrArgs, ctx: ExecutionContext) -> DictOut:
        return DictOut(
            result=await self._gh().create_pr(
                args.repo, args.head, args.base, args.title, args.body
            )
        )


def dev_tools(svc: DevWorkspaceService) -> list[Tool]:
    return [
        DevOverview(svc), DevSearchCode(svc), DevReadFiles(svc), DevProposePatch(svc),
        DevApplyPatch(svc), DevRevertPatch(svc), DevCreateProject(svc), DevRun(svc),
        DevFixTests(svc), DevGenerate(svc), GitStatusTool(svc), GitDiffTool(svc), GitLogTool(svc),
        GitAddTool(svc), GitCommitTool(svc), GitBranchTool(svc), GitPushTool(svc), GitPullTool(svc),
        GitHubCreateRepo(svc), GitHubCreateIssue(svc), GitHubCreatePr(svc),
    ]  # fmt: skip
