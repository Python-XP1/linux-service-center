# Changelog

## 0.10.0-rc2 - 2026-09-19

_Release candidate 2. This is not yet a stable release._

### Added

- Added Debian packaging templates and an isolated `scripts/build_deb.sh` workflow for a release-candidate `0.10.0~rc2` `Architecture: all` package, with GUI/CLI launchers, desktop integration, explicit runtime dependency metadata and a whitelisted runtime payload.
- Added packaging regression tests that verify runtime-file exclusions, Debian dependency metadata, launcher paths, desktop integration, release-candidate version semantics and the isolated build workflow.
- Added a reproducible release gate in `scripts/release_gate.py` that ties compilation and the full test suite to an exact Git commit, verifies clean worktrees, requires the tests to be versioned, and can prove a release tag resolves exactly to the tested HEAD.
- Added GitHub Actions release-gate automation for Python 3.10, 3.11 and 3.12, an optional Pillow-enabled pass, and exact tag-to-HEAD validation for pushed `v*` tags.
- Integrated the Process Inspector into the main CLI as a dedicated menu entry.
- Added shared structured command items for Process Inspector suggestions used by both CLI and GUI.
- Added centralized command safety classification in `core/command_safety.py`.
- Added shared administrator credential validation in `core/admin_auth.py` for CLI Advanced Mode authentication.
- Added shared service catalog logic in `core/service_catalog.py` for saved, system and user service discovery.
- Added shared favorites persistence in `core/favorites.py` for both GUI and CLI.
- Added CLI User Service listing.
- Added CLI Enable and Disable service actions through the existing shared service manager backend.
- Added read-only CLI service log access through the existing shared service manager backend.
- Added a CLI Advanced Mode with administrator authentication and a five-minute inactivity timeout.
- Added CLI views for all services, search/filter, service details, favorites and system metrics.
- Added CLI Add/Remove saved-service management with the same Advanced-Mode requirement as the GUI.
- Added CLI Auto-refresh service monitoring with a ten-second refresh interval and Ctrl+C exit.
- Added CLI Open URL support for services with a configured URL.
- Added automated coverage for Process Inspector integration, command safety, administrator authentication, shared service discovery, favorites and CLI/GUI service parity.
- Added the project `logo.PNG` to the main GUI header beside the Linux Service Center title, with automatic size limiting and graceful fallback when the asset is unavailable.
- Added `Tools -> GitHub Repository` for direct access to the public project repository.
- Added a themed `About Linux Service Center...` window with the project logo when available, development-build status, MIT license note, GitHub shortcut and single-instance focus behavior.

### Improved

