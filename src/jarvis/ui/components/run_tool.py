"""Developer "Run tool" panel (prompt 05 §1, §13): run any registered tool by hand. Calls go
through the same ToolExecutor as everything else (validation, policy, approval, audit)."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from jarvis.contracts.tools import ExecutionContext, ToolCall, ToolResult, ToolSpec
from jarvis.ui.components.basic import Button, Label, Select
from jarvis.ui.context import UiContext


def example_args(spec: ToolSpec, home: str) -> dict[str, Any]:
    args: dict[str, Any] = {}
    for name, field in spec.input_model.model_fields.items():
        if not field.is_required():
            continue
        args[name] = home if name in dict(spec.path_args) else ""
    return args


class RunToolPanel(QWidget):
    def __init__(self, ctx: UiContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.specs = {s.name: s for s in ctx.services.tools.specs()}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.tool = Select([(n, f"{n} — {s.title}") for n, s in self.specs.items()])
        self.tool.setAccessibleName("Tool")
        self.tool.currentIndexChanged.connect(lambda _i: self._fill_example())
        row.addWidget(self.tool, 1)
        self.run_btn = Button("Run", "primary", on_click=self.run)
        row.addWidget(self.run_btn)
        lay.addLayout(row)
        self.description = Label("", "secondary")
        self.description.setWordWrap(True)
        lay.addWidget(self.description)
        lay.addWidget(Label("Arguments (JSON)", "muted"))
        self.args = QPlainTextEdit()
        self.args.setAccessibleName("Tool arguments as JSON")
        self.args.setFixedHeight(90)
        lay.addWidget(self.args)
        lay.addWidget(Label("Result", "muted"))
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMinimumHeight(160)
        lay.addWidget(self.output)
        self._fill_example()

    def _fill_example(self) -> None:
        spec = self.specs.get(self.tool.value())
        if spec is None:
            return
        self.description.setText(f"Level {int(spec.level)} · {spec.description}")
        home = str(self.ctx.paths.root)
        self.args.setPlainText(json.dumps(example_args(spec, home), indent=2))

    def run(self) -> None:
        try:
            args = json.loads(self.args.toPlainText() or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
        except ValueError as exc:
            self.output.setPlainText(f"Invalid JSON: {exc}")
            return
        self.run_btn.setEnabled(False)
        self.output.setPlainText("Running…")
        call = ToolCall(tool=self.tool.value(), args=args)
        ctx = ExecutionContext(agent_id="user", user_intent="Run from the developer panel")
        self.ctx.bridge.call(self.ctx.services.executor.execute(call, ctx), self._show, self._error)

    def _show(self, result: ToolResult) -> None:
        self.run_btn.setEnabled(True)
        data = result.model_dump(mode="json", exclude_none=True)
        self.output.setPlainText(json.dumps(data, indent=2, ensure_ascii=False))

    def _error(self, err) -> None:
        self.run_btn.setEnabled(True)
        self.output.setPlainText(f"{err.code}: {err.message}")
