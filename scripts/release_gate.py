#!/usr/bin/env python3
"""Reproducible source/test gate for Linux Service Center releases.

Development mode validates the current staging tree. Strict/release mode never
executes that working tree: it clones the repository into a fresh temporary
checkout at the exact HEAD commit and validates only that isolated snapshot.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tokenize
from dataclasses import asdict, dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = (
    "README.md",
    "CHANGELOG.md",
    "LICENSE.txt",
    "requirements.txt",
)
SCAN_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".agents",
        ".codex",
        ".mypy_cache",
        ".stfolder",
        ".venv",
        "venv",
        "__pycache__",
    }
)
GIT_TIMEOUT_SECONDS = 30
TEST_TIMEOUT_SECONDS = 120


class GateFailure(RuntimeError):
    """A release-gate condition was not satisfied."""


@dataclass(frozen=True)
class TestSummary:
    count: int
    skipped: int


@dataclass(frozen=True)
class GateReport:
    mode: str
    source: str
    commit: str | None
    tree: str | None
    clean_before: bool | None
    clean_after: bool | None
    tag: str | None
    python_files: int
    tests: int
    skipped: int
    source_manifest_sha256: str


def _run(
    command: list[str],
    root: Path,
    *,
    timeout: float,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            command,
            cwd=root,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except (FileNotFoundError, PermissionError, OSError) as error:
        raise GateFailure(f"Cannot execute {command[0]}: {error}") from error
    except subprocess.TimeoutExpired as error:
        raise GateFailure(
            f"Command timed out after {timeout:g} seconds: {' '.join(command)}"
        ) from error


def _git(
    root: Path,
    *arguments: str,
    check: bool = True,
) -> subprocess.CompletedProcess:
    result = _run(
        ["git", *arguments],
        root,
        timeout=GIT_TIMEOUT_SECONDS,
    )
    if check and result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "unknown Git error"
        raise GateFailure(f"git {' '.join(arguments)} failed: {message}")
    return result


def is_git_checkout(root: Path) -> bool:
    try:
        result = _git(root, "rev-parse", "--is-inside-work-tree", check=False)
    except GateFailure:
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def git_commit(root: Path) -> str:
    return _git(root, "rev-parse", "HEAD").stdout.strip()


def git_tree(root: Path) -> str:
    return _git(root, "rev-parse", "HEAD^{tree}").stdout.strip()


def git_status(root: Path) -> str:
    return _git(
        root,
        "status",
        "--porcelain",
        "--untracked-files=all",
    ).stdout


def index_flags_that_hide_worktree_changes(root: Path) -> list[str]:
    """Return tracked paths whose index flags can hide working-tree changes."""
    output = _git(root, "ls-files", "-v").stdout
    flagged = []

    for line in output.splitlines():
        if len(line) < 3 or line[1] != " ":
            continue

        marker = line[0]
        path = line[2:]

        # With -v, assume-unchanged entries use a lower-case status letter.
        # Skip-worktree is reported as S. Both are rejected for a release gate.
        if marker.islower() or marker == "S":
            flagged.append(path)

    return flagged


def worktree_is_release_clean(root: Path) -> bool:
    return (
        not git_status(root).strip()
        and not index_flags_that_hide_worktree_changes(root)
    )


def assert_clean_worktree(root: Path) -> None:
    status = git_status(root)
    flagged = index_flags_that_hide_worktree_changes(root)

    if not status.strip() and not flagged:
        return

    details = []
    if status.strip():
        details.extend(status.splitlines()[:20])
    if flagged:
        details.append(
            "index flags hiding worktree changes: "
            + ", ".join(flagged[:20])
        )

    raise GateFailure(
        "Git worktree is not release-clean. Commit/stage normal changes and "
        "remove assume-unchanged/skip-worktree flags before a strict gate:\n"
        + "\n".join(details)
    )


def assert_tag_points_at_head(root: Path, tag: str, head: str) -> None:
    if not tag or any(char.isspace() for char in tag):
        raise GateFailure("Release tag must be one non-empty Git ref name.")

    result = _git(
        root,
        "rev-parse",
        "--verify",
        f"refs/tags/{tag}^{{commit}}",
        check=False,
    )
    if result.returncode != 0:
        raise GateFailure(f"Release tag does not exist: {tag}")

    tagged_commit = result.stdout.strip()
    if tagged_commit != head:
        raise GateFailure(
            f"Release tag {tag} points to {tagged_commit}, not tested HEAD {head}."
        )


def assert_required_paths(root: Path) -> None:
    missing = [name for name in REQUIRED_FILES if not (root / name).is_file()]
    if not (root / "tests").is_dir():
        missing.append("tests/")

    if missing:
        raise GateFailure(
            "Required release paths are missing: " + ", ".join(missing)
        )


def assert_release_snapshot(root: Path) -> None:
    """Validate properties that must be true inside the committed snapshot."""
    assert_required_paths(root)

    symlink_paths = []
    for current_root, dirs, names in os.walk(root):
        if ".git" in dirs:
            dirs.remove(".git")
        current = Path(current_root)
        for name in [*dirs, *names]:
            path = current / name
            if path.is_symlink():
                symlink_paths.append(path.relative_to(root).as_posix())

    if symlink_paths:
        raise GateFailure(
            "Symlinks are forbidden in a release snapshot because their "
            "targets are not guaranteed to be part of the tested commit: "
            + ", ".join(sorted(symlink_paths)[:20])
        )

    discoverable = sorted((root / "tests").glob("test*.py"))
    if not discoverable:
        raise GateFailure(
            "Committed tests/ contains no discoverable test*.py files."
        )

    cache_artifacts = []
    for current_root, dirs, names in os.walk(root):
        current = Path(current_root)
        if ".git" in dirs:
            dirs.remove(".git")

        for name in names:
            path = current / name
            if name.endswith((".pyc", ".pyo")) or "__pycache__" in path.parts:
                cache_artifacts.append(path.relative_to(root).as_posix())

    if cache_artifacts:
        raise GateFailure(
            "Committed executable Python cache artifacts are forbidden in a "
            "release snapshot: " + ", ".join(cache_artifacts[:20])
        )


def materialize_commit(root: Path, commit: str, destination: Path) -> None:
    """Create an independent local clone checked out at exactly *commit*."""
    destination = destination.resolve()
    if destination.exists():
        raise GateFailure(f"Snapshot destination already exists: {destination}")

    clone = _run(
        [
            "git",
            "clone",
            "--quiet",
            "--no-hardlinks",
            "--no-checkout",
            "--",
            str(root),
            str(destination),
        ],
        root,
        timeout=GIT_TIMEOUT_SECONDS,
    )
    if clone.returncode != 0:
        message = clone.stderr.strip() or clone.stdout.strip() or "unknown clone error"
        raise GateFailure(f"Could not materialize release snapshot: {message}")

    checkout = _git(
        destination,
        "checkout",
        "--quiet",
        "--detach",
        commit,
        check=False,
    )
    if checkout.returncode != 0:
        message = (
            checkout.stderr.strip()
            or checkout.stdout.strip()
            or "unknown checkout error"
        )
        raise GateFailure(
            f"Could not check out tested commit {commit}: {message}"
        )

    actual = git_commit(destination)
    if actual != commit:
        raise GateFailure(
            f"Isolated snapshot resolved to {actual}, expected {commit}."
        )


def _fallback_python_files(root: Path) -> list[Path]:
    files: list[Path] = []

    for current_root, dirs, names in os.walk(root):
        dirs[:] = [
            name
            for name in dirs
            if name not in SCAN_EXCLUDED_DIRS
        ]
        current = Path(current_root)
        for name in names:
            if name.endswith(".py"):
                files.append(current / name)

    return sorted(files)


def python_files_for_gate(root: Path) -> list[Path]:
    return _fallback_python_files(root)


def compile_python_files(paths: list[Path], root: Path) -> None:
    failures: list[str] = []

    for path in paths:
        try:
            with tokenize.open(path) as source_file:
                source = source_file.read()
            compile(source, str(path.relative_to(root)), "exec")
        except (OSError, SyntaxError, UnicodeError) as error:
            failures.append(f"{path.relative_to(root)}: {error}")

    if failures:
        raise GateFailure(
            "Python compilation failed:\n" + "\n".join(failures)
        )


def source_manifest_sha256(root: Path) -> str:
    """Hash all source-snapshot files except Git's own metadata."""
    digest = hashlib.sha256()

    for current_root, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name != ".git")
        current = Path(current_root)

        for name in sorted(names):
            path = current / name
            relative = path.relative_to(root).as_posix().encode("utf-8")
            digest.update(relative)
            digest.update(b"\0")

            if path.is_symlink():
                digest.update(b"L")
                digest.update(os.readlink(path).encode("utf-8", errors="surrogateescape"))
            elif path.is_file():
                digest.update(b"F")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
            else:
                continue

            digest.update(b"\0")

    return digest.hexdigest()


