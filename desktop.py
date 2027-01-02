"""Windows 桌面入口。网页模式仍可用 server.py 启动。"""

from argparse import ArgumentParser, ArgumentTypeError
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from functools import partial
from http.server import ThreadingHTTPServer
import logging
import os
from pathlib import Path
import socket
import sys
import tempfile
from threading import Thread
import threading

from backend.store import Store
from desktop_companion import Companion
from desktop_tray import attach_tray
from desktop_reminders import DesktopReminders
from desktop_diary import DesktopDiary
from desktop_browser import BrowserRelay, ROUTE
from server import Handler, WEB


DESKTOP_PORT = 8767
TEMP_VARIABLES = ("TMPDIR", "TEMP", "TMP")
WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
WEBVIEW2_DOWNLOAD = "https://developer.microsoft.com/microsoft-edge/webview2/#download-section"


class StartupError(Exception):
    """Only these static messages can cross into a dialog or terminal."""
    _messages = {
        "target": "步时缓存目录指向了其他位置。请指定一个本机目录。",
        "port": "步时无法启动本机端口。若步时已在后台运行，可在系统托盘打开或退出。",
        "platform": "步时桌面入口适用于 Windows。也可运行 server.py 后在浏览器打开。",
        "webview": f"请安装微软 WebView2 运行时后再打开步时。\n{WEBVIEW2_DOWNLOAD}",
        "dependency": "缺少步时桌面依赖。开发环境请先安装 requirements-desktop.txt 中的依赖。",
        "window": "步时无法打开桌面窗口。请检查桌面运行环境后重试。",
    }

    def __init__(self, code):
        super().__init__(self._messages.get(code, self._messages["window"]))


class DesktopArguments(ArgumentParser):
    def error(self, message):
        # argparse would otherwise echo unrecognised values, including paths.
        self.exit(2, "启动参数无效。请用 --help 查看步时支持的选项。\n")


@dataclass(frozen=True)
class DesktopPaths:
    database: Path
    cache: Path
    temporary: Path
    webview_profile: Path


def application_directory(resources, executable=None):
    if executable is None:
        return resources
    executable_directory = executable.parent
    release_directory = executable_directory.parent
    cache_directory = release_directory.parent
    workspace = cache_directory.parent
    if (release_directory.name == "desktop-release" and cache_directory.name == ".cache"
            and (workspace / "server.py").is_file() and (workspace / "frontend" / "index.html").is_file()):
        return workspace
    return executable_directory


def cache_subdirectory(base, name):
    path = (base / name).resolve()
    if path == base or not path.is_relative_to(base):
        raise StartupError("target")
    return path


def desktop_paths(args, application_dir):
    data_root = Path(args.data_dir or application_dir).expanduser().resolve()
    database = Path(args.db or os.environ.get("BYTIME_DB") or (data_root / "database" / "bytime.sqlite3"))
    cache = Path(args.cache_dir).expanduser().resolve() if args.cache_dir else cache_subdirectory(data_root, ".cache")
    return DesktopPaths(database.expanduser().resolve(), cache,
                        cache_subdirectory(cache, "desktop-tmp"),
                        cache_subdirectory(cache, "desktop-webview"))


@contextmanager
def desktop_temporary_directory(directory):
    directory.mkdir(parents=True, exist_ok=True)
    prior_environment = {key: os.environ.get(key) for key in TEMP_VARIABLES}
    prior_tempdir = tempfile.tempdir
    try:
        os.environ.update(dict.fromkeys(TEMP_VARIABLES, str(directory)))
        tempfile.tempdir = str(directory)
        yield
    finally:
        tempfile.tempdir = prior_tempdir
        for key, value in prior_environment.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class DesktopHandler(Handler):
    timeout = 20
    desktop_chat = True

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        if self.path == ROUTE:
            self.server.diary_relay.serve(self)
        else:
            super().do_POST()

    def do_OPTIONS(self):
        if self.path == ROUTE:
            self.server.diary_relay.serve(self)
        else:
            self.json_out(403, {"error":"不接受跨站请求。"})


class DesktopHTTPServer(ThreadingHTTPServer):
    request_queue_size = 64
    allow_reuse_address = False
    daemon_threads = False

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        # The default handler prints a traceback with the address and request.
        logging.getLogger(__name__).warning("步时本机请求未完成。")


@contextmanager
def desktop_service(paths, port, store=None, relay=None, *, handler=DesktopHandler):
    try:
        server = DesktopHTTPServer(("127.0.0.1", port), handler)
    except OSError as error:
        raise StartupError("port") from error
    with server:
        server.diary_relay = relay or BrowserRelay()
        server.RequestHandlerClass = partial(handler, store=store or Store(paths.database), cache_dir=paths.cache)
        service = Thread(target=server.serve_forever, kwargs={"poll_interval": .1}, name="ByTimeDesktopHTTP")
        service.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            service.join()


