import base64
from contextlib import ExitStack, contextmanager
from datetime import date,timedelta
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from tempfile import SpooledTemporaryFile, TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from backend.store import Store
from server import Handler


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9ZsAAAAASUVORK5CYII=")


class MealsAndPhotos(unittest.TestCase):
    def setUp(self):
        resources=self.enterContext(ExitStack())
        directory=resources.enter_context(TemporaryDirectory())
        self.today=date.today().isoformat()
        self.yesterday=(date.today()-timedelta(days=1)).isoformat()
        store=Store(Path(directory)/"test.db")
        self.cache=Path(directory)/".cache"
        class QuietHandler(Handler):
            def log_message(self,*args):pass
        handler=partial(QuietHandler,store=store,cache_dir=self.cache)
        self.server=resources.enter_context(ThreadingHTTPServer(("127.0.0.1",0),handler))
        # Join request handlers before Windows tries to remove the test database.
        self.server.daemon_threads=False
        thread=Thread(target=self.server.serve_forever,kwargs={"poll_interval":.05},daemon=True)
        thread.start()
        resources.callback(thread.join,2)
        resources.callback(self.server.shutdown)

    def call(self,method,path,data=None,mode="personal",status=200,content_type="application/json"):
        q="&" if "?" in path else "?"
        connection=HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        try:
            body=json.dumps(data).encode() if isinstance(data,dict) else data
            connection.request(method,"/api/"+path+q+"mode="+mode,body,{"Content-Type":content_type})
            reply=connection.getresponse()
            result=reply.read()
            self.assertEqual(reply.status,status,result if reply.status!=status else "")
            return json.loads(result) if reply.getheader("Content-Type").startswith("application/json") else result
        finally:connection.close()

    def test_dish_names_and_optional_energy_are_preserved(self):
        key=self.call("POST","meals",{"date":self.today,"name":"午餐","dishes":[
            {"name":"番茄炒蛋","items":[{"foodId":3,"grams":100}]},{"name":"菌菇汤","items":[]}
        ]})["id"]
        state=self.call("GET","state")
        meal=next(m for m in state["meals"] if m["id"]==key)
        self.assertEqual(meal["dishNames"],["番茄炒蛋","菌菇汤"])
        self.assertEqual(meal["totals"]["kcal"],143)
        self.assertFalse(meal["totalsKnown"])
        self.assertIsNone(meal["dishes"][1]["totals"])
        self.call("PUT","nutrition-day",{"date":self.today,"completed":True})
        self.assertEqual(self.call("GET","state")["energyDay"]["status"],"unknown")
        self.call("PUT",f"meals/{key}",{"date":self.today,"name":"午餐","dishes":[{"name":"番茄鱼汤"}]})
        self.assertIsNone(self.call("GET","state")["energyDay"]["kcal"])
        self.call("DELETE",f"meals/{key}")
        self.assertEqual(self.call("GET","state")["energyDay"]["status"],"empty")

    def test_first_consent_day_sorting_and_archive_isolated_by_profile(self):
        endpoint="meal-photos?date="+self.yesterday
        self.call("POST",endpoint,PNG,status=403,content_type="image/png")
        self.assertIsNone(self.call("GET","state")["mealPhotoConsent"])
        self.call("PUT","meal-photos/consent",{"allowed":True})
        self.call("POST",endpoint,b"<svg>test only</svg>",status=415,content_type="image/svg+xml")
        self.call("POST",endpoint,b"this is not an image",status=400,content_type="image/png")
        photo=self.call("POST",endpoint,PNG,content_type="image/png")["id"]
        self.assertEqual(self.call("POST",endpoint,PNG,content_type="image/png")["id"],photo)
        self.call("POST","meals",{"date":self.today,"name":"晚餐","dishes":[{"name":"清蒸鱼"}]})
        photo_path=f"meal-photos/{photo}"
        self.assertEqual(self.call("GET","state")["mealPhotos"],[{"id":photo,"date":self.yesterday}])
        self.call("GET",photo_path,mode="demo",status=404)
        self.call("DELETE",photo_path,mode="demo",status=404)
        self.assertEqual(self.call("GET",photo_path),PNG)
        with ZipFile(BytesIO(self.call("GET","meal-photos/archive"))) as archive:
            self.assertEqual(archive.read(f"{self.yesterday}/照片-{photo}.png"),PNG)
            lines=archive.read(self.today+"/饮食记录.txt").decode("utf-8-sig")
            self.assertIn("清蒸鱼",lines)
            self.assertIn("能量未估算",lines)
        day_archive=f"meal-photos/archive?from={self.today}&to={self.today}"
        with ZipFile(BytesIO(self.call("GET",day_archive))) as archive:
            self.assertTrue(all(self.yesterday not in p for p in archive.namelist()))
        self.call("PUT","meal-photos/consent",{"allowed":False})
        self.call("POST",endpoint,PNG,status=403,content_type="image/png")
        self.assertEqual(self.call("GET",photo_path),PNG)
        self.call("DELETE",photo_path)
        self.assertEqual(self.call("GET","state")["mealPhotos"],[])

    def test_archive_rolls_over_into_application_cache_and_is_removed(self):
        self.call("POST","meals",{"date":self.today,"name":"晚餐","dishes":[{"name":"清蒸鱼"}]})
        disk_files=[]
        closed=Event()

        @contextmanager
        def spool(*,max_size,mode,dir):
            try:
                with SpooledTemporaryFile(max_size=1,mode=mode,dir=dir) as file:
                    disk_files.append(file)
                    yield file
            finally:
                closed.set()

        with patch("server.SpooledTemporaryFile",side_effect=spool) as open_spool:
            with ZipFile(BytesIO(self.call("GET","meal-photos/archive"))) as archive:
                self.assertIn(self.today+"/饮食记录.txt",archive.namelist())
            open_spool.assert_called_once_with(max_size=4*1024*1024,mode="w+b",dir=self.cache/"archive")
        self.assertTrue(closed.wait(3))
        self.assertTrue(disk_files[0]._rolled)
        self.assertTrue(disk_files[0].closed)
        self.assertEqual(list((self.cache/"archive").iterdir()),[])

    def test_pages_model_assets_and_account_data_disable_browser_http_cache(self):
        for path in ("/","/app.js","/vendor/pose/pose_landmarker_lite.task","/api/state?mode=personal"):
            with self.subTest(path=path):
                connection=HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
                try:
                    connection.request("HEAD",path)
                    reply=connection.getresponse()
                    self.assertEqual(reply.status,200)
                    self.assertEqual(reply.getheader("Cache-Control"),"no-store")
                finally:
                    connection.close()