def parse_test_summary(output: str) -> TestSummary:
    match = re.search(r"Ran\s+(\d+)\s+tests?", output)
    if match is None:
        raise GateFailure("Could not determine unittest test count.")

    count = int(match.group(1))
    if count <= 0:
        raise GateFailure("unittest discovered zero tests.")

    skipped_match = re.search(r"skipped=(\d+)", output)
    skipped = int(skipped_match.group(1)) if skipped_match else 0
    return TestSummary(count=count, skipped=skipped)


def sanitized_test_environment() -> dict[str, str]:
    env = os.environ.copy()

    for key in (
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONINSPECT",
        "PYTHONPYCACHEPREFIX",
    ):
        env.pop(key, None)

    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONHASHSEED"] = "0"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def run_tests(root: Path) -> TestSummary:
    result = _run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-v",
        ],
        root,
        timeout=TEST_TIMEOUT_SECONDS,
        env=sanitized_test_environment(),
    )
    output = "\n".join(part for part in (result.stdout, result.stderr) if part)

    if result.returncode != 0:
        tail = "\n".join(output.splitlines()[-80:])
        raise GateFailure(
            "Unit tests failed. Last output lines:\n" + tail
        )

    return parse_test_summary(output)


def _validate_test_source(root: Path) -> tuple[int, TestSummary, str]:
    python_files = python_files_for_gate(root)
    if not python_files:
        raise GateFailure("No Python source files found for compilation.")

    compile_python_files(python_files, root)
    manifest_before = source_manifest_sha256(root)
    test_summary = run_tests(root)
    manifest_after = source_manifest_sha256(root)

    if manifest_after != manifest_before:
        raise GateFailure(
            "The validated source snapshot changed during the test run. "
            f"Before={manifest_before}, after={manifest_after}."
        )

    return len(python_files), test_summary, manifest_before


