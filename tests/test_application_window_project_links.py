import unittest
from unittest.mock import Mock, patch

from ui import application_window
from ui.application_window import ApplicationWindow


class FakeMenu:
    def __init__(self, parent=None, **kwargs):
        self.parent = parent
        self.kwargs = kwargs
        self.commands = []
        self.separators = 0
        self.cascades = []

    def add_command(self, **kwargs):
        self.commands.append(kwargs)

    def add_separator(self):
        self.separators += 1

    def add_cascade(self, **kwargs):
        self.cascades.append(kwargs)


class FakeRoot:
    def __init__(self):
        self.config = None
        self.bindings = []

    def configure(self, **kwargs):
        self.config = kwargs

    def bind(self, sequence, callback):
        self.bindings.append((sequence, callback))


class FakeTopLevel:
    def __init__(self):
        self.title_value = None
        self.config = None
        self.resizable_value = None
        self.transient_parent = None
        self.protocols = {}
        self.destroyed = False
        self.exists = True
        self.lift_calls = 0
        self.focus_calls = 0

    def title(self, value):
        self.title_value = value

    def configure(self, **kwargs):
        self.config = kwargs

    def resizable(self, width, height):
        self.resizable_value = (width, height)

    def transient(self, parent):
        self.transient_parent = parent

    def protocol(self, name, callback):
        self.protocols[name] = callback

    def winfo_exists(self):
        return self.exists

    def lift(self):
        self.lift_calls += 1

    def focus_force(self):
        self.focus_calls += 1

    def destroy(self):
        self.destroyed = True
        self.exists = False


class FakeWidget:
    def __init__(self, parent=None, **kwargs):
        self.parent = parent
        self.kwargs = kwargs
        self.pack_options = None

    def pack(self, **kwargs):
        self.pack_options = kwargs
        return self


class ApplicationWindowProjectLinkTests(unittest.TestCase):
    def test_tools_menu_contains_github_and_about_without_main_toolbar_changes(self):
        root = FakeRoot()
        window = ApplicationWindow.__new__(ApplicationWindow)
        window.root = root
        window.open_diagnostics_window = Mock(name="open_diagnostics")
        window.open_github_repository = Mock(name="open_github")
        window.show_about_window = Mock(name="show_about")
        created = []

        def menu_factory(parent=None, **kwargs):
            menu = FakeMenu(parent, **kwargs)
            created.append(menu)
            return menu

        with patch.object(application_window.tk, "Menu", side_effect=menu_factory):
            window._install_application_menu()

        self.assertEqual(len(created), 2)
        menu_bar, tools_menu = created
        self.assertEqual(tools_menu.separators, 1)
        self.assertEqual(
            [item["label"] for item in tools_menu.commands],
            ["Diagnostics...", "GitHub Repository", "About Linux Service Center..."],
        )
        self.assertIs(tools_menu.commands[0]["command"], window.open_diagnostics_window)
        self.assertIs(tools_menu.commands[1]["command"], window.open_github_repository)
        self.assertIs(tools_menu.commands[2]["command"], window.show_about_window)
        self.assertEqual(menu_bar.cascades, [{"label": "Tools", "menu": tools_menu}])
        self.assertEqual(root.config, {"menu": menu_bar})
        self.assertEqual(root.bindings, [("<Control-d>", window.open_diagnostics_window)])

    def test_github_action_opens_exact_public_repository_and_fails_closed(self):
        window = ApplicationWindow.__new__(ApplicationWindow)

        with patch.object(application_window.webbrowser, "open", return_value=True) as opened:
            self.assertTrue(window.open_github_repository())
        opened.assert_called_once_with(application_window.GITHUB_URL)
        self.assertEqual(
            application_window.GITHUB_URL,
            "https://github.com/Python-XP1/linux-service-center",
        )

        with patch.object(
            application_window.webbrowser,
            "open",
            side_effect=application_window.webbrowser.Error("no browser"),
        ):
            self.assertFalse(window.open_github_repository())

    def test_about_window_is_themed_reuses_logo_and_exposes_github_and_close(self):
        root = object()
        about = FakeTopLevel()
        buttons = []
        labels = []

        window = ApplicationWindow.__new__(ApplicationWindow)
        window.root = root
        window.about_window = None
        window.logo_image = object()
        window.open_github_repository = Mock(name="open_github")

        def button_factory(parent=None, **kwargs):
            widget = FakeWidget(parent, **kwargs)
            buttons.append(widget)
            return widget

        def label_factory(parent=None, **kwargs):
            widget = FakeWidget(parent, **kwargs)
            labels.append(widget)
            return widget

        with patch.object(application_window.tk, "Toplevel", return_value=about), \
                patch.object(application_window.tk, "Frame", side_effect=FakeWidget), \
                patch.object(application_window.tk, "Label", side_effect=label_factory), \
                patch.object(application_window.tk, "Button", side_effect=button_factory):
            window.show_about_window()

        self.assertIs(window.about_window, about)
        self.assertEqual(about.title_value, "About Linux Service Center")
        self.assertEqual(about.config, {"bg": application_window.theme.BG_MAIN})
        self.assertEqual(about.resizable_value, (False, False))
        self.assertIs(about.transient_parent, root)
        self.assertIs(about.protocols["WM_DELETE_WINDOW"].__self__, window)
        self.assertEqual(
            [widget.kwargs.get("text") for widget in labels if "text" in widget.kwargs],
            [
                "Linux Service Center",
                application_window.APP_STATUS,
                "GUI + CLI service management for systemd-based Linux systems.",
                "Built with Python • MIT License",
            ],
        )
        logo_labels = [widget for widget in labels if widget.kwargs.get("image") is window.logo_image]
        self.assertEqual(len(logo_labels), 1)
        self.assertEqual([button.kwargs["text"] for button in buttons], ["GitHub Repository", "Close"])
        self.assertIs(buttons[0].kwargs["command"], window.open_github_repository)
        self.assertIs(buttons[1].kwargs["command"].__self__, window)

    def test_existing_about_window_is_focused_instead_of_duplicated(self):
        existing = FakeTopLevel()
        window = ApplicationWindow.__new__(ApplicationWindow)
        window.about_window = existing

        with patch.object(application_window.tk, "Toplevel") as top_level:
            window.show_about_window()

        top_level.assert_not_called()
        self.assertEqual(existing.lift_calls, 1)
        self.assertEqual(existing.focus_calls, 1)

    def test_close_about_window_destroys_and_clears_reference(self):
        about = FakeTopLevel()
        window = ApplicationWindow.__new__(ApplicationWindow)
        window.about_window = about

        window._close_about_window()

        self.assertTrue(about.destroyed)
        self.assertIsNone(window.about_window)


if __name__ == "__main__":
    unittest.main()
