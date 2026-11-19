"""Command templates: file validation and parameter checks, including injection attempts."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.contracts.errors import JarvisError
from jarvis.tools.builtin.cmd_templates import Param, Template, build_argv, load_templates

pytestmark = pytest.mark.unit
SHIPPED = Path(__file__).resolve().parents[3] / "config" / "command_templates.toml"


def ok_path(raw: str) -> str:
    return "C:\\Work\\" + raw.split("\\")[-1]


def test_shipped_templates_are_valid() -> None:
    templates, error = load_templates(SHIPPED)
    assert error is None, error
    assert {"git_status", "git_log", "python_version", "pytest", "winget_search"} <= set(templates)
    for name, tpl in templates.items():
        assert "--accept-source-agreements" not in tpl.args, (
            f"{name} would accept terms for the user"
        )
        assert "--accept-package-agreements" not in tpl.args


def test_int_enum_and_optional_params() -> None:
    log = Template(title="t", exe="git", args=["log", "-n", "{count}"],
                   params={"count": Param(type="int", min=1, max=50, default=10)})  # fmt: skip
    assert build_argv(log, {}, ok_path) == ["log", "-n", "10"]
    assert build_argv(log, {"count": 3}, ok_path) == ["log", "-n", "3"]
    for bad in (0, 51, "3", True, 2.5):
        with pytest.raises(JarvisError):
            build_argv(log, {"count": bad}, ok_path)
    test = Template(
        title="t",
        exe="python",
        args=["-m", "pytest", "{target}"],
        params={"target": Param(type="path", optional=True)},
    )
    assert build_argv(test, {}, ok_path) == ["-m", "pytest"]  # optional left out: argument dropped
    assert build_argv(test, {"target": "C:\\x\\tests"}, ok_path) == [
        "-m",
        "pytest",
        "C:\\Work\\tests",
    ]
    with pytest.raises(JarvisError, match="Unknown"):
        build_argv(test, {"other": "x"}, ok_path)


@pytest.mark.parametrize(
    "value",
    ["7zip & del C:\\x", "a | b", "a; b", "$(whoami)", "`id`", "a\"b", "it's", "a\nb", "a\rb",
     "%PATH%", "^x", "<x", ">x", "--source=evil", "-v"],
)  # fmt: skip
def test_injection_attempts_are_rejected(value: str) -> None:
    search = Template(title="t", exe="winget", args=["search", "{query}"],
                      params={"query": Param(type="text", pattern="^[A-Za-z0-9 ._+-]{1,50}$")})  # fmt: skip
    with pytest.raises(JarvisError):
        build_argv(search, {"query": value}, ok_path)


def test_each_value_is_one_whole_argument() -> None:
    search = Template(title="t", exe="winget", args=["search", "{query}"],
                      params={"query": Param(type="text", pattern="^[A-Za-z0-9 ._+-]{1,50}$")})  # fmt: skip
    assert build_argv(search, {"query": "seven zip"}, ok_path) == [
        "search",
        "seven zip",
    ]  # not split


def test_invalid_template_files(tmp_path: Path) -> None:
    def load(text: str):
        f = tmp_path / "t.toml"
        f.write_text(text, encoding="utf-8")
        return load_templates(f)

    assert load('version = 1\n[templates.x1]\ntitle="t"\nexe="C:\\\\bad\\\\git.exe"\nargs=[]\n')[1]
    assert load('version = 1\n[templates.x1]\ntitle="t"\nexe="git"\nargs=["{nope}"]\n')[1]
    assert "anchored" in load('version = 1\n[templates.x1]\ntitle="t"\nexe="git"\nargs=["{q}"]\n'
                              '[templates.x1.params.q]\ntype="text"\npattern="abc"\n')[1]  # fmt: skip
    templates, error = load("not toml [")
    assert templates == {} and error
