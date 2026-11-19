"""Project templates (FR-DEV-004): small, working starting points, each with its own tests.

Placeholders: ``__NAME__`` (project name as typed), ``__PACKAGE__`` (Python package name).
Projects are generated only into a new or empty folder inside a read-and-change location.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from jarvis.contracts.errors import ErrorCode, JarvisError

PYPROJECT = """[project]
name = "__NAME__"
version = "0.1.0"
description = "__NAME__"
requires-python = ">=3.11"
dependencies = [__DEPS__]

[dependency-groups]
dev = ["pytest>=8"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
"""
GITIGNORE = ".venv/\n__pycache__/\n*.pyc\n.pytest_cache/\ndist/\nbuild/\n.env\n"

PYTHON_PACKAGE = {
    "pyproject.toml": PYPROJECT.replace("__DEPS__", ""),
    ".gitignore": GITIGNORE,
    "README.md": "# __NAME__\n\nA Python package.\n\n```\nuv sync\nuv run pytest\n```\n",
    "src/__PACKAGE__/__init__.py": '"""__NAME__."""\n\n__version__ = "0.1.0"\n',
    "src/__PACKAGE__/core.py": '''"""Core functions of __NAME__."""


def greet(name: str) -> str:
    """Return a friendly greeting."""
    return f"Hello, {name}!"
''',
    "tests/test_core.py": """from __PACKAGE__.core import greet


def test_greet() -> None:
    assert greet("World") == "Hello, World!"
""",
}

FASTAPI_SERVICE = {
    "pyproject.toml": PYPROJECT.replace("__DEPS__", '"fastapi>=0.115", "uvicorn>=0.30"').replace(
        'dev = ["pytest>=8"]', 'dev = ["pytest>=8", "httpx>=0.27"]'
    ),
    ".gitignore": GITIGNORE,
    "README.md": "# __NAME__\n\nA FastAPI service.\n\n```\nuv sync\nuv run uvicorn __PACKAGE__.main:app --reload\nuv run pytest\n```\n",
    "src/__PACKAGE__/__init__.py": "",
    "src/__PACKAGE__/main.py": '''"""__NAME__ API."""

from fastapi import FastAPI

app = FastAPI(title="__NAME__")
NOTES: dict[int, str] = {}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/notes")
def add_note(text: str) -> dict[str, int | str]:
    note_id = len(NOTES) + 1
    NOTES[note_id] = text
    return {"id": note_id, "text": text}


@app.get("/notes/{note_id}")
def get_note(note_id: int) -> dict[str, int | str]:
    return {"id": note_id, "text": NOTES.get(note_id, "")}
''',
    "tests/test_api.py": """from fastapi.testclient import TestClient

from __PACKAGE__.main import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_notes_round_trip() -> None:
    created = client.post("/notes", params={"text": "buy milk"}).json()
    assert client.get(f"/notes/{created['id']}").json()["text"] == "buy milk"
""",
}

STATIC_SITE = {
    "index.html": """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>__NAME__</title>
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <main>
    <h1>__NAME__</h1>
    <p>Edit <code>index.html</code> to get started.</p>
    <a href="about.html">About</a>
  </main>
  <script src="script.js"></script>
</body>
</html>
""",
    "about.html": """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>About __NAME__</title><link rel="stylesheet" href="styles.css"></head>
<body><main><h1>About</h1><a href="index.html">Home</a></main></body>
</html>
""",
    "styles.css": "body { font-family: system-ui, sans-serif; margin: 2rem; }\nmain { max-width: 40rem; }\n",
    "script.js": "document.title += ' ✓';\n",
    ".gitignore": ".DS_Store\n",
    "tests/test_site.py": '''"""Checks that every local link and asset referenced by the pages exists."""

from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("href", "src") and value and "://" not in value and not value.startswith("#"):
                self.refs.append(value)


def test_local_links_exist() -> None:
    for page in ROOT.glob("*.html"):
        parser = Links()
        parser.feed(page.read_text(encoding="utf-8"))
        for ref in parser.refs:
            assert (ROOT / ref).exists(), f"{page.name} links to missing {ref}"


def test_pages_have_titles() -> None:
    for page in ROOT.glob("*.html"):
        assert "<title>" in page.read_text(encoding="utf-8")
''',
}

PYSIDE6_APP = {
    "pyproject.toml": PYPROJECT.replace("__DEPS__", '"PySide6-Essentials>=6.7"')
    .replace('dev = ["pytest>=8"]', 'dev = ["pytest>=8"]\n')
    .rstrip()
    + '\n\n[project.gui-scripts]\n__PACKAGE__ = "__PACKAGE__.app:main"\n',
    ".gitignore": GITIGNORE,
    "README.md": "# __NAME__\n\nA PySide6 desktop app.\n\n```\nuv sync\nuv run __PACKAGE__\nuv run pytest\n```\n",
    "src/__PACKAGE__/__init__.py": "",
    "src/__PACKAGE__/app.py": '''"""__NAME__: a small PySide6 window."""

import sys

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget


class MainWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("__NAME__")
        self.count = 0
        self.label = QLabel("Clicked 0 times")
        button = QPushButton("Click me")
        button.clicked.connect(self.increment)
        layout = QVBoxLayout(self)
        layout.addWidget(self.label)
        layout.addWidget(button)

    def increment(self) -> None:
        self.count += 1
        self.label.setText(f"Clicked {self.count} times")


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
''',
    "tests/test_app.py": """import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from __PACKAGE__.app import MainWindow


def test_click_counts() -> None:
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    w.increment()
    w.increment()
    assert w.label.text() == "Clicked 2 times"
    assert app is not None
""",
}


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    description: str
    files: dict[str, str]
    needs: tuple[str, ...] = ()  # third-party packages the template's own tests need


TEMPLATES = {
    t.id: t
    for t in (
        Template("python_package", "Python package", "src layout, pytest", PYTHON_PACKAGE),
        Template("fastapi_service", "FastAPI service", "API with tests (FastAPI, uvicorn)",
                 FASTAPI_SERVICE, ("fastapi", "httpx")),
        Template("static_site", "Static website", "HTML/CSS/JS with a link checker test", STATIC_SITE),
        Template("pyside6_app", "PySide6 desktop app", "window with a button and a test",
                 PYSIDE6_APP, ("PySide6",)),
    )
}  # fmt: skip


def package_name(name: str) -> str:
    pkg = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower()
    if not pkg or pkg[0].isdigit():
        pkg = f"app_{pkg}"
    return pkg


def validate_name(name: str) -> str:
    name = name.strip()
    if not re.match(r"^[A-Za-z][A-Za-z0-9 ._-]{0,60}$", name):
        raise JarvisError.of(
            ErrorCode.VALIDATION,
            "Use a project name of letters, digits, spaces, '.', '_' or '-' (starting with a letter).",
        )
    return name


def render(template_id: str, name: str) -> dict[str, str]:
    tpl = TEMPLATES.get(template_id)
    if tpl is None:
        raise JarvisError.of(ErrorCode.NOT_FOUND, f"There is no template “{template_id}”. "
                             f"Available: {', '.join(TEMPLATES)}.")  # fmt: skip
    name = validate_name(name)
    pkg = package_name(name)
    dist = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    out = {}
    for rel, content in tpl.files.items():
        rel = rel.replace("__PACKAGE__", pkg)
        text = content.replace("__PACKAGE__", pkg)
        text = text.replace('name = "__NAME__"', f'name = "{dist}"').replace("__NAME__", name)
        out[rel] = text
    return out


def generate(template_id: str, name: str, dest: Path) -> list[str]:
    """Write a template into ``dest`` (must not exist or be empty)."""
    files = render(template_id, name)
    if dest.exists() and any(dest.iterdir()):
        raise JarvisError.of(ErrorCode.CONFLICT, f"{dest} is not empty; choose a new folder.")
    dest.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
    return sorted(files)
