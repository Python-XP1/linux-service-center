import platform
import shutil
import subprocess


SEPARATOR = "------------------------"
LABEL_WIDTH = 12
COMMAND_TIMEOUT_SECONDS = 5


def run_command(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command,
            text=True,
            capture_output=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return "Command timed out."
    except (FileNotFoundError, PermissionError, OSError):
        return "Command failed."

    if result.returncode != 0:
        return result.stderr.strip() or "Command failed."

    return result.stdout.strip()


def add_section(lines: list[str], title: str) -> None:
    if lines:
        lines.append("")

    lines.append(title)
    lines.append(SEPARATOR)


def add_value(lines: list[str], label: str, value: str) -> None:
    lines.append(f"{label + ':':<{LABEL_WIDTH}}{value}")


def parse_cpu_model(cpu_output: str) -> str:
    if not cpu_output:
        return "Not available"

    if ":" in cpu_output:
        return cpu_output.split(":", 1)[1].strip()

    return cpu_output.strip()


def parse_memory(memory_output: str) -> dict[str, str]:
    memory = {
        "total": "Not available",
        "used": "Not available",
        "free": "Not available",
        "available": "Not available",
    }

    for line in memory_output.splitlines():
        line = line.strip()

        if ":" not in line or line.lower().startswith("swap:"):
            continue

        parts = line.split()
        if len(parts) >= 7:
            memory["total"] = parts[1]
            memory["used"] = parts[2]
            memory["free"] = parts[3]
            memory["available"] = parts[6]
        break

    return memory


def read_temperature() -> str:
    value = run_command(
        [
            "sh",
            "-c",
            "cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null | awk '{print $1/1000 \" °C\"}' || echo 'Not available'",
        ]
    )

    if not value or value in {"Command failed.", "Command timed out.", "Not available"}:
        return "n/a"

    return value


def read_cpu_load() -> str:
    """Return one-minute load average normalized by logical CPU count.

    This is scheduler load, not CPU utilization, so it is deliberately not
    rendered as a percentage.
    """
    load = run_command(["sh", "-c", "awk '{print $1}' /proc/loadavg"])

    try:
        cpu_count = int(run_command(["nproc"]))
        load_value = float(load)
    except (TypeError, ValueError):
        return "n/a"

    if cpu_count <= 0 or load_value < 0:
        return "n/a"

    return f"{load_value / cpu_count:.2f}/core"


def get_system_metrics() -> dict[str, str]:
    memory = parse_memory(run_command(["free", "-h"]))
    disk = shutil.disk_usage("/")

    memory_available = memory["available"]
    if memory_available == "Not available":
        memory_available = "n/a"

    return {
        "temperature": read_temperature(),
        "disk_free": f"{disk.free // (1024**3)} GB",
        "memory_available": memory_available,
        "cpu_load": read_cpu_load(),
    }


def get_system_diagnostics() -> str:
    lines = []

    add_section(lines, "🖥️ System")
    add_value(lines, "OS", f"{platform.system()} {platform.release()}")
    add_value(lines, "Machine", platform.machine())
    add_value(lines, "Python", platform.python_version())

    add_section(lines, "⚙️ CPU")
    cpu_model = parse_cpu_model(
        run_command(["sh", "-c", "lscpu | grep 'Model name' || true"])
    )
    add_value(lines, "Model", cpu_model)

    add_section(lines, "🧠 Memory")
    memory = parse_memory(run_command(["free", "-h"]))
    add_value(lines, "Total", memory["total"])
    add_value(lines, "Used", memory["used"])
    add_value(lines, "Free", memory["free"])
    add_value(lines, "Available", memory["available"])

    add_section(lines, "💾 Disk")
    disk = shutil.disk_usage("/")
    add_value(lines, "Total", f"{disk.total // (1024**3)} GB")
    add_value(lines, "Used", f"{disk.used // (1024**3)} GB")
    add_value(lines, "Free", f"{disk.free // (1024**3)} GB")

    add_section(lines, "🌡️ Temperature")
    lines.append(
        run_command(
            [
                "sh",
                "-c",
                "cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null | awk '{print $1/1000 \" °C\"}' || echo 'Not available'",
            ]
        )
    )

    return "\n".join(lines)
