"""Command templates (FR-SYS-008, docs/12 §3): the only way JARVIS runs a command line.

A template fixes the program and its arguments; only typed parameters vary, and each one is
validated and inserted as ONE whole argument (no shell, so no quoting or splitting can change
what runs). Text parameters must also match an anchored pattern and may never contain shell
metacharacters, as a second line of defence. Programs run through ProcessSupervisor (Job
Object, no window, timeout, output cap) in an authorised folder.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ExecutionContext,
    PermissionLevel,
    RiskFlag,
    StrictModel,
    ToolSpec,
    TrustLevel,
)
from jarvis.tools.base import Tool

FORBIDDEN_CHARS = set("&|;$`<>\"'\r\n\x00%^")
PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
PROGRAM = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


class Param(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["int", "enum", "text", "path"]
    min: int | None = None
    max: int | None = None
    values: list[str] | None = None
    pattern: str | None = None
    optional: bool = False
    default: int | str | None = None

    @field_validator("pattern")
    @classmethod
    def _anchored(cls, v: str | None) -> str | None:
        if v is not None:
            if not (v.startswith("^") and v.endswith("$")):
                raise ValueError("text patterns must be anchored with ^ and $")
            re.compile(v)
        return v


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    exe: str
    args: list[str]
    params: dict[str, Param] = {}
    cwd: Literal["required", "optional", "none"] = "none"
    writes: bool = False
    network: bool = False
    timeout_s: float = Field(default=60, gt=0, le=3600)

    @field_validator("exe")
    @classmethod
    def _program(cls, v: str) -> str:
        if not PROGRAM.match(v) or "\\" in v or "/" in v:
            raise ValueError("exe must be a bare program name (resolved on PATH), not a path")
        return v


class TemplateFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    templates: dict[str, Template]


def load_templates(path: Path) -> tuple[dict[str, Template], str | None]:
    """Returns (templates, error). An invalid file yields no templates and a reason."""
    try:
        data = TemplateFile.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except ValidationError as exc:
        e = exc.errors()[0]
        return {}, f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}"[:200]
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return {}, str(exc).splitlines()[0][:200]
    for name, tpl in data.templates.items():
        if not NAME.match(name):
            return {}, f"template name {name!r} is invalid"
        used = {m for a in tpl.args for m in PLACEHOLDER.findall(a)}
        if used != set(tpl.params):
            return (
                {},
                f"template {name}: placeholders {sorted(used)} do not match "
                f"params {sorted(tpl.params)}",
            )
    return data.templates, None


def build_argv(tpl: Template, values: dict[str, Any], check_path) -> list[str]:
    """Validate parameter values and substitute them. ``check_path(raw) -> canonical str``."""
    unknown = set(values) - set(tpl.params)
    if unknown:
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"Unknown parameter(s): {', '.join(sorted(unknown))}."
        )
    resolved: dict[str, str | None] = {}
    for name, p in tpl.params.items():
        v = values.get(name, p.default)
        if v is None:
            if p.optional:
                resolved[name] = None
                continue
            raise JarvisError.of(ErrorCode.VALIDATION, f"Parameter {name} is required.")
        resolved[name] = _check_value(name, p, v, check_path)
    argv: list[str] = []
    for arg in tpl.args:
        names = PLACEHOLDER.findall(arg)
        if names and all(resolved[n] is None for n in names):
            continue  # optional parameter left out: drop the whole argument
        argv.append(PLACEHOLDER.sub(lambda m: resolved[m.group(1)] or "", arg))
    return argv


def _check_value(name: str, p: Param, v: Any, check_path) -> str:
    if p.type == "int":
        if isinstance(v, bool) or not isinstance(v, int):
            raise JarvisError.of(ErrorCode.VALIDATION, f"{name} must be a whole number.")
        if (p.min is not None and v < p.min) or (p.max is not None and v > p.max):
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"{name} must be between {p.min} and {p.max}."
            )
        return str(v)
    if not isinstance(v, str):
        raise JarvisError.of(ErrorCode.VALIDATION, f"{name} must be text.")
    if FORBIDDEN_CHARS & set(v):
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"{name} contains characters that are never allowed in commands."
        )
    if p.type == "enum":
        if v not in (p.values or []):
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"{name} must be one of: {', '.join(p.values or [])}."
            )
        return v
    if p.type == "text":
        if not re.fullmatch(p.pattern or r"^[A-Za-z0-9 ._-]{1,100}$", v):
            raise JarvisError.of(ErrorCode.VALIDATION, f"{name} has an unexpected format.")
        if v.startswith("-"):
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"{name} may not start with '-' (it would become an option)."
            )
        return v
    return check_path(v)  # path


class RunArgs(StrictModel):
    template: str = Field(max_length=40, description="Template name, e.g. git_status")
    params: dict[str, int | str] = Field(default_factory=dict)
    cwd: str | None = Field(default=None, description="Authorised folder to run in")


class RunResult(BaseModel):
    template: str
    argv: list[str]
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    truncated: bool


class CmdRunTemplate(Tool):
    spec = ToolSpec(
        name="cmd.run_template",
        title="Run an approved command",
        description="Run one of JARVIS's approved command templates (e.g. git_status, git_log, "
        "python_version, pytest, winget_search) with validated parameters. No other commands.",
        input_model=RunArgs,
        output_model=RunResult,
        level=PermissionLevel.NORMAL,
        timeout_s=3700,
        path_args=(("cwd", "read"),),
        scope_arg="template",
        output_trust=TrustLevel.UNTRUSTED,
    )

    def __init__(
        self, templates: dict[str, Template], procs, guard, externals=None, max_output: int = 64_000
    ) -> None:
        self.templates = templates
        self.procs = procs
        self.guard = guard
        self.externals = externals
        self.max_output = max_output

    def extra_risks(self, args: RunArgs) -> frozenset[RiskFlag]:
        tpl = self.templates.get(args.template)
        return frozenset({RiskFlag.NETWORK}) if tpl is not None and tpl.network else frozenset()

    def _resolve_exe(self, name: str) -> str:
        located = None
        if self.externals is not None:
            try:
                located = self.externals.locate(name)  # known externals (git, ffmpeg, …)
            except KeyError:
                located = None  # not tracked there: fall back to PATH
        exe = located or shutil.which(name)
        if not exe:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, f"{name} is not installed or not on PATH.")
        return exe

    def _path(self, writes: bool):
        def check(raw: str) -> str:
            c = self.guard.check(raw, "write" if writes else "read")
            if c.verdict != "inside":
                raise JarvisError.of(ErrorCode.PERMISSION_DENIED, c.reason)
            return str(c.path)

        return check

    async def run(self, args: RunArgs, ctx: ExecutionContext) -> RunResult:
        tpl = self.templates.get(args.template)
        if tpl is None:
            names = ", ".join(sorted(self.templates)) or "none"
            raise JarvisError.of(
                ErrorCode.NOT_FOUND, f"There is no template “{args.template}”. Available: {names}."
            )
        cwd: Path | None = None
        if tpl.cwd == "required" and not args.cwd:
            raise JarvisError.of(
                ErrorCode.VALIDATION, f"{args.template} needs a folder to run in (cwd)."
            )
        if args.cwd and tpl.cwd != "none":
            cwd = Path(self._path(tpl.writes)(args.cwd))  # also enforces read-and-change if writes
            if not await asyncio.to_thread(cwd.is_dir):
                raise JarvisError.of(ErrorCode.NOT_FOUND, f"{cwd} is not a folder.")
        argv = [self._resolve_exe(tpl.exe), *build_argv(tpl, args.params, self._path(tpl.writes))]
        result = await self.procs.run(
            argv, cwd=cwd, timeout=tpl.timeout_s, max_output_bytes=self.max_output
        )
        return RunResult(
            template=args.template,
            argv=[Path(argv[0]).name, *argv[1:]],
            exit_code=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            duration_s=round(result.duration_s, 2),
            truncated=result.stdout_truncated or result.stderr_truncated,
        )
