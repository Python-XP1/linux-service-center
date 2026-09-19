from ui import theme

import tkinter as tk
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None

from assistant.backend_assistant import get_backend_info
from core.admin_auth import verify_sudo_password as core_verify_sudo_password
from core.app_settings import (
    get_skip_advanced_warning,
    set_skip_advanced_warning,
)
from core.config_loader import add_service_to_config, remove_service_from_config
from core.favorites import (
    load_favorites as core_load_favorites,
    save_favorites as core_save_favorites,
    toggle_saved_favorite as core_toggle_saved_favorite,
)
from core.service_catalog import filter_services, load_service_catalog
from core.service_details import format_service_details, load_service_details
from core.service_manager import (
    start_service as core_start_service,
    stop_service as core_stop_service,
    restart_service as core_restart_service,
    enable_service as core_enable_service,
    disable_service as core_disable_service,
    get_service_logs as core_get_service_logs,
)
from core.service_target import validate_service_target
from diagnostics.system_info import get_system_metrics
from ui.diagnostics_window import DiagnosticsWindow
from ui.main_window import MainWindow


READ_ONLY_ACTIONS = ("Refresh", "Details", "Favorite", "Logs", "Open URL")
WRITE_ACTIONS = ("Add", "Remove", "Start", "Stop", "Restart", "Enable", "Disable")
ACTION_FRAME_PADY = 7
ACTION_BUTTON_PADY = 5
ACTION_ROW_GAP = 4
BOTTOM_SAFE_AREA = 28
LOGO_PATH = Path(__file__).resolve().parent.parent / "logo.PNG"
LOGO_MAX_SIZE = 56
GITHUB_URL = "https://github.com/Python-XP1/linux-service-center"
APP_STATUS = "Release candidate 2"

UI_CATALOG_TIMEOUT_SECONDS = 30
UI_DETAILS_TIMEOUT_SECONDS = 20
UI_LOGS_TIMEOUT_SECONDS = 20
UI_METRICS_TIMEOUT_SECONDS = 18
UI_BACKEND_TIMEOUT_SECONDS = 15
UI_AUTH_TIMEOUT_SECONDS = 12
UI_PERSISTENCE_TIMEOUT_SECONDS = 12


