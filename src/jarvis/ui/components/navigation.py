"""Sidebar navigation and header bar (docs/13 §3, §4.1)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from jarvis.ui import icons
from jarvis.ui.components.basic import Button, IconButton, Label
from jarvis.ui.components.feedback import StatusPill
from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.manager import ThemeManager


class _NavButton(Button):
    def __init__(self, page_id: str, title: str, icon_name: str, shortcut: str | None) -> None:
        super().__init__(title, "nav", icon_name=icon_name)
        self.page_id = page_id
        self.full_title = title
        self.setCheckable(True)
        tip = f"{title} ({shortcut})" if shortcut else title
        self.setToolTip(tip)
        self.setAccessibleName(title)


class SidebarNav(QFrame):
    page_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(t.SIDEBAR_WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(t.SPACE_3, t.SPACE_4, t.SPACE_3, t.SPACE_3)
        lay.setSpacing(t.SPACE_1)

        brand = QHBoxLayout()
        brand.setSpacing(t.SPACE_2)
        self._logo = QLabel()
        brand.addWidget(self._logo)
        self._brand_text = Label("JARVIS", "heading")
        brand.addWidget(self._brand_text, 1)
        self.collapse_btn = IconButton(
            "menu", "Collapse sidebar", size=16, on_click=self.toggle_collapsed
        )
        brand.addWidget(self.collapse_btn)
        lay.addLayout(brand)
        lay.addSpacing(t.SPACE_4)

        self._items = QVBoxLayout()
        self._items.setSpacing(2)
        lay.addLayout(self._items)
        lay.addStretch(1)
        self.footer = Label("", "muted")
        self.footer.setWordWrap(True)
        lay.addWidget(self.footer)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, _NavButton] = {}
        self._group_labels: list[QLabel] = []
        self._current_group: str | None = None
        self.collapsed = False
        mgr = ThemeManager.instance()
        if mgr is not None:
            mgr.changed.connect(self._paint_logo)
        self._paint_logo()

    def _paint_logo(self, _palette: object = None) -> None:
        self._logo.setPixmap(icons.pixmap("logo", ThemeManager.current_palette().accent, 22))

    def add_page(
        self, page_id: str, title: str, icon_name: str, group: str, shortcut: str | None = None
    ) -> None:
        if group != self._current_group:
            if self._current_group is not None:
                self._items.addSpacing(t.SPACE_3)
            cap = Label(group.upper(), "caption")
            cap.setContentsMargins(t.SPACE_3, 0, 0, t.SPACE_1)
            self._items.addWidget(cap)
            self._group_labels.append(cap)
            self._current_group = group
        btn = _NavButton(page_id, title, icon_name, shortcut)
        btn.clicked.connect(lambda: self.page_selected.emit(page_id))
        self._group.addButton(btn)
        self._items.addWidget(btn)
        self._buttons[page_id] = btn

    def set_current(self, page_id: str) -> None:
        btn = self._buttons.get(page_id)
        if btn is not None:
            btn.setChecked(True)

    def page_ids(self) -> list[str]:
        return list(self._buttons)

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self.collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self.collapsed = collapsed
        self.setFixedWidth(t.SIDEBAR_COLLAPSED_WIDTH if collapsed else t.SIDEBAR_WIDTH)
        self._brand_text.setVisible(not collapsed)
        self._logo.setVisible(not collapsed)
        self.footer.setVisible(not collapsed)
        for lbl in self._group_labels:
            lbl.setVisible(not collapsed)
        for btn in self._buttons.values():
            btn.setText("" if collapsed else btn.full_title)
        self.collapse_btn.setToolTip("Expand sidebar" if collapsed else "Collapse sidebar")


class HeaderBar(QFrame):
    tasks_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HeaderBar")
        self.setFixedHeight(t.HEADER_HEIGHT)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(t.SPACE_6, 0, t.SPACE_4, 0)
        lay.setSpacing(t.SPACE_2)
        self.title = Label("", "heading")
        lay.addWidget(self.title)
        lay.addStretch(1)
        self.ai_pill = StatusPill("AI engine: not set up", "neutral")
        lay.addWidget(self.ai_pill)
        self.tasks_btn = Button(
            "No active tasks", "ghost", icon_name="tasks", on_click=self.tasks_clicked.emit
        )
        self.tasks_btn.setToolTip("Open Tasks")
        lay.addWidget(self.tasks_btn)
        self.extra = QHBoxLayout()
        self.extra.setSpacing(t.SPACE_1)
        lay.addLayout(self.extra)

    def set_title(self, text: str) -> None:
        self.title.setText(text)

    def set_active_tasks(self, count: int) -> None:
        self.tasks_btn.setText(
            "No active tasks"
            if count == 0
            else f"{count} task running"
            if count == 1
            else f"{count} tasks running"
        )
        self.tasks_btn.set_icon_name("tasks")

    def add_action(self, widget: QWidget) -> None:
        self.extra.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
