"""Disposable, offline training conversation. Never reads a configured data directory."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import date, timedelta
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

BASE = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(BASE))
from backend import workout_import
from backend.store import day
from scripts.agent_demo import ExampleStore, LocalExample
from server import LocalHTTPServer

SAMPLE = json.loads((BASE/'tests'/'training_chat_sample.json').read_text(encoding='utf-8'))
PLAN, EXPECTED, RECORD = SAMPLE['plan'], SAMPLE['expected'], SAMPLE['record']
FIRST, SECOND, THIRD, FOURTH = SAMPLE['turns']


def populate(store, db, uid, today):
    yesterday = (date.fromisoformat(today)-timedelta(days=1)).isoformat()
    store.write(db, uid, "profile", "PUT", None, dict(name="临时训练示例", equipment="健身房", goals=["提升力量"]))
    for eid, sets, reps, minutes in [(24, 8, 15, None), (52, 1, 1, 85)]:
        store.write(db, uid, "workouts", "POST", None, dict(
            date=yesterday, exerciseId=eid, sets=sets, reps=reps, minutes=minutes, done=True))
    parsed = workout_import.preview_request(dict(kind="plan", text=PLAN), store.exercises(db, uid))
    assert len(parsed["rows"]) == 10 and not parsed["warnings"], parsed
    workout_import.apply_batch(db, uid, dict(kind="plan", date=today, rows=parsed["rows"],
        title=parsed["title"], individualSets=True, confirm=True), store, day)
    store.write(db, uid, "workouts", "POST", None, dict(
        date=yesterday, exerciseId=parsed["rows"][-1]["exerciseId"], sets=3, reps=10, weight=12, done=True))


def create(path, *, synthetic_personal=False):
    """Create a fresh file exclusively, even for isolated WebView tests."""
    path.parent.mkdir(exist_ok=True, parents=True)
    path.touch(exist_ok=False)
    store = ExampleStore(path)
    with closing(store.connect()) as db, db:
        populate(store, db, 2 if synthetic_personal else 1, date.today().isoformat())
    return store


def main():
    parser = ArgumentParser(description="临时训练对话示例，只在本机使用独立数据库。")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--webview-test", type=Path, help="仅供窗口自动化使用的新建临时目录")
    args = parser.parse_args()
    if args.webview_test:
        folder = args.webview_test.resolve(strict=True)
        if (folder.parent != BASE/".cache"/"desktop-tests" or not folder.name.startswith("webview ")
                or (folder/"database").exists()):
            raise SystemExit("需要独立的新建测试目录。")
        create(folder/"database"/"demo.sqlite3", synthetic_personal=True)
        return
    root = BASE/".cache"/"demo"
    root.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=root, prefix="training-") as folder:
        store = create(Path(folder)/"demo.sqlite3")
        handler = partial(LocalExample, store=store, cache_dir=Path(folder))
        with LocalHTTPServer(("127.0.0.1", args.port), handler) as service:
            print(f"临时训练示例 http://127.0.0.1:{service.server_port}/  选择演示档案，按 Ctrl+C 退出。", flush=True)
            try:
                service.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
