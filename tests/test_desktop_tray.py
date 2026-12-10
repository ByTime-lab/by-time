from types import SimpleNamespace
import unittest

from desktop_tray import WindowsTray


class Event:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self, sender, args=None):
        for handler in self.handlers:
            handler(sender, args)


class MenuItems(list):
    def Add(self, text):
        item = SimpleNamespace(Text=text, Click=Event())
        self.append(item)
        return item


class Menu:
    def __init__(self):
        self.Items = MenuItems()
        self.disposed = False

    def Dispose(self):
        self.disposed = True


class Icon:
    def __init__(self):
        self.Visible = False
        self.MouseDoubleClick = Event()
        self.disposed = False

    def Dispose(self):
        self.Visible = False
        self.disposed = True


class Form:
    def __init__(self):
        self.WindowState = "normal"
        self.Icon = object()
        self.Visible = True
        self.Resize = Event()
        self.FormClosing = Event()
        self.FormClosed = Event()
        self.closed = False
        self.activated = False

    def Hide(self):
        self.Visible = False

    def Show(self):
        self.Visible = True

    def Activate(self):
        self.activated = True

    def Close(self, reason="user"):
        args = SimpleNamespace(Cancel=False, CloseReason=reason)
        self.FormClosing.fire(self, args)
        if not args.Cancel:
            self.closed = True
            self.FormClosed.fire(self)


class DesktopTrayTests(unittest.TestCase):
    def setUp(self):
        self.form = Form()
        self.forms = SimpleNamespace(
            ContextMenuStrip=Menu, NotifyIcon=Icon,
            FormWindowState=SimpleNamespace(Minimized="minimized"),
            MouseButtons=SimpleNamespace(Left="left"),
            CloseReason=SimpleNamespace(UserClosing="user"),
        )
        self.tray = WindowsTray(self.form, self.forms)
        self.tray.attach()

    def test_minimize_and_double_click_restore_the_maximized_window(self):
        self.assertIs(self.tray.icon.Icon, self.form.Icon)
        self.assertTrue(self.tray.icon.Visible)
        self.form.WindowState = "maximized"
        self.form.Resize.fire(self.form)
        self.form.WindowState = "minimized"
        self.form.Resize.fire(self.form)
        self.assertFalse(self.form.Visible)
        self.assertFalse(self.form.closed)
        self.tray.icon.MouseDoubleClick.fire(self.tray.icon, SimpleNamespace(Button="right"))
        self.assertFalse(self.form.Visible)

        def show_minimized_placement():
            self.form.Visible = True
            self.form.WindowState = "minimized"
            self.form.Resize.fire(self.form)

        self.form.Show = show_minimized_placement
        self.tray.icon.MouseDoubleClick.fire(self.tray.icon, SimpleNamespace(Button="left"))
        self.assertTrue(self.form.Visible)
        self.assertTrue(self.form.activated)
        self.assertEqual(self.form.WindowState, "maximized")

    def test_window_close_hides_and_tray_quit_releases_resources(self):
        open_item, quit_item = self.tray.menu.Items
        self.assertEqual((open_item.Text, quit_item.Text), ("打开步时", "退出步时"))
        self.form.Close()
        self.assertFalse(self.form.Visible)
        self.assertFalse(self.form.closed)
        open_item.Click.fire(open_item)
        self.assertTrue(self.form.Visible)
        self.form.Close()
        quit_item.Click.fire(quit_item)
        self.assertTrue(self.form.closed)
        self.assertTrue(self.tray.icon.disposed)
        self.assertTrue(self.tray.menu.disposed)

    def test_windows_shutdown_is_not_canceled(self):
        self.form.Close("shutdown")
        self.assertTrue(self.form.closed)
        self.assertTrue(self.tray.icon.disposed)

    def test_failed_tray_setup_leaves_window_close_available(self):
        self.form = Form()

        class BrokenIcon(Icon):
            def __setattr__(self, name, value):
                if name == "Visible" and value:
                    raise OSError("托盘不可用")
                super().__setattr__(name, value)

        self.forms.NotifyIcon = BrokenIcon
        tray = WindowsTray(self.form, self.forms)
        with self.assertRaises(OSError):
            tray.attach()
        self.assertTrue(tray.menu.disposed)
        self.assertTrue(tray.icon.disposed)
        self.form.Close()
        self.assertTrue(self.form.closed)
