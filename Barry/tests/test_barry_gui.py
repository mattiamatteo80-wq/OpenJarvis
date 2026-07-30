# File: Barry/tests/test_barry_gui.py
"""Unit tests for Barry's GUI and notifier components."""

import sys
import unittest
from unittest.mock import MagicMock, patch

# Mock pystray and tkinter to make tests run in a headless/Linux environment.
mock_pystray = MagicMock()
mock_pystray.Icon = MagicMock()
mock_pystray.Menu = MagicMock()
mock_pystray.MenuItem = MagicMock()
mock_pystray.Menu.SEPARATOR = "SEPARATOR"
sys.modules["pystray"] = mock_pystray

mock_tkinter = MagicMock()
mock_tkinter.Tk = MagicMock()
mock_tkinter.WORD = "word"
mock_tkinter.END = "end"
mock_tkinter.NORMAL = "normal"
mock_tkinter.DISABLED = "disabled"
mock_tkinter.X = "x"
mock_tkinter.LEFT = "left"
mock_tkinter.RIGHT = "right"
sys.modules["tkinter"] = mock_tkinter
sys.modules["tkinter.scrolledtext"] = MagicMock()
sys.modules["tkinter.ttk"] = MagicMock()

# Ensure Barry is in python path
sys.path.insert(0, "./Barry")

from gui.toast_notifier import show_toast
from gui.tray_controller import _create_default_icon, TrayController, ChatWindow
from PIL import Image


class TestBarryGui(unittest.TestCase):
    """Test suite for Barry's System Tray and Notification components."""

    @patch("gui.toast_notifier.notification")
    def test_show_toast(self, mock_notification):
        """Test that show_toast calls notify with correct arguments."""
        show_toast("Test Title", "Test Message", timeout=10)
        mock_notification.notify.assert_called_once_with(
            title="Barry AI OS: Test Title",
            message="Test Message",
            app_icon=None,
            timeout=10,
        )

    def test_create_default_icon(self):
        """Test that default icon is a 64x64 PIL Image."""
        img = _create_default_icon()
        self.assertIsInstance(img, Image.Image)
        self.assertEqual(img.size, (64, 64))

    def test_tray_controller_init_and_start(self):
        """Test TrayController initialization and start method."""
        on_open_chat = MagicMock()
        on_show_status = MagicMock()
        on_quit = MagicMock()
        on_send = MagicMock()

        controller = TrayController(
            on_open_chat=on_open_chat,
            on_show_status=on_show_status,
            on_quit=on_quit,
            on_send=on_send,
        )

        self.assertFalse(controller._running)
        controller.start()
        self.assertTrue(controller._running)
        controller.stop()
        self.assertFalse(controller._running)


if __name__ == "__main__":
    unittest.main()
