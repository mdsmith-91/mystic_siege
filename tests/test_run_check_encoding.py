#!/usr/bin/env python3
"""Regression test for MS-001: run_check.py must not crash on legacy console codecs.

The health check prints non-ASCII glyphs. When stdout is a pipe (CI logs,
redirects, terminals) under a codec that cannot encode them — e.g. Windows'
default cp1252 — the script raised UnicodeEncodeError *after* all imports
succeeded and exited 1, masking its own success signal. These tests run
run_check.py in a subprocess with stdout forced to cp1252 (the failure mode)
and to utf-8 (the control), and assert a clean exit with the success banner.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUN_CHECK = REPO_ROOT / "run_check.py"


def _run_run_check(encoding: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = encoding
    env.setdefault("SDL_VIDEODRIVER", "dummy")
    env.setdefault("SDL_AUDIODRIVER", "dummy")
    return subprocess.run(
        [sys.executable, str(RUN_CHECK)],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )


def test_run_check_passes_under_cp1252_stdout() -> None:
    result = _run_run_check("cp1252")
    assert result.returncode == 0, (
        f"run_check.py exited {result.returncode} under PYTHONIOENCODING=cp1252; "
        f"stderr tail: {(result.stderr or '')[-400:]}"
    )
    assert "UnicodeEncodeError" not in (result.stderr or ""), (
        "run_check.py emitted a UnicodeEncodeError under cp1252 stdout"
    )
    assert "All checks passed!" in result.stdout


def test_run_check_passes_under_utf8_stdout() -> None:
    result = _run_run_check("utf-8")
    assert result.returncode == 0, (
        f"run_check.py exited {result.returncode} under PYTHONIOENCODING=utf-8; "
        f"stderr tail: {(result.stderr or '')[-400:]}"
    )
    assert "All checks passed!" in result.stdout


def main() -> None:
    test_run_check_passes_under_cp1252_stdout()
    test_run_check_passes_under_utf8_stdout()
    print("run_check encoding regression checks passed.")


if __name__ == "__main__":
    main()