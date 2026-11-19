"""Git operations (FR-DEV-006) with fixed argument lists built here — never a shell, never
``--force``, never history rewriting (no rebase/reset/amend), pull is fast-forward only.

Every value from a caller is validated (branch names with ``git check-ref-format``, remote names
against the repository's own remotes, paths inside the workspace) and passed as one argv
element after ``--`` where git allows it.
"""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.procs import ProcessSupervisor
from jarvis.dev.patches import check_rel_path

SAFE_BRANCH = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
SAFE_REMOTE = re.compile(r"^[A-Za-z0-9._-]{1,50}$")
MAX_DIFF = 60_000
# Environment for every git call: no prompts (credential helper may still be used), no pager.
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "PAGER": "cat", "LC_ALL": "C.UTF-8"}


@dataclass
class GitStatus:
    branch: str | None
    upstream: str | None
    ahead: int
    behind: int
    files: list[tuple[str, str]] = field(default_factory=list)  # (XY code, path)

    @property
    def clean(self) -> bool:
        return not self.files

    def text(self) -> str:
        head = f"On branch {self.branch or '(detached)'}"
        if self.upstream:
            head += f", tracking {self.upstream} (ahead {self.ahead}, behind {self.behind})"
        if self.clean:
            return head + ". Working tree clean."
        return head + ":\n" + "\n".join(f"{code} {path}" for code, path in self.files[:200])


def parse_status(out: str) -> GitStatus:
    """``git status --porcelain=v1 --branch`` output."""
    branch = upstream = None
    ahead = behind = 0
    files: list[tuple[str, str]] = []
    for line in out.splitlines():
        if line.startswith("## "):
            head = line[3:]
            m = re.match(
                r"(?:No commits yet on |Initial commit on )?(\S+?)(?:\.\.\.(\S+))?(?: \[(.*)\])?$",
                head,
            )
            if m:
                branch = None if m.group(1) == "HEAD" else m.group(1)
                upstream = m.group(2)
                info = m.group(3) or ""
                a = re.search(r"ahead (\d+)", info)
                b = re.search(r"behind (\d+)", info)
                ahead, behind = int(a.group(1)) if a else 0, int(b.group(1)) if b else 0
        elif len(line) > 3:
            files.append((line[:2], line[3:]))
    return GitStatus(branch, upstream, ahead, behind, files)


