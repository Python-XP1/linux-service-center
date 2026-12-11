# Linux Service Center

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Platform](https://img.shields.io/badge/platform-Linux-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)
![Version](https://img.shields.io/badge/version-0.10.0--rc2-B79A6A)
![Status](https://img.shields.io/badge/status-release%20candidate-orange)

Linux Service Center is a Linux-only service management and diagnostics tool with a modern Tkinter GUI and an interactive CLI.

It is developed primarily on Raspberry Pi OS / Debian-family systems using `systemd`. Other systemd-based distributions may work, but are not currently covered by the same development test environment.

> [!WARNING]
> **Release candidate:** `v0.10.0-rc2`
>
> This is a release candidate, not a stable production release. It has passed the strict isolated-commit gate and practical Debian package validation, but broader distribution testing is still pending.

Public repository:

https://github.com/Python-XP1/linux-service-center

---

## Features

- Modern dark-themed GUI with responsive service controls
- Interactive CLI with the same core service-management capabilities
- SYSTEM and USER service discovery
- Start / Stop / Restart services
- Enable / Disable autostart
- Add and remove saved services
- Search and filter services by status and scope
- Service details and status information
- Service favorites shared between GUI and CLI
- Service log viewer
- Local service URL shortcuts
- Auto-refresh service monitoring
- System metrics for normalized 1-minute CPU scheduler load per logical core, RAM, disk and temperature
- Built-in system diagnostics
- Process Inspector with process grouping, parent-chain inspection, PID/start-time snapshot validation, per-unit cached systemd inspection, manager detection, restart-policy analysis, heuristic evidence scoring and recovery guidance
- Central fail-closed command safety classification for diagnostic suggestions
- Normal Mode / Advanced Mode separation for write operations
- D-Bus backend with `systemctl` fallback
- Direct GitHub repository shortcut and About dialog in the GUI

---

## Safety model

Read-only inspection and diagnostic features are available without Advanced Mode.

Write operations such as Start, Stop, Restart, Enable, Disable, Add and Remove require **Advanced Mode** in both GUI and CLI.

Advanced Mode validates administrator credentials with `sudo -v` and expires after five minutes of inactivity. System-scope write actions also require explicit confirmation before execution.

The Process Inspector does not automatically execute the recovery commands it suggests. Suggested commands are classified centrally as normal/read-only or Advanced, and unknown or ambiguous command forms fail closed to Advanced. Its evidence score is a diagnostic heuristic, not a calibrated probability; process snapshots are discarded when a detected PID start time changes during collection. During one analysis, systemd properties are queried once per unique manager/UID/unit and reused for matching processes; GUI analysis also supports cooperative cancellation when the diagnostics window is closed.

Command Safety is a conservative **UX guard**, not an authorization or sandbox boundary. Operating-system permissions, `sudo`, systemd and normal file permissions remain the real security boundaries. Bare executable names are trusted only as generated PATH-based suggestions; arbitrary executable paths, unknown `systemctl` options and Python execution require Advanced Mode.

Backend selection is scope-aware for read-only discovery: D-Bus is used when the matching system or user bus is available, with a read-only `systemctl` fallback. Mutating operations are not automatically retried through a second backend. GUI timeouts stop waiting for a result but do not pretend that an underlying D-Bus call has been cancelled; the corresponding background-task key remains reserved until the worker actually finishes. The optional pydbus path currently has no application-wide end-to-end deadline across an entire multi-call discovery/details operation, so prolonged D-Bus stalls remain a documented beta limitation.

User configuration is stored outside the installation tree under `$XDG_CONFIG_HOME/linux-service-center/`, or `~/.config/linux-service-center/` when `XDG_CONFIG_HOME` is unset or invalid. The files `services.json`, `settings.json` and `favorites.json` may contain local service names, paths, URLs or preferences and are written with private file permissions. Do not store passwords, API keys, tokens or private keys in them.

---

## Screenshots

The repository contains development screenshots used for documentation. They may lag slightly behind the latest development UI.

### Main GUI

![Linux Service Center main GUI](screenshots/main_gui.png)

### Add Service

![Add service dialog](screenshots/add_service.png)

### CLI

![Linux Service Center CLI](screenshots/cli.png)

### Diagnostics

![Diagnostics window](screenshots/diagnose.png)

---

## Requirements

### Required runtime

- Linux with `systemd`
- Python **3.10 or newer**
- Tkinter for the GUI
- `sudo` for Advanced Mode authentication and SYSTEM mutations
- standard Linux utilities used by diagnostics and service inspection, including `systemctl`, `journalctl`, `ps`, `pstree`, `free`, `nproc`, `lscpu` and `awk`

The current development/test environment uses **Python 3.11** on a Raspberry Pi OS / Debian-family system.

On Debian-family systems, the minimum GUI/development packages are typically:

```bash
sudo apt install python3-tk python3-venv sudo procps psmisc util-linux
```

### Optional Pillow support

Pillow is used only for high-quality logo rendering. If Pillow is unavailable, the GUI still starts normally and omits the logo.

The default `requirements.txt` installs this optional enhancement:

```bash
python3 -m pip install -r requirements.txt
```

### Optional D-Bus support

D-Bus discovery is an optional capability. If the Python D-Bus stack is unavailable or the matching system/user bus cannot be reached, read-only discovery falls back to `systemctl`.

`pydbus` relies on PyGObject/GObject-Introspection components that are native distribution dependencies. It is therefore intentionally **not** installed from `requirements.txt`.

On Debian-family systems, the relevant packages are commonly:

```bash
sudo apt install python3-gi python3-pydbus gir1.2-glib-2.0
```

If those distribution-provided Python modules should be visible inside a virtual environment, create that environment with system site packages:

```bash
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Package names can differ on non-Debian distributions.

---

## Installation

Clone the public repository:

```bash
git clone https://github.com/Python-XP1/linux-service-center.git
cd linux-service-center
```

A virtual environment is recommended. For the systemctl-only runtime path:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

For optional D-Bus support using distribution-provided PyGObject/pydbus modules, use the `--system-site-packages` variant shown in the Requirements section.

### Release Candidate Debian package

The repository contains a tested Debian packaging definition under `packaging/debian/`.
Because the project tooling keeps the development tree free of generated Debian
state, `scripts/build_deb.sh` creates a fresh temporary source tree,
materializes the standard `debian/` files there, runs the package test phase
and builds the binary package with `dpkg-buildpackage`.

Build the current release-candidate package with:

```bash
bash scripts/build_deb.sh
```

If Debian build tools are missing, install the build prerequisites first:

```bash
sudo apt install build-essential debhelper dpkg-dev git python3-tk python3-pil python3-pil.imagetk
```

The expected artifact is:

```text
dist/linux-service-center_0.10.0~rc2_all.deb
```

The package is intentionally marked as a Release Candidate, not a stable
release. Its runtime payload contains the supported application modules,
launchers, logo and desktop entry. Repository-local JSON state, tests,
screenshots, legacy code and developer caches are excluded from the installed
package.

To install the locally built package:

```bash
sudo apt install ./dist/linux-service-center_0.10.0~rc2_all.deb
```

The installed launchers are `linux-service-center` for the GUI and
`linux-service-center-cli` for the CLI.

### User configuration and migration

Linux Service Center does not write runtime configuration into the repository or installation directory. Per-user configuration is stored in:

```text
$XDG_CONFIG_HOME/linux-service-center/
```

or, by default:

```text
~/.config/linux-service-center/
```

The directory contains `services.json`, `settings.json` and `favorites.json` as needed. Missing default files are not created merely by reading settings or favorites.

For upgrades from older source-tree versions, a valid legacy JSON file found beside the application source is copied once into the new XDG location only when the corresponding XDG file does not already exist. The legacy file is left untouched and an existing XDG file is never overwritten by migration.

---

## Start GUI

From the project root:

```bash
python3 -m ui.app
```

## Start CLI

From the project root:

```bash
python3 -m cli.app
```

---

## Platform status

- **Primary development target:** Raspberry Pi OS / Debian-family Linux with `systemd`
- **Current test runtime:** Python 3.11
- **Expected but not yet covered by a maintained test matrix:** Ubuntu, Linux Mint and other compatible systemd-based distributions
- **Not supported:** Windows

USER-service behavior also depends on a reachable user systemd manager/session bus. This is not guaranteed in every SSH, container or headless-session setup.

---

## Relevant project structure

```text
linux-service-center/
├── assistant/      # backend-related helper logic
├── backends/       # D-Bus and systemctl service backends
├── cli/            # terminal interface
├── core/           # shared service, details, safety, auth, catalog and persistence logic
├── diagnostics/    # system diagnostics and Process Inspector
├── models/         # shared data models
├── screenshots/    # README/documentation screenshots
├── scripts/        # release/test gate tooling
├── tests/          # automated test suite
├── ui/             # Tkinter GUI, diagnostics window and shared theme
├── app.py
├── logo.PNG
├── requirements.txt
├── README.md
├── CHANGELOG.md
└── LICENSE.txt
```

GUI and CLI intentionally share the same core service-management, catalog filtering, service-detail retrieval/formatting, favorites, authentication and safety logic to reduce behavioral drift between interfaces.

The supported GUI entry point is `python3 -m ui.app`, which instantiates `ApplicationWindow`. `MainWindow` provides the reusable Tkinter shell plus generic window/mode/selection behavior, while service discovery, filtering, details, logs, persistence orchestration, authentication and service mutations use the `ApplicationWindow`/shared-core path rather than separate business implementations in the base class.

---

## Release validation

Development work can be checked from a non-Git staging copy with:

```bash
python3 scripts/release_gate.py
```

That mode compiles Python sources in memory and runs the full unittest suite, but it is **not sufficient for a release** because it cannot prove which Git commit was tested.

Before creating a release, copy the finished work into the Git checkout, commit it, and run the strict gate from a clean working tree:

```bash
python3 scripts/release_gate.py --require-clean
```

The strict gate requires a release-clean Git checkout, rejects index flags such as `assume-unchanged` / `skip-worktree`, then creates a fresh local clone checked out at the exact `HEAD` commit. Compilation and unittest discovery run only inside that isolated commit snapshot; ignored working-tree tests, stale bytecode caches and other unversioned executable files therefore cannot join the release test run.

The strict gate additionally requires:

- the required release documentation and a discoverable `tests/test*.py` suite to exist in the committed snapshot,
- no committed `.pyc` / `__pycache__` artifacts,
- at least one discovered unittest,
- the relevant Python source files to compile successfully in memory,
- the complete unittest suite to pass,
- the complete isolated source manifest to be identical before and after the tests,
- the original Git `HEAD`, tag relationship and release-clean worktree to remain unchanged during validation.

After the strict gate passes, create the release tag and validate that the tag resolves to the exact tested commit:

```bash
git tag -a vX.Y.Z -m "Linux Service Center vX.Y.Z"
python3 scripts/release_gate.py --release-tag vX.Y.Z
```

Only after that tagged gate succeeds should the tag be pushed or a release artifact be built.

GitHub Actions repeats the strict gate on Python 3.10, 3.11 and 3.12, runs an additional Pillow-enabled gate, and performs the exact tag-to-HEAD validation for pushed `v*` tags.

---

## Release status

Current release candidate: **v0.10.0-rc2**.

The current release-candidate cycle focuses on validating CLI/GUI parity, safer administrative actions, Process Inspector diagnostics, Debian packaging and upgrade behavior.

The latest stable release documented in the changelog remains **v0.9.4** until a new stable version is explicitly released.

Current automated Share validation: **323 discovered tests**; environments without Pillow skip the single optional Pillow-backed real-logo test. **80 Python files** pass in-memory syntax validation.

---

## License

MIT License. See `LICENSE.txt`.

---

Built with ❤️ by PythonXP. Supported by AI.
