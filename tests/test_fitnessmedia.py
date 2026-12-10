import base64
from contextlib import ExitStack
from datetime import date, timedelta
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from zipfile import ZipFile

from backend.store import Store
from server import Handler


# A generated 2 × 2 solid-color JPEG, with no personal content.
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcp"
    "LDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIy"
    "MjIyMjIyMjIyMjIyMjL/wAARCAACAAIDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAT/xAAUEAEAAAAAAAAAAAAA"
    "AAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAABQf/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCIAamz/9k="
)


class FitnessPhotoTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        root = Path(stack.enter_context(TemporaryDirectory()))
        self.today = date.today().isoformat()
        self.yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.tomorrow = (date.today() + timedelta(days=1)).isoformat()

        class QuietHandler(Handler):
            def log_message(self, *args):
                pass

        handler = partial(QuietHandler, store=Store(root / "test.sqlite3"), cache_dir=root / ".cache")
        server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        stack.callback(thread.join, 2)
        stack.callback(server.shutdown)

    def call(self, method, path, *, body=None, mode="personal", status=200, headers=None):
        if headers is None:
            headers = {}
        query_join = "&" if "?" in path else "?"
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, "/api/" + path + query_join + "mode=" + mode, body, headers)
            response = connection.getresponse()
            content = response.read()
            self.assertEqual(response.status, status, content[:300])
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("Cross-Origin-Resource-Policy"), "same-origin")
            if response.getheader("Content-Type").startswith("application/json"):
                return json.loads(content)
            return content
        finally:
            connection.close()

    def add(self, day, content=JPEG, **kwargs):
        return self.call("POST", f"fitness-photos?date={day}", body=content,
                         headers={"Content-Type": "image/jpeg"}, **kwargs)

    def test_local_record_list_range_download_and_remove(self):
        recent = self.add(self.today)["photo"]
        earlier = self.add(self.yesterday)["photo"]
        self.assertEqual(self.add(self.today)["photo"], recent)
        self.assertNotEqual(earlier["id"], recent["id"])
        only_today = self.call("GET", f"fitness-photos?from={self.today}&to={self.today}")
        self.assertEqual(only_today["items"], [recent])
        self.assertEqual(only_today["dates"], [{"date": self.yesterday, "count": 1}, {"date": self.today, "count": 1}])
        self.assertEqual(self.call("GET", "fitness-photos")["items"], [earlier, recent])
        recent_path = "fitness-photos/" + str(recent["id"])
        self.assertEqual(self.call("GET", recent_path), JPEG)
        self.assertEqual(self.call("HEAD", recent_path), b"")
        self.assertEqual(self.call("GET", "fitness-photos", mode="demo"), {"items": [], "dates": []})
        self.call("GET", recent_path, mode="demo", status=404)
        self.call("DELETE", recent_path, mode="demo", status=404)
        self.assertEqual(self.call("GET", recent_path), JPEG)
        zipped = self.call("GET", f"fitness-photos/archive?from={self.yesterday}&to={self.yesterday}")
        with ZipFile(BytesIO(zipped)) as archive:
            name = f"{self.yesterday}/健身照片-{earlier['id']}.jpg"
            self.assertEqual(archive.namelist(), [name, "说明.txt"])
            self.assertEqual(archive.read(name), JPEG)
        self.assertEqual(self.call("DELETE", recent_path), {"ok": True})
        self.call("GET", recent_path, status=404)
        self.assertNotEqual(self.add(self.today)["photo"]["id"], recent["id"])

    def test_remote_requests_and_general_exports_exclude_fitness_photos(self):
        photo = self.add(self.today)["photo"]
        path = "fitness-photos/" + str(photo["id"])
        for endpoint in ("fitness-photos", path, "fitness-photos/archive"):
            with self.subTest(endpoint=endpoint):
                self.call("GET", endpoint, status=403, headers={"Origin": "http://cloud.invalid"})
                self.call("GET", endpoint, status=403, headers={"Sec-Fetch-Site": "same-site"})
                self.call("GET", endpoint, status=403, headers={"X-Forwarded-For": "203.0.113.1"})
                self.call("GET", endpoint, status=403, headers={"Host": "cloud.invalid"})
        self.call("DELETE", path, status=403, headers={"Origin": "http://cloud.invalid"})
        self.call("PUT", "fitness-photos/cloud", body=b"{}", status=404)
        self.assertEqual(self.call("GET", path), JPEG)
        state = self.call("GET", "state")
        exported = self.call("GET", "export")
        self.assertFalse(set(state) & {"fitnessPhotos", "fitness_photos"})
        self.assertFalse(set(exported) & {"fitnessPhotos", "fitness_photos"})
        self.assertEqual(state["mealPhotos"], [])
        with ZipFile(BytesIO(self.call("GET", "meal-photos/archive"))) as archive:
            self.assertFalse(any(name.endswith(".jpg") for name in archive.namelist()))

    def test_error_cases_do_not_leave_photos(self):
        self.add(self.today, mode="demo", status=403)
        self.add(self.tomorrow, status=400)
        self.call("GET", f"fitness-photos?from={self.today}&to={self.yesterday}", status=400)
        self.call("GET", "fitness-photos/archive?from=oops", status=400)
        self.add(self.today, b"\xff\xd8\xff" + b"x" * 20 + b"\xff\xd9", status=400)
        oversized = bytearray(JPEG)
        width_at = JPEG.index(b"\xff\xc0") + 7
        oversized[width_at:width_at + 2] = (1921).to_bytes(2, "big")
        self.add(self.today, oversized, status=400)
        self.call("POST", f"fitness-photos?date={self.today}", body=b"test", status=415,
                  headers={"Content-Type": "image/svg+xml"})
        self.assertEqual(self.call("GET", "fitness-photos"), {"items": [], "dates": []})
