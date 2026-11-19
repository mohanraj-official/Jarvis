"""Qt stylesheet generated from tokens. Widgets select styles through object names and
dynamic properties (``variant``, ``tone``, ``role``) — never through inline colours."""

from __future__ import annotations

from jarvis.ui.theme import tokens as t
from jarvis.ui.theme.tokens import Palette


def _fam(families: list[str]) -> str:
    return ", ".join(f'"{f}"' for f in families)


def build_qss(p: Palette) -> str:
    rc, rcard = t.RADIUS_CONTROL, t.RADIUS_CARD
    return f"""
* {{
    font-family: {_fam(t.FONT_FAMILY)};
    font-size: {t.FONT_BODY}pt;
    color: {p.text_primary};
    outline: none;
}}
QWidget#AppRoot, QMainWindow, QDialog {{ background: {p.bg_app}; }}
QWidget#ContentArea {{ background: {p.bg_app}; }}
QToolTip {{
    background: {p.bg_elevated}; color: {p.text_primary};
    border: 1px solid {p.border_strong}; border-radius: {rc}px; padding: 4px 8px;
}}

/* ---------- typography ---------- */
QLabel {{ background: transparent; }}
QLabel[role="display"] {{ font-family: {_fam(t.FONT_FAMILY_DISPLAY)}; font-size: {t.FONT_XXL}pt; font-weight: 600; }}
QLabel[role="title"] {{ font-family: {_fam(t.FONT_FAMILY_DISPLAY)}; font-size: {t.FONT_XL}pt; font-weight: 600; }}
QLabel[role="heading"] {{ font-size: {t.FONT_MD}pt; font-weight: 600; }}
QLabel[role="secondary"] {{ color: {p.text_secondary}; }}
QLabel[role="muted"] {{ color: {p.text_muted}; font-size: {t.FONT_SM}pt; }}
QLabel[role="caption"] {{ color: {p.text_muted}; font-size: {t.FONT_XS}pt; font-weight: 600; }}
QLabel[role="mono"] {{ font-family: {_fam(t.FONT_MONO)}; font-size: {t.FONT_SM}pt; color: {p.text_secondary}; }}
QLabel[role="error"] {{ color: {p.danger}; font-size: {t.FONT_SM}pt; }}
QLabel#KeyCap {{
    font-family: {_fam(t.FONT_MONO)}; font-size: {t.FONT_XS}pt; color: {p.text_secondary};
    border: 1px solid {p.border_strong}; border-bottom-width: 2px; border-radius: 4px;
    padding: 0px 5px; background: {p.bg_elevated};
}}
QLabel[role="metric"] {{ font-family: {_fam(t.FONT_FAMILY_DISPLAY)}; font-size: {t.FONT_XL}pt; font-weight: 600; }}

/* ---------- buttons ---------- */
QPushButton {{
    border-radius: {rc}px; padding: 7px 14px; font-weight: 600;
    border: 1px solid {p.border_strong}; background: {p.bg_elevated}; color: {p.text_primary};
}}
QPushButton:hover {{ background: {p.bg_hover}; }}
QPushButton:pressed {{ background: {p.bg_pressed}; }}
QPushButton:focus {{ border: 1px solid {p.focus_ring}; }}
QPushButton:disabled {{ color: {p.text_disabled}; border-color: {p.border_subtle}; background: {p.bg_surface}; }}
QPushButton[variant="primary"] {{ background: {p.accent_fill}; color: {p.accent_fg}; border: 1px solid {p.accent_fill}; }}
QPushButton[variant="primary"]:hover {{ background: {p.accent_hover}; border-color: {p.accent_hover}; }}
QPushButton[variant="primary"]:pressed {{ background: {p.accent_pressed}; }}
QPushButton[variant="primary"]:focus {{ border: 1px solid {p.focus_ring}; }}
QPushButton[variant="primary"]:disabled {{ background: {p.bg_hover}; color: {p.text_disabled}; border-color: {p.bg_hover}; }}
QPushButton[variant="ghost"] {{ background: transparent; border: 1px solid transparent; color: {p.text_secondary}; }}
QPushButton[variant="ghost"]:hover {{ background: {p.bg_hover}; color: {p.text_primary}; }}
QPushButton[variant="ghost"]:focus {{ border: 1px solid {p.focus_ring}; }}
QPushButton[variant="danger"] {{ background: {p.danger_soft}; color: {p.danger}; border: 1px solid {p.danger}; }}
QPushButton[variant="danger"]:hover {{ background: {p.bg_hover}; color: {p.danger}; }}
QPushButton[variant="icon"] {{
    background: transparent; border: 1px solid transparent; padding: 6px; border-radius: {rc}px;
}}
QPushButton[variant="icon"]:hover {{ background: {p.bg_hover}; }}
QPushButton[variant="icon"]:pressed {{ background: {p.bg_pressed}; }}
QPushButton[variant="icon"]:focus {{ border: 1px solid {p.focus_ring}; }}
QPushButton[variant="icon"]:checked {{ background: {p.accent_soft}; }}

/* ---------- inputs ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {{
    background: {p.bg_input}; border: 1px solid {p.border_strong}; border-radius: {rc}px;
    padding: 6px 10px; selection-background-color: {p.accent}; selection-color: {p.accent_fg};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {p.focus_ring}; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled {{ color: {p.text_disabled}; background: {p.bg_surface}; border-color: {p.border_subtle}; }}
QLineEdit[error="true"], QPlainTextEdit[error="true"] {{ border: 1px solid {p.danger}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {p.bg_elevated}; border: 1px solid {p.border_strong}; selection-background-color: {p.bg_hover};
    selection-color: {p.text_primary}; outline: none; padding: 4px;
}}

/* ---------- surfaces ---------- */
QFrame#Card {{ background: {p.bg_surface}; border: 1px solid {p.border_subtle}; border-radius: {rcard}px; }}
QFrame#Card[interactive="true"]:hover {{ border-color: {p.border_strong}; }}
QFrame#Divider {{ background: {p.border_subtle}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#Sidebar {{ background: {p.bg_surface}; border-right: 1px solid {p.border_subtle}; }}
QFrame#HeaderBar {{ background: {p.bg_app}; border-bottom: 1px solid {p.border_subtle}; }}
QFrame#FloatingFrame {{
    background: {p.bg_surface}; border: 1px solid {p.border_strong}; border-radius: {t.RADIUS_FLOATING}px;
}}
QFrame#Composer {{ background: {p.bg_input}; border: 1px solid {p.border_strong}; border-radius: {rcard}px; }}
QFrame#Composer[disabled="true"] {{ border-color: {p.border_subtle}; background: {p.bg_surface}; }}
QTextBrowser#ChatMarkdown {{ background: transparent; border: none; padding: 0px; }}
QFrame#UserBubble {{ background: {p.accent_soft}; border-radius: {rcard}px; }}
QFrame#ActionCard {{ background: {p.bg_input}; border: 1px solid {p.border_subtle}; border-radius: {rc}px; }}
QFrame#ConversationList {{ background: {p.bg_surface}; border-right: 1px solid {p.border_subtle}; }}
QFrame#DetailDrawer {{ background: {p.bg_surface}; border-left: 1px solid {p.border_subtle}; }}

/* ---------- navigation ---------- */
QPushButton[variant="nav"] {{
    text-align: left; padding: 8px 12px; border-radius: {rc}px; border: 1px solid transparent;
    background: transparent; color: {p.text_secondary}; font-weight: 500;
}}
QPushButton[variant="nav"]:hover {{ background: {p.bg_hover}; color: {p.text_primary}; }}
QPushButton[variant="nav"]:checked {{ background: {p.accent_soft}; color: {p.text_primary}; font-weight: 600; }}
QPushButton[variant="nav"]:focus {{ border: 1px solid {p.focus_ring}; }}

/* ---------- status pills ---------- */
QLabel#StatusPill {{ border-radius: 10px; padding: 2px 10px; font-size: {t.FONT_SM}pt; font-weight: 600; }}
QLabel#StatusPill[tone="neutral"] {{ background: {p.bg_hover}; color: {p.text_secondary}; }}
QLabel#StatusPill[tone="success"] {{ background: {p.success_soft}; color: {p.success}; }}
QLabel#StatusPill[tone="warning"] {{ background: {p.warning_soft}; color: {p.warning}; }}
QLabel#StatusPill[tone="danger"] {{ background: {p.danger_soft}; color: {p.danger}; }}
QLabel#StatusPill[tone="info"] {{ background: {p.info_soft}; color: {p.info}; }}
QLabel#StatusPill[tone="live"] {{ background: {p.danger_soft}; color: {p.listening}; }}

/* ---------- banners & toasts ---------- */
QFrame#Banner {{ border-radius: {rc}px; border: 1px solid {p.border_subtle}; }}
QFrame#Banner[tone="info"] {{ background: {p.info_soft}; border-color: {p.info}; }}
QFrame#Banner[tone="warning"] {{ background: {p.warning_soft}; border-color: {p.warning}; }}
QFrame#Banner[tone="danger"] {{ background: {p.danger_soft}; border-color: {p.danger}; }}
QFrame#Banner[tone="success"] {{ background: {p.success_soft}; border-color: {p.success}; }}
QFrame#Toast {{ background: {p.bg_elevated}; border: 1px solid {p.border_strong}; border-radius: {rcard}px; }}
QFrame#Toast[tone="danger"] {{ border-left: 3px solid {p.danger}; }}
QFrame#Toast[tone="warning"] {{ border-left: 3px solid {p.warning}; }}
QFrame#Toast[tone="success"] {{ border-left: 3px solid {p.success}; }}
QFrame#Toast[tone="info"] {{ border-left: 3px solid {p.info}; }}

/* ---------- progress ---------- */
QProgressBar {{ background: {p.bg_hover}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 3px; }}

/* ---------- lists & scroll ---------- */
QListWidget, QTreeWidget, QTableWidget {{
    background: transparent; border: none; outline: none;
}}
QTableWidget {{ alternate-background-color: {p.bg_input}; gridline-color: transparent; }}
QTableWidget::item {{ padding: 4px 8px; }}
QTableWidget::item:selected {{ background: {p.accent_soft}; color: {p.text_primary}; }}
QListWidget::item, QTreeWidget::item {{ padding: 6px 8px; border-radius: {rc}px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: {p.bg_hover}; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {p.accent_soft}; color: {p.text_primary}; }}
QHeaderView::section {{ background: transparent; color: {p.text_muted}; border: none; padding: 6px 8px; font-weight: 600; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border_strong}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p.text_muted}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.border_strong}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------- tabs ---------- */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: transparent; color: {p.text_secondary}; padding: 8px 14px; margin-right: 4px;
    border-bottom: 2px solid transparent; font-weight: 600;
}}
QTabBar::tab:hover {{ color: {p.text_primary}; }}
QTabBar::tab:selected {{ color: {p.text_primary}; border-bottom: 2px solid {p.accent}; }}

/* ---------- checkbox (used inside toggles' accessible fallback) ---------- */
QCheckBox {{ spacing: 8px; }}

QMenu {{ background: {p.bg_elevated}; border: 1px solid {p.border_strong}; border-radius: {rc}px; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {p.bg_hover}; }}
QMenu::item:disabled {{ color: {p.text_disabled}; }}
QMenu::separator {{ height: 1px; background: {p.border_subtle}; margin: 4px 6px; }}
"""
