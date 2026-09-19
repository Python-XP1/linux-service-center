import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from ui import application_window
from ui.application_window import ApplicationWindow


class FakeWidget:
    def __init__(self, text="", master=None, children=None):
        self.text = text
        self.master = master
        self.children = list(children or [])
        self.pack_forget_calls = 0
        self.pack_options = None

        for child in self.children:
            child.master = self

    def cget(self, key):
        if key == "text":
            return self.text
        return ""

    def winfo_children(self):
        return list(self.children)

    def pack_forget(self):
        self.pack_forget_calls += 1

    def pack(self, **kwargs):
        self.pack_options = kwargs


class ApplicationWindowLogoTests(unittest.TestCase):
    def make_image_api(self, opened, lanczos=99):
        return SimpleNamespace(
            open=opened,
            Resampling=SimpleNamespace(LANCZOS=lanczos),
        )

    def test_title_search_finds_nested_header_label(self):
        title = FakeWidget("Linux Service Center")
        header = FakeWidget(children=[title])
        other = FakeWidget("Other")
        root = FakeWidget(children=[other, header])

        window = ApplicationWindow.__new__(ApplicationWindow)
        window.root = root

        self.assertIs(window._find_title_label(), title)
        self.assertIs(title.master, header)

    def test_logo_is_scaled_repacked_before_nested_title_and_kept_alive(self):
        title = FakeWidget("Linux Service Center")
        header = FakeWidget(children=[title])
        root = FakeWidget(children=[FakeWidget("Other"), header])
        source_image = Mock(size=(512, 256))
        source_image.convert.return_value = source_image
        scaled = source_image.resize.return_value
        tk_image = object()
        logo_label = FakeWidget()
        opened = MagicMock()
        opened.return_value.__enter__.return_value = source_image
        photo = Mock(return_value=tk_image)

        window = ApplicationWindow.__new__(ApplicationWindow)
        window.root = root
        window.logo_image = None
        window.logo_label = None

        with patch.object(application_window, "Image", self.make_image_api(opened)), \
                patch.object(application_window, "ImageTk", SimpleNamespace(PhotoImage=photo)), \
                patch.object(application_window.tk, "Label", return_value=logo_label) as label:
            window._install_header_logo()

        opened.assert_called_once_with(application_window.LOGO_PATH)
        source_image.convert.assert_called_once_with("RGBA")
        source_image.resize.assert_called_once_with((56, 28), 99)
        photo.assert_called_once_with(scaled, master=root)
        label.assert_called_once_with(
            header,
            image=tk_image,
            bg=application_window.theme.BG_MAIN,
            bd=0,
            highlightthickness=0,
        )
        self.assertEqual(title.pack_forget_calls, 1)
        self.assertEqual(logo_label.pack_options, {"side": "left", "padx": (0, 10)})
        self.assertEqual(title.pack_options, {"side": "left"})
        self.assertIs(window.logo_image, tk_image)
        self.assertIs(window.logo_label, logo_label)

    def test_missing_pillow_fails_open_without_touching_header(self):
        window = ApplicationWindow.__new__(ApplicationWindow)
        window.root = Mock()
        window.logo_image = None
        window.logo_label = None

        with patch.object(application_window, "Image", None), \
                patch.object(application_window, "ImageTk", None):
            window._install_header_logo()

        window.root.winfo_children.assert_not_called()
        self.assertIsNone(window.logo_image)
        self.assertIsNone(window.logo_label)

    def test_missing_logo_fails_open_without_touching_header(self):
        window = ApplicationWindow.__new__(ApplicationWindow)
        window.root = Mock()
        missing_path = Mock()
        missing_path.is_file.return_value = False
        image_api = SimpleNamespace(open=Mock(), Resampling=SimpleNamespace(LANCZOS=99))
        image_tk = SimpleNamespace(PhotoImage=Mock())

        with patch.object(application_window, "LOGO_PATH", missing_path), \
                patch.object(application_window, "Image", image_api), \
                patch.object(application_window, "ImageTk", image_tk):
            window._install_header_logo()

        window.root.winfo_children.assert_not_called()
        image_api.open.assert_not_called()
        image_tk.PhotoImage.assert_not_called()

    def test_small_portrait_and_thin_images_keep_proportions_and_bounds(self):
        for size, expected in (((20, 10), None), ((100, 200), (28, 56)), ((1000, 1), (56, 1))):
            with self.subTest(size=size):
                title = FakeWidget("Linux Service Center")
                window = ApplicationWindow.__new__(ApplicationWindow)
                window.root = FakeWidget(children=[FakeWidget(children=[title])])
                source = Mock(size=size)
                source.convert.return_value = source
                opened = MagicMock()
                opened.return_value.__enter__.return_value = source
                photo = Mock()
                with patch.object(application_window, "Image", self.make_image_api(opened)), \
                        patch.object(application_window, "ImageTk", SimpleNamespace(PhotoImage=photo)), \
                        patch.object(application_window.tk, "Label"):
                    window._install_header_logo()
                source.convert.assert_called_once_with("RGBA")
                if expected is None:
                    source.resize.assert_not_called()
                    self.assertIs(photo.call_args.args[0], source)
                else:
                    self.assertEqual(source.resize.call_args.args[0], expected)
                    self.assertLessEqual(max(expected), application_window.LOGO_MAX_SIZE)

    def test_older_pillow_uses_legacy_lanczos(self):
        window = ApplicationWindow.__new__(ApplicationWindow)
        title = FakeWidget("Linux Service Center")
        window.root = FakeWidget(children=[FakeWidget(children=[title])])
        source = Mock(size=(512, 256))
        source.convert.return_value = source
        opened = MagicMock()
        opened.return_value.__enter__.return_value = source
        legacy = SimpleNamespace(open=opened, LANCZOS=1)
        image_tk = SimpleNamespace(PhotoImage=Mock())

        with patch.object(application_window, "Image", legacy), \
                patch.object(application_window, "ImageTk", image_tk), \
                patch.object(application_window.tk, "Label"):
            window._install_header_logo()

        source.resize.assert_called_once_with((56, 28), 1)

    def test_image_failures_leave_header_untouched(self):
        errors = (
            OSError("image failure"),
            ValueError("invalid image"),
            application_window.tk.TclError("Tk failure"),
            RuntimeError("no Tk root"),
            AttributeError("unsupported image API"),
        )
        for stage in ("open", "convert", "resize", "photo"):
            for error in errors:
                with self.subTest(stage=stage, error=type(error).__name__):
                    window = ApplicationWindow.__new__(ApplicationWindow)
                    title = FakeWidget("Linux Service Center")
                    window.root = FakeWidget(children=[FakeWidget(children=[title])])
                    window.logo_image = None
                    window.logo_label = None
                    source = Mock(size=(512, 256))
                    source.convert.return_value = source
                    opened = MagicMock()
                    opened.return_value.__enter__.return_value = source
                    photo = Mock()
                    image_api = self.make_image_api(opened)
                    image_tk = SimpleNamespace(PhotoImage=photo)
                    {"open": opened, "convert": source.convert,
                     "resize": source.resize, "photo": photo}[stage].side_effect = error

                    with patch.object(application_window, "Image", image_api), \
                            patch.object(application_window, "ImageTk", image_tk), \
                            patch.object(application_window.tk, "Label") as label:
                        window._install_header_logo()

                    label.assert_not_called()
                    self.assertEqual(title.pack_forget_calls, 0)
                    self.assertIsNone(window.logo_image)
                    self.assertIsNone(window.logo_label)

    def test_real_logo_is_readable_and_rgba_scaling_preserves_alpha(self):
        if application_window.Image is None:
            self.skipTest("Pillow is not installed in this test environment")

        self.assertTrue(application_window.LOGO_PATH.is_file())
        with application_window.Image.open(application_window.LOGO_PATH) as source:
            image = source.convert("RGBA")
        self.assertEqual(image.mode, "RGBA")
        self.assertGreater(min(image.size), 0)
        transparent = application_window.Image.new("RGBA", (112, 56), (20, 30, 40, 0))
        resampling = getattr(application_window.Image, "Resampling", application_window.Image)
        resized = transparent.resize((56, 28), resampling.LANCZOS)
        self.assertEqual(resized.getextrema()[3], (0, 0))


if __name__ == "__main__":
    unittest.main()
