"""Entry point used ONLY by the separately staged Windows training preview."""
from argparse import ArgumentParser
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import desktop
from scripts.training_chat_demo import create
from scripts.agent_demo import LocalExample
from server import Handler


class TrainingPreview(desktop.DesktopHandler):
    def bytes_out(self, status, body, kind, extra=None):
        if status == 200 and kind.startswith("text/html"):
            body = body.replace(b'<html lang="zh-CN">', b'<html lang="zh-CN" data-training-preview>', 1)
            body = body.replace(b'<main id="content"', (
                '<div class="day-sandbox"><b>训练对话测试版</b>'
                '<span>独立测试档案 · 与日常记录分开保存</span></div><main id="content"').encode(),1)
        super().bytes_out(status,body,kind,extra)


class TrainingExample(LocalExample):
    """An offline example with the real clock. No morning demo or simulated agenda."""
    timeout = 20
    json_out = Handler.json_out

    def log_message(self, *args):
        pass


def launch(root, argv):
    parser = ArgumentParser(description="步时 · 训练对话测试版", allow_abbrev=False)
    parser.add_argument("--training-demo", action="store_true")
    parser.add_argument("--port", type=desktop.desktop_port)
    parser.add_argument("--db")
    parser.add_argument("--cache-dir")
    options = parser.parse_args(argv)
    if options.db or options.cache_dir:
        if not options.db or not options.cache_dir or options.training_demo:
            parser.error("窗口验收需要同时提供独立数据库与缓存，不支持和临时演示混用。")
        return desktop.main(argv)
    if options.training_demo:
        with TemporaryDirectory(prefix="bytime-training-",ignore_cleanup_errors=True) as folder:
            path = Path(folder)
            db = path/"demo.sqlite3"
            create(db)
            return desktop.main(["--port",str(options.port or 18768),"--db",str(db),"--cache-dir",str(path/"cache")],
                                handler=TrainingExample)
    # An explicit database and cache take precedence over BYTIME_DB and the installed workspace.
    profile = root/"TestProfile"
    return desktop.main(["--port",str(options.port or 18767),"--db",str(profile/"database"/"training.sqlite3"),
                         "--cache-dir",str(profile/"cache")],handler=TrainingPreview)


if __name__=="__main__":
    os.environ["BYTIME_NOTIFICATION_TEST"]="isolated"
    root = (Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else
            Path(__file__).resolve().parent/".cache"/"training-preview")
    sys.exit(launch(root,sys.argv[1:]))