class ApplicationWindow(MainWindow):
    """Main application window with shared core and background I/O."""

    def __init__(self):
        self.diagnostics_window = None
        self.about_window = None
        self.logo_image = None
        self.logo_label = None
        self.advanced_deadline = None
        self._auth_generation = 0
        self._skip_advanced_warning = False
        super().__init__()
        self._load_initial_persistence_async()
        self.refresh_backend_status()
        self._install_header_logo()
        self._reflow_action_bar()
        self._install_application_menu()

    def _submit_ui_task(
        self,
        func,
        *,
        on_success=None,
        on_error=None,
        on_timeout=None,
        key=None,
        timeout_seconds=None,
    ):
        """Submit blocking work to the shared Tk-safe background runner.

        If no task runner is available, fail closed and return False. Tests that
        need deterministic execution provide an explicit controlled runner
        instead of using a second synchronous production path.
        """
        runner = getattr(self, "task_runner", None)
        if runner is None:
            return False

        submit_kwargs = {
            "on_success": on_success,
            "on_error": on_error,
            "on_timeout": on_timeout,
            "key": key,
        }
        if timeout_seconds is not None:
            submit_kwargs["timeout_seconds"] = timeout_seconds

        return runner.submit(func, **submit_kwargs)

    def _load_initial_persistence_async(self):
        """Load startup settings/favorites without blocking Tk construction."""

        def load_state():
            return bool(get_skip_advanced_warning()), core_load_favorites()

        def on_success(result):
            skip_warning, favorites = result
            self._skip_advanced_warning = skip_warning
            self.favorites = favorites
            self.render_services()

        return self._submit_ui_task(
            load_state,
            on_success=on_success,
            on_error=lambda error: messagebox.showwarning(
                "Preferences",
                f"Startup preferences could not be loaded:\n\n{error}",
            ),
            on_timeout=lambda: messagebox.showwarning(
                "Preferences",
                "Startup preferences are taking too long to load; safe defaults remain active.",
            ),
            key="initial-persistence",
            timeout_seconds=UI_PERSISTENCE_TIMEOUT_SECONDS,
        )

    def load_favorites(self):
        """Use the shared favorites store also used by the CLI."""
        return core_load_favorites()

    def save_favorites(self, favorites):
        """Persist favorites through the shared core store."""
        core_save_favorites(favorites)

    def toggle_selected_favorite(self):
        service = self.get_selected_service()
        if not service:
            return

        def on_success(result):
            updated, _ = result
            self.favorites = updated
            self.render_services()

        submitted = self._submit_ui_task(
            lambda: core_toggle_saved_favorite(
                service.scope,
                service.service,
            ),
            on_success=on_success,
            on_error=lambda error: messagebox.showerror(
                "Favorites",
                f"Favorites could not be updated:\n\n{error}",
            ),
            key="favorites-write",
        )
        if not submitted:
            messagebox.showwarning(
                "Favorites",
                "Another local settings operation is still running.",
            )
        return submitted

    def render_services(self):
        """Render the table through the shared catalog filter."""
        self.tree.delete(*self.tree.get_children())

        query = self.search_var.get()
        active_filter = self.filter_var.get()

        scope = active_filter if active_filter in {"system", "user"} else "all"
        status = active_filter if active_filter in {"active", "inactive"} else "all"

        self.visible_services = filter_services(
            self.services,
            query=query,
            scope=scope,
            status=status,
            favorites=self.favorites,
        )

        for service in self.visible_services:
            service_name = service.service
            if self.is_favorite(service):
                service_name = f"★ {service_name}"

            self.tree.insert(
                "",
                "end",
                values=(
                    service.scope,
                    service_name,
                    service.status,
                    service.startup,
                ),
                tags=(self.get_tag(service.status),),
            )

    def _show_read_only_text_window(self, title: str, body: str):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry("760x420")
        window.configure(bg=theme.BG_MAIN)

        text = tk.Text(
            window,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_PRIMARY,
            insertbackground=theme.TEXT_PRIMARY,
            relief="flat",
            wrap="word",
            padx=12,
            pady=12,
        )
        text.pack(fill="both", expand=True, padx=14, pady=14)
        text.insert("1.0", body)
        text.configure(state="disabled")
        return window

    def show_service_details(self):
        """Load shared service details without blocking Tk's main loop."""
        service = self.get_selected_service()
        if service is None:
            return

        def on_success(details):
            self._show_read_only_text_window(
                f"Service Details - {service.service}",
                format_service_details(details),
            )

        def on_error(error):
            messagebox.showerror(
                "Service details",
                f"Service details could not be loaded:\n\n{error}",
            )

        submitted = self._submit_ui_task(
            lambda: load_service_details(service),
            on_success=on_success,
            on_error=on_error,
            on_timeout=lambda: messagebox.showwarning(
                "Service details",
                "Service details timed out. No state-changing action was performed.",
            ),
            key="service-details",
            timeout_seconds=UI_DETAILS_TIMEOUT_SECONDS,
        )
        if not submitted:
            messagebox.showwarning(
                "Service details",
                "Another background task is still occupying the worker pool.",
            )

    def show_logs_selected(self):
        """Load logs through the shared service-manager facade off the Tk thread."""
        service = self.get_selected_service()
        if service is None:
            return

        def on_success(result):
            ok, logs = result
            body = logs or "No logs available."
            self._show_read_only_text_window(
                f"Logs - {service.service}",
                body,
            )
            if not ok:
                messagebox.showwarning(
                    "Logs warning",
                    "Logs could not be loaded completely. See log window for details.",
                )

        submitted = self._submit_ui_task(
            lambda: core_get_service_logs(
                service.scope,
                service.service,
                lines=80,
            ),
            on_success=on_success,
            on_error=lambda error: messagebox.showerror(
                "Logs",
                f"Logs could not be loaded:\n\n{error}",
            ),
            on_timeout=lambda: messagebox.showwarning(
                "Logs",
                "Log retrieval timed out.",
            ),
            key="service-logs",
            timeout_seconds=UI_LOGS_TIMEOUT_SECONDS,
        )
        if not submitted:
            messagebox.showwarning(
                "Logs",
                "Another background task is still occupying the worker pool.",
            )

    def verify_sudo_password(self, password: str) -> bool:
        """Use the same bounded sudo validation helper as the CLI."""
        return core_verify_sudo_password(password)

    def _next_auth_generation(self) -> int:
        self._auth_generation = getattr(self, "_auth_generation", 0) + 1
        return self._auth_generation

    def _is_current_auth_generation(self, generation: int) -> bool:
        return generation == getattr(self, "_auth_generation", 0)

    def _persist_skip_warning_async(self, value: bool) -> bool:
        def on_success(ok):
            if not ok:
                messagebox.showwarning(
                    "Preferences",
                    "The Advanced Mode warning preference could not be saved.",
                )

        submitted = self._submit_ui_task(
            lambda: set_skip_advanced_warning(value),
            on_success=on_success,
            on_error=lambda error: messagebox.showwarning(
                "Preferences",
                f"The Advanced Mode warning preference could not be saved:\n\n{error}",
            ),
            key="settings-warning-write",
        )
        if not submitted:
            messagebox.showwarning(
                "Preferences",
                "Another preferences write is still running.",
            )
        return submitted

    def switch_to_normal_mode(self):
        """Make an explicit Normal Mode selection invalidate pending auth."""
        self._next_auth_generation()
        self.advanced_mode = False
        self.stop_advanced_timer()
        self.safe_mode.set("normal")
        self.update_action_button_state()

    def switch_to_advanced_mode(self):
        """Authenticate for Advanced Mode without blocking the Tk event loop."""
        auth_generation = self._next_auth_generation()

        skip_warning = getattr(self, "_skip_advanced_warning", None)
        if skip_warning is None:
            # Headless unit tests may construct the window with __new__().
            skip_warning = bool(get_skip_advanced_warning())

        if not skip_warning:
            warning_result = self.show_advanced_warning()

            if not warning_result["accepted"]:
                self.advanced_mode = False
                self.safe_mode.set("normal")
                return

            if warning_result["skip_warning"]:
                self._skip_advanced_warning = True
                self._persist_skip_warning_async(True)

        password = self.ask_sudo_password()

        if password is None:
            self.advanced_mode = False
            self.safe_mode.set("normal")
            self.update_action_button_state()
            return

        # Fail closed while authentication is in progress.
        self.advanced_mode = False
        self.safe_mode.set("normal")
        self.update_action_button_state()

        def finish_authentication(ok):
            if not self._is_current_auth_generation(auth_generation):
                return

            if not ok:
                messagebox.showerror(
                    "Permission denied",
                    "Invalid password or administrator authentication failed.",
                )
                self.advanced_mode = False
                self.safe_mode.set("normal")
                self.update_action_button_state()
                return

            self.advanced_mode = True
            self.safe_mode.set("advanced")
            self.update_action_button_state()
            self.start_advanced_timer()

        submitted = self._submit_ui_task(
            lambda: self.verify_sudo_password(password),
            on_success=finish_authentication,
            on_error=lambda _error: finish_authentication(False),
            on_timeout=lambda: finish_authentication(False),
            key="sudo-auth",
            timeout_seconds=UI_AUTH_TIMEOUT_SECONDS,
        )
        if not submitted:
            messagebox.showwarning(
                "Administrator Authentication",
                "Authentication is already in progress or no worker is available.",
            )

    def start_advanced_timer(self):
        """Track inactivity with monotonic time as well as Tk's callback timer."""
        self.advanced_deadline = (
            time.monotonic() + (self.advanced_timeout_ms / 1000.0)
        )
        super().start_advanced_timer()

    def stop_advanced_timer(self):
        self.advanced_deadline = None
        super().stop_advanced_timer()

    def reset_advanced_timer(self):
        if not self.is_advanced_mode():
            return
        self.start_advanced_timer()

    def advanced_timeout(self):
        self.advanced_deadline = None
        self.advanced_timer_id = None
        self.advanced_mode = False
        self.safe_mode.set("normal")
        self.update_action_button_state()
        messagebox.showinfo(
            "Advanced Mode expired",
            "Advanced Mode expired due to inactivity.",
        )

    def is_advanced_mode(self):
        """Fail closed even when Tk's scheduled timeout callback is delayed."""
        if not getattr(self, "advanced_mode", False):
            return False

        deadline = getattr(self, "advanced_deadline", None)
        if deadline is None or time.monotonic() < deadline:
            return True

        self.stop_advanced_timer()
        self.advanced_timeout()
        return False

    def _require_advanced_for_mutation(self, parent=None) -> bool:
        if self.is_advanced_mode():
            return True

        kwargs = {"parent": parent} if parent is not None else {}
        messagebox.showwarning(
            "Advanced Mode required",
            "This action is only available in Advanced Mode.",
            **kwargs,
        )
        return False

    def _add_saved_service_target(
        self,
        scope,
        raw_service,
        parent=None,
        on_complete=None,
    ):
        try:
            target = validate_service_target(
                scope,
                raw_service,
                append_service_suffix=True,
            )
        except ValueError as error:
            kwargs = {"parent": parent} if parent is not None else {}
            messagebox.showerror(
                "Invalid service target",
                str(error),
                **kwargs,
            )
            return None

        if not self._require_advanced_for_mutation(parent=parent):
            return None

        def on_success(was_added):
            if on_complete is not None:
                on_complete(was_added)

        kwargs = {"parent": parent} if parent is not None else {}
        submitted = self._submit_ui_task(
            lambda: add_service_to_config(target.scope, target.service),
            on_success=on_success,
            on_error=lambda error: messagebox.showerror(
                "Service not saved",
                f"Saved-service configuration could not be updated:\n\n{error}",
                **kwargs,
            ),
            key="saved-service-write",
        )
        if not submitted:
            messagebox.showwarning(
                "Service not saved",
                "Another saved-service operation is still running.",
                **kwargs,
            )
        return submitted

    @staticmethod
    def _widget_is_alive(widget) -> bool:
        try:
            return bool(widget.winfo_exists())
        except (AttributeError, tk.TclError):
            return False

    def _finish_add_service(self, dialog, result):
        dialog_alive = self._widget_is_alive(dialog)
        parent_kwargs = {"parent": dialog} if dialog_alive else {}

        if not result.success:
            messagebox.showerror(
                "Service not saved",
                result.error or "Saved-service configuration could not be updated.",
                **parent_kwargs,
            )
            return

        if not result.changed:
            messagebox.showwarning(
                "Service already exists",
                "This service is already saved.",
                **parent_kwargs,
            )
            return

        if dialog_alive:
            dialog.destroy()

        self.refresh_services()
        messagebox.showinfo(
            "Service added",
            "Service saved successfully.",
        )

    def add_service_dialog(self):
        if not self._require_advanced_for_mutation():
            return

        dialog = tk.Toplevel(self.root)
        dialog.title("Add Service")
        dialog.geometry("420x240")
        dialog.configure(bg=theme.BG_MAIN)

        scope_var = tk.StringVar(value="system")
        service_var = tk.StringVar()

        tk.Label(
            dialog,
            text="Service",
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 10, "bold"),
        ).pack(anchor="w", padx=18, pady=(18, 6))

        service_entry = tk.Entry(
            dialog,
            **theme.INPUT,
            textvariable=service_var,
            relief="flat",
            font=("Arial", 11),
        )
        service_entry.pack(fill="x", padx=18)
        service_entry.focus_set()

        tk.Label(
            dialog,
            text="Scope",
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 10, "bold"),
        ).pack(anchor="w", padx=18, pady=(16, 6))

        scope_frame = tk.Frame(dialog, bg=theme.BG_MAIN)
        scope_frame.pack(fill="x", padx=18)

        for scope in ("system", "user"):
            tk.Radiobutton(
                scope_frame,
                **theme.RADIO,
                text=scope,
                value=scope,
                variable=scope_var,
                bg=theme.BG_MAIN,
                fg=theme.TEXT_PRIMARY,
                font=("Arial", 10, "bold"),
            ).pack(side="left", padx=(0, 12))

        def save_service():
            raw_service = service_var.get().strip()

            if not raw_service:
                messagebox.showwarning(
                    "Missing service",
                    "Please enter a service name.",
                    parent=dialog,
                )
                return

            def finish_add(result):
                self._finish_add_service(dialog, result)

            self._add_saved_service_target(
                scope_var.get(),
                raw_service,
                parent=dialog,
                on_complete=finish_add,
            )

        self.make_button(dialog, "Save", save_service, theme.ADD_BG).pack(
            anchor="e",
            padx=18,
            pady=18,
        )

    def remove_selected_service(self):
        if not self._require_advanced_for_mutation():
            return

        service = self.get_selected_service()
        if not service:
            return

        try:
            target = validate_service_target(service.scope, service.service)
        except ValueError as error:
            messagebox.showerror("Invalid service target", str(error))
            return

        confirm = messagebox.askyesno(
            "Remove service",
            f"Remove this saved service from config?\n\n{target.service}\n\n"
            "This does not stop, disable or delete the real systemd service.",
        )
        if not confirm:
            return

        if not self._require_advanced_for_mutation():
            return

        def on_success(result):
            if not result.success:
                messagebox.showerror(
                    "Service not removed",
                    result.error or "Saved-service configuration could not be updated.",
                )
                return

            if not result.changed:
                messagebox.showwarning(
                    "Service not removed",
                    "This service is not saved in services.json.",
                )
                return

            self.refresh_services()
            messagebox.showinfo(
                "Service removed",
                "Service removed from config.",
            )

        submitted = self._submit_ui_task(
            lambda: remove_service_from_config(
                target.scope,
                target.service,
            ),
            on_success=on_success,
            on_error=lambda error: messagebox.showerror(
                "Service not removed",
                f"Saved-service configuration could not be updated:\n\n{error}",
            ),
            key="saved-service-write",
        )
        if not submitted:
            messagebox.showwarning(
                "Service not removed",
                "Another saved-service operation is still running.",
            )
        return submitted

    def _run_selected_service_action(self, action_name, action_func, title):
        """Validate one exact service target before confirmation and execution."""
        if not self._require_advanced_for_mutation():
            return

        service = self.get_selected_service()
        if not service:
            return

        try:
            target = validate_service_target(service.scope, service.service)
        except ValueError as error:
            messagebox.showerror(
                "Invalid service target",
                f"Service action blocked:\n\n{error}",
            )
            return

        if target.scope == "system":
            confirmed = messagebox.askyesno(
                "Confirm system action",
                f"You are about to {action_name} a SYSTEM service:\n\n"
                f"{target.service}\n\n"
                "This may affect your operating system or critical services.\n\n"
                "Continue?",
            )
            if not confirmed:
                return

        # A confirmation dialog may outlive the inactivity deadline.
        if not self._require_advanced_for_mutation():
            return

        def on_success(result):
            ok, message = result
            text = message or str(ok)

            if ok:
                messagebox.showinfo(title, text)
            elif "outcome is unknown" in text.lower():
                messagebox.showwarning(title, text)
            else:
                messagebox.showerror(title, text)

            # Never retry a mutation automatically. Re-read state only.
            self.refresh_services()

        def on_error(error):
            messagebox.showerror(
                title,
                f"Service action failed:\n\n{error}",
            )
            self.refresh_services()

        submitted = self._submit_ui_task(
            lambda: action_func(target.scope, target.service),
            on_success=on_success,
            on_error=on_error,
            key="service-mutation",
        )
        if not submitted:
            messagebox.showwarning(
                title,
                "Another service mutation is already running.",
            )

    def start_selected(self):
        self._run_selected_service_action(
            "start",
            core_start_service,
            "Start service",
        )

    def stop_selected(self):
        self._run_selected_service_action(
            "stop",
            core_stop_service,
            "Stop service",
        )

    def restart_selected(self):
        self._run_selected_service_action(
            "restart",
            core_restart_service,
            "Restart service",
        )

    def enable_selected(self):
        self._run_selected_service_action(
            "enable",
            core_enable_service,
            "Enable service",
        )

    def disable_selected(self):
        self._run_selected_service_action(
            "disable",
            core_disable_service,
            "Disable service",
        )

    def update_system_metrics(self):
        """Refresh compact system metrics without blocking Tk."""
        def on_success(metrics):
            self.metrics_var.set(
                "🌡️ {temperature}   💾 {disk_free}   🧠 {memory_available}   "
                "⚙️ {cpu_load}".format(**metrics)
            )

        submitted = self._submit_ui_task(
            get_system_metrics,
            on_success=on_success,
            on_error=lambda _error: self.metrics_var.set(
                "🌡️ n/a   💾 n/a   🧠 n/a   ⚙️ n/a"
            ),
            on_timeout=lambda: self.metrics_var.set(
                "🌡️ n/a   💾 n/a   🧠 n/a   ⚙️ n/a"
            ),
            key="system-metrics",
            timeout_seconds=UI_METRICS_TIMEOUT_SECONDS,
        )
        return submitted

    def refresh_backend_status(self):
        """Refresh backend label through the background runner."""
        def on_success(info):
            backend = str(info.get("active_backend", "unknown")).upper()
            self.backend_status_var.set(f"Backend: {backend}")

        submitted = self._submit_ui_task(
            get_backend_info,
            on_success=on_success,
            on_error=lambda _error: self.backend_status_var.set(
                "Backend: unavailable"
            ),
            on_timeout=lambda: self.backend_status_var.set(
                "Backend: timeout"
            ),
            key="backend-info",
            timeout_seconds=UI_BACKEND_TIMEOUT_SECONDS,
        )
        return submitted

    def refresh_services(self):
        """Load the shared catalog without blocking Tk's main loop."""
        def on_success(catalog):
            self.services = catalog.services
            self.render_services()

            current_time = datetime.now().strftime("%H:%M:%S")
            warnings = []
            if not catalog.system_available:
                warnings.append("System services unavailable")
            elif not catalog.system_complete:
                warnings.append("System services partial")
            if not catalog.user_available:
                warnings.append("User services unavailable")
            elif not catalog.user_complete:
                warnings.append("User services partial")

            status = f"Last refresh: {current_time}"
            if warnings:
                status += " | " + " | ".join(warnings)
            self.refresh_status_var.set(status)

            self.update_system_metrics()
            self.refresh_backend_status()

            if not catalog.system_available and catalog.system_error:
                messagebox.showwarning(
                    "Service discovery",
                    f"System services could not be loaded:\n\n{catalog.system_error}",
                )

        def on_error(error):
            messagebox.showerror(
                "Service discovery",
                f"Service discovery failed:\n\n{error}",
            )

        submitted = self._submit_ui_task(
            load_service_catalog,
            on_success=on_success,
            on_error=on_error,
            on_timeout=lambda: messagebox.showwarning(
                "Service discovery",
                "Service discovery timed out. Previous service data was retained.",
            ),
            key="service-refresh",
            timeout_seconds=UI_CATALOG_TIMEOUT_SECONDS,
        )
        if not submitted:
            messagebox.showwarning(
                "Service discovery",
                "Another refresh is still running or no worker is available.",
            )
        return submitted

    def _find_title_label(self):
        """Find the title label anywhere below the root widget tree."""
        pending = list(self.root.winfo_children())

        while pending:
            widget = pending.pop(0)

            try:
                if widget.cget("text") == "Linux Service Center":
                    return widget
            except (tk.TclError, AttributeError):
                pass

            try:
                pending.extend(widget.winfo_children())
            except (tk.TclError, AttributeError):
                pass

        return None

    def _install_header_logo(self):
        """Place the project logo directly before the main title when available."""
        if Image is None or ImageTk is None:
            return

        if not LOGO_PATH.is_file():
            return

        title_label = self._find_title_label()
        if title_label is None:
            return

        header = title_label.master
        if header is None:
            return

        try:
            with Image.open(LOGO_PATH) as source:
                pil_image = source.convert("RGBA")
            width, height = pil_image.size
            max_dimension = max(width, height)
            if max_dimension > LOGO_MAX_SIZE:
                scale = LOGO_MAX_SIZE / max_dimension
                new_size = (
                    max(1, round(width * scale)),
                    max(1, round(height * scale)),
                )
                resampling = getattr(Image, "Resampling", Image)
                pil_image = pil_image.resize(new_size, resampling.LANCZOS)
            image = ImageTk.PhotoImage(pil_image, master=self.root)
        except (OSError, ValueError, tk.TclError, RuntimeError, AttributeError):
            return

        title_label.pack_forget()
        self.logo_label = tk.Label(
            header,
            image=image,
            bg=theme.BG_MAIN,
            bd=0,
            highlightthickness=0,
        )
        self.logo_label.pack(side="left", padx=(0, 10))
        title_label.pack(side="left")
        self.logo_image = image

    def _reflow_action_bar(self):
        """Arrange actions in responsive rows and preserve a bottom safe area."""
        action_frame = self.add_button.master
        widgets = list(action_frame.winfo_children())
        widgets_by_text = {}
        auto_refresh = None
        refresh_status = None

        for widget in widgets:
            try:
                text = widget.cget("text")
            except tk.TclError:
                text = ""

            if text:
                widgets_by_text[text] = widget
            if text == "Auto refresh":
                auto_refresh = widget

            try:
                textvariable = widget.cget("textvariable")
            except tk.TclError:
                textvariable = ""

            if textvariable and str(textvariable) == str(self.refresh_status_var):
                refresh_status = widget

        for widget in widgets:
            widget.pack_forget()

        action_frame.configure(pady=ACTION_FRAME_PADY)

        for column in range(7):
            action_frame.grid_columnconfigure(
                column,
                weight=1,
                uniform="action",
            )

        for column, label in enumerate(READ_ONLY_ACTIONS):
            widget = widgets_by_text.get(label)
            if widget is not None:
                widget.configure(pady=ACTION_BUTTON_PADY)
                widget.grid(
                    row=0,
                    column=column,
                    padx=4,
                    pady=(0, ACTION_ROW_GAP),
                    sticky="ew",
                )

        for column, label in enumerate(WRITE_ACTIONS):
            widget = widgets_by_text.get(label)
            if widget is not None:
                widget.configure(pady=ACTION_BUTTON_PADY)
                widget.grid(
                    row=1,
                    column=column,
                    padx=4,
                    pady=(0, ACTION_ROW_GAP),
                    sticky="ew",
                )

        if auto_refresh is not None:
            auto_refresh.grid(
                row=2,
                column=0,
                columnspan=2,
                padx=6,
                pady=(0, 0),
                sticky="w",
            )

        if refresh_status is not None:
            refresh_status.grid(
                row=2,
                column=2,
                columnspan=5,
                padx=6,
                pady=(0, 0),
                sticky="e",
            )

        action_frame.grid_rowconfigure(3, minsize=BOTTOM_SAFE_AREA)

    def _install_application_menu(self):
        menu_bar = tk.Menu(self.root, **theme.MENU)
        tools_menu = tk.Menu(menu_bar, tearoff=0, **theme.MENU)
        tools_menu.add_command(
            label="Diagnostics...",
            command=self.open_diagnostics_window,
            accelerator="Ctrl+D",
        )
        tools_menu.add_separator()
        tools_menu.add_command(
            label="GitHub Repository",
            command=self.open_github_repository,
        )
        tools_menu.add_command(
            label="About Linux Service Center...",
            command=self.show_about_window,
        )
        menu_bar.add_cascade(label="Tools", menu=tools_menu)
        self.root.configure(menu=menu_bar)
        self.root.bind("<Control-d>", self.open_diagnostics_window)

    def open_github_repository(self):
        """Open the public project repository in the system default browser."""
        try:
            return webbrowser.open(GITHUB_URL)
        except webbrowser.Error:
            return False

    def show_about_window(self):
        """Show a small themed project-information window."""
        if self.about_window is not None:
            try:
                if self.about_window.winfo_exists():
                    self.about_window.lift()
                    self.about_window.focus_force()
                    return
            except tk.TclError:
                pass

        about = tk.Toplevel(self.root)
        self.about_window = about
        about.title("About Linux Service Center")
        about.configure(bg=theme.BG_MAIN)
        about.resizable(False, False)
        about.transient(self.root)
        about.protocol("WM_DELETE_WINDOW", self._close_about_window)

        body = tk.Frame(
            about,
            bg=theme.BG_PANEL,
            highlightbackground=theme.BORDER_GOLD,
            highlightthickness=1,
            bd=0,
        )
        body.pack(fill="both", expand=True, padx=18, pady=18)

        if self.logo_image is not None:
            tk.Label(
                body,
                image=self.logo_image,
                bg=theme.BG_PANEL,
                bd=0,
                highlightthickness=0,
            ).pack(pady=(18, 8))

        tk.Label(
            body,
            text="Linux Service Center",
            bg=theme.BG_PANEL,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 18, "bold"),
        ).pack(padx=28, pady=(18 if self.logo_image is None else 0, 4))

        tk.Label(
            body,
            text=APP_STATUS,
            bg=theme.BG_PANEL,
            fg=theme.ACCENT_GOLD,
            font=("Arial", 10, "bold"),
        ).pack(pady=(0, 12))

        tk.Label(
            body,
            text="GUI + CLI service management for systemd-based Linux systems.",
            bg=theme.BG_PANEL,
            fg=theme.TEXT_SECONDARY,
            wraplength=360,
            justify="center",
        ).pack(padx=24, pady=(0, 6))

        tk.Label(
            body,
            text="Built with Python • MIT License",
            bg=theme.BG_PANEL,
            fg=theme.TEXT_SECONDARY,
        ).pack(padx=24, pady=(0, 14))

        tk.Button(
            body,
            text="GitHub Repository",
            command=self.open_github_repository,
            bg=theme.BG_SECONDARY,
            fg=theme.TEXT_PRIMARY,
            padx=18,
            pady=7,
            **theme.BUTTON,
        ).pack(fill="x", padx=24, pady=(0, 8))

        tk.Button(
            body,
            text="Close",
            command=self._close_about_window,
            bg=theme.BG_SECONDARY,
            fg=theme.TEXT_PRIMARY,
            padx=18,
            pady=7,
            **theme.BUTTON,
        ).pack(fill="x", padx=24, pady=(0, 18))

    def _close_about_window(self):
        if self.about_window is None:
            return
        try:
            self.about_window.destroy()
        except tk.TclError:
            pass
        finally:
            self.about_window = None

    def open_diagnostics_window(self, event=None):
        if self.diagnostics_window is not None and self.diagnostics_window.is_open():
            self.diagnostics_window.focus()
            return

        self.diagnostics_window = DiagnosticsWindow(
            self.root,
            is_advanced_mode=self.is_advanced_mode,
            on_close=self._clear_diagnostics_window,
        )

    def _clear_diagnostics_window(self):
        self.diagnostics_window = None