- Moved GUI backend, metrics, discovery, details, logs, authentication and service mutations off the Tkinter main thread through a shared background task runner.
- Added bounded subprocess execution for systemctl, journalctl and diagnostic commands; timed-out mutations report an unknown outcome and are never retried automatically.
- SYSTEM mutations now use non-interactive `sudo -n` after prior credential validation so GUI actions cannot hang on a hidden password prompt.
- Moved per-user runtime configuration to XDG config paths instead of the current working directory.
- Added one-time migration of valid legacy `services.json`, `settings.json` and `favorites.json` files into the XDG config directory without deleting or overwriting existing user data.
- Hardened JSON loading against invalid UTF-8 and non-hashable settings values, and removed write-on-read initialization for missing settings/favorites.
- Hardened JSON lock creation with descriptor-based private permissions and no symlink following where supported.
- Hardened administrative target handling so invalid scopes, wildcards and ambiguous unit names fail closed before confirmation or backend execution.
- Saved-service metadata is now merged with current live status instead of hiding runtime state.
- D-Bus discovery is selected per scope and read-only operation, with bounded systemctl fallback when discovery fails.
- Advanced Mode is re-checked at the actual mutation boundary in both CLI and GUI, including after modal dialogs or delayed input.
- JSON persistence now uses shared schema checks, private files, lock files and atomic replacement; invalid documents are preserved instead of silently overwritten.
- Process Inspector snapshots validate PID start time, preserve argv boundaries, use PID-only numeric searches and present heuristic evidence as non-probabilistic.
- Process Inspector systemd properties are cached once per manager/UID/unit and GUI analysis supports cooperative cancellation.
- CLI and GUI now share catalog filtering, service-detail retrieval/formatting, logs, favorites, authentication and mutation paths.
- Removed obsolete duplicate service-management logic from `MainWindow`; it is now a Tkinter view/base class only.
- Documented Python 3.10+ as the actual minimum runtime and separated optional Pillow/D-Bus capabilities from mandatory system requirements.
- Removed unused `psutil` from the supported runtime dependency list; it remains relevant only to legacy code outside the supported entry points.
- Replaced Tkinter subsample logo rendering with Pillow/LANCZOS for smoother proportional scaling within 56 px, preserving RGBA transparency and the existing nested header placement.
- Made Pillow-backed logo rendering optional at import time: if Pillow is unavailable, the GUI still starts normally and simply omits the logo.
- Kept graceful logo fallback for missing or corrupt files and image/Tk conversion errors.
- Kept project links and About information in the Tools menu instead of adding more controls to the main service toolbar.
- Applied a shared Dark Luxury theme with navy/black backgrounds, warm gold/bronze borders, bright primary text and muted secondary labels.
- Harmonized navigation buttons and dark action tints, including legible disabled states and subdued service-status colors.
- Aligned search fields, filters, metrics, menus and Diagnostics panels with the same dashboard palette.
- Preserved the responsive three-row action bar and all existing service/diagnostic behavior.
- Added a compact bottom safe area to the responsive action bar so Auto Refresh and refresh status remain visible above desktop panels in maximized layouts.
- Reduced vertical action-bar padding while retaining the existing three-row grouping and equal-width responsive columns.
- CLI and GUI now share the same Process Inspector command classification path instead of maintaining separate command-group logic.
- Process Inspector suggestions are labeled as `READ-ONLY` or `ADVANCED` in the CLI.
- Process Inspector CLI output now clarifies that suggested commands are never executed automatically.
- Existing Process Inspector core analysis continues to be reused by both interfaces without duplicating detection, grouping, recovery or confidence logic.
- CLI and GUI now use the same deduplicated service catalog for saved, system and user services.
- CLI and GUI now use the same favorites storage implementation and file format.
- CLI service discovery supports both system and user scopes through the shared core/service-manager path.
- CLI Start, Stop and Restart actions now follow the same Advanced-Mode requirement as the GUI instead of being directly available from Normal Mode.
- CLI Enable and Disable actions use the same service-manager functions already used by the GUI.
- CLI service listings now include status, startup state and service description for both system and user services.
- CLI search and filtering follow the same scope/status semantics as the GUI and sort favorites first.
- GUI service refresh now consumes the shared service catalog rather than maintaining a separate discovery implementation.
- Reworked the GUI action area into responsive rows so controls no longer overflow horizontally on smaller or full-screen layouts.
- Separated read-only actions, service-changing actions and Auto Refresh/status into dedicated rows with equal-width responsive columns.

### Fixed

