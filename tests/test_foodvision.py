"""用临时数据库和本机对话接口验证图像发送及只读草稿。"""
import base64
import json
import sqlite3
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from backend import foodvision, modelservice
from backend.catalog_reference import REFERENCE_ID_BASE


PHOTO = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9ZsAAAAASUVORK5CYII="
)


class FoodVisionTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.configuration={"baseUrl":"http://127.0.0.1:11434/v1","model":"文字模型","visionModel":"图像模型"}

    def configure(self,**overrides):
        return modelservice.update(self.db,1,{**self.configuration,**overrides})

    def test_separate_model_uses_existing_address_without_activating_text(self):
        info=self.configure(model="")
        self.assertTrue(info["visionConfigured"])
        self.assertFalse(info["configured"])
        self.assertEqual(info["visionModel"],"图像模型")
        updated=modelservice.update(self.db,1,{"model":"新文字模型"})
        self.assertTrue(updated["configured"])
        self.assertEqual(updated["visionModel"],"图像模型")
        self.assertNotIn("apiKey",foodvision.settings(self.db,1))
        self.assertFalse(foodvision.settings(self.db,2)["configured"])
        modelservice.clear(self.db,1)
        self.assertFalse(foodvision.settings(self.db,1)["configured"])

    def test_no_image_leaves_without_exact_destination_and_confirmation(self):
        self.configure()
        preview=foodvision.settings(self.db,1)
        with patch.object(modelservice,"complete_vision") as outside:
            for confirm,token,uid in [
                (False,preview["previewToken"],1),(1,preview["previewToken"],1),
                (True,"bad-token",1),(True,preview["previewToken"],2)
            ]:
                with self.subTest(confirm=confirm,uid=uid),self.assertRaises(ValueError):
                    foodvision.recognize(self.db,uid,"image/png",PHOTO,confirm,token)
            with self.assertRaises(ValueError):
                foodvision.recognize(self.db,1,"image/png",b"not an image",True,preview["previewToken"])
            modelservice.update(self.db,1,{"visionModel":"另一图像模型"})
            with self.assertRaises(ValueError):
                foodvision.recognize(self.db,1,"image/png",PHOTO,True,preview["previewToken"])
            outside.assert_not_called()

    def test_malformed_or_unbounded_model_result_is_not_accepted(self):
        self.configure()
        token=foodvision.settings(self.db,1)["previewToken"]
        for body in [
            "模糊结果", '{"dishes":"鸡蛋"}', '{"dishes":[{"name":"\ud800"}]}',
            '{"dishes":[{"name":"米饭","grams":NaN,"minGrams":100,"maxGrams":200}]}',
            '{"dishes":[{"name":"米饭","grams":1e400,"minGrams":100,"maxGrams":200}]}',
            '{"dishes":[{"name":"米饭","grams":150,"minGrams":200,"maxGrams":100}]}',
            '{"dishes":[{"name":"米饭","grams":true,"minGrams":1,"maxGrams":200}]}',
            '{"dishes":[{"name":"米饭","grams":true}]}',
            '{"dishes":[{"name":"米饭","grams":150,"minGrams":100}]}',
            '{"dishes":[{"name":"盖饭","ingredients":[{"name":"米饭","ratio":80},{"name":"鸡胸肉","ratio":40}]}]}',
            '{"dishes":[{"name":"盖饭","ingredients":[{"name":"米饭","ratio":true}]}]}',
            '{"dishes":[{"name":"盖饭","ingredients":[{"name":"米饭","ratio":NaN}]}]}',
            '{"dishes":[{"name":"盖饭","ingredients":[{"name":"米饭","ratio":"70"}]}]}',
        ]:
            with self.subTest(body=repr(body)),patch.object(modelservice,"complete_vision",return_value=body),self.assertRaises(ValueError):
                foodvision.recognize(self.db,1,"image/png",PHOTO,True,token)
        with patch.object(modelservice,"complete_vision",return_value='{"dishes":[]}'):
            self.assertEqual(foodvision.recognize(self.db,1,"image/png",PHOTO,True,token)["dishes"],[])

    def test_single_food_lookup_never_invents_the_contents_of_a_dish(self):
        self.configure()
        token=foodvision.settings(self.db,1)["previewToken"]
        payload={"dishes":[{"name":name,"grams":110} for name in ("熟白米饭","红烧牛肉","不明盖饭")]}
        with patch.object(modelservice,"complete_vision",return_value=json.dumps(payload)):
            rice, stew, unknown=foodvision.recognize(self.db,1,"image/png",PHOTO,True,token)["dishes"]
        self.assertEqual(rice["ingredients"],[dict(name="熟白米饭",foodId=REFERENCE_ID_BASE+168878,ratio=100)])
        self.assertEqual(rice["grams"],110)
        self.assertIsNone(rice["minGrams"])
        self.assertIsNone(rice["maxGrams"])
        self.assertEqual(stew["ingredients"],[])
        self.assertEqual(unknown["ingredients"],[])

    def test_actual_local_compatible_call_sends_image_only_and_returns_draft(self):
        seen=[]
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path,self.headers.get("Authorization"),payload))
                content=(
                    '```json\n{"dishes":[{"name":"红烧牛肉面","grams":320,"minGrams":240,"maxGrams":430,'
                    '"ingredients":[{"name":"白米饭","ratio":65,"foodId":1,"kcal":999},'
                    '{"name":"牛肉片","ratio":25,"foodId":11},{"name":"汤汁","ratio":null}]},'
                    '{"name":"凉拌黄瓜","grams":null,"minGrams":null,"maxGrams":null}]}\n```'
                )
                reply=json.dumps({"choices":[{"message":{"content":content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        provider=ThreadingHTTPServer(("127.0.0.1",0),Provider)
        self.addCleanup(provider.server_close)
        thread=Thread(target=provider.serve_forever,kwargs={"poll_interval":.05},daemon=True)
        thread.start()
        self.addCleanup(thread.join,2)
        self.addCleanup(provider.shutdown)
        self.configure(baseUrl=f"http://127.0.0.1:{provider.server_port}/v1")
        initial=self.db.total_changes
        token=foodvision.settings(self.db,1)["previewToken"]
        result=foodvision.recognize(self.db,1,"image/png",PHOTO,True,token)
        draft=result["dishes"][0]
        self.assertEqual({k:v for k,v in draft.items() if k!="allergen_info"},{
            "name":"红烧牛肉面","grams":320,"minGrams":240,"maxGrams":430,
            "ingredients":[{"name":"白米饭","ratio":65,"foodId":REFERENCE_ID_BASE+168878},
                           {"name":"牛肉片","ratio":25,"foodId":None},
                           {"name":"汤汁","ratio":None,"foodId":None}],
        })
        self.assertEqual(draft["allergen_info"]["contains"],[])
        self.assertTrue(draft["allergen_info"]["unknown"])
        self.assertIsNone(result["dishes"][1]["grams"])
        self.assertEqual(self.db.total_changes,initial)
        self.assertEqual(len(seen),1)
        path,auth,payload=seen[0]
        self.assertEqual(path,"/v1/chat/completions")
        self.assertIsNone(auth)
        self.assertEqual(payload["model"],"图像模型")
        image=payload["messages"][1]["content"][1]["image_url"]["url"]
        self.assertEqual(image,"data:image/png;base64,"+base64.b64encode(PHOTO).decode())
