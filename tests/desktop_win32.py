"""Win32 checks scoped to the process started by desktop_webview.mjs."""

import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import struct
import sys


user = ctypes.windll.user32
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user.IsWindowVisible.argtypes = [wintypes.HWND]
user.IsIconic.argtypes = [wintypes.HWND]
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user.SendMessageW.argtypes = user.PostMessageW.argtypes
user.SendMessageW.restype = wintypes.LPARAM
user.EnumWindows.argtypes = [ENUM, wintypes.LPARAM]
user.EnumThreadWindows.argtypes = [wintypes.DWORD, ENUM, wintypes.LPARAM]


def windows(pid, thread=None):
    found = []

    @ENUM
    def identify(handle, _):
        owner = wintypes.DWORD()
        thread_id = user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == pid:
            title, kind = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(handle, title, len(title))
            user.GetClassNameW(handle, kind, len(kind))
            found.append((handle, thread_id, title.value, kind.value))
        return True

    if thread is None:
        user.EnumWindows(identify, 0)
    else:
        user.EnumThreadWindows(thread, identify, 0)
    return found


def application_window(pid):
    return next((row for row in windows(pid) if row[2] == "步时"), None)


def notify(pid, thread, main_handle, event):
    # WinForms NotifyIcon uses WM_USER + 1024 on its own hidden NativeWindow.
    # Only send to hidden, untitled WinForms windows owned by the test GUI thread.
    targets = [handle for handle, _, title, classname in windows(pid, thread)
               if handle != main_handle and not title and classname.startswith("WindowsForms10.Window.0.")
               and not user.IsWindowVisible(handle)]
    assert targets, "未找到桌面测试进程的托盘窗口。"
    assert all(user.PostMessageW(handle, 0x0800, 0, event) for handle in targets), "未能向测试窗口发送托盘事件。"


def icon_frames(data):
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1) and count, "图标文件格式有误。"
    for index in range(count):
        width, height, _, _, _, _, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + index * 16)
        yield width or 256, height or 256, data[offset:offset + size]


def verify_executable_icon(executable, ico):
    from PyInstaller.utils.win32.winresource import get_resources

    image_type, group_type = 3, 14  # RT_ICON, RT_GROUP_ICON
    resources = get_resources(str(executable), types=[image_type, group_type])
    expected = sorted(icon_frames(ico.read_bytes()))
    for localized in resources.get(group_type, {}).values():
        for language, group in localized.items():
            count = struct.unpack_from("<H", group, 4)[0]
            frames = []
            for index in range(count):
                width, height, _, _, _, _, _, ident = struct.unpack_from("<BBBBHHIH", group, 6 + index * 14)
                frames.append((width or 256, height or 256, resources[image_type][ident][language]))
            if sorted(frames) == expected:
                return True
    raise AssertionError("桌面程序中的图标与步时图标源文件不一致。")


def invoke_tray_item(pid, label):
    import clr
    from System import IntPtr
    from System.Runtime.InteropServices import RuntimeEnvironment

    wpf = Path(str(RuntimeEnvironment.GetRuntimeDirectory())) / "WPF"
    for assembly in ("WindowsBase", "UIAutomationTypes", "UIAutomationClient"):
        clr.AddReference(str(wpf / (assembly + ".dll")))
    from System.Windows.Automation import AutomationElement, InvokePattern, PropertyCondition, TreeScope

    for handle, _, _, kind in windows(pid):
        if not kind.startswith("WindowsForms10.") or not user.IsWindowVisible(handle):
            continue
        root = AutomationElement.FromHandle(IntPtr(handle))
        quit_item = root.FindFirst(TreeScope.Descendants,
                                   PropertyCondition(AutomationElement.NameProperty, label))
        if quit_item is not None:
            quit_item.GetCurrentPattern(InvokePattern.Pattern).Invoke()
            return True
    return False


def main():
    operation, first, *args = sys.argv[1:]
    if operation == "icon":
        return verify_executable_icon(Path(first), Path(args[0]))
    pid = int(first)
    window = application_window(pid)
    if not window:
        return None
    handle, thread, _, _ = window
    if operation in ("cancel-meal-consent", "cancel-lift-consent", "cancel-set-consent"):
        # Never approve a model call. Close only the modal of this test process.
        expected = {"cancel-meal-consent":"步时 · 确认本次餐图",
                    "cancel-lift-consent":"步时 · 核对本次动作画面",
                    "cancel-set-consent":"步时 · 核对整组动作画面"}[operation]
        dialog = next((h for h, t, title, kind in windows(pid)
                       if title == expected and t == thread
                       and kind.startswith("WindowsForms10.") and user.IsWindowVisible(h)), None)
        return bool(dialog and user.PostMessageW(dialog, 0x0010, 0, 0))
    if operation == "pet":
        pet = next((row for row in windows(pid) if row[2] == "小步 · 训练伙伴"), None)
        if pet is None:
            return None
        ex = user.GetWindowLongW(wintypes.HWND(pet[0]), -20)
        return {"visible": bool(user.IsWindowVisible(pet[0])), "topmost": bool(ex & 8),
                "layered": bool(ex & 0x80000)}
    if operation == "status":
        return {"handle": handle, "visible": bool(user.IsWindowVisible(handle)), "minimized": bool(user.IsIconic(handle)),
                "icon": bool(user.SendMessageW(handle, 0x007F, 1, 0))}  # WM_GETICON / ICON_BIG
    if operation == "minimize":
        return bool(user.PostMessageW(handle, 0x0112, 0xF020, 0))  # WM_SYSCOMMAND / SC_MINIMIZE
    if operation == "close":
        return bool(user.PostMessageW(handle, 0x0112, 0xF060, 0))  # WM_SYSCOMMAND / SC_CLOSE (window close button)
    if operation == "restore":
        notify(pid, thread, handle, 0x0203)  # WM_LBUTTONDBLCLK
        return True
    if operation == "menu":
        notify(pid, thread, handle, 0x0205)  # WM_RBUTTONUP
        return True
    if operation == "quit":
        return invoke_tray_item(pid, "退出步时")
    if operation == "summon":
        return invoke_tray_item(pid, "显示桌宠")
    if operation == "hide-pet":
        return invoke_tray_item(pid, "收起桌宠")
    raise ValueError(operation)


if __name__ == "__main__":
    print(json.dumps(main()))
