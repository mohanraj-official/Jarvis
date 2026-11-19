"""Turn pytest output into what a model (and a person) needs: totals and, per failure, the test,
the file:line where it failed and the error line (FR-DEV-005/008)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SUMMARY = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?)")
_FAILED = re.compile(r"^(FAILED|ERROR) (\S+?)(?: - (.*))?$")
_LOCATION = re.compile(r"^([^\s:][^:]*\.py):(\d+): (\w+)")


@dataclass
class Failure:
    test: str
    message: str = ""
    file: str | None = None
    line: int | None = None


@dataclass
class TestReport:
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    failures: list[Failure] = field(default_factory=list)
    collected_nothing: bool = False

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.errors == 0 and not self.collected_nothing

    def text(self, max_failures: int = 10) -> str:
        head = f"{self.passed} passed, {self.failed} failed, {self.errors} errors, {self.skipped} skipped"
        lines = [head]
        for f in self.failures[:max_failures]:
            where = f" ({f.file}:{f.line})" if f.file else ""
            lines.append(f"- {f.test}{where}: {f.message}")
        if self.collected_nothing:
            lines.append("No tests were found.")
        return "\n".join(lines)


def strip_ansi(text: str) -> str:
    return ANSI.sub("", text)


def parse_pytest(output: str) -> TestReport:
    text = strip_ansi(output)
    r = TestReport()
    lines = text.splitlines()
    for line in reversed(lines):
        # final line: "1 failed, 2 passed in 0.12s" (possibly between "=====" bars)
        if not re.search(r"\bin [\d.]+s\b", line):
            continue
        if _SUMMARY.search(line) or "no tests ran" in line:
            for n, kind in _SUMMARY.findall(line):
                n = int(n)
                if kind == "passed":
                    r.passed = n
                elif kind == "failed":
                    r.failed = n
                elif kind.startswith("error"):
                    r.errors = n
                elif kind == "skipped":
                    r.skipped = n
            if "no tests ran" in line:
                r.collected_nothing = True
            break
    locs: dict[str, tuple[str, int, str]] = {}
    current = None
    for line in lines:
        m = re.match(r"^_{3,} (\S.*?) _{3,}$", line)
        if m:
            current = m.group(1)
            continue
        loc = _LOCATION.match(line.strip())
        if loc and current:
            locs[current] = (loc.group(1), int(loc.group(2)), loc.group(3))
    for line in lines:
        m = _FAILED.match(line.strip())
        if not m:
            continue
        test, msg = m.group(2), (m.group(3) or "").strip()
        short = test.split("::")[-1]
        f = Failure(test, msg)
        hit = locs.get(short) or next((v for k, v in locs.items() if k.endswith(short)), None)
        if hit:
            f.file, f.line = hit[0].replace("\\", "/"), hit[1]
            if not f.message:
                f.message = hit[2]
        r.failures.append(f)
    if r.failed == 0 and r.errors == 0 and r.failures:
        r.failed = sum(1 for f in r.failures)
    return r


def failure_files(report: TestReport) -> list[str]:
    """Files named in failures, in order, without duplicates."""
    seen: list[str] = []
    for f in report.failures:
        if f.file and f.file not in seen:
            seen.append(f.file)
    return seen
