"""Windows 系统托盘。窗口和托盘由同一个 WinForms 线程管理。"""

import logging


logger = logging.getLogger(__name__)


class WindowsTray:
    def __init__(self, form, forms, companion=None, reminders=None):
        self.companion = companion
        self.reminders = reminders
        self.form = form
        self.forms = forms
        self.restore_state = form.WindowState
        self.active = False
        self.quitting = False
        self.restoring = False
        self.menu = forms.ContextMenuStrip()
        self.icon = None

    def attach(self):
        try:
            self.icon = self.forms.NotifyIcon()
            self.icon.Icon = self.form.Icon
            self.icon.Text = "步时"
            self.icon.ContextMenuStrip = self.menu
            self.menu.Items.Add("打开步时").Click += self.restore
            if self.companion is not None:
                self.companion.attach(self)
            self.menu.Items.Add("退出步时").Click += self.quit
            self.icon.MouseDoubleClick += self.on_double_click
            self.icon.Visible = True
            self.form.Resize += self.on_resize
            self.form.FormClosing += self.on_closing
            self.form.FormClosed += self.on_closed
            self.active = True
            if self.reminders is not None:
                try:
                    self.reminders.attach(self)
                except Exception:
                    logger.warning("未能启用托盘提醒。",exc_info=True)
        except Exception:
            self.dispose()
            raise

    def on_resize(self, *_):
        if self.restoring:
            return
        state = self.form.WindowState
        if state == self.forms.FormWindowState.Minimized:
            if self.active and not self.quitting:
                self.form.Hide()
        else:
            self.restore_state = state

    def on_closing(self, sender, event):
        if (self.active and not self.quitting and not event.Cancel
                and event.CloseReason == self.forms.CloseReason.UserClosing):
            self.form.Hide()
            event.Cancel = True

    def on_double_click(self, sender, event):
        if event.Button == self.forms.MouseButtons.Left:
            self.restore()

    def restore(self, *_):
        if not self.active or self.quitting:
            return
        self.restoring = True
        try:
            # Showing a hidden WinForms window can replay its minimized placement.
            self.form.Show()
            self.form.WindowState = self.restore_state
            self.form.Activate()
        finally:
            self.restoring = False

    def quit(self, *_):
        self.quitting = True
        try:
            self.form.Close()
        finally:
            self.quitting = False

    def on_closed(self, *_):
        if self.active:
            self.dispose()

    def dispose(self):
        self.active = False
        if self.reminders is not None:
            self.reminders.dispose()
        if self.companion is not None:
            try:
                self.companion.dispose()
            except Exception:
                logger.warning("关闭桌宠时发生错误。", exc_info=True)
        if self.icon is not None:
            self.icon.Dispose()
        self.menu.Dispose()


def attach_tray(window, companion=None, reminders=None):
    try:
        from System.Windows import Forms

        WindowsTray(window.native, Forms, companion, reminders).attach()
    except Exception:
        logger.warning("未能打开步时系统托盘，窗口保持常规最小化和关闭。", exc_info=True)
