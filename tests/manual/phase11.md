# Manual / measured record: Phase 11 (software development agent)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300 · Git 2.56.1 · uv 0.13.9 · qwen3:4b-instruct

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M11-01 | Coder model | Owner chose the installed qwen3:4b (no download); `dev.model_profile = "balanced"` |
| M11-02 | GitHub API | Owner chose to build it, off until a token is added |
| — | Node.js | Not installed, so no npm templates |

## Verified automatically
- **Temp workspace:**
  - overview (.env and node_modules skipped, cache rebuilt on new files);
  - search, Python symbols, numbered reads;
  - `../`, `.env`, `.git/config` and absolute paths refused.
- **Patches:**
  - from find/replace edits and from unified diffs, applied and reverted;
  - a stale file is a conflict and nothing is written;
  - selected-files apply;
  - Windows line endings kept.
- **Runs:** pytest through the template, output streamed, failures parsed (test, file, line, message); non-project templates and paths outside the project refused.
- **SC-10 (real uv, network):**
  - FastAPI project created;
  - `uv sync` built its own `.venv`, and its 2 tests passed through `dev.run`;
  - JARVIS's site-packages untouched.
- **SC-11:**
  - scripted fix loop (1 round);
  - the chat flow read → propose → apply, with only `dev.apply_patch` asked;
  - `dev.fix_tests` asked once for the loop and again for its patch;
  - **live qwen3:4b fixed the deliberate bug in 27 s, 1 round**.
- **SC-12 (local bare remote):** init, add, commit (identity checked), outgoing commits listed, push, branch creation; invalid branch names (`-f`, `..`, spaces) refused.
- **Templates:** python_package, static_site and pyside6_app generate, and their own tests pass. FastAPI was covered by SC-10.
- **GitHub (mock server):** token validated and stored; repo, issue and PR calls; errors explained; the token is never in a URL.
- **UI:** Code page lists workspaces, shows the overview, patches apply from the page, console streams; diff viewer per-file accept, reject, read-only when applied.

## Findings during this phase
1. **Invalid pytest option:** the failed-first template used `-ff`, which pytest does not accept; it is now `--failed-first`. Found by the debug-loop test.
2. **Overview cache:** folder mtimes missed a new file within the same tick; file names are now part of the cache key.
3. **Store Python stub:** the Microsoft Store "python.exe" stub could have been picked when a project has no environment; it is excluded.
4. **Static rule naming:** the static rule "only the executor calls `.run`" required renaming the git and dev runners (`call`, `run_command`).

## Owner checks
| # | Check | Expected |
|---|---|---|
| M11-03 | Code page → New project… → FastAPI service in a folder you authorised; Install dependencies; Run tests (SC-10) | `uv sync` output in the console; 2 tests pass |
| M11-04 | Break a function in it, then ask in chat: "Fix the failing tests in notes api" (SC-11) | An approval to start, then the patch shown (approve); tests pass |
| M11-05 | "Commit these changes and push" with a real remote (SC-12) | Commit message preview; push asks with the remote, URL and commits |
| M11-06 (optional) | Code page → GitHub → paste a fine-grained token → Connect; ask "create a private GitHub repository called notes-api" | Asked every time; repository created |
