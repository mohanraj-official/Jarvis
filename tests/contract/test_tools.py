"""Tool contract suite (docs/11 §7): every registered tool must pass."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from jarvis.contracts.tools import (
    TOOL_NAME,
    ExecutionContext,
    PermissionLevel,
    RiskFlag,
    StrictModel,
    ToolSpec,
)
from jarvis.security.policy import load_policy
from jarvis.tools.base import Tool, validate_spec
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.dev import dev_tools
from jarvis.tools.builtin.image import image_tools
from jarvis.tools.builtin.media import media_tools
from jarvis.tools.builtin.memory import memory_tools
from jarvis.tools.builtin.vision import vision_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.unit
TOOLS = [
    *builtin_tools(Limits(), undo=UndoStore(None), guard=object(), procs=object(), templates={},
                   elevation=object()),  # type: ignore[arg-type]
    *web_tools(None, Path("."), Path(".")),
    *memory_tools(None),
    *vision_tools(None),
    *dev_tools(None),
    *image_tools(None, None),
    *media_tools(None),  # type: ignore[arg-type]
]  # fmt: skip
POLICY = load_policy(Path(__file__).resolve().parents[2] / "config" / "permission_policy.toml")


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.spec.name)
def test_builtin_tool_contract(tool: Tool) -> None:
    spec = tool.spec
    validate_spec(tool)
    assert TOOL_NAME.match(spec.name)
    assert spec.input_model.model_config.get("extra") == "forbid"
    assert 0 < spec.timeout_s <= 7200
    assert len(spec.description) <= 400
    assert spec.level in (PermissionLevel.READ, PermissionLevel.NORMAL, PermissionLevel.ELEVATED)
    if RiskFlag.DESTRUCTIVE in spec.risks or spec.batch:
        assert spec.supports_preview, "destructive and batch tools must preview"
    with pytest.raises(ValidationError):
        spec.input_model.model_validate({"definitely_not_a_field": 1})


def test_registry_names_are_unique() -> None:
    reg = ToolRegistry(TOOLS)
    with pytest.raises(ValueError, match="already registered"):
        reg.register(TOOLS[0])
    assert len(reg) == len(TOOLS)


@pytest.mark.parametrize("tool", TOOLS, ids=lambda t: t.spec.name)
def test_every_builtin_tool_has_a_policy_rule(tool: Tool) -> None:
    """A tool without a rule is denied by default; shipping one is a bug (found with fs.undo)."""
    assert not POLICY.safe_mode, POLICY.error
    match = POLICY.rule_for(tool.spec.name)
    assert match is not None, f"{tool.spec.name} has no rule in permission_policy.toml"
    assert match[1].default != "deny"
    # docs/12 §1: NETWORK alone does not force a question (read-only web tools are allowed,
    # under the web domain policy); any other risk or level >= 2 must ask.
    if tool.spec.level >= PermissionLevel.NORMAL or (tool.spec.risks - {RiskFlag.NETWORK}):
        assert match[1].default == "ask", f"{tool.spec.name} would run without asking ({match[0]})"


class Loose(BaseModel):  # extra fields allowed: must be refused
    x: int = 0


class Strict(StrictModel):
    path: str = ""


class Out(BaseModel):
    pass


def _tool(**kw) -> Tool:
    name = kw.pop("name", "t.x")
    inp = kw.pop("inp", Strict)

    class T(Tool):
        spec = ToolSpec(
            name=name,
            title="t",
            description="t",
            input_model=inp,
            output_model=Out,
            level=PermissionLevel.NORMAL,
            **kw,
        )

        async def run(self, args, ctx: ExecutionContext):
            return Out()

    return T()


@pytest.mark.parametrize(
    "kw,msg",
    [
        ({"inp": Loose}, "forbid unknown fields"),
        ({"risks": frozenset({RiskFlag.DESTRUCTIVE})}, "must support preview"),
        ({"batch": True}, "must support preview"),
        ({"supports_preview": True}, "preview\\(\\) is not implemented"),
        ({"undoable": True}, "must return an undo_id"),
        ({"path_args": (("nope", "read"),)}, "not an input field"),
    ],
)
def test_bad_specs_are_refused_at_registration(kw, msg) -> None:
    with pytest.raises(ValueError, match=msg):
        ToolRegistry([_tool(**kw)])


def test_raw_command_field_is_refused() -> None:
    class Cmd(StrictModel):
        command: str

    with pytest.raises(ValueError, match="raw command"):
        ToolRegistry([_tool(inp=Cmd)])


@pytest.mark.parametrize("name", ["Fs.list", "fs", "fs.", "fs..x", "fs.List", "1fs.x", "fs.x-y"])
def test_tool_name_format(name: str) -> None:
    with pytest.raises(ValidationError):
        ToolSpec(
            name=name, title="t", description="t", input_model=Strict, output_model=Out, level=1
        )  # type: ignore[arg-type]
