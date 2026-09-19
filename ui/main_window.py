from ui import theme

# ui/main_window.py

import tkinter as tk
import webbrowser
from tkinter import ttk, messagebox

from core.app_settings import (
    get_skip_advanced_warning,
    set_mode,
    set_skip_advanced_warning,
)
from ui.background_tasks import UiTaskRunner
from core.url_safety import validated_service_url


class MainWindow:
    """Tkinter view/base class.

    Service discovery, persistence, authentication, filtering, details, logs
    and mutations are supplied by ApplicationWindow through shared core paths.
    Instantiate the supported GUI through ui.app / ApplicationWindow.
    """

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Linux Service Center")
        self.root.geometry("1100x650")
        self.task_runner = UiTaskRunner(self.root)

        self.services = []
        self.visible_services = []
        self.search_var = tk.StringVar()
        self.filter_var = tk.StringVar(value="all")
        self.auto_refresh_enabled = tk.BooleanVar(value=True)
        self.auto_refresh_interval_ms = 10000
        self.refresh_status_var = tk.StringVar(value="Last refresh: never")
        self.backend_status_var = tk.StringVar(value="Backend: checking...")
        self.metrics_var = tk.StringVar(value="🌡️ n/a   💾 n/a   🧠 n/a   ⚙️ n/a")
        self.advanced_mode = False
        self.safe_mode = tk.StringVar(value="normal")
        self.advanced_timeout_ms = 300000
        self.advanced_timer_id = None
        self.favorites = set()

        self.build_ui()
        self.refresh_services()
        self.schedule_auto_refresh(refresh_now=False)

    def load_favorites(self):
        """Load favorites through the supported application/core path."""
        raise NotImplementedError

    def save_favorites(self, favorites):
        """Persist favorites through the supported application/core path."""
        raise NotImplementedError

    def verify_sudo_password(self, password: str) -> bool:
        """Validate administrator credentials through the shared auth helper."""
        raise NotImplementedError

    def refresh_services(self):
        """Refresh service discovery through the shared catalog."""
        raise NotImplementedError

    def render_services(self):
        """Render services using shared filtering semantics."""
        raise NotImplementedError

    def show_service_details(self):
        """Show details through the shared details model."""
        raise NotImplementedError

    def show_logs_selected(self):
        """Show logs through the shared service-manager facade."""
        raise NotImplementedError

    def toggle_selected_favorite(self):
        """Toggle favorites through the shared persistence layer."""
        raise NotImplementedError

    def add_service_dialog(self):
        """Open the application-level add-service flow."""
        raise NotImplementedError

    def remove_selected_service(self):
        """Run the application-level remove-service flow."""
        raise NotImplementedError

    def start_selected(self):
        """Start the selected service through the shared mutation path."""
        raise NotImplementedError

    def stop_selected(self):
        """Stop the selected service through the shared mutation path."""
        raise NotImplementedError

    def restart_selected(self):
        """Restart the selected service through the shared mutation path."""
        raise NotImplementedError

    def enable_selected(self):
        """Enable the selected service through the shared mutation path."""
        raise NotImplementedError

    def disable_selected(self):
        """Disable the selected service through the shared mutation path."""
        raise NotImplementedError

    def build_ui(self):
        self.root.configure(bg=theme.BG_MAIN)

        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "Treeview",
            background=theme.BG_PANEL,
            foreground=theme.TEXT_PRIMARY,
            fieldbackground=theme.BG_PANEL,
            rowheight=28,
            bordercolor=theme.BORDER_GOLD,
            borderwidth=1,
        )

        style.configure(
            "Treeview.Heading",
            background=theme.BG_HEADER,
            foreground=theme.TEXT_PRIMARY,
            font=("Arial", 10, "bold"),
            bordercolor=theme.BORDER_GOLD,
            relief="flat",
        )

        style.map(
            "Treeview",
            background=[("selected", theme.SELECTED)],
            foreground=[("selected", theme.TEXT_PRIMARY)],
        )

        style.map("Treeview.Heading", background=[("active", theme.BG_TOOLBAR)])
        style.configure("TScrollbar", background=theme.BG_HEADER,
                        troughcolor=theme.BG_MAIN, arrowcolor=theme.TEXT_SECONDARY,
                        bordercolor=theme.BORDER_GOLD)
        style.map("TScrollbar", background=[("active", theme.SELECTED)])

        header = tk.Frame(self.root, bg=theme.BG_MAIN, padx=18, pady=14)
        header.pack(fill="x")

        tk.Label(
            header,
            text="Linux Service Center",
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 26, "bold"),
        ).pack(side="left")

        tk.Label(
            header,
            textvariable=self.backend_status_var,
            bg=theme.BG_MAIN,
            fg=theme.ACCENT_GOLD,
            font=("Arial", 11, "bold"),
        ).pack(side="right")

        mode_frame = tk.Frame(header, bg=theme.BG_MAIN)
        mode_frame.pack(side="right", padx=16)

        tk.Radiobutton(
            mode_frame,
            **theme.RADIO,
            text="Normal Mode",
            value="normal",
            variable=self.safe_mode,
            command=self.switch_to_normal_mode,
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 10, "bold"),
        ).pack(side="left", padx=4)

        tk.Radiobutton(
            mode_frame,
            **theme.RADIO,
            text="Advanced Mode",
            value="advanced",
            variable=self.safe_mode,
            command=self.switch_to_advanced_mode,
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 10, "bold"),
        ).pack(side="left", padx=4)

        self.metrics_label = tk.Label(
            self.root,
            **theme.BORDER,
            textvariable=self.metrics_var,
            bg=theme.BG_SECONDARY,
            fg=theme.TEXT_PRIMARY,
            font=("Arial", 11, "bold"),
            anchor="w",
            padx=18,
            pady=8,
        )
        self.metrics_label.pack(fill="x", padx=18, pady=(0, 6))

        search_frame = tk.Frame(self.root, bg=theme.BG_MAIN, padx=18, pady=6)
        search_frame.pack(fill="x")

        tk.Label(
            search_frame,
            text="Search service",
            bg=theme.BG_MAIN,
            fg=theme.TEXT_SECONDARY,
            font=("Arial", 10, "bold"),
        ).pack(side="left", padx=(0, 10))

        search_entry = tk.Entry(
            search_frame,
            **theme.INPUT,
            textvariable=self.search_var,
            relief="flat",
            font=("Arial", 11),
        )
        search_entry.pack(side="left", fill="x", expand=True)

        filter_frame = tk.Frame(self.root, bg=theme.BG_MAIN, padx=18, pady=6)
        filter_frame.pack(fill="x")

        for label, value in [
            ("All", "all"),
            ("Active", "active"),
            ("Inactive", "inactive"),
            ("System", "system"),
            ("User", "user"),
        ]:
            tk.Radiobutton(
                filter_frame,
                **theme.RADIO,
                text=label,
                value=value,
                variable=self.filter_var,
                command=self.render_services,
                bg=theme.BG_MAIN,
                fg=theme.TEXT_PRIMARY,
                font=("Arial", 10, "bold"),
            ).pack(side="left", padx=6)

        self.search_var.trace_add("write", lambda *_: self.render_services())

        self.tree = ttk.Treeview(
            self.root,
            columns=("scope", "service", "status", "startup"),
            show="headings",
        )

        for col, text, width in [
            ("scope", "Scope", 100),
            ("service", "Service", 390),
            ("status", "Status", 140),
            ("startup", "Startup", 140),
        ]:
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width)

        self.tree.tag_configure("active", background=theme.ACTIVE_BG, foreground=theme.ACTIVE_FG)
        self.tree.tag_configure("inactive", background=theme.INACTIVE_BG, foreground=theme.INACTIVE_FG)
        self.tree.tag_configure("unknown", background=theme.NEUTRAL_BG, foreground=theme.TEXT_SECONDARY)

        self.tree.pack(fill="both", expand=True, padx=18, pady=10)
        self.tree.bind("<<TreeviewSelect>>", self.register_user_activity, add="+")

        buttons = tk.Frame(self.root, bg=theme.BG_PANEL, padx=18, pady=14, **theme.BORDER)
        buttons.pack(fill="x")

        self.make_button(buttons, "Refresh", self.refresh_services, theme.BG_SECONDARY).pack(
            side="left", padx=6
        )
        self.make_button(
            buttons,
            "Details",
            self.show_service_details,
            theme.BG_SECONDARY,
        ).pack(side="left", padx=6)
        self.make_button(
            buttons,
            "Favorite",
            self.toggle_selected_favorite,
            theme.BG_SECONDARY,
        ).pack(side="left", padx=6)
        self.add_button = self.make_button(
            buttons,
            "Add",
            self.add_service_dialog,
            theme.ADD_BG,
        )
        self.add_button.pack(side="left", padx=6)
        self.remove_button = self.make_button(
            buttons,
            "Remove",
            self.remove_selected_service,
            theme.REMOVE_BG,
        )
        self.remove_button.pack(side="left", padx=6)
        self.start_button = self.make_button(
            buttons,
            "Start",
            self.start_selected,
            theme.START_BG,
        )
        self.start_button.pack(side="left", padx=6)
        self.stop_button = self.make_button(
            buttons,
            "Stop",
            self.stop_selected,
            theme.STOP_BG,
        )
        self.stop_button.pack(side="left", padx=6)
        self.restart_button = self.make_button(
            buttons,
            "Restart",
            self.restart_selected,
            theme.RESTART_BG,
        )
        self.restart_button.pack(side="left", padx=6)
        self.enable_button = self.make_button(
            buttons, "Enable", self.enable_selected, theme.ENABLE_BG
        )
        self.enable_button.pack(side="left", padx=6)
        self.disable_button = self.make_button(
            buttons, "Disable", self.disable_selected, theme.DISABLE_BG
        )
        self.disable_button.pack(side="left", padx=6)
        self.make_button(buttons, "Logs", self.show_logs_selected, theme.BG_SECONDARY).pack(
            side="left", padx=6
        )
        self.make_button(buttons, "Open URL", self.open_selected_url, theme.BG_SECONDARY).pack(
            side="left", padx=6
        )
        auto_refresh_check = tk.Checkbutton(
            buttons,
            **theme.BORDER,
            text="Auto refresh",
            variable=self.auto_refresh_enabled,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_PRIMARY,
            selectcolor=theme.BG_PANEL,
            activebackground=theme.BG_PANEL,
            activeforeground=theme.TEXT_PRIMARY,
            font=("Arial", 10, "bold"),
        )
        auto_refresh_check.pack(side="left", padx=12)
        tk.Label(
            buttons,
            textvariable=self.refresh_status_var,
            bg=theme.BG_PANEL,
            fg=theme.TEXT_SECONDARY,
            font=("Arial", 10),
        ).pack(side="left", padx=12)

        self.update_action_button_state()
        self.root.bind_all("<Motion>", self.register_user_activity, add="+")
        self.root.bind_all("<Button>", self.register_user_activity, add="+")
        self.root.bind_all("<Key>", self.register_user_activity, add="+")

    def switch_to_normal_mode(self):
        self.advanced_mode = False
        self.stop_advanced_timer()
        set_mode("normal")
        self.safe_mode.set("normal")
        self.update_action_button_state()

    def switch_to_advanced_mode(self):
        if not get_skip_advanced_warning():
            warning_result = self.show_advanced_warning()

            if not warning_result["accepted"]:
                self.advanced_mode = False
                self.safe_mode.set("normal")
                return

            if warning_result["skip_warning"]:
                set_skip_advanced_warning(True)

        password = self.ask_sudo_password()

        if password is None:
            self.advanced_mode = False
            self.safe_mode.set("normal")
            set_mode("normal")
            self.update_action_button_state()
            return

        if not self.verify_sudo_password(password):
            messagebox.showerror(
                "Permission denied",
                "Invalid password or administrator authentication failed.",
            )
            self.advanced_mode = False
            self.safe_mode.set("normal")
            set_mode("normal")
            self.update_action_button_state()
            return

        self.advanced_mode = True
        set_mode("advanced")
        self.safe_mode.set("advanced")
        self.update_action_button_state()
        self.start_advanced_timer()

    def show_advanced_warning(self):
        result = {
            "accepted": False,
            "skip_warning": False,
        }
        warning = tk.Toplevel(self.root)
        warning.title("Advanced Mode Warning")
        warning.geometry("560x280")
        warning.configure(bg=theme.BG_MAIN)
        warning.transient(self.root)

        skip_var = tk.BooleanVar(value=False)

        text = (
            "Editing, modifying, adding or removing systemd services may lead to "
            "unexpected behavior.\n\n"
            "In the worst case, your system may become unstable or lose critical "
            "functionality.\n\n"
            "Advanced Mode is intended for experienced users only."
        )

        tk.Label(
            warning,
            text=text,
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            justify="left",
            wraplength=480,
            padx=18,
            pady=18,
        ).pack(fill="x")

        tk.Checkbutton(
            warning,
            text="Do not show this warning again",
            variable=skip_var,
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            selectcolor=theme.BG_PANEL,
            activebackground=theme.BG_MAIN,
            activeforeground=theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=18)

        button_row = tk.Frame(warning, bg=theme.BG_MAIN)
        button_row.pack(fill="x", padx=18, pady=18)

        def cancel():
            result["accepted"] = False
            warning.destroy()

        warning.protocol("WM_DELETE_WINDOW", cancel)

        def accept():
            result["accepted"] = True
            result["skip_warning"] = skip_var.get()
            warning.destroy()

        self.make_button(button_row, "Cancel", cancel, theme.DISABLE_BG).pack(
            side="right", padx=6
        )
        self.make_button(button_row, "OK", accept, theme.ENABLE_BG).pack(side="right", padx=6)

        warning.update_idletasks()
        warning.wait_visibility()
        warning.grab_set()
        warning.focus_set()

        self.root.wait_window(warning)
        return result

    def ask_sudo_password(self) -> str | None:
        result = {"password": None}
        dialog = tk.Toplevel(self.root)
        dialog.title("Administrator Authentication")
        dialog.configure(bg=theme.BG_MAIN)
        dialog.transient(self.root)

        tk.Label(
            dialog,
            text="Enter your password to enable Advanced Mode.",
            bg=theme.BG_MAIN,
            fg=theme.TEXT_PRIMARY,
            justify="left",
            padx=18,
            pady=18,
        ).pack(fill="x")

        password_var = tk.StringVar()
        password_entry = tk.Entry(
            dialog,
            **theme.INPUT,
            textvariable=password_var,
            show="*",
            relief="flat",
            font=("Arial", 11),
        )
        password_entry.pack(fill="x", padx=18)

        button_row = tk.Frame(dialog, bg=theme.BG_MAIN)
        button_row.pack(fill="x", padx=18, pady=18)

        def cancel():
            result["password"] = None
            dialog.destroy()

        def accept(event=None):
            result["password"] = password_var.get()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", cancel)
        password_entry.bind("<Return>", accept)

        self.make_button(button_row, "Cancel", cancel, theme.DISABLE_BG).pack(
            side="right", padx=6
        )
        self.make_button(button_row, "OK", accept, theme.ENABLE_BG).pack(side="right", padx=6)

        dialog.update_idletasks()
        dialog.wait_visibility()
        dialog.grab_set()
        dialog.focus_set()
        password_entry.focus_set()

        self.root.wait_window(dialog)
        return result["password"]

    def is_advanced_mode(self):
        return self.advanced_mode

    def start_advanced_timer(self):
        if self.advanced_timer_id is not None:
            self.root.after_cancel(self.advanced_timer_id)

        self.advanced_timer_id = self.root.after(
            self.advanced_timeout_ms,
            self.advanced_timeout,
        )

    def stop_advanced_timer(self):
        if self.advanced_timer_id is not None:
            self.root.after_cancel(self.advanced_timer_id)
            self.advanced_timer_id = None

    def reset_advanced_timer(self):
        if not self.advanced_mode:
            return

        self.start_advanced_timer()

    def advanced_timeout(self):
        self.advanced_timer_id = None
        self.advanced_mode = False
        set_mode("normal")
        self.safe_mode.set("normal")
        self.update_action_button_state()
        messagebox.showinfo(
            "Advanced Mode expired",
            "Advanced Mode expired due to inactivity.",
        )

    def register_user_activity(self, event=None):
        if not self.advanced_mode:
            return

        self.reset_advanced_timer()

    def update_action_button_state(self):
        state = "normal" if self.is_advanced_mode() else "disabled"

        for button in [
            self.add_button,
            self.remove_button,
            self.start_button,
            self.stop_button,
            self.restart_button,
            self.enable_button,
            self.disable_button,
        ]:
            theme.set_button_state(button, state)

    def favorite_key(self, service):
        return (service.scope, service.service)

    def is_favorite(self, service):
        return self.favorite_key(service) in self.favorites

    def make_button(self, parent, text, command, color):
        return tk.Button(
            parent,
            **theme.BUTTON,
            text=text,
            command=command,
            bg=color,
            fg=theme.TEXT_PRIMARY,
            relief="flat",
            padx=20,
            pady=8,
            font=("Arial", 10, "bold"),
        )

    def get_tag(self, status):
        if status == "active":
            return "active"
        if status == "inactive":
            return "inactive"
        return "unknown"

    def update_system_metrics(self):
        """Update metrics through the supported application background-I/O path."""
        raise NotImplementedError

    def schedule_auto_refresh(self, *, refresh_now=True):
        try:
            if refresh_now and self.auto_refresh_enabled.get():
                self.refresh_services()
        finally:
            self.root.after(
                self.auto_refresh_interval_ms,
                self.schedule_auto_refresh,
            )

    def get_selected_service(self):
        selected = self.tree.selection()

        if not selected:
            messagebox.showwarning(
                "No selection",
                "Please select a service first.",
            )
            return None

        index = self.tree.index(selected[0])

        if index >= len(self.visible_services):
            return None

        return self.visible_services[index]

    def open_selected_url(self):
        service = self.get_selected_service()
        if not service:
            return

        url = getattr(service, "url", "").strip()

        if not url:
            messagebox.showwarning(
                "No URL",
                "No URL configured for this service.",
            )
            return

        validated_url = validated_service_url(url)
        if not validated_url:
            messagebox.showwarning(
                "Unsupported URL",
                "Only HTTP and HTTPS service URLs can be opened.",
            )
            return

        webbrowser.open(validated_url)

    def close(self):
        diagnostics_window = getattr(self, "diagnostics_window", None)
        if diagnostics_window is not None:
            try:
                diagnostics_window.close()
            except (AttributeError, tk.TclError):
                pass

        try:
            self.task_runner.close()
        finally:
            self.root.destroy()

    def run(self):
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.mainloop()
