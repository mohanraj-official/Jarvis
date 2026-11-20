"""Tool router (ADR-027): small, relevant tool groups per request; none for plain chat."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.agents.router import route
from jarvis.tools.builtin import builtin_tools
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.limits import Limits
from jarvis.tools.undo import UndoStore

pytestmark = pytest.mark.unit
AVAILABLE = {
    t.spec.name
    for t in builtin_tools(
        Limits(),
        undo=UndoStore(None),
        guard=object(),
        procs=object(),
        templates={},
        elevation=object(),
    )
}
AVAILABLE |= {t.spec.name for t in web_tools(None, Path("."), Path("."))}


@pytest.mark.parametrize(
    "text,must,must_not",
    [
        ("Organise the files in C:\\x into subfolders by file type.", {"fs.list", "fs.move"},
         {"fs.create_dir", "uia.type_text", "fs.delete_permanent"}),
        ("How much disk space and RAM am I using?", {"sys.info"}, {"fs.move"}),
        ("Open VS Code and Chrome", {"apps.launch"}, {"fs.delete"}),
        ("Create a folder called Tax 2026 in Documents", {"fs.create_dir"}, set()),
        ("Type hello into the Notepad window", {"uia.type_text"}, set()),
        ("Install 7-Zip", {"elevated.winget_install", "cmd.run_template"}, set()),
        ("Delete the temp files in project X", {"fs.search", "fs.delete"}, {"fs.delete_permanent"}),
        ("Permanently delete old.log", {"fs.delete_permanent"}, set()),
        ("Search the web for the latest PySide6 release notes", {"web.search", "web.read"}, {"fs.search", "fs.move"}),
        ("Find the PDF files in my Documents", {"fs.search"}, set()),
    ],
)  # fmt: skip
def test_requests_get_relevant_tools(text: str, must: set[str], must_not: set[str]) -> None:
    _groups, names = route(text, AVAILABLE)
    assert must <= set(names), names
    assert not (must_not & set(names)), names
    assert len(names) <= 16


@pytest.mark.parametrize(
    "text", ["What is a CPU?", "Tell me a joke", "Summarise the French revolution"]
)
def test_plain_chat_gets_no_tools(text: str) -> None:
    assert route(text, AVAILABLE) == ([], [])


def test_only_available_tools_are_offered() -> None:
    assert route("open notepad", {"apps.launch"}) == (["apps"], ["apps.launch"])


MEMORY_TOOLS = {"memory.search", "memory.suggest", "memory.update", "memory.delete"}


@pytest.mark.parametrize(
    "text",
    [
        "What do you remember about me?",
        "Forget that I have a Pixel 6",
        "I prefer pandas over polars, can you show an example?",
        "My name is Mohan and I work at Infosys",
        "What's in your memory?",
    ],
)
def test_memory_requests_get_memory_tools(text: str) -> None:
    _groups, names = route(text, AVAILABLE | MEMORY_TOOLS)
    assert set(names) >= MEMORY_TOOLS, names


@pytest.mark.parametrize(
    "text", ["How much memory is my laptop using?", "What is a memory leak?", "Tell me a joke"]
)
def test_ram_and_chat_do_not_get_memory_tools(text: str) -> None:
    _groups, names = route(text, AVAILABLE | MEMORY_TOOLS)
    assert not MEMORY_TOOLS & set(names), names


MEDIA_TOOLS = {"media.probe", "media.convert", "media.trim", "media.extract_audio", "media.thumbnail",
               "media.concat", "media.compress", "audio.normalize", "media.transcribe", "media.subtitles",
               "media.summarize", "tts.to_file"}  # fmt: skip


@pytest.mark.parametrize(
    ("text", "must"),
    [
        ("Make English subtitles for lecture.mp4", {"media.subtitles"}),
        ("Transcribe the meeting recording in Downloads", {"media.transcribe", "fs.search"}),
        ("Convert this video to MP3", {"media.convert", "media.extract_audio"}),
        ("Cut the clip from 1:20 to 2:05", {"media.trim"}),
        ("Compress the video so it fits WhatsApp", {"media.compress", "media.convert"}),
        ("The podcast is too quiet, normalise it", {"audio.normalize"}),
        ("Summarise this lecture video", {"media.summarize"}),
        ("Save this text as speech, text to speech mp3", {"tts.to_file"}),
    ],
)
def test_media_requests_get_media_tools(text: str, must: set[str]) -> None:
    _groups, names = route(text, AVAILABLE | MEDIA_TOOLS)
    assert must <= set(names), names
    assert len(names) <= 16


def test_plain_chat_still_gets_no_media_tools() -> None:
    for text in ("What is a CPU?", "Summarise the French revolution", "Tell me a joke"):
        assert not MEDIA_TOOLS & set(route(text, AVAILABLE | MEDIA_TOOLS)[1])


def test_agent_scope_is_not_crowded_out_by_other_groups() -> None:
    """Phase 17 (SC-04 end to end): "project" also matches the dev group; with the dev tools
    available the shared limit pushed fs.delete off the list. Per agent it must be there."""
    from jarvis.agents.router import MAX_TOOLS, route, tools_for

    dev = {f"dev.{n}" for n in ("overview", "search_code", "read_files", "propose_patch",
                                "apply_patch", "run", "fix_tests", "create_project", "templates")}  # fmt: skip
    groups, offered = route("Delete the temp files in project X", AVAILABLE | dev)
    assert {"files", "dev"} <= set(groups) and len(offered) <= MAX_TOOLS
    files_agent = {t for t in AVAILABLE if t.startswith("fs.")}
    assert {"fs.search", "fs.delete"} <= set(tools_for(groups, files_agent))