def has_webview2():
    import winreg

    key = rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_CLIENT}"
    for hive, view in ((winreg.HKEY_CURRENT_USER, 0),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
                       (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY)):
        try:
            with winreg.OpenKey(hive, key, access=winreg.KEY_READ | view) as installed:
                version, _ = winreg.QueryValueEx(installed, "pv")
                if tuple(int(part) for part in version.split(".")) > (0, 0, 0, 0):
                    return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def show_window(paths, port, *, handler=DesktopHandler):
    if sys.platform != "win32":
        raise StartupError("platform")
    if not has_webview2():
        raise StartupError("webview")
    try:
        import webview
    except ImportError as error:
        raise StartupError("dependency") from error

    paths.webview_profile.mkdir(parents=True, exist_ok=True)
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["ALLOW_FILE_URLS"] = False
    icon = WEB / "brand.ico"
    store = Store(paths.database)
    relay = BrowserRelay()
    with desktop_service(paths, port, store, relay, handler=handler) as url:
        window = webview.create_window("步时", url, width=1240, height=850, min_size=(460, 640),
                                      background_color="#111312", text_select=True)
        companion = Companion(cache_subdirectory(paths.cache, "step-window.json"), url)
        reminders = DesktopReminders(store, companion)
        diary = DesktopDiary(store, paths.cache, url, relay=relay)
        # Notifications read connection freshness only. They cannot initiate a sync.
        store.reminder_sync_status = diary.snapshot
        def open_private_diary():
            # Only the existing loopback UI, never an address from script arguments.
            import webbrowser
            return webbrowser.open_new_tab(url+"diary.html")

        def open_assistant():
            # The user's browser handles sign-in. No clipboard, query, token,
            # prompt or local file is passed in the URL.
            import webbrowser
            return webbrowser.open_new_tab("https://chatgpt.com/")

        window.expose(companion.pet_sync, companion.pet_toggle, companion.pet_status, reminders.reminder_profile,
                      open_private_diary, open_assistant, diary.auto_diary, diary.estimate_meal_photo,
                      diary.cancel_meal_photo, diary.send_training_text, diary.lift_video,
                      diary.review_lift, diary.cancel_lift_review)
        window.events.before_show += lambda: attach_tray(window, companion, reminders)
        # The tray gets first refusal on the close button. Only a real exit
        # should dispose the authenticated WebView before the main form closes.
        window.events.before_show += lambda: diary.attach(window)
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(paths.webview_profile),
                      icon=str(icon) if icon.is_file() else None)


def desktop_port(value):
    try:
        port = int(value)
    except ValueError as error:
        raise ArgumentTypeError("端口必须是整数。") from error
    if not 1 <= port <= 65535:
        raise ArgumentTypeError("端口须在 1 到 65535 之间。")
    return port


def show_error(message):
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "步时暂时无法启动", 0x10)
    elif sys.stderr is not None:
        print(message, file=sys.stderr)


@contextmanager
def desktop_diagnostics(log_file):
    # WebView and background exceptions can include URLs, account names,
    # private file names and request values. Never persist their raw streams.
    # This scope owns the standalone desktop process, not server.py or imports.
    with log_file.open("a", encoding="utf-8", buffering=1) as log, \
            open(os.devnull, "w", encoding="utf-8") as sink, \
            redirect_stdout(sink), redirect_stderr(sink):
        previous_level = logging.root.manager.disable
        previous_hook = threading.excepthook

        def worker_error(_):
            try:
                log.write("步时后台任务异常。\n")
            except (OSError, ValueError):
                # An error in this hook would fall back to the full traceback.
                pass

        try:
            # A preconfigured library handler may bypass sys.stderr entirely.
            logging.disable(sys.maxsize)
            threading.excepthook = worker_error
            yield
        except StartupError:
            log.write("步时启动条件未满足。\n")
            raise
        except SystemExit as error:
            # A library may call sys.exit(message). Letting it escape prints
            # that message to the original stderr after this context closes.
            if error.code is None or (type(error.code) is int and error.code == 0):
                return
            log.write("步时桌面运行环境意外退出。\n")
            raise StartupError("window") from None
        except Exception:
            log.write("步时桌面窗口启动异常。\n")
            raise StartupError("window") from None
        finally:
            threading.excepthook = previous_hook
            logging.disable(previous_level)


def main(argv=None, *, handler=None):
    parser = DesktopArguments(prog="步时", description="打开步时桌面版。", allow_abbrev=False)
    parser.add_argument("--port", type=desktop_port, default=DESKTOP_PORT)
    parser.add_argument("--data-dir", help="存放步时数据的目录。")
    parser.add_argument("--db", help="现有步时数据库的路径。")
    parser.add_argument("--cache-dir", help="桌面配置与临时文件目录。")
    args = parser.parse_args(argv)
    try:
        executable = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None
        root = application_directory(Path(__file__).resolve().parent, executable)
        paths = desktop_paths(args, root)
        with desktop_temporary_directory(paths.temporary):
            log_file = cache_subdirectory(paths.cache, "desktop.log")
            with desktop_diagnostics(log_file):
                if handler is None:
                    show_window(paths, args.port)
                else:
                    show_window(paths, args.port, handler=handler)
    except StartupError as error:
        show_error(str(error))
        return 1
    except (OSError, ValueError, RuntimeError):
        show_error("无法写入步时数据或缓存目录。请选择有写入权限的本机目录。")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