- Fixed nested cgroup manager attribution so an outer service/scope delegation boundary takes precedence over a later inner `user@UID.service`; the Inspector no longer turns container/delegated user-manager paths into host-user service recommendations.
- Hardened installed GUI/CLI launchers against current-working-directory and user-site module shadowing by starting from the fixed application directory with Python environment/user-site isolation.
- Tightened strict release snapshots by rejecting committed symlinks, closing the remaining path for importing Python code outside the tested commit.
- Hardened Debian source staging so runtime/test trees are copied as explicit Python source files instead of recursively inheriting local bytecode/cache artifacts.
- Moved startup Settings/Favorites loading off the Tk construction path, made delayed Add-Service callbacks safe after their dialog is closed, and removed the duplicate immediate startup auto-refresh.
- Fixed the standalone Process Inspector bootstrap so it can be invoked from a foreign current working directory without requiring `PYTHONPATH`.
- Added Debian ImageTk dependency metadata for the optional Pillow-backed logo path.
- Removed the remaining duplicate Process Inspector analysis implementation; the compatibility entry point now delegates to the shared cached/cancellable analyzer.
- Fixed `/proc` executable/CWD link reads so missing symlinks are reported as unknown instead of being rendered as invented resolved path text.
- Fixed CLI EOF/Ctrl+C shutdown, invalid read-only scope fallback, unsupported service URL schemes, relative-HOME XDG fallback and Diagnostics cancellation during main-window shutdown.
- Removed the test-only synchronous GUI task execution path; production and tests now exercise the same runner-based submission contract, with tests supplying an explicit controlled runner.
- Replaced ambiguous saved-service Add/Remove booleans with structured mutation outcomes that distinguish semantic no-op, invalid target and storage failure while retaining boolean compatibility for changed-success checks.
- Corrected the CPU dashboard metric to report normalized one-minute scheduler load per logical core instead of presenting load average as CPU-utilization percentage.
- Fixed backend discovery partial-failure semantics with a shared list-compatible result contract carrying completeness and warning metadata; D-Bus and systemctl now preserve usable runtime entries without falsely claiming complete discovery, and the shared core can fall back from partial D-Bus discovery to a complete systemctl result.
- Fixed legacy JSON migration failures on read paths: services, settings and favorites can continue reading the untouched legacy document with an explicit migration warning instead of aborting startup/read flows when the XDG target cannot be created.
- Fixed ambiguous post-replace persistence failures: directory-open/fsync failures after a successful atomic replace are classified as durability uncertainty, the visible document is re-read, and confirmed visible commits return their logical result with a warning instead of being misreported as “not saved.”
- Fixed Process Inspector cgroup-manager boundary handling: cgroup-v1 prefers the systemd hierarchy, delegated service/scope subtrees no longer invent nested host-service ownership, and internally queried service targets are validated and separated from systemctl options with `--`.
- Fixed Process Inspector health semantics so `LoadState=loaded` no longer implies a healthy service; ActiveState/SubState are queried and loaded active, failed and inactive units are distinguished explicitly.
- Fixed remaining synchronous GUI I/O paths: Diagnostics system overview and Favorites/Add/Remove persistence now run outside the Tk main thread, while JSON lock waits are bounded instead of potentially blocking forever.
- Removed unused persistent GUI mode writes; Advanced Mode remains a runtime-only authenticated state, while the warning preference is cached before the Tk mainloop and persisted asynchronously.
- Fixed stale GUI authentication callbacks so a later success result cannot override an explicit switch back to Normal Mode; asynchronous auth requests are now generation-checked.
- Fixed background-task timeout lifecycle so a task key remains reserved until the underlying worker actually finishes; UI timeout no longer allows duplicate same-key workers to accumulate and saturate the pool.
- Fixed strict/release validation so tests and compilation run only in a fresh isolated checkout of the exact HEAD commit; ignored tests, stale working-tree bytecode and hidden `assume-unchanged` changes can no longer influence a passing release gate.
- Fixed release validation accepting zero discovered tests and added full isolated-source manifest verification before/after the test run.
- Fixed unit-file-only alias and template entries so their runtime status remains `unknown` instead of being invented as `inactive`; ordinary unloaded service units still report `inactive`.
- Fixed Process Inspector command rendering for escaped systemd unit and slice names by building argv lists and rendering them with `shlex.join()`; copied commands now preserve backslashes and exact targets.
- Removed generic raw `kill PID` respawn recipes for unmanaged processes because a previously stable snapshot cannot prove that the same PID still identifies the same process at copy/paste time.
- Fixed Process Inspector cgroup manager detection to use exact path segments and the `user@UID.service` manager boundary instead of substring matching; custom system slices and user units whose names contain `system.slice` are now classified correctly.
- Fixed user-manager UID attribution so the UID encoded by the cgroup manager boundary takes precedence over the process UID for manager queries and grouping.
- Fixed D-Bus detail-property failures so remote property errors are returned through the backend contract and trigger the existing read-only systemctl fallback instead of escaping the shared details path.
- Fixed Auto Refresh scheduling so the next timer is registered even when a refresh raises an exception.
- Fixed GUI Advanced Mode so activity cannot revive a deadline that has already expired.
- Fixed CWD-dependent configuration behavior that could create or read different runtime files depending on how the application was launched.
- Fixed the first-read favorites/settings initialization race by no longer writing default documents merely because a file is absent.
- Fixed scope/target validation mismatches that could allow an invalid scope to bypass SYSTEM confirmation while still producing a SYSTEM command.
- Fixed service catalog deduplication so saved services retain configured metadata while live status/startup data comes from current discovery.
- Fixed failed-service parsing and startup-state handling in the systemctl discovery path.
- Fixed Process Inspector manager/error interpretation so unavailable or failed systemd queries are not treated as proven orphaned units.
- Fixed repeated per-process systemd queries and stale Diagnostics workers continuing unnecessary work after cancellation.
- Fixed header-logo discovery so the logo is found beside the nested title label inside the header frame instead of only searching direct root-window children.
- Fixed GUI import failure when Pillow is not installed; the logo feature now fails open instead of preventing `ui.application_window` from loading.

