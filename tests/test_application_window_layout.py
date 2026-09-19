import unittest

from ui.application_window import (
    ACTION_BUTTON_PADY,
    ACTION_FRAME_PADY,
    ACTION_ROW_GAP,
    BOTTOM_SAFE_AREA,
    ApplicationWindow,
    READ_ONLY_ACTIONS,
    WRITE_ACTIONS,
)


class FakeWidget:
    def __init__(self, text="", textvariable=""):
        self.text = text
        self.textvariable = textvariable
        self.master = None
        self.pack_forget_calls = 0
        self.grid_options = None
        self.configure_options = {}

    def cget(self, key):
        if key == "text":
            return self.text
        if key == "textvariable":
            return self.textvariable
        return ""

    def pack_forget(self):
        self.pack_forget_calls += 1

    def configure(self, **kwargs):
        self.configure_options.update(kwargs)

    def grid(self, **kwargs):
        self.grid_options = kwargs


class FakeFrame:
    def __init__(self, children):
        self.children = children
        self.column_config = {}
        self.row_config = {}
        self.configure_options = {}
        for child in children:
            child.master = self

    def winfo_children(self):
        return list(self.children)

    def configure(self, **kwargs):
        self.configure_options.update(kwargs)

    def grid_columnconfigure(self, column, **kwargs):
        self.column_config[column] = kwargs

    def grid_rowconfigure(self, row, **kwargs):
        self.row_config[row] = kwargs


class ApplicationWindowLayoutTests(unittest.TestCase):
    def test_action_bar_reflows_into_separate_responsive_rows(self):
        status_variable = "status-var"
        widgets = {label: FakeWidget(text=label) for label in READ_ONLY_ACTIONS + WRITE_ACTIONS}
        auto_refresh = FakeWidget(text="Auto refresh")
        refresh_status = FakeWidget(textvariable=status_variable)
        children = list(widgets.values()) + [auto_refresh, refresh_status]
        frame = FakeFrame(children)

        window = ApplicationWindow.__new__(ApplicationWindow)
        window.add_button = widgets["Add"]
        window.refresh_status_var = status_variable

        window._reflow_action_bar()

        for child in children:
            self.assertEqual(child.pack_forget_calls, 1)

        self.assertEqual(frame.configure_options["pady"], ACTION_FRAME_PADY)

        for column, label in enumerate(READ_ONLY_ACTIONS):
            with self.subTest(label=label):
                self.assertEqual(widgets[label].grid_options["row"], 0)
                self.assertEqual(widgets[label].grid_options["column"], column)
                self.assertEqual(widgets[label].grid_options["sticky"], "ew")
                self.assertEqual(widgets[label].grid_options["pady"], (0, ACTION_ROW_GAP))
                self.assertEqual(widgets[label].configure_options["pady"], ACTION_BUTTON_PADY)

        for column, label in enumerate(WRITE_ACTIONS):
            with self.subTest(label=label):
                self.assertEqual(widgets[label].grid_options["row"], 1)
                self.assertEqual(widgets[label].grid_options["column"], column)
                self.assertEqual(widgets[label].grid_options["sticky"], "ew")
                self.assertEqual(widgets[label].grid_options["pady"], (0, ACTION_ROW_GAP))
                self.assertEqual(widgets[label].configure_options["pady"], ACTION_BUTTON_PADY)

        self.assertEqual(auto_refresh.grid_options["row"], 2)
        self.assertEqual(auto_refresh.grid_options["column"], 0)
        self.assertEqual(auto_refresh.grid_options["columnspan"], 2)
        self.assertEqual(auto_refresh.grid_options["sticky"], "w")
        self.assertEqual(auto_refresh.grid_options["pady"], (0, 0))

        self.assertEqual(refresh_status.grid_options["row"], 2)
        self.assertEqual(refresh_status.grid_options["column"], 2)
        self.assertEqual(refresh_status.grid_options["columnspan"], 5)
        self.assertEqual(refresh_status.grid_options["sticky"], "e")
        self.assertEqual(refresh_status.grid_options["pady"], (0, 0))

        self.assertEqual(set(frame.column_config), set(range(7)))
        for config in frame.column_config.values():
            self.assertEqual(config, {"weight": 1, "uniform": "action"})

        self.assertEqual(frame.row_config[3], {"minsize": BOTTOM_SAFE_AREA})


if __name__ == "__main__":
    unittest.main()
