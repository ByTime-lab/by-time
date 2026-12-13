"""A small, transparent WPF companion alongside the main WinForms/WebView2 window."""
from base64 import b64decode
import json
import logging
from math import isfinite
from pathlib import Path
from struct import unpack


log = logging.getLogger(__name__)
TILE = 224
SIZE = 158
TITLE = "小步 · 训练伙伴"


def decode_frames(encoded):
    """Only accept the fixed-size, in-memory PNG sheet drawn by our renderer."""
    if not isinstance(encoded, str) or not 50 <= len(encoded) <= 3_000_000:
        raise ValueError("桌宠图像大小无效。")
    data = b64decode(encoded, validate=True)
    if (data[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
            or unpack(">II", data[16:24]) != (5*TILE, 5*TILE) or data[24:26] != b"\x08\x06"):
        raise ValueError("桌宠图像格式无效。")
    return data


def preferences(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and type(data.get("visible")) is bool:
            position = [data.get(axis) for axis in ("left", "top")]
            if all(type(x) in (int, float) and -100000 <= x <= 100000 for x in position):
                return data["visible"], tuple(position)
            return data["visible"], None
    except (ValueError, OSError):
        pass
    return True, None


class Companion:
    """The mascot is optional. It never owns the service or opens another browser."""

    def __init__(self, storage, url):
        self.path, self.url = storage, url
        self.enabled, self.position = preferences(storage)
        self.view = self.host = self.tray = self.clock = self.menu_item = None
        self.frames = []
        self.closed = self.still = False
        self.index = 0
        self.start = None

    def attach(self, tray):
        self.host, self.tray = tray.form, tray
        self.menu_item = tray.menu.Items.Add("桌宠准备中")
        self.menu_item.Enabled = False
        self.menu_item.Click += self.toggle

    def _create(self):
        # Load the platform's .NET Framework libraries on the main GUI thread.
        import clr
        from System.Runtime.InteropServices import RuntimeEnvironment
        wpf = Path(str(RuntimeEnvironment.GetRuntimeDirectory())) / "WPF"
        for library in ("WindowsBase", "PresentationCore", "PresentationFramework"):
            clr.AddReference(str(wpf / (library + ".dll")))
        from System.Windows import Window, WindowStyle, ResizeMode, SystemParameters
        from System.Windows.Controls import Image, ContextMenu, MenuItem
        from System.Windows.Media import Brushes, RenderOptions, BitmapScalingMode
        from System.Windows.Input import Cursors

        self.view = v = Window()
        v.Title = TITLE
        v.WindowStyle = getattr(WindowStyle, "None")
        v.AllowsTransparency = True
        v.Background = Brushes.Transparent
        v.ResizeMode = ResizeMode.NoResize
        v.ShowInTaskbar = False
        v.ShowActivated = False
        v.Topmost = True
        v.Width = v.Height = SIZE
        area = SystemParameters.WorkArea
        v.Left, v.Top = self.position or (area.Right - SIZE - 28, area.Bottom - SIZE - 12)
        self.picture = Image()
        RenderOptions.SetBitmapScalingMode(self.picture, BitmapScalingMode.HighQuality)
        self.picture.Cursor = Cursors.Hand
        self.picture.ToolTip = "单击打招呼 · 拖动换位置 · 双击打开步时 · 右键打开菜单"
        v.Content = self.picture
        v.MouseLeftButtonDown += self.down
        v.MouseMove += self.move
        v.MouseLeftButtonUp += self.up
        v.Closing += self.on_closing
        menu = ContextMenu()
        for title, action in (("打开步时", self.tray.restore), ("成长记录", self.open_growth),
                              ("下一餐", self.open_meal), ("下一练", self.open_training),
                              ("收起桌宠", self.toggle)):
            item = MenuItem()
            item.Header = title
            item.Click += action
            menu.Items.Add(item)
        v.ContextMenu = menu
        self.clock = self.tray.forms.Timer()
        self.clock.Interval = 155
        self.clock.Tick += self.tick

    def _paint(self, data, still):
        if self.view is None:
            self._create()
        from System import Array, Byte
        from System.IO import MemoryStream
        from System.Windows import Int32Rect
        from System.Windows.Media.Imaging import BitmapImage, BitmapCacheOption, CroppedBitmap

        stream = MemoryStream(Array[Byte](data))
        try:
            sheet = BitmapImage()
            sheet.BeginInit()
            sheet.CacheOption = BitmapCacheOption.OnLoad
            sheet.StreamSource = stream
            sheet.EndInit()
            sheet.Freeze()
        finally:
            stream.Dispose()
        tiles = [CroppedBitmap(sheet, Int32Rect(i % 5 * TILE, i // 5 * TILE, TILE, TILE)) for i in range(25)]
        for tile in tiles:
            tile.Freeze()
        self.frames, self.still, self.index = tiles, still, 0
        self.picture.Source = tiles[0]
        self.menu_item.Enabled = True
        self._apply()
        return {"ready": True, "visible": self.enabled}

    def _apply(self):
        from System.Windows import SystemParameters
        self.clock.Stop()
        self.clock.Interval = 155
        self.start = None
        self.index = 0
        self.picture.Source = self.frames[0]
        self.menu_item.Text = "收起桌宠" if self.enabled else "显示桌宠"
        if self.enabled:
            # Recover a window whose former monitor is now disconnected.
            v = self.view
            if not (SystemParameters.VirtualScreenLeft - SIZE/2 < v.Left <
                    SystemParameters.VirtualScreenLeft + SystemParameters.VirtualScreenWidth - SIZE/2 and
                    SystemParameters.VirtualScreenTop - SIZE/2 < v.Top <
                    SystemParameters.VirtualScreenTop + SystemParameters.VirtualScreenHeight - SIZE/2):
                area = SystemParameters.WorkArea
                v.Left, v.Top = area.Right - SIZE - 28, area.Bottom - SIZE - 12
            if not v.IsVisible:
                v.Show()
            if not self.still:
                self.clock.Start()
        else:
            self.view.Hide()

    def _save(self):
        if self.closed or not self.frames:
            return
        left, top = self.view.Left, self.view.Top
        if isfinite(left) and isfinite(top):
            # No user measurements, drawings or photos on disk.
            try:
                with self.path.open("w", encoding="utf-8") as handle:
                    json.dump(dict(visible=self.enabled, left=round(left), top=round(top)), handle)
            except OSError:
                log.warning("无法保存桌宠位置。")

    def toggle(self, *_):
        return self._set_visible(not self.enabled)

    def _shortcut(self, action):
        if self.closed or self.tray.quitting:
            return
        self.tray.restore()
        if str(self.host.webview.Source.GetLeftPart(self._path_part())) != self.url:
            return
        self.host.webview.CoreWebView2.ExecuteScriptAsync(
            "window.dispatchEvent(new CustomEvent('bytime-pet-open',{detail:" + json.dumps(action) + "}))")

    def open_growth(self, *_):
        self._shortcut("growth")

    def open_meal(self, *_):
        self._shortcut("meal")

    def open_training(self, *_):
        self._shortcut("training")

    def _set_visible(self, enabled):
        if not self.frames:
            return None
        self.enabled = enabled
        self._apply()
        self._save()
        # Asynchronous, constant script. Never wait for WebView2 from its GUI thread.
        self.host.webview.CoreWebView2.ExecuteScriptAsync(
            "window.dispatchEvent(new CustomEvent('bytime-pet',{detail:" + json.dumps(enabled) + "}))")
        return self.enabled

    def on_closing(self, _, event):
        if not self.closed and not self.tray.quitting:
            event.Cancel = True
            self._set_visible(False)

    def down(self, _, event):
        if event.ClickCount == 2:
            self.start = None
            self.tray.restore()
        else:
            self.start = event.GetPosition(self.view)

    def move(self, _, event):
        if self.start is None:
            return
        from System.Windows.Input import MouseButtonState
        if event.LeftButton != MouseButtonState.Pressed:
            self.start = None
            return
        here = event.GetPosition(self.view)
        if abs(here.X-self.start.X) + abs(here.Y-self.start.Y) >= 5:
            self.start = None
            self.view.DragMove()
            self._save()

    def up(self, *_):
        if self.start is None:
            return
        self.start = None
        self.index = 20 if self.still else 16
        self.picture.Source = self.frames[self.index]
        self.clock.Interval = 550 if self.still else 68
        self.clock.Start()

    def tick(self, *_):
        if self.closed or not self.frames:
            return
        if self.still or self.index in (15, 24):
            self.index = 0
            self.clock.Interval = 155
            if self.still:
                self.clock.Stop()
        else:
            self.index += 1
        self.picture.Source = self.frames[self.index]

    def dispose(self):
        self.closed = True
        if self.clock is not None:
            self.clock.Stop()
            self.clock.Dispose()
        if self.view is not None:
            self.view.Close()
        self.frames.clear()

    def _local(self, task):
        """WebView callbacks run on workers. WPF and the tray stay on their owner thread."""
        if self.closed or self.host is None or self.host.IsDisposed:
            return None
        from System import Action
        result = []
        def invoke():
            try:
                if not self.closed and str(self.host.webview.Source.GetLeftPart(self._path_part())) == self.url:
                    result.append(task())
            except Exception:
                if self.menu_item is not None and not self.frames and not self.closed:
                    self.menu_item.Text = "桌宠暂不可用"
                log.exception("桌宠暂不可用，步时仍可使用。")
        self.host.Invoke(Action(invoke))
        return result[0] if result else None

    @staticmethod
    def _path_part():
        from System import UriPartial
        return UriPartial.Path

    def pet_sync(self, pixels, still):
        if type(still) is not bool:
            return None
        data = decode_frames(pixels)
        return self._local(lambda: self._paint(data, still))

    def pet_toggle(self, enabled):
        if type(enabled) is not bool:
            return None
        return self._local(lambda: self._set_visible(enabled))

    def pet_status(self):
        return self._local(lambda: self.enabled if self.frames else None)