### Security

- Command classification now follows a fail-closed model: only explicitly known safe diagnostic command forms are allowed without Advanced Mode.
- Unknown, ambiguous or unsupported executables are classified as Advanced by default.
- State-changing `systemctl` actions remain Advanced while the existing explicit read-only allowlist is preserved.
- `kill`, `killall` and `pkill` remain Advanced-only.
- Shell control syntax, malformed command lines and shell wrappers such as `sh -c` and `bash -c` are classified conservatively as Advanced.
- `sudo` without a subcommand and `sudo` invocations using unsupported options are classified as Advanced.
- Python execution is always classified as Advanced; the safety layer no longer trusts a relative script path or working directory as proof that an invocation is read-only.
- `journalctl` is restricted to known read-only log-viewing forms; maintenance operations remain Advanced.
- CLI Start, Stop, Restart, Enable and Disable are blocked in Normal Mode.
- CLI Add and Remove saved-service actions are also blocked in Normal Mode to match GUI behavior.
- CLI Advanced Mode requires successful `sudo -v` credential validation and expires after five minutes of inactivity.
- System-scope write actions retain an additional explicit confirmation after Advanced Mode has been enabled.
- CLI service logs, service discovery, filtering, details, favorites, metrics and auto-refresh remain available without Advanced Mode because they are read-only or local presentation operations.

### Tests

