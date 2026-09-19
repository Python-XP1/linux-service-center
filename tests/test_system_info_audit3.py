import unittest
from unittest.mock import patch

from diagnostics import system_info


class SystemInfoAudit3Tests(unittest.TestCase):
    def test_cpu_metric_is_normalized_load_not_fake_percentage(self):
        with patch.object(
            system_info,
            "run_command",
            side_effect=["2.00", "4"],
        ):
            value = system_info.read_cpu_load()

        self.assertEqual(value, "0.50/core")
        self.assertNotIn("%", value)

    def test_cpu_metric_handles_invalid_or_impossible_values(self):
        cases = (
            (["bad", "4"], "n/a"),
            (["2.0", "0"], "n/a"),
            (["-1.0", "4"], "n/a"),
        )

        for values, expected in cases:
            with self.subTest(values=values), patch.object(
                system_info,
                "run_command",
                side_effect=values,
            ):
                self.assertEqual(system_info.read_cpu_load(), expected)

    def test_system_metrics_exposes_load_with_unambiguous_text(self):
        with patch.object(
            system_info,
            "parse_memory",
            return_value={"available": "2 Gi"},
        ), patch.object(
            system_info,
            "run_command",
            return_value="unused",
        ), patch.object(
            system_info,
            "read_temperature",
            return_value="42 °C",
        ), patch.object(
            system_info,
            "read_cpu_load",
            return_value="0.25/core",
        ), patch.object(
            system_info.shutil,
            "disk_usage",
            return_value=type(
                "Disk",
                (),
                {"free": 20 * (1024**3)},
            )(),
        ):
            metrics = system_info.get_system_metrics()

        self.assertEqual(metrics["cpu_load"], "0.25/core")
        self.assertEqual(metrics["memory_available"], "2 Gi")
        self.assertEqual(metrics["disk_free"], "20 GB")


if __name__ == "__main__":
    unittest.main()
