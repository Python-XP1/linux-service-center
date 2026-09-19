import contextlib
import unittest
from unittest.mock import Mock, patch

from ui import main_window, theme
from ui.diagnostics_window import DiagnosticsWindow


class ThemeTests(unittest.TestCase):
    def test_main_widgets_use_shared_theme_without_changing_callbacks(self):
        window = main_window.MainWindow.__new__(main_window.MainWindow)
        window.root = Mock()
        for name in ("safe_mode", "metrics_var", "search_var", "filter_var",
                     "auto_refresh_enabled", "refresh_status_var", "backend_status_var"):
            setattr(window, name, Mock())
        window.update_action_button_state = Mock()
        with contextlib.ExitStack() as stack:
            widgets = {name: stack.enter_context(patch.object(main_window.tk, name))
                       for name in ("Frame", "Label", "Entry", "Radiobutton", "Button", "Checkbutton")}
            stack.enter_context(patch.object(main_window.ttk, "Style"))
            tree = stack.enter_context(patch.object(main_window.ttk, "Treeview"))
            window.build_ui()
        window.root.configure.assert_called_with(bg=theme.BG_MAIN)
        entry = widgets["Entry"].call_args.kwargs
        self.assertEqual(entry["bg"], theme.BG_MAIN)
        self.assertEqual(entry["highlightbackground"], theme.BORDER_GOLD)
        self.assertIs(entry["textvariable"], window.search_var)
        buttons = {call.kwargs["text"]: call.kwargs for call in widgets["Button"].call_args_list}
        for label in ("Refresh", "Details", "Favorite", "Logs", "Open URL"):
            self.assertEqual(buttons[label]["bg"], theme.BG_SECONDARY)
        for options in buttons.values():
            self.assertEqual(options["highlightbackground"], theme.BORDER_GOLD)
            self.assertEqual(options["disabledforeground"], theme.DISABLED_FG)
        self.assertEqual(buttons["Start"]["command"], window.start_selected)
        self.assertEqual(buttons["Stop"]["command"], window.stop_selected)
        radios = {call.kwargs["text"]: call.kwargs for call in widgets["Radiobutton"].call_args_list}
        self.assertEqual(radios["Advanced Mode"]["command"], window.switch_to_advanced_mode)
        self.assertEqual(radios["All"]["command"], window.render_services)
        for options in radios.values():
            self.assertEqual(options["selectcolor"], theme.SELECTED)
            self.assertFalse(options["indicatoron"])
        tree.return_value.tag_configure.assert_any_call(
            "active", background=theme.ACTIVE_BG, foreground=theme.ACTIVE_FG)

    def test_disabled_button_restores_tint_and_preserves_command(self):
        class Button:
            def __init__(self):
                self.options = {"background": theme.START_BG, "command": object()}

            def cget(self, key):
                return self.options[key]

            def configure(self, **options):
                self.options.update(options)

        button = Button()
        command = button.options["command"]
        theme.set_button_state(button, "disabled")
        self.assertEqual(button.options["bg"], theme.DISABLED_BG)
        self.assertEqual(button.options["highlightbackground"], theme.DISABLED_BORDER)
        theme.set_button_state(button, "disabled")
        theme.set_button_state(button, "normal")
        self.assertEqual(button.options["bg"], theme.START_BG)
        self.assertEqual(button.options["highlightbackground"], theme.BORDER_GOLD)
        self.assertIs(button.options["command"], command)

    def test_diagnostics_buttons_share_main_style_and_callback(self):
        window = DiagnosticsWindow.__new__(DiagnosticsWindow)
        callback = Mock()
        with patch("ui.diagnostics_window.tk.Button") as button:
            window._make_button(Mock(), "Analyze", callback, theme.BG_SECONDARY)
        options = button.call_args.kwargs
        self.assertIs(options["command"], callback)
        for key, value in theme.BUTTON.items():
            self.assertEqual(options[key], value)
        callback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