- Expanded the automated test suite from 58 to 323 discovered tests. The most recent completed Share validation reported `Ran 323 tests` and `OK (skipped=1)`; environments without Pillow skip the single optional Pillow-backed real-logo test. The current tree also passes in-memory syntax validation for 80/80 Python files.
- Added regression coverage for fail-closed handling, absolute executable paths, sudo wrapping, shell syntax, Python command restrictions, journalctl maintenance options and shared CLI/GUI command-item generation.
- Added tests confirming that Normal Mode blocks all CLI service write actions before any service backend call occurs.
- Added tests for Advanced Mode authentication success, authentication failure and inactivity expiration.
- Added tests for system-action confirmation, user-service write routing, User Service listing and read-only log access.
- Added tests for the shared administrator validation helper, including timeout/error fail-closed behavior.
- Added tests for shared service catalog deduplication, availability errors, filtering, favorite-first sorting and service lookup.
- Added tests for shared favorites load/save/toggle behavior without modifying the real project favorites file.
- Added tests for CLI service details, Add/Remove saved services, search/filter, favorites, system metrics, auto-refresh and Open URL behavior.
- Added tests confirming that the GUI delegates service discovery and favorites persistence to the shared core implementation.
- Added a headless GUI regression test for the responsive action-bar row layout, including the bottom safe-area reservation and compact button spacing.
- Added three headless theme tests covering shared widget styling, preserved callbacks and disabled-button color restoration.
- Added eight header-logo tests covering nested title discovery, automatic downscaling, persistent image references, missing-Pillow fail-open behavior, missing/corrupt assets, Pillow compatibility and alpha handling.
- Added five headless project-link tests covering Tools-menu entries, exact public GitHub URL routing, browser-error fallback, themed About content and single-instance About-window behavior.
- Existing Process Inspector integration, manager detection, restart-policy, recovery, grouping and adapter tests remain green.
- Added regression coverage for strict service-target validation, live-state merging, failed-unit parsing, scope-aware D-Bus fallback, execution-time Advanced Mode checks and shared GUI authentication.
- Added persistence tests for malformed JSON, atomic replacement, private file modes and concurrent favorite updates.
- Added Command Safety tests for unknown systemctl options, arbitrary executable paths and Python execution.
- Added Process Inspector tests for PID reuse, argv preservation, heuristic scoring, MainPID/group-root selection, per-unit caching and cancellation.
- Added Shared Core tests for common service-detail contracts, GUI/CLI detail parity, shared filtering/log paths and removal of legacy MainWindow business logic.
- Added runtime/dependency regression tests for the Python 3.10+ floor, optional Pillow-only PyPI requirements and documented native D-Bus fallback setup.
- Added GUI background-I/O regression tests for worker-thread execution, Tk-thread callbacks, duplicate-task suppression, timeouts, non-blocking mutations/authentication and resilient Auto Refresh scheduling.
- Added XDG/persistence regression tests for absolute/relative XDG handling, CWD independence, one-time legacy migration, no-write reads, invalid UTF-8, malformed settings types and lock-file symlink rejection.
- Added D-Bus detail regression tests proving that remote property-access failures are contained and fall back to systemctl exactly once through the shared service-manager path.
- Added Process Inspector regression tests for custom system slices, user-unit names containing `system.slice`, authoritative `user@UID.service` ownership and the user-manager service's system-manager boundary.
- Added Process Inspector regression tests proving escaped unit/slice targets survive shell parsing unchanged and unmanaged respawn guidance never emits raw PID-kill/sleep recipes.
- Added backend parity regressions proving unit-file aliases and service templates remain runtime-unknown while ordinary unloaded service units remain inactive.
- Added release-gate regression tests for exact tag identity, clean-tree enforcement, versioned/discoverable test-suite requirements, zero-test rejection, in-memory compilation, deterministic unittest execution and GitHub Actions wiring.
- Added real temporary-Git integration regressions proving ignored tests/caches cannot enter the release suite, `assume-unchanged` is rejected, strict validation executes an isolated commit snapshot, and source mutation during tests invalidates the gate.
- Added GUI lifecycle regressions proving stale authentication success cannot re-enable Advanced Mode after an explicit Normal Mode selection.
- Added task-runner regressions proving UI timeout retains the active task key until worker completion and still leaves unused worker capacity available to other operations.

---

## 0.9.4 - 2026-06-19

### Added

- Support for both SYSTEM and USER services.
- User Service creation directly from the Service Assistant.
- Service type selection (User recommended / System advanced).
- Unified browser for installed services.
- Additional CLI actions (Open URL, Open Folder, Open in VS Code).
- Safety confirmations before executing system-level actions.

### Improved

- GUI and CLI now share the same service management logic.
- Service Assistant automatically recommends USER services for projects inside the home directory.
- Folder selection workflow has been redesigned.
- Improved automatic service scope detection.
- Improved service status, startup and uptime handling.
- Improved compatibility with existing services.
- Better handling of invalid or incomplete service entries.
- Updated `.gitignore` rules for local configuration files.

### Fixed

- Fixed incorrect folder selection in Service Assistant.
- Fixed Service Assistant losing focus after closing the folder picker.
- Fixed CLI crashes caused by command handling inconsistencies.
- Fixed several edge cases when reading service information.
- Fixed synchronization issues between GUI and CLI behavior.

### Security

- Added warnings before executing critical system actions.
- Improved separation between SYSTEM and USER service operations.
- USER services never require elevated privileges.

---

**Linux Service Center v0.9.4**

This release focuses on improving reliability, consistency and usability between the GUI and CLI versions.

The Service Assistant has been refined, USER services are now easier to create and manage, and several internal improvements have been made to provide a more predictable experience when working with multiple self-hosted projects and services.
