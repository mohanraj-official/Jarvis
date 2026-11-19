# Phase 11 — Software Development Agent

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Make JARVIS a practical coding companion inside approved workspaces: register dev workspaces, understand codebases (overview, search, read), propose changes as validated unified diffs shown in a diff viewer and applied only after approval with backups, create projects from templates, run tests/linters/scripts via command templates with streamed output, a bounded debug loop, Git operations (push/pull confirmed every time), optional GitHub API with a user PAT, and per-project Python environments via uv.

## 2. Documentation to read
`docs/09` M11, `11`, `12` §2–3 (dev, git rows; command templates), `06` §3.1 (coding feasibility B), `02` SC-10…12, checklist DEV.

## 3. Preconditions
- [ ] Phases 1–8 *Completed* (projects/workspaces from Phase 8, templates & tools from Phase 6); tests pass.
- [ ] Quality profile coder model availability discussed with owner (download approval; 7 B is slow — record expectations).

## 4. Dependencies
None required (git CLI via ProcessSupervisor; `difflib` stdlib; patch application implemented in Python with strict validation). Optional: GitHub REST via `httpx` (already present).

## 5. Files
```
src/jarvis/dev/{workspace,overview,search,patches,templates,git_ops,github,envs,debug_loop}.py
src/jarvis/dev/templates/{python_package,fastapi_service,static_site,pyside6_app}/...   (minimal, tested templates)
src/jarvis/tools/builtin/{dev,git,github}.py
config/command_templates.toml               (add: pytest, ruff, uv add/sync/run, npm test? only if owner uses node — ask)
src/jarvis/ui/components/diff_view.py, ui/pages/projects.py (dev workspace features)
tests/unit/dev/*, tests/integration/test_dev_*.py (temp git repos), tests/manual/phase11.md
```

## 6. Depends on
Phase 5 (tools), Phase 6 (command templates, single-agent loop), Phase 8 (projects/workspaces), Phase 3 (Quality/coder profile), Phase 1 (tasks).

## 7. Interfaces
`DevWorkspaceService` and tools per `docs/09` M11. `PatchProposal(id, workspace_id, files[{path, old_sha, new_content_or_hunks}], summary, risk)`.

## 8. Implementation requirements
1. Workspaces = `workspaces` rows with `kind=dev_project`, read_write; all dev tools confined (PathGuard); `.git`, `.venv`, `node_modules`, build outputs excluded from reads/search by default.
2. Overview: tree (depth-limited), language stats, key files (README, pyproject, package.json, etc.), entry points; cached with mtime invalidation; < 30 s for 5 k files.
3. Search: regex/literal search in Python (multithreaded via `to_thread` chunks) with result caps; symbol-ish search for Python (`ast`) definitions.
4. Patches: model must output unified diff; validator checks paths inside workspace, file hashes unchanged since read (`E_CONFLICT` otherwise), hunks apply cleanly; DiffView shows side-by-side/inline; apply → backup originals to `<data>/backups/patches/<id>/`, write atomically; revert action available.
5. Templates: parameterised (name, package name); generate into empty/new folder only; each template has a test that generates it and runs its own tests in a temp dir (live where tool available).
6. Run: command templates (`dev.run template=pytest path=…`) with streaming output to UI, timeout, cancel (tree kill); output truncated for LLM with failure extraction (pytest summary/traceback parser).
7. Debug loop: run tests → parse failures → read relevant files → propose patch → (approval) → re-run; max 3 iterations; stops on approval rejection; summary at end.
8. Git: `status/diff/log` L1; `add/commit/branch/checkout` L2 with commit message preview (model-suggested, editable); `push/pull` ask every time with remote + branch + commit list; never `--force` (template has no such parameter); never rewrite history.
9. GitHub (optional, P2): PAT from Credential Manager; create repo/issue/PR; disabled with explanation when no token.
10. Project envs: `uv venv`/`uv add` inside workspace via templates with approval; JARVIS's own venv never modified.

## 9. UI/UX
Projects page dev tab: workspace list, overview card, recent runs with status, Git status widget; DiffView with per-file accept/reject; run output console (monospace, ANSI stripped, copy).

## 10. Security
No arbitrary commands; templates only; patches cannot touch files outside workspace or `.git/`; secrets files (`.env`, `*.pem`) not read without per-file approval; push is EXTERNAL_COMMUNICATION.

## 11. Error handling
Dirty working tree conflicts; merge conflicts (report, no auto-resolve); git not configured (user.name/email missing → guidance); network failures on push; patch hunk mismatch; tests hang (timeout).

## 12. Async
Search/overview chunked; runs as tasks with streamed lines (throttled); UI responsive during large test runs.

## 13. Unit tests
diff validator (path escape, hash mismatch, malformed hunks); patch apply/revert; pytest output parser; template rendering; git command builder (no unsafe args).

## 14. Integration tests
Temp repo: overview, search, propose/apply/revert patch, commit; template generation + its tests; debug loop with scripted LLM fixing a deliberate bug; SC-10, SC-11, SC-12 (push against a local bare repo remote).

## 15. Acceptance criteria
FR-DEV-001…006, 008…010 with evidence (007 P2 status recorded); SC-10…12 pass.

## 16. Documentation
`docs/12` dev templates list, `docs/18` coding-quality limits observed with local models, status files, checklist, `NEXT_STEP.md` → Phase 12.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.
