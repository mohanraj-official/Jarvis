"""Desktop UI (PySide6). Runs on the Qt GUI thread only.

Rule (docs/08 §2, ADR-002): UI code talks to services exclusively through
:class:`jarvis.ui.bridge.CoreBridge`; services never import this package.
"""
