import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import release_gate


def _run_git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=root,
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(arguments)} failed: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def _write_required_project_files(root: Path) -> None:
    for filename in (
        "README.md",
        "CHANGELOG.md",
        "LICENSE.txt",
        "requirements.txt",
    ):
        (root / filename).write_text("test\n", encoding="utf-8")
    (root / "tests").mkdir(exist_ok=True)


def _init_repo(root: Path) -> None:
    _run_git(root, "init", "-q")
    _run_git(root, "config", "user.email", "gate-test@example.invalid")
    _run_git(root, "config", "user.name", "Release Gate Test")


def _commit_all(root: Path, message: str = "fixture") -> None:
    _run_git(root, "add", ".")
    _run_git(root, "commit", "-q", "-m", message)


def _create_passing_repo(root: Path) -> None:
    _write_required_project_files(root)
    (root / ".gitignore").write_text(
        "__pycache__/\n*.pyc\ntests/test_ignored.py\n",
        encoding="utf-8",
    )
    (root / "subject.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "tests" / "test_subject.py").write_text(
        "import unittest\n"
        "import subject\n\n"
        "class SubjectTests(unittest.TestCase):\n"
        "    def test_committed_value(self):\n"
        "        self.assertEqual(subject.VALUE, 1)\n",
        encoding="utf-8",
    )
    _init_repo(root)
    _commit_all(root)


class ReleaseGateParsingTests(unittest.TestCase):
    def test_parse_test_summary_reads_count_and_skips(self):
        summary = release_gate.parse_test_summary(
            "Ran 252 tests in 0.201s\n\nOK (skipped=1)\n"
        )

        self.assertEqual(summary.count, 252)
        self.assertEqual(summary.skipped, 1)

    def test_parse_test_summary_rejects_missing_count(self):
        with self.assertRaises(release_gate.GateFailure):
            release_gate.parse_test_summary("OK")

    def test_parse_test_summary_rejects_zero_tests(self):
        with self.assertRaises(release_gate.GateFailure) as context:
            release_gate.parse_test_summary(
                "Ran 0 tests in 0.001s\n\nOK\n"
            )

        self.assertIn("zero tests", str(context.exception))


