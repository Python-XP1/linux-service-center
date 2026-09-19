import subprocess
import unittest
from unittest.mock import Mock, patch

from core.admin_auth import verify_sudo_password


class AdminAuthTests(unittest.TestCase):
    @patch("core.admin_auth.subprocess.run")
    def test_verify_sudo_password_uses_validation_only(self, run):
        run.return_value = Mock(returncode=0)

        self.assertTrue(verify_sudo_password("secret"))
        run.assert_called_once_with(
            ["sudo", "-S", "-v"],
            input="secret\n",
            text=True,
            capture_output=True,
            timeout=10,
        )

    @patch("core.admin_auth.subprocess.run")
    def test_verify_sudo_password_rejects_failure_and_blank(self, run):
        run.return_value = Mock(returncode=1)
        self.assertFalse(verify_sudo_password("wrong"))
        self.assertFalse(verify_sudo_password(""))
        self.assertEqual(run.call_count, 1)

    @patch("core.admin_auth.subprocess.run", side_effect=subprocess.TimeoutExpired("sudo", 10))
    def test_verify_sudo_password_fails_closed_on_execution_errors(self, run):
        self.assertFalse(verify_sudo_password("secret"))
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
