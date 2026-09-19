import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
README = PROJECT_ROOT / "README.md"
REQUIREMENTS = PROJECT_ROOT / "requirements.txt"


class RuntimeRequirementsTests(unittest.TestCase):
    def test_runtime_and_documentation_require_python_310_or_newer(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 10))

        readme = README.read_text(encoding="utf-8")
        self.assertIn("Python **3.10 or newer**", readme)
        self.assertIn("python-3.10%2B", readme)

    def test_pypi_requirements_only_contain_optional_pillow(self):
        active_requirements = [
            line.strip()
            for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]

        self.assertEqual(active_requirements, ["Pillow>=9.0"])

    def test_readme_documents_optional_native_dbus_stack_and_fallback(self):
        readme = README.read_text(encoding="utf-8")

        for expected in (
            "### Optional D-Bus support",
            "python3-gi",
            "python3-pydbus",
            "--system-site-packages",
            "falls back to `systemctl`",
        ):
            self.assertIn(expected, readme)


if __name__ == "__main__":
    unittest.main()
