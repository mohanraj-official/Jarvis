"""Tool base class and registration-time checks (docs/11 §3, FR-SEC-001).

Implement ``run`` (and ``preview`` when the spec says ``supports_preview``). Raise
``ToolError`` / ``JarvisError`` for expected failures; anything else becomes ``E_INTERNAL`` with
a trace id. **Only ``tools/executor.py`` may call ``run``** (static test in tests/security).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

from pydantic import BaseModel

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import ActionPreview, ExecutionContext, RiskFlag, ToolSpec

ToolError = JarvisError  # docs/11 §2 calls it ToolError; same type

# Input fields that would let a caller pass a raw command line (NFR-SEC-003).
COMMAND_FIELD_NAMES = {
    "command",
    "cmd",
    "shell",
    "script",
    "powershell",
    "commandline",
    "cmdline",
    "exec",
}


class Tool(ABC):
    spec: ClassVar[ToolSpec]

    async def precheck(self, args: Any, ctx: ExecutionContext) -> None:
        """Refusals that do not depend on the user's answer (e.g. a form's send button via
        web.click). The executor runs this before the policy decision and any approval, so
        nobody is asked to approve something that would be refused anyway."""
        return None

    def scope_target(self, args: Any) -> str | None:
        """What a grant for this call is scoped to (app, template, website…). Default: the
        value of ``spec.scope_arg``; web tools override it with the site's domain."""
        return str(getattr(args, self.spec.scope_arg)) if self.spec.scope_arg else None

    def extra_risks(self, args: Any) -> frozenset[RiskFlag]:
        """Risks that depend on the arguments (e.g. opening a program, not a document)."""
        return frozenset()

    async def preview(self, args: Any, ctx: ExecutionContext) -> ActionPreview:
        raise JarvisError.of(ErrorCode.INTERNAL, f"{self.spec.name} has no preview.")

    @abstractmethod
    async def run(self, args: Any, ctx: ExecutionContext) -> BaseModel: ...

    async def undo(self, journal: dict[str, Any], ctx: ExecutionContext) -> None:
        raise JarvisError.of(ErrorCode.UNAVAILABLE, f"{self.spec.name} cannot be undone.")


def validate_spec(tool: Tool) -> None:
    """Raise ValueError if a tool's spec breaks the contract. Called at registration."""
    spec = getattr(tool, "spec", None)
    if not isinstance(spec, ToolSpec):
        raise ValueError(f"{type(tool).__name__} has no ToolSpec")
    config = spec.input_model.model_config
    if config.get("extra") != "forbid":
        raise ValueError(f"{spec.name}: input model must forbid unknown fields (extra='forbid')")
    if (RiskFlag.DESTRUCTIVE in spec.risks or spec.batch) and not spec.supports_preview:
        raise ValueError(f"{spec.name}: destructive or batch tools must support preview")
    if spec.supports_preview and type(tool).preview is Tool.preview:
        raise ValueError(f"{spec.name}: supports_preview is set but preview() is not implemented")
    if spec.undoable and "undo_id" not in spec.output_model.model_fields:
        raise ValueError(f"{spec.name}: undoable tools must return an undo_id (see fs.undo)")
    fields = spec.input_model.model_fields
    for name, f in fields.items():
        if name.lower() in COMMAND_FIELD_NAMES and f.annotation in (str, str | None):
            raise ValueError(f"{spec.name}: field {name!r} would accept a raw command string")
    if spec.scope_arg is not None and spec.scope_arg not in fields:
        raise ValueError(f"{spec.name}: scope_arg {spec.scope_arg!r} is not an input field")
    for locator, _access in spec.path_args:
        name = locator.partition(".")[0].removesuffix("[]")
        if name not in fields:
            raise ValueError(f"{spec.name}: path argument {name!r} is not an input field")
