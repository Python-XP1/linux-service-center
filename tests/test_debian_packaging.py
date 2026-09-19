import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = PROJECT_ROOT / "packaging" / "debian"


class DebianPackagingTests(unittest.TestCase):
    def read_template(self, name: str) -> str:
        return (TEMPLATE_DIR / name).read_text(encoding="utf-8")

    def test_runtime_install_manifest_is_explicit_and_excludes_development_state(self):
        manifest = self.read_template("install.txt")
        lines = {
            line.strip()
            for line in manifest.splitlines()
            if line.strip()
        }

        expected_runtime = {
            "assistant usr/lib/linux-service-center",
            "backends usr/lib/linux-service-center",
            "cli usr/lib/linux-service-center",
            "core usr/lib/linux-service-center",
            "diagnostics usr/lib/linux-service-center",
            "models usr/lib/linux-service-center",
            "ui usr/lib/linux-service-center",
            "logo.PNG usr/lib/linux-service-center",
            "debian/linux-service-center.desktop usr/share/applications",
        }
        self.assertEqual(lines, expected_runtime)

        for forbidden in (
            "tests",
            "legacy",
            "screenshots",
            "services.json",
            "settings.json",
            "favorites.json",
            ".mypy_cache",
            ".agents",
            ".codex",
        ):
            self.assertNotIn(forbidden, manifest)

    def test_control_declares_architecture_runtime_and_optional_dependencies(self):
        control = self.read_template("control.txt")

        self.assertIn("Package: linux-service-center", control)
        self.assertIn("Architecture: all", control)
        self.assertIn("python3 (>= 3.10)", control)
        self.assertIn("python3-tk", control)
        self.assertIn("sudo", control)
        self.assertIn("systemd", control)
        self.assertIn("procps", control)
        self.assertIn("psmisc", control)
        self.assertIn("util-linux", control)
        self.assertIn("Recommends:", control)
        self.assertIn("python3-pil", control)
        self.assertIn("python3-pil.imagetk", control)
        self.assertIn("Suggests:", control)
        self.assertIn("python3-pydbus", control)

    def test_debian_build_runs_full_tests_before_binary_packaging(self):
        rules = self.read_template("rules.txt")

        self.assertIn("override_dh_auto_test:", rules)
        self.assertIn(
            "python3 -m unittest discover -s tests -v",
            rules,
        )
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", rules)
        self.assertIn(
            "debian/linux-service-center-launcher "
            "debian/linux-service-center/usr/bin/linux-service-center",
            rules,
        )
        self.assertIn(
            "debian/linux-service-center-cli-launcher "
            "debian/linux-service-center/usr/bin/linux-service-center-cli",
            rules,
        )

    def test_launchers_use_fixed_runtime_without_cwd_or_user_site_shadowing(self):
        gui = self.read_template("gui-launcher.sh")
        cli = self.read_template("cli-launcher.sh")

        for launcher in (gui, cli):
            self.assertIn("APP_DIR=/usr/lib/linux-service-center", launcher)
            self.assertIn('cd "$APP_DIR"', launcher)
            self.assertIn("/usr/bin/python3 -E -s -B", launcher)
            self.assertNotIn("PYTHONPATH=", launcher)

        self.assertIn("-m ui.app", gui)
        self.assertIn("-m cli.app", cli)

    def test_launcher_python_flags_prevent_hostile_pythonpath_shadowing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            installed = root / "installed"
            hostile = root / "hostile"
            (installed / "cli").mkdir(parents=True)
            (hostile / "cli").mkdir(parents=True)
            (installed / "cli" / "__init__.py").write_text("", encoding="utf-8")
            (hostile / "cli" / "__init__.py").write_text("", encoding="utf-8")
            (installed / "cli" / "app.py").write_text(
                "print('INSTALLED_RUNTIME')\n",
                encoding="utf-8",
            )
            (hostile / "cli" / "app.py").write_text(
                "print('HOSTILE_CWD_OR_PATH')\n",
                encoding="utf-8",
            )

            env = os.environ.copy()
            env["PYTHONPATH"] = str(hostile)
            result = subprocess.run(
                [sys.executable, "-E", "-s", "-B", "-m", "cli.app"],
                cwd=installed,
                env=env,
                text=True,
                capture_output=True,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "INSTALLED_RUNTIME")

    def test_desktop_entry_uses_packaged_launcher_and_logo(self):
        desktop = self.read_template("desktop-entry.txt")

        self.assertIn("Type=Application", desktop)
        self.assertIn("Exec=linux-service-center", desktop)
        self.assertIn(
            "Icon=/usr/lib/linux-service-center/logo.PNG",
            desktop,
        )
        self.assertIn("Terminal=false", desktop)

    def test_package_version_is_development_not_release_candidate(self):
        changelog = self.read_template("changelog.txt")

        self.assertTrue(
            changelog.startswith(
                "linux-service-center (0.10.0~dev1)"
            )
        )
        self.assertNotIn("~rc", changelog.lower())

    def test_build_script_uses_fresh_tree_and_copies_only_finished_deb_back(self):
        script = (
            PROJECT_ROOT / "scripts" / "build_deb.sh"
        ).read_text(encoding="utf-8")

        self.assertIn("mktemp -d", script)
        self.assertIn("dpkg-checkbuilddeps", script)
        self.assertIn("dpkg-buildpackage -b -us -uc", script)
        self.assertIn('OUTPUT_DIR="$PROJECT_ROOT/dist"', script)
        self.assertIn("copy_python_tree", script)
        self.assertIn("-type f -name '*.py'", script)
        self.assertIn("staged source contains Python bytecode", script)
        self.assertIn("staged source contains __pycache__", script)
        self.assertNotIn('cp -a "$PROJECT_ROOT/$directory"', script)
        self.assertNotIn("sudo apt install -y", script)


if __name__ == "__main__":
    unittest.main()
