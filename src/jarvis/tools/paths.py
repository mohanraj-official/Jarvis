"""Path arguments of a tool call: find them, and put canonical paths back (docs/11 §8).

``ToolSpec.path_args`` entries name where paths live in the input model:
- ``"path"``            a ``str`` field
- ``"paths[]"``         a ``list[str]`` field: every element
- ``"items[].source"``  a list of models: that attribute of every element

The executor checks every located path with PathGuard and hands the tool a copy of the
arguments in which each path is replaced by its canonical form, so the tool acts on exactly
the path that was checked.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from jarvis.contracts.tools import PathAccess, ToolSpec


@dataclass(frozen=True)
class Located:
    field: str
    index: int | None
    attr: str | None
    raw: Any
    access: PathAccess


def parse(locator: str) -> tuple[str, bool, str | None]:
    """``"items[].source"`` → ("items", True, "source")."""
    head, _, attr = locator.partition(".")
    is_list = head.endswith("[]")
    return head.removesuffix("[]"), is_list, attr or None


def root_field(locator: str) -> str:
    return parse(locator)[0]


def locate(spec: ToolSpec, args: BaseModel) -> list[Located]:
    out: list[Located] = []
    for locator, access in spec.path_args:
        field, is_list, attr = parse(locator)
        value = getattr(args, field)
        if value is None:
            continue
        if not is_list:
            out.append(Located(field, None, None, value, access))
            continue
        for i, item in enumerate(value):
            raw = getattr(item, attr) if attr else item
            out.append(Located(field, i, attr, raw, access))
    return out


def replace(args: BaseModel, located: list[Located], canonical: list[str | None]) -> BaseModel:
    """Copy of ``args`` with each located path replaced by its canonical form (if any)."""
    data: dict[str, Any] = {name: getattr(args, name) for name in type(args).model_fields}
    for loc, new in zip(located, canonical, strict=True):
        if new is None:
            continue
        if loc.index is None:
            data[loc.field] = new
        elif loc.attr is None:
            items = list(data[loc.field])
            items[loc.index] = new
            data[loc.field] = items
        else:
            items = list(data[loc.field])
            items[loc.index] = items[loc.index].model_copy(update={loc.attr: new})
            data[loc.field] = items
    return args.model_copy(update=data)