def _run_isolated_commit_gate(
    root: Path,
    commit: str,
) -> tuple[int, TestSummary, str]:
    with tempfile.TemporaryDirectory(
        prefix="linux-service-center-release-gate-"
    ) as tmpdir:
        snapshot = Path(tmpdir) / "snapshot"
        materialize_commit(root, commit, snapshot)
        assert_release_snapshot(snapshot)
        return _validate_test_source(snapshot)


def run_gate(
    root: Path,
    *,
    require_clean: bool = False,
    release_tag: str | None = None,
) -> GateReport:
    root = root.resolve()
    assert_required_paths(root)

    git_available = is_git_checkout(root)
    strict = require_clean or release_tag is not None

    if strict and not git_available:
        raise GateFailure(
            "Strict/release gate requires a Git checkout so the tested source "
            "can be tied to an exact commit."
        )

    commit = git_commit(root) if git_available else None
    tree = git_tree(root) if git_available else None
    clean_before = None
    clean_after = None

    if strict:
        assert_clean_worktree(root)
        clean_before = True

        if release_tag is not None:
            assert_tag_points_at_head(root, release_tag, commit or "")

        python_count, test_summary, manifest = _run_isolated_commit_gate(
            root,
            commit or "",
        )
        source = "isolated-commit-snapshot"
    else:
        clean_before = (
            worktree_is_release_clean(root)
            if git_available
            else None
        )
        python_count, test_summary, manifest = _validate_test_source(root)
        source = "working-tree"

    if git_available:
        ending_commit = git_commit(root)
        if ending_commit != commit:
            raise GateFailure(
                f"HEAD changed during gate: {commit} -> {ending_commit}."
            )

        clean_after = worktree_is_release_clean(root)
        if strict and not clean_after:
            raise GateFailure(
                "The original Git worktree changed during the isolated gate."
            )

        if release_tag is not None:
            assert_tag_points_at_head(root, release_tag, ending_commit)

    return GateReport(
        mode="release" if release_tag else ("strict" if require_clean else "development"),
        source=source,
        commit=commit,
        tree=tree,
        clean_before=clean_before,
        clean_after=clean_after,
        tag=release_tag,
        python_files=python_count,
        tests=test_summary.count,
        skipped=test_summary.skipped,
        source_manifest_sha256=manifest,
    )


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compile and test Linux Service Center release sources."
    )
    parser.add_argument(
        "--require-clean",
        action="store_true",
        help=(
            "require a release-clean Git checkout and test a fresh isolated "
            "checkout of HEAD"
        ),
    )
    parser.add_argument(
        "--release-tag",
        metavar="TAG",
        help=(
            "require TAG to resolve exactly to HEAD and test that exact commit "
            "in isolation"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the final gate report as JSON",
    )
    return parser


def _print_human_report(report: GateReport) -> None:
    print("=== Linux Service Center release gate: PASS ===")
    print(f"Mode:          {report.mode}")
    print(f"Source:        {report.source}")
    print(f"Commit:        {report.commit or 'not a Git checkout'}")
    print(f"Tree:          {report.tree or 'not a Git checkout'}")
    print(f"Tag:           {report.tag or '-'}")
    print(f"Clean before:  {report.clean_before}")
    print(f"Clean after:   {report.clean_after}")
    print(f"Python files:  {report.python_files}")
    print(f"Tests:         {report.tests}")
    print(f"Skipped:       {report.skipped}")
    print(f"Source SHA:    {report.source_manifest_sha256}")


def main(argv: list[str] | None = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    started = time.monotonic()

    try:
        report = run_gate(
            PROJECT_ROOT,
            require_clean=args.require_clean,
            release_tag=args.release_tag,
        )
    except GateFailure as error:
        print(f"RELEASE GATE FAILED: {error}", file=sys.stderr)
        return 1

    if args.json:
        payload = asdict(report)
        payload["duration_seconds"] = round(time.monotonic() - started, 3)
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        _print_human_report(report)
        print(f"Duration:      {time.monotonic() - started:.3f}s")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
