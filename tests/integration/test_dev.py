"""Phase 11 integration tests (prompt 11 §14): temp git repos — overview, search, propose /
apply / revert patches, run tests through templates, the debug loop with a scripted model fixing
a deliberate bug (SC-11), templates generating projects whose own tests pass (SC-10), git
commit and push to a local bare remote (SC-12), and confinement."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.procs import ProcessSupervisor
from jarvis.dev import templates as tpl
from jarvis.dev.service import DevWorkspaceService, FixEdit, FixPlan
from jarvis.security.service import SecurityService
from jarvis.tools.builtin.cmd_templates import load_templates

pytestmark = pytest.mark.integration
REPO = Path(__file__).resolve().parents[2]
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

CALC = """def add(a, b):
    return a - b  # deliberate bug


def mul(a, b):
    return a * b
"""
TEST_CALC = """from calc import add, mul


def test_add():
    assert add(2, 3) == 5


def test_mul():
    assert mul(2, 3) == 6
"""


class FakeModels:
    """Stands in for ModelManager.structured: returns scripted fix plans."""

    def __init__(self, plans) -> None:
        self.plans = list(plans)
        self.prompts: list[str] = []

    async def structured(self, profile, messages, schema, **kw):
        self.prompts.append(messages[-1].content)
        return self.plans.pop(0)


class Env:
    pass


@pytest.fixture
async def env(paths, db, tmp_path: Path):
    e = Env()
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.sec = SecurityService(db, e.bus, paths)
    await e.sec.start()
    e.store = SettingsStore(paths.settings_file)
    e.store.load()
    templates, err = load_templates(REPO / "config" / "command_templates.toml")
    assert err is None
    e.procs = ProcessSupervisor()
    e.home = tmp_path / "Projects"
    e.home.mkdir()
    await e.sec.add_workspace(str(e.home), "read_write", "Projects")
    e.models = FakeModels([])
    e.svc = DevWorkspaceService(e.sec, e.procs, e.bus, e.store, e.models, templates, paths.data,
                                paths.backups, own_roots=[REPO, Path(sys.prefix)])  # fmt: skip
    # Tests run the project's tests with JARVIS's interpreter (has pytest); the real uv path is
    # covered by the live template test below.
    e.svc._python = lambda root: [sys.executable]  # type: ignore[method-assign]
    e.proj = e.home / "calc"
    e.proj.mkdir()
    (e.proj / "calc.py").write_text(CALC, encoding="utf-8")
    (e.proj / "test_calc.py").write_text(TEST_CALC, encoding="utf-8")
    (e.proj / ".env").write_text("API_KEY=secret123", encoding="utf-8")
    (e.proj / "node_modules").mkdir()
    (e.proj / "node_modules" / "junk.js").write_text("x", encoding="utf-8")
    e.ws = await e.svc.register(str(e.proj), "calc")
    yield e
    await e.procs.shutdown()


async def test_register_overview_search_read(env) -> None:
    assert env.ws.kind == "dev_project" and env.ws.access == "read_write"
    o = await env.svc.overview("calc")
    assert o.files == 2 and o.languages[0][0] == "Python" and o.tests == 1
    assert "node_modules" not in "\n".join(o.tree) and ".env" not in "\n".join(o.tree)
    assert await env.svc.overview(None) is o  # cached (only one workspace)
    (env.proj / "extra.py").write_text("x = 1\n", encoding="utf-8")
    assert (await env.svc.overview("calc")).files == 3  # folder changed → rebuilt
    matches, more = await env.svc.search("calc", "return a")
    assert {m.path for m in matches} == {"calc.py"} and not more
    assert not (await env.svc.search("calc", "secret123"))[0]  # .env never searched
    syms = await env.svc.symbols("calc", "add")
    assert ("calc.py", "add", "function") in [
        (s.path, s.name, s.kind) for s in syms
    ]  # substring match: test_add too
    r = await env.svc.read("calc", "calc.py")
    assert r["text"].splitlines()[1] == "2|     return a - b  # deliberate bug"
    for bad in ("../outside.txt", ".env", "C:/Windows/win.ini", ".git/config"):
        with pytest.raises(JarvisError):
            await env.svc.read("calc", bad)


async def test_propose_apply_revert_and_conflicts(env) -> None:
    prop = await env.svc.propose("calc", edits=[{"path": "calc.py", "find": "return a - b",
                                                 "replace": "return a + b"}], summary="Fix add")  # fmt: skip
    assert prop.files[0].added == 1 and prop.files[0].removed == 1
    assert "return a - b" in (env.proj / "calc.py").read_text()  # nothing written yet
    done = await env.svc.apply(prop.id)
    assert done == ["calc.py"] and "return a + b" in (env.proj / "calc.py").read_text()
    with pytest.raises(JarvisError) as ei:
        await env.svc.apply(prop.id)
    assert ei.value.info.code == ErrorCode.CONFLICT
    await env.svc.revert(prop.id)
    assert (env.proj / "calc.py").read_text() == CALC
    # stale proposal: the file changes after proposing → refused, nothing written
    p2 = await env.svc.propose("calc", diff="--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b  # deliberate bug\n+    return a + b\n",
                               summary="Fix via diff")  # fmt: skip
    (env.proj / "calc.py").write_text(CALC + "\n# edited\n", encoding="utf-8")
    with pytest.raises(JarvisError) as ei:
        await env.svc.apply(p2.id)
    assert ei.value.info.code == ErrorCode.CONFLICT
    for bad in ({"path": "../evil.py", "content": "x"}, {"path": ".env", "find": "secret", "replace": "x"},
                {"path": ".git/hooks/pre-commit", "content": "x"}):  # fmt: skip
        with pytest.raises(JarvisError):
            await env.svc.propose("calc", edits=[bad], summary="bad")
    newf = await env.svc.propose(
        "calc", edits=[{"path": "docs/notes.md", "content": "# Notes\n"}], summary="Docs"
    )
    await env.svc.apply(newf.id)
    assert (env.proj / "docs" / "notes.md").read_text() == "# Notes\n"
    await env.svc.revert(newf.id)
    assert not (env.proj / "docs" / "notes.md").exists()


async def test_run_tests_with_template_and_parse(env) -> None:
    lines = []
    env.bus.subscribe("dev.run.output", lambda ev: lines.extend(ev.payload["lines"]))
    r = await env.svc.run_command("calc", "pytest")
    assert r.exit_code == 1 and r.status == "failed"
    assert r.report.failed == 1 and r.report.passed == 1
    f = r.report.failures[0]
    assert f.test.endswith("test_add") and f.file == "test_calc.py"
    await asyncio.sleep(0.3)
    assert any("test_add" in ln for ln in lines)  # streamed
    with pytest.raises(JarvisError):
        await env.svc.run_command("calc", "python_script", {"script": "../../outside.py"})
    with pytest.raises(JarvisError):
        await env.svc.run_command("calc", "winget_search", {"query": "x"})  # not a project command


async def test_sc11_debug_loop_fixes_the_bug(env) -> None:
    env.models.plans = [FixPlan(explanation="add subtracted instead of adding",
                                edits=[FixEdit(path="calc.py", find="return a - b  # deliberate bug",
                                               replace="return a + b")])]  # fmt: skip
    approvals = []

    async def approve(prop):
        approvals.append([f.path for f in prop.files])
        return True

    r = await env.svc.fix_tests("calc", approve)
    assert r["result"] == "passing" and r["rounds"] == 1
    assert approvals == [["calc.py"]]
    assert "return a + b" in (env.proj / "calc.py").read_text()
    assert "test_calc.py" in env.models.prompts[0] and "calc.py" in env.models.prompts[0]


async def test_debug_loop_stops_when_declined_and_after_max_rounds(env) -> None:
    plan = FixPlan(explanation="try", edits=[FixEdit(path="calc.py", find="def mul(a, b):",
                                                     replace="def mul(a, b):  # touched")])  # fmt: skip
    env.models.plans = [plan]

    async def no(prop):
        return False

    r = await env.svc.fix_tests("calc", no)
    assert r["result"] == "declined" and (env.proj / "calc.py").read_text() == CALC
    env.store.update({"dev": {"max_fix_iterations": 2}})
    env.models.plans = [
        plan,
        FixPlan(
            explanation="again",
            edits=[FixEdit(path="calc.py", find="  # touched", replace="  # again")],
        ),
    ]

    async def yes(prop):
        return True

    r = await env.svc.fix_tests("calc", yes)
    assert r["result"] == "still_failing" and r["rounds"] == 2


async def test_generate_tests_and_readme_as_proposals(env) -> None:
    from jarvis.dev.service import NewFile

    env.models.plans = [
        NewFile(path="ignored.py", content="from calc import mul\n\n\ndef test_mul_zero():\n    assert mul(0, 5) == 0\n",
                explanation="tests for mul"),
        NewFile(path="README.md", content="# calc\n\nTiny maths helpers.\n", explanation="readme"),
    ]  # fmt: skip
    prop = await env.svc.generate("calc", "tests", ["calc.py"])
    assert [f.path for f in prop.files] == ["tests/test_calc_generated.py"]  # JARVIS picks the path
    assert not (env.proj / "tests").exists()  # only proposed
    await env.svc.apply(prop.id)
    assert "test_mul_zero" in (env.proj / "tests" / "test_calc_generated.py").read_text()
    assert "=== calc.py ===" in env.models.prompts[0]
    readme = await env.svc.generate("calc", "readme", [])
    assert readme.files[0].path == "README.md" and "Tiny maths" in readme.files[0].new_content
    with pytest.raises(JarvisError):
        await env.svc.generate("calc", "poem", [])


@needs_git
async def test_sc12_git_commit_and_push_to_local_remote(env, tmp_path) -> None:
    git = env.svc.git
    root = env.proj
    await git.init(root)
    await git.call(root, "config", "user.name", "JARVIS Test")
    await git.call(root, "config", "user.email", "test@example.invalid")
    st = await git.status(root)
    assert st.branch == "main" and {p for _c, p in st.files} >= {"calc.py", "test_calc.py"}
    with pytest.raises(JarvisError) as ei:
        await git.commit(root, "nothing staged")
    assert ei.value.info.code == ErrorCode.CONFLICT
    await git.add(root, ["calc.py", "test_calc.py"])
    sha = await git.commit(root, "Initial commit")
    assert len(sha) >= 7 and (await git.log(root, 5))[0][3] == "Initial commit"
    remote = tmp_path / "remote.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True
    )
    await git.call(root, "remote", "add", "origin", str(remote))
    out = await git.outgoing(root)
    assert out["new_branch"] and len(out["commits"]) == 1
    pushed = await git.push(root)
    assert pushed["branch"] == "main"
    assert (await git.outgoing(root))["commits"] == []
    assert subprocess.run(["git", "--git-dir", str(remote), "log", "--oneline"], capture_output=True,
                          text=True).stdout.strip().endswith("Initial commit")  # fmt: skip
    await git.create_branch(root, "feature/x")
    assert (await git.status(root)).branch == "feature/x"
    for bad in ("-f", "a..b", "bad name", "--force"):
        with pytest.raises(JarvisError):
            await git.create_branch(root, bad)
    d, _ = await git.diff(root)
    assert d == ""  # nothing uncommitted except untracked .env


async def test_confinement_and_own_installation(env) -> None:
    for bad in (str(REPO), str(Path(sys.prefix)), str(REPO.parent)):
        with pytest.raises(JarvisError) as ei:
            await env.svc.register(bad, "x")
        assert ei.value.info.code == ErrorCode.PERMISSION_DENIED
    with pytest.raises(JarvisError):
        await env.svc.create_project("python_package", "demo", str(REPO / "outside"))


@pytest.mark.parametrize("template_id", ["python_package", "static_site", "pyside6_app"])
async def test_templates_generate_and_their_tests_pass(env, template_id) -> None:
    ws, files = await env.svc.create_project(template_id, f"Demo {template_id}", str(env.home))
    root = Path(ws.path)
    assert files and (root / files[0]).exists()
    with pytest.raises(JarvisError):
        await env.svc.create_project(template_id, f"Demo {template_id}", str(env.home))  # not empty
    extra = {}
    if (root / "src").is_dir():
        extra = {"PYTHONPATH": str(root / "src")}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=root,
                       capture_output=True, text=True, env={**__import__("os").environ, **extra,
                                                             "QT_QPA_PLATFORM": "offscreen"}, timeout=300)  # fmt: skip
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]


def test_fastapi_template_renders() -> None:
    files = tpl.render("fastapi_service", "Notes API")
    assert "src/notes_api/main.py" in files and 'name = "notes-api"' in files["pyproject.toml"]
    compile(files["src/notes_api/main.py"], "main.py", "exec")
    compile(files["tests/test_api.py"], "test_api.py", "exec")


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")
async def test_sc10_fastapi_project_with_uv_sync_and_tests(env) -> None:
    """SC-10 with the real uv: create the FastAPI project, install its dependencies into its own
    .venv (network) and run its tests through dev.run."""
    from jarvis.dev.service import DevWorkspaceService

    env.svc._python = DevWorkspaceService._python.__get__(env.svc)  # the real resolver
    ws, _files = await env.svc.create_project("fastapi_service", "notes api", str(env.home))
    sync = await env.svc.run_command(ws.label, "uv_sync")
    if sync.exit_code != 0 and ("network" in sync.output.lower() or "dns" in sync.output.lower()):
        pytest.skip("no network for uv sync")
    assert sync.exit_code == 0, sync.output[-1500:]
    assert (Path(ws.path) / ".venv" / "Scripts" / "python.exe").is_file()
    r = await env.svc.run_command(ws.label, "pytest")
    assert r.exit_code == 0 and r.report.passed == 2, r.output[-1500:]
    assert not (REPO / ".venv" / "Lib" / "site-packages" / "fastapi").exists()  # JARVIS untouched


@pytest.mark.live_ollama
@pytest.mark.slow
async def test_live_model_fixes_the_bug(env, paths) -> None:
    """The real Balanced model (qwen3:4b-instruct) in the debug loop: records how long a fix
    takes and whether it works (docs/18 coding limits)."""
    import time

    from jarvis.brain.catalog import load_catalog
    from jarvis.brain.model_manager import ModelManager
    from jarvis.brain.providers.fake import FakeRuntime
    from jarvis.brain.providers.ollama import OllamaProvider
    from jarvis.core.capabilities import CapabilityRegistry
    from jarvis.data.db import Database
    from jarvis.data.repos.models import ModelRepository
    from jarvis.tasks.manager import TaskManager

    provider = OllamaProvider()
    health = await provider.health()
    names = {m.name for m in await provider.list_models()} if health.status == "running" else set()
    if "qwen3:4b-instruct" not in names:
        await provider.aclose()
        pytest.skip("Ollama is not running or qwen3:4b-instruct is not installed")
    env.store.update({"models": {"profiles": {"balanced": "qwen3:4b-instruct"}}})
    db = Database(paths.database_file)
    await db.open()
    caps = CapabilityRegistry(env.bus)
    mm = ModelManager(provider, FakeRuntime("running"), load_catalog(REPO / "config" / "model_catalog.toml"),
                      ModelRepository(db), TaskManager(env.bus, None), env.store, caps, env.bus, paths.models)  # fmt: skip
    await mm.refresh()
    env.svc.models = mm

    async def yes(prop):
        return True

    t0 = time.perf_counter()
    try:
        r = await env.svc.fix_tests("calc", yes)
    finally:
        await provider.aclose()
        await db.close()
    print(
        f"\nlive fix: {r['result']} in {time.perf_counter() - t0:.0f} s, rounds={r['rounds']}, "
        f"explanation={[h.get('explanation', h.get('error')) for h in r['history']]}"
    )
    assert r["result"] == "passing"
    assert "a + b" in (env.proj / "calc.py").read_text()
