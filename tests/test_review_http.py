"""验证本机工作台与模拟的兼容接口能交换已获同意的摘要，不连接真实模型。"""
from contextlib import ExitStack
from functools import partial
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import json
import unittest

from backend.store import Store
from server import Handler


class ReviewExchange(unittest.TestCase):
    def test_opt_in_end_to_end_with_local_provider(self):
        seen=[]
        class SimulatedProvider(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                seen.append((self.path,json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                body=json.dumps({"choices":[{"message":{"content":"本机协议测试回复"}}]}).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
        class QuietApp(Handler):
            def log_message(self,*args):pass
        def start(stack,handler):
            server=stack.enter_context(ThreadingHTTPServer(("127.0.0.1",0),handler))
            th=Thread(target=server.serve_forever,kwargs={"poll_interval":.05},daemon=True)
            th.start();stack.callback(th.join,2);stack.callback(server.shutdown)
            return server.server_port
        with ExitStack() as stack:
            db=Store(Path(stack.enter_context(TemporaryDirectory()))/"test.sqlite3")
            app=start(stack,partial(QuietApp,store=db))
            provider=start(stack,SimulatedProvider)
            def call(method,path,data=None,expected=200):
                c=HTTPConnection("127.0.0.1",app,timeout=3)
                try:
                    c.request(method,"/api/"+path+"?mode=demo",None if data is None else json.dumps(data).encode(),{"Content-Type":"application/json"})
                    r=c.getresponse();obj=json.loads(r.read())
                    self.assertEqual(r.status,expected,obj)
                    return obj
                finally:c.close()
            base=f"http://127.0.0.1:{provider}/v1"
            self.assertTrue(call("PUT","model",{"baseUrl":base,"model":"demo-model"})["configured"])
            old=call("GET","review");self.assertEqual(seen,[])
            self.assertEqual(old["destination"]["baseUrl"],base)
            call("POST","review/generate",{"confirm":False,"previewToken":old["previewToken"]},400)
            call("PUT","model",{"baseUrl":base,"model":"demo-next"})
            call("POST","review/generate",{"confirm":True,"previewToken":old["previewToken"]},400)
            call("POST","model/test",{"confirm":True,"baseUrl":base,"model":"demo-model"},400)
            self.assertEqual(seen,[])
            current=call("GET","review")
            self.assertEqual(call("POST","review/generate",{"confirm":True,"previewToken":current["previewToken"]})["text"],"本机协议测试回复")
            self.assertEqual(len(seen),1)
            path,body=seen[0];self.assertEqual(path,"/v1/chat/completions")
            self.assertEqual(body["model"],"demo-next")
            self.assertEqual([m["content"] for m in body["messages"] if m["role"]=="user"],[current["outboundSummary"]])
            self.assertNotIn("林舟",str(body));self.assertNotIn("apiKey",str(body))