class Git:
    def __init__(self, procs: ProcessSupervisor, git_exe: str | None = None) -> None:
        self.procs = procs
        self._exe = git_exe

    @property
    def exe(self) -> str:
        if self._exe is None:
            found = shutil.which("git")
            if not found:
                raise JarvisError.of(ErrorCode.UNAVAILABLE, "Git is not installed.",
                                     hint="Install Git for Windows (winget install Git.Git).")  # fmt: skip
            self._exe = found
        return self._exe

    async def call(self, root: Path, *args: str, timeout: float = 60, check: bool = True):
        argv = [self.exe, "-c", "core.quotepath=off", "-c", "color.ui=never", *args]
        r = await self.procs.run(argv, cwd=root, timeout=timeout, env_overrides=GIT_ENV,
                                 max_output_bytes=400_000)  # fmt: skip
        if check and r.returncode != 0:
            msg = (r.stderr or r.stdout).strip().splitlines()
            raise JarvisError.of(ErrorCode.EXTERNAL, f"git {args[0]} failed: {msg[-1] if msg else r.returncode}",
                                 hint=_hint((r.stderr or "") + (r.stdout or "")))  # fmt: skip
        return r

    async def is_repo(self, root: Path) -> bool:
        r = await self.call(root, "rev-parse", "--is-inside-work-tree", check=False)
        return r.returncode == 0 and r.stdout.strip() == "true"

    async def init(self, root: Path) -> None:
        await self.call(root, "init", "-b", "main")

    async def status(self, root: Path) -> GitStatus:
        r = await self.call(root, "status", "--porcelain=v1", "--branch", "--untracked-files=all")
        return parse_status(r.stdout)

    async def diff(
        self, root: Path, path: str | None = None, staged: bool = False
    ) -> tuple[str, bool]:
        args = ["diff", "--no-ext-diff", "--stat", "--patch"]
        if staged:
            args.append("--cached")
        if path:
            check_rel_path(root, path)
            args += ["--", path]
        r = await self.call(root, *args)
        out = r.stdout
        return out[:MAX_DIFF], len(out) > MAX_DIFF

    async def log(self, root: Path, count: int = 10) -> list[tuple[str, str, str, str]]:
        count = max(1, min(200, int(count)))
        r = await self.call(root, "log", f"-n{count}", "--date=short", "--pretty=format:%h%x1f%ad%x1f%an%x1f%s",
                           check=False)  # fmt: skip
        if r.returncode != 0:
            return []  # no commits yet
        return [tuple(line.split("\x1f", 3)) for line in r.stdout.splitlines() if line]  # type: ignore[misc]

    async def add(self, root: Path, paths: list[str]) -> list[str]:
        if not paths:
            raise JarvisError.of(ErrorCode.VALIDATION, "Name the files to add (or '.' for all).")
        clean = []
        for p in paths[:200]:
            if p == ".":
                clean.append(".")
            else:
                check_rel_path(root, p)
                clean.append(p)
        await self.call(root, "add", "--", *clean)
        return clean

    async def identity(self, root: Path) -> tuple[str, str]:
        name = (await self.call(root, "config", "user.name", check=False)).stdout.strip()
        email = (await self.call(root, "config", "user.email", check=False)).stdout.strip()
        return name, email

    async def commit(self, root: Path, message: str) -> str:
        message = message.strip()
        if not message or len(message) > 5000:
            raise JarvisError.of(
                ErrorCode.VALIDATION, "A commit needs a message (up to 5 000 characters)."
            )
        name, email = await self.identity(root)
        if not name or not email:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, "Git does not know who you are yet.",
                hint='Run once in a terminal: git config --global user.name "Your Name" and '
                'git config --global user.email "you@example.com".',
            )  # fmt: skip
        staged = await self.call(root, "diff", "--cached", "--name-only")
        if not staged.stdout.strip():
            raise JarvisError.of(
                ErrorCode.CONFLICT, "Nothing is staged to commit (use git.add first)."
            )
        await self.call(root, "commit", "-m", message)
        return (await self.call(root, "rev-parse", "--short", "HEAD")).stdout.strip()

    async def _valid_branch(self, root: Path, name: str) -> str:
        if not SAFE_BRANCH.match(name) or name.startswith("-"):
            raise JarvisError.of(ErrorCode.VALIDATION, f"“{name}” is not a valid branch name.")
        r = await self.call(root, "check-ref-format", "--branch", name, check=False)
        if r.returncode != 0:
            raise JarvisError.of(ErrorCode.VALIDATION, f"“{name}” is not a valid branch name.")
        return name

    async def branches(self, root: Path) -> list[str]:
        r = await self.call(root, "branch", "--format=%(refname:short)", check=False)
        return [b for b in r.stdout.splitlines() if b]

    async def create_branch(self, root: Path, name: str, switch: bool = True) -> str:
        name = await self._valid_branch(root, name)
        if name in await self.branches(root):
            raise JarvisError.of(ErrorCode.CONFLICT, f"Branch “{name}” already exists.")
        if switch:
            await self.call(root, "switch", "-c", name)
        else:
            await self.call(root, "branch", name)
        return name

    async def checkout(self, root: Path, name: str) -> str:
        name = await self._valid_branch(root, name)
        if name not in await self.branches(root):
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"There is no branch “{name}”.")
        await self.call(root, "switch", name)  # git refuses if local changes would be lost
        return name

    async def remotes(self, root: Path) -> dict[str, str]:
        r = await self.call(root, "remote", "-v", check=False)
        out: dict[str, str] = {}
        for line in r.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[-1] == "(push)":
                out[parts[0]] = parts[1]
        return out

    async def _remote_branch(
        self, root: Path, remote: str | None, branch: str | None
    ) -> tuple[str, str]:
        remotes = await self.remotes(root)
        if not remotes:
            raise JarvisError.of(ErrorCode.NOT_FOUND, "This repository has no remote.",
                                 hint="Add one: git remote add origin <url>.")  # fmt: skip
        remote = remote or ("origin" if "origin" in remotes else next(iter(remotes)))
        if not SAFE_REMOTE.match(remote) or remote not in remotes:
            raise JarvisError.of(ErrorCode.NOT_FOUND, f"There is no remote “{remote}”.")
        if branch is None:
            st = await self.status(root)
            if not st.branch:
                raise JarvisError.of(ErrorCode.CONFLICT, "Not on a branch (detached HEAD).")
            branch = st.branch
        branch = await self._valid_branch(root, branch)
        return remote, branch

    async def outgoing(
        self, root: Path, remote: str | None = None, branch: str | None = None
    ) -> dict:
        """What a push would send: remote URL, branch and the commits not yet on the remote."""
        remote, branch = await self._remote_branch(root, remote, branch)
        url = (await self.remotes(root))[remote]
        ref = f"refs/remotes/{remote}/{branch}"
        has = (
            await self.call(root, "rev-parse", "--verify", "--quiet", ref, check=False)
        ).returncode == 0
        rng = f"{remote}/{branch}..{branch}" if has else branch
        r = await self.call(root, "log", "--oneline", "-n50", rng, check=False)
        return {
            "remote": remote,
            "url": url,
            "branch": branch,
            "new_branch": not has,
            "commits": [c for c in r.stdout.splitlines() if c],
        }

    async def push(self, root: Path, remote: str | None = None, branch: str | None = None) -> dict:
        info = await self.outgoing(root, remote, branch)
        args = ["push", "--porcelain"]
        if info["new_branch"]:
            args.append("--set-upstream")
        args += [info["remote"], f"refs/heads/{info['branch']}:refs/heads/{info['branch']}"]
        r = await self.call(root, *args, timeout=180)
        info["output"] = (r.stdout + r.stderr).strip()[-2000:]
        return info

    async def pull(self, root: Path, remote: str | None = None, branch: str | None = None) -> dict:
        remote, branch = await self._remote_branch(root, remote, branch)
        st = await self.status(root)
        if any(code != "??" for code, _ in st.files):
            raise JarvisError.of(
                ErrorCode.CONFLICT, "You have uncommitted changes; commit them first."
            )
        r = await self.call(root, "pull", "--ff-only", remote, branch, timeout=180)
        return {"remote": remote, "branch": branch, "output": (r.stdout + r.stderr).strip()[-2000:]}


def _hint(output: str) -> str | None:
    o = output.lower()
    if "not possible to fast-forward" in o or "divergent" in o:
        return "Your branch and the remote have both changed; merge them yourself (JARVIS never rewrites history)."
    if "conflict" in o:
        return "There is a merge conflict; resolve it in your editor (JARVIS does not resolve conflicts)."
    if "could not read username" in o or "authentication" in o or "permission denied" in o:
        return (
            "Git could not sign in to the remote; set up Git Credential Manager or an SSH key once."
        )
    if "could not resolve host" in o or "unable to access" in o:
        return "The remote could not be reached; check the internet connection."
    if "would be overwritten" in o:
        return "Commit or stash your changes first."
    return None