class ReleaseGateCompilationTests(unittest.TestCase):
    def test_compile_python_files_accepts_valid_source_without_writing_pyc(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            source = root / "demo.py"
            source.write_text("value = 42\n", encoding="utf-8")

            release_gate.compile_python_files([source], root)

            self.assertFalse((root / "__pycache__").exists())

    def test_compile_python_files_reports_syntax_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            source = root / "broken.py"
            source.write_text("if True print('broken')\n", encoding="utf-8")

            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.compile_python_files([source], root)

            self.assertIn("broken.py", str(context.exception))

    def test_fallback_scan_excludes_dev_and_cache_directories(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            keep = root / "core" / "keep.py"
            ignored = root / ".mypy_cache" / "ignored.py"
            pycache = root / "__pycache__" / "cached.py"

            keep.parent.mkdir()
            ignored.parent.mkdir()
            pycache.parent.mkdir()
            keep.write_text("pass\n", encoding="utf-8")
            ignored.write_text("pass\n", encoding="utf-8")
            pycache.write_text("pass\n", encoding="utf-8")

            found = release_gate.python_files_for_gate(root)

            self.assertEqual(found, [keep])


class ReleaseGateGitIdentityTests(unittest.TestCase):
    def test_release_tag_must_point_to_tested_head(self):
        result = subprocess.CompletedProcess(
            args=["git"],
            returncode=0,
            stdout="different-commit\n",
            stderr="",
        )

        with patch.object(release_gate, "_git", return_value=result):
            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.assert_tag_points_at_head(
                    Path("/tmp/project"),
                    "v1.0.0",
                    "tested-head",
                )

        self.assertIn("not tested HEAD", str(context.exception))

    def test_release_tag_accepts_exact_tested_head(self):
        result = subprocess.CompletedProcess(
            args=["git"],
            returncode=0,
            stdout="tested-head\n",
            stderr="",
        )

        with patch.object(release_gate, "_git", return_value=result):
            release_gate.assert_tag_points_at_head(
                Path("/tmp/project"),
                "v1.0.0",
                "tested-head",
            )

    def test_strict_gate_requires_git_checkout(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_required_project_files(root)

            with patch.object(
                release_gate,
                "is_git_checkout",
                return_value=False,
            ):
                with self.assertRaises(release_gate.GateFailure) as context:
                    release_gate.run_gate(root, require_clean=True)

        self.assertIn("requires a Git checkout", str(context.exception))

    def test_release_snapshot_requires_discoverable_tests(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _write_required_project_files(root)
            (root / "tests" / "helper.py").write_text(
                "VALUE = 1\n",
                encoding="utf-8",
            )

            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.assert_release_snapshot(root)

        self.assertIn("no discoverable", str(context.exception))

    def test_dirty_worktree_fails_strict_identity_check(self):
        with patch.object(
            release_gate,
            "git_status",
            return_value=" M core/service_manager.py\n",
        ), patch.object(
            release_gate,
            "index_flags_that_hide_worktree_changes",
            return_value=[],
        ):
            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.assert_clean_worktree(Path("/tmp/project"))

        self.assertIn("not release-clean", str(context.exception))


@unittest.skipUnless(shutil.which("git"), "git is required for integration fixtures")
class ReleaseGateRealGitIntegrationTests(unittest.TestCase):
    def test_strict_gate_executes_fresh_commit_snapshot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            _create_passing_repo(root)

            report = release_gate.run_gate(root, require_clean=True)

            self.assertEqual(report.tests, 1)
            self.assertEqual(report.source, "isolated-commit-snapshot")
            self.assertEqual(report.commit, _run_git(root, "rev-parse", "HEAD"))
            self.assertTrue(report.clean_before)
            self.assertTrue(report.clean_after)

    def test_ignored_untracked_test_and_cache_cannot_join_release_suite(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            _create_passing_repo(root)

            ignored_test = root / "tests" / "test_ignored.py"
            ignored_test.write_text(
                "import unittest\n\n"
                "class IgnoredTests(unittest.TestCase):\n"
                "    def test_must_not_execute(self):\n"
                "        self.fail('ignored test escaped into release gate')\n",
                encoding="utf-8",
            )
            cache_dir = root / "__pycache__"
            cache_dir.mkdir()
            (cache_dir / "subject.cpython-311.pyc").write_bytes(
                b"not valid bytecode and must never be copied"
            )

            report = release_gate.run_gate(root, require_clean=True)

            self.assertEqual(report.tests, 1)
            self.assertTrue(ignored_test.exists())


    def test_committed_external_python_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            root = base / "repo"
            root.mkdir()
            external = base / "external.py"
            external.write_text("VALUE = 1\n", encoding="utf-8")

            _write_required_project_files(root)
            (root / "subject.py").symlink_to(external)
            (root / "tests" / "test_subject.py").write_text(
                "import unittest\n"
                "import subject\n\n"
                "class SubjectTests(unittest.TestCase):\n"
                "    def test_value(self):\n"
                "        self.assertEqual(subject.VALUE, 1)\n",
                encoding="utf-8",
            )
            _init_repo(root)
            _commit_all(root)

            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.run_gate(root, require_clean=True)

        self.assertIn("Symlinks are forbidden", str(context.exception))

    def test_assume_unchanged_is_rejected_before_release_gate(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            _create_passing_repo(root)

            _run_git(root, "update-index", "--assume-unchanged", "subject.py")
            (root / "subject.py").write_text("VALUE = 2\n", encoding="utf-8")

            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.run_gate(root, require_clean=True)

            self.assertIn("index flags", str(context.exception))

    def test_committed_helper_only_suite_cannot_pass_with_zero_tests(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            _write_required_project_files(root)
            (root / "subject.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "tests" / "helper.py").write_text(
                "VALUE = 1\n",
                encoding="utf-8",
            )
            _init_repo(root)
            _commit_all(root)

            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.run_gate(root, require_clean=True)

            self.assertIn("no discoverable", str(context.exception))

    def test_test_modifying_isolated_source_fails_manifest_check(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            _write_required_project_files(root)
            (root / "subject.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "tests" / "test_mutation.py").write_text(
                "import unittest\n"
                "from pathlib import Path\n\n"
                "class MutationTests(unittest.TestCase):\n"
                "    def test_mutates_source(self):\n"
                "        target = Path(__file__).resolve().parents[1] / 'subject.py'\n"
                "        target.write_text('VALUE = 2\\n', encoding='utf-8')\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            _init_repo(root)
            _commit_all(root)

            with self.assertRaises(release_gate.GateFailure) as context:
                release_gate.run_gate(root, require_clean=True)

            self.assertIn("changed during the test run", str(context.exception))


class ReleaseGateExecutionTests(unittest.TestCase):
    def test_run_tests_forces_isolated_non_bytecode_environment(self):
        completed = subprocess.CompletedProcess(
            args=["python"],
            returncode=0,
            stdout="",
            stderr="Ran 7 tests in 0.01s\n\nOK\n",
        )

        with patch.object(
            release_gate,
            "_run",
            return_value=completed,
        ) as run:
            with patch.dict(
                os.environ,
                {
                    "PYTHONPATH": "/tmp/injected",
                    "PYTHONHOME": "/tmp/home",
                },
                clear=False,
            ):
                summary = release_gate.run_tests(Path("/tmp/project"))

        self.assertEqual(summary.count, 7)
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(env["PYTHONHASHSEED"], "0")
        self.assertEqual(env["PYTHONNOUSERSITE"], "1")
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("PYTHONHOME", env)

    def test_ci_workflow_uses_strict_and_tagged_gate(self):
        workflow_path = (
            Path(__file__).resolve().parent.parent
            / ".github"
            / "workflows"
            / "release-gate.yml"
        )
        if not workflow_path.is_file():
            self.skipTest(
                "GitHub workflow is repository CI metadata and is not present "
                "in this source-package test environment"
            )

        workflow = workflow_path.read_text(encoding="utf-8")

        self.assertIn(
            "python scripts/release_gate.py --require-clean",
            workflow,
        )
        self.assertIn(
            'python scripts/release_gate.py --release-tag "$GITHUB_REF_NAME"',
            workflow,
        )
        self.assertIn('"3.10"', workflow)
        self.assertIn('"3.11"', workflow)
        self.assertIn('"3.12"', workflow)


if __name__ == "__main__":
    unittest.main()
