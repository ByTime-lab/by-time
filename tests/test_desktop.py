from argparse import Namespace
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from desktop import (StartupError, TEMP_VARIABLES, application_directory, desktop_paths,
                     desktop_service, desktop_temporary_directory)


class DesktopTests(unittest.TestCase):
    def setUp(self):
        sandbox = Path(__file__).resolve().parents[1] / ".cache" / "desktop-tests"
        sandbox.mkdir(parents=True, exist_ok=True)
        self.temp = self.enterContext(tempfile.TemporaryDirectory(prefix="workspace ", dir=sandbox))
        self.root = Path(self.temp)
        self.paths = desktop_paths(Namespace(data_dir=None, db=self.root / "database" / "test.sqlite3",
                                             cache_dir=None), self.root)

    def test_source_portable_and_workspace_exports_choose_writable_data_roots(self):
        resources = self.root / "repo"
        resources.mkdir()
        (resources / "server.py").touch()
        (resources / "frontend").mkdir()
        (resources / "frontend" / "index.html").touch()
        packed = resources / ".cache" / "desktop-release" / "ByTime" / "ByTime.exe"
        portable = self.root / "portable" / "ByTime.exe"
        self.assertEqual(application_directory(resources), resources)
        self.assertEqual(application_directory(packed.parent / "_internal", packed), resources)
        self.assertEqual(application_directory(portable.parent / "_internal", portable), portable.parent)

    def test_cache_and_temp_paths_are_kept_in_the_selected_directory(self):
        cache = self.root / "alternate cache"
        home = self.root / "alternate data"
        with patch.dict(os.environ, {"BYTIME_DB": str(home / "old.sqlite3")}):
            paths = desktop_paths(Namespace(data_dir=home, db=None, cache_dir=cache), self.root)
        self.assertEqual(paths.database, home / "old.sqlite3")
        self.assertEqual(paths.cache, cache)
        self.assertEqual(paths.webview_profile, cache / "desktop-webview")
        originals = {key: os.environ.get(key) for key in TEMP_VARIABLES}
        with desktop_temporary_directory(paths.temporary):
            self.assertEqual(Path(tempfile.gettempdir()), paths.temporary)
            self.assertTrue(paths.temporary.is_dir())
            self.assertTrue(all(Path(os.environ[key]) == paths.temporary for key in TEMP_VARIABLES))
        self.assertEqual({key: os.environ.get(key) for key in TEMP_VARIABLES}, originals)

    @staticmethod
    def fetch(url, endpoint, data=None):
        payload = json.dumps(data).encode() if data is not None else None
        request = Request(url + endpoint, data=payload, headers={"Content-Type": "application/json"})
        with closing(urlopen(request, timeout=5)) as response:
            return response.headers, response.read()

    def test_desktop_serves_the_same_database_and_releases_its_own_port(self):
        with desktop_temporary_directory(self.paths.temporary), desktop_service(self.paths, 0) as url:
            port = urlparse(url).port
            self.assertEqual(urlparse(url).hostname, "127.0.0.1")
            self.assertIn("步时", self.fetch(url, "")[1].decode())
            self.assertEqual(self.fetch(url, "vendor/pose/pose_landmarker_lite.task")[0]["Content-Length"], "5777746")
            self.fetch(url, "api/meals?mode=personal", {
                "date": date.today().isoformat(), "name": "午餐", "dishes": [{"name": "纯测试餐"}],
            })
            self.assertTrue(self.paths.database.is_file())
            with self.assertRaises(StartupError):
                with desktop_service(self.paths, port):
                    self.fail("已在用的桌面端口被另一个窗口绑定。")
        with self.assertRaises(URLError):
            self.fetch(url, "")
        with desktop_temporary_directory(self.paths.temporary), desktop_service(self.paths, port) as reopened:
            self.assertEqual(reopened, url)
            state = json.loads(self.fetch(reopened, "api/state?mode=personal")[1])
            self.assertEqual(state["meals"][0]["dishNames"], ["纯测试餐"])


if __name__ == "__main__":
    unittest.main()
