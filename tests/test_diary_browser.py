"""Desktop browser hand-off. All identities, tab keys and records are disposable."""
from concurrent.futures import Future
from contextlib import closing
from datetime import date
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit
import json
import re
import secrets

from backend import diary_auto as auto, diary_sync as sync
from backend.store import Store
from desktop import DesktopPaths, desktop_service
from desktop_browser import BrowserRelay, ROUTE
from desktop_diary import DesktopDiary

ORIGIN = "https://synthetic.example.chatgpt.site"
ACCESS = dict(origin=ORIGIN, protocol=sync.PROTOCOL, autoVersion=auto.AUTO, account="a"*64)
TODAY = date.today().isoformat()


class BrowserTest(TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.paths = DesktopPaths(tmp/"test.sqlite3", tmp, tmp, tmp/"webview")
        self.store = Store(self.paths.database)
        self.db = self.enterContext(closing(self.store.connect()))
        self.relay = BrowserRelay()
        self.url = self.enterContext(desktop_service(self.paths, 0, self.store, self.relay))
        self.port = urlsplit(self.url).port
        self.pc = self.controller()
        self.key = secrets.token_hex(32)
        self.args = dict(origin=ORIGIN,first=TODAY,scopes=["training","reviews"],target="copy",confirm=True)

    def controller(self):
        pc=DesktopDiary(self.store,self.paths.cache,self.url,relay=self.relay)
        self.addCleanup(pc.close)
        pc.dispatch=lambda fn:fn()
        pc.local=lambda:True
        pc.command("mode",{"mode":"personal"})
        return pc

    def start(self):
        info=self.pc.command("enable",self.args)
        self.assertEqual(info["code"],"browserGrant")
        self.assertNotIn("loginUrl",self.pc.command("open",{}))
        self.assertIsNone(auto.grant(self.db))
        url=info["loginUrl"]
        self.assertRegex(url,re.escape(ORIGIN+"/sync/browser#"+str(self.port))+r"\.[a-f0-9]{64}$")
        self.assertEqual(url,self.pc.command("copy",{})["loginUrl"])
        self.token=url.split(".")[-1]
        self.assertNotIn(self.token,str(self.pc.snapshot(True)))
        self.assertNotIn(self.token,self.db.execute("SELECT group_concat(device) FROM diary_auto").fetchone()[0] or "")

    def call(self, data=None, *, method="POST", path=ROUTE, headers=None):
        h={"Origin":ORIGIN,"Content-Type":"application/json","X-ByTime":"browser-1",
           "Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"cors",**(headers or {})}
        with closing(HTTPConnection("127.0.0.1",self.port,timeout=5)) as c:
            # A browser preflight carries no payload. Sending a second packet
            # after the server has answered can provoke a TCP reset on Windows.
            c.request(method,path,None if data is None else json.dumps(data),headers=h)
            res=c.getresponse()
            return res.status,dict(res.getheaders()),res.read()

    def send(self,kind,**values):
        status,h,body=self.call(dict({"tab":self.key,"kind":kind},**values))
        self.assertEqual(status,200)
        self.assertEqual(h["Access-Control-Allow-Origin"],ORIGIN)
        self.assertNotIn("Access-Control-Allow-Credentials",h)
        return json.loads(body)

    def claim(self):
        data=self.send("claim",ticket=self.token,identity=ACCESS)
        self.assertEqual(data["code"],"propose")
        self.assertEqual(data["scopes"],["reviews","training"])
        self.assertEqual(data["first"],TODAY)
        self.assertIsNone(auto.grant(self.db))
        self.result={**ACCESS,"first":TODAY,"scopes":data["scopes"],"device":data["device"]}
        return data

    def enroll(self):
        self.start()
        r=self.claim()
        self.assertFalse(r["existing"])
        self.assertEqual(self.send("approve",result=self.result),dict(code="connected",desktop=r["desktop"]))
        self.assertEqual(self.send("approve",result=self.result)["code"],"connected")
        return r

    def test_meal_cancellation_is_scoped_to_one_active_window_request(self):
        from uuid import uuid4
        key, other = str(uuid4()), str(uuid4())
        def analysis(data, folder, confirm, active):
            self.assertTrue(active())
            self.assertFalse(self.pc.cancel_meal_photo(other))
            self.assertTrue(active())
            self.assertIn("error", self.pc.estimate_meal_photo({}, other))
            self.assertTrue(self.pc.cancel_meal_photo(key))
            self.assertFalse(active())
            return {"error":"已取消"}
        with patch("backend.desktop_meal_model.recognize", side_effect=analysis) as request:
            self.assertIn("error",self.pc.estimate_meal_photo({}, "invalid"))
            request.assert_not_called()
            self.assertEqual(self.pc.estimate_meal_photo({},key), {"error":"已取消"})
            self.assertEqual(request.call_count,1)
        self.assertFalse(self.pc.cancel_meal_photo(key))

    def test_only_one_route_one_origin_and_no_cookies(self):
        self.assertEqual(self.call()[0],403)
        self.start()
        preflight={"Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"content-type,x-bytime",
                   "Access-Control-Request-Private-Network":"true"}
        status,h,_=self.call(method="OPTIONS",headers=preflight)
        self.assertEqual(status,204)
        self.assertEqual(h["Access-Control-Allow-Origin"],ORIGIN)
        self.assertEqual(h["Access-Control-Allow-Private-Network"],"true")
        for header in ({"Origin":"null"},{"Origin":ORIGIN+".invalid"},{"Origin":"https://other.chatgpt.site"},
                       {"Host":"localhost:"+str(self.port)},{"Forwarded":"host=example.org"},
                       {"X-Forwarded-For":"127.0.0.1"},{"X-ByTime":"diary"},{"Sec-Fetch-Mode":"navigate"},
                       {"Cookie":"test=1"},{"Authorization":"test"}):
            status,h,_=self.call(headers=header)
            self.assertEqual(status,403)
            self.assertNotIn("Access-Control-Allow-Origin",h)
        for route in ("/api/diary/status?mode=personal","/api/meals?mode=personal",ROUTE+"?x=1"):
            for method in ("POST","OPTIONS"):
                status,h,_=self.call(method=method,path=route,headers=preflight)
                self.assertEqual(status,403)
                self.assertNotIn("Access-Control-Allow-Origin",h)
        self.assertEqual(self.call(method="OPTIONS",headers={**preflight,"Access-Control-Request-Method":"GET"})[0],403)
        self.assertEqual(self.call(headers={"Content-Type":"text/plain"})[0],415)
        self.assertEqual(self.send("claim",ticket="b"*64,identity=ACCESS)["code"],"expired")
        self.assertIsNone(auto.grant(self.db))

    def test_one_use_and_no_exchange_before_authorization(self):
        self.start()
        first=self.claim()
        self.assertTrue(self.pc.snapshot(True)["claimed"])
        self.assertEqual(self.send("claim",ticket=self.token,identity=ACCESS),first)
        self.assertEqual(self.send("claim",tab="c"*64,ticket=self.token,identity=ACCESS)["code"],"expired")
        self.assertEqual(self.send("poll")["code"],"denied")
        self.assertEqual(self.send("approve",tab="c"*64,result=self.result)["code"],"denied")
        self.assertEqual(self.send("resume",identity=ACCESS),first)
        self.assertIsNone(auto.grant(self.db))
        self.assertEqual(self.send("cancel")["code"],"closed")
        self.assertIsNone(self.relay.current)
        self.assertIsNone(auto.grant(self.db))

    def test_timeout_cancel_demo_and_late_return(self):
        self.start()
        self.pc.link.until=monotonic()-1
        self.assertEqual(self.send("claim",ticket=self.token,identity=ACCESS)["code"],"expired")
        self.pc.tick()
        self.assertEqual(self.pc.snapshot()["code"],"expired")
        self.assertIsNone(self.relay.current)
        self.start()
        self.claim()
        self.pc.command("mode",dict(mode="demo"))
        self.assertIsNone(self.pc.command("enable",self.args))
        self.assertIsNone(self.relay.current)
        self.assertEqual(self.call(dict(tab=self.key,kind="approve",result=self.result))[0],403)
        self.assertIsNone(auto.grant(self.db))
        self.pc.command("mode",dict(mode="personal"))
        self.start()
        self.claim()
        self.pc.command("cancel",{})
        self.assertIsNone(self.relay.current)
        self.assertIsNone(auto.grant(self.db))

    def test_mismatched_identity_device_and_changed_scope(self):
        for changes in ({"device":"0"*32},{"first":"1900-01-01"},{"scopes":["goals"]},{"account":"f"*64}):
            self.start()
            self.claim()
            r=self.send("approve",result={**self.result,**changes})
            self.assertIn(r["code"],("account","scope"))
            self.assertIsNone(auto.grant(self.db))

    def test_resume_restart_reconnect_and_revoke(self):
        first=self.enroll()
        config=auto.grant(self.db)
        binding=auto.browser_binding(self.db,config)
        self.assertNotIn(self.key,binding)
        self.assertNotIn(self.token,binding)
        self.assertEqual(binding[1],first["desktop"])
        self.pc.close()
        self.assertIsNone(self.relay.current)
        self.pc=self.controller()
        with patch.object(self.pc,"open_window") as login:
            self.pc.tick()
            login.assert_not_called()
        self.assertEqual(self.pc.snapshot()["code"],"browser")
        self.assertEqual(self.send("resume",tab="2"*64,identity=ACCESS)["code"],"denied")
        self.assertEqual(self.send("poll")["code"],"resume")
        self.assertEqual(self.send("resume",identity=ACCESS),dict(code="connected",desktop=first["desktop"]))
        self.pc.link.last_seen=monotonic()-65
        self.pc.tick()
        self.assertEqual(self.pc.snapshot()["code"],"browser")
        self.assertTrue(auto.grant(self.db))
        self.assertEqual(self.send("resume",identity=ACCESS)["code"],"connected")
        invitation=self.pc.command("login",dict(target="copy"))
        self.assertEqual(invitation["code"],"browserGrant")
        key2=secrets.token_hex(32)
        r=self.send("claim",identity=ACCESS,ticket=invitation["loginUrl"].split(".")[-1],tab=key2)
        self.assertTrue(r["existing"])
        self.assertEqual(r["device"],config["device"])
        self.assertEqual(self.send("approve",tab=key2,result=self.result)["code"],"connected")
        self.assertEqual(self.send("resume",identity=ACCESS)["code"],"denied")
        self.key=key2
        self.pc.command("disable",dict(confirm=True))
        self.assertIsNone(auto.grant(self.db))
        self.assertIsNone(auto.browser_binding(self.db,config))
        m=self.send("poll")
        self.assertEqual(m["request"]["action"],"forget")
        self.assertEqual(self.send("reply",id=m["id"],value={"revoked":True})["code"],"ok")
        self.assertIsNone(self.relay.current)

    def test_reply_id_replay_and_failed_delivery(self):
        self.enroll()
        result=Future()
        self.pc.link.post("request",dict(action="index"),result)
        m=self.send("poll")
        self.assertEqual(m,self.send("poll"))
        self.assertEqual(m["code"],"request")
        self.assertEqual(self.send("reply",id="0"*32,value={})["code"],"stale")
        self.assertFalse(result.done())
        for _ in range(2):
            self.assertEqual(self.send("reply",id=m["id"],value=ACCESS)["code"],"ok")
        self.assertEqual(result.result(),ACCESS)
        self.assertEqual(self.send("command",action="disable")["code"],"denied")
        self.assertTrue(auto.grant(self.db))
        self.pc.link.post("request",dict(action="index"),Future())
        self.assertEqual(self.send("reply",id=self.send("poll")["id"],error="offline")["code"],"ok")
        self.assertEqual(self.send("resume",identity={**ACCESS,"account":"f"*64})["code"],"account")
        self.assertTrue(auto.grant(self.db))
        self.assertIsNone(self.relay.current)

    def test_browser_never_releases_unconfirmed_photo_packet_and_keeps_tab_connected(self):
        self.enroll()
        refused = Future()
        self.pc.link.post("request", dict(action="upload", args=dict(operation="confirmedPhotoMeal",
                          confirm=True, date=TODAY)), refused)
        self.assertEqual(self.send("poll"), {"code":"idle"})
        with self.assertRaises(ValueError):
            refused.result(timeout=1)
        self.assertIsNone(self.pc.link.pending)
        self.assertIsNone(self.pc.link.packet)
        self.assertFalse(self.pc.link.wake.is_set())
        self.assertTrue(self.pc.link.ready)
        followup = Future()
        self.pc.link.post("request", dict(action="index"), followup)
        msg = self.send("poll")
        self.assertEqual(msg["request"], {"action":"index"})
        self.assertEqual(self.send("reply", id=msg["id"], value=ACCESS), {"code":"ok"})
        self.assertEqual(followup.result(timeout=1), ACCESS)

    def test_browser_launch_failure_retains_copy_and_draft(self):
        with patch("webbrowser.open_new_tab",return_value=False):
            snap=self.pc.command("enable",dict(self.args,target="browser"))
        self.assertIn("复制登录链接",snap["launchError"])
        self.assertEqual(self.pc.command("copy",{})["loginUrl"],self.pc.link.url)
        self.assertEqual(snap["scopes"],["reviews","training"])
        self.pc.command("cancel",{})
        with patch.object(self.pc,"open_window"):
            self.pc.command("enable",dict(self.args,target="embedded"))
        switched=self.pc.command("switch-browser",{})
        self.assertEqual(switched["scopes"],["reviews","training"])
        self.assertEqual(switched["first"],TODAY)
        self.assertEqual(switched["loginUrl"],self.pc.link.url)

    def test_cancel_after_manual_revoke_does_not_return_queued_data(self):
        config=self.enroll()
        result=Future()
        self.pc.link.post("request",dict(action="upload",args={"text":"isolated-test"}),result)
        with self.db:
            sync.dispatch(self.store,self.db,2,"revoke",dict(confirm=True))
        self.assertIsNone(auto.browser_binding(self.db,config))
        self.assertEqual(self.send("poll"),{"code":"revoked"})
        self.assertIsNone(self.relay.current)
        self.assertFalse(auto.grant(self.db))

    def test_browser_launch_is_user_initiated_and_generated_locally(self):
        with patch("webbrowser.open_new_tab",return_value=True) as op:
            self.start()
            op.assert_not_called()
            self.pc.command("launch",dict(url="https://example.org"))
            op.assert_called_once_with(self.pc.link.url)
            self.pc.command("cancel",{})
            info=self.pc.command("enable",dict(self.args,target="browser"))
            self.assertNotIn("loginUrl",info)
            self.assertEqual(op.call_args.args[0],self.pc.link.url)
            self.assertEqual(op.call_count,2)
            self.pc.command("cancel",{})
        self.assertIsNone(auto.grant(self.db))

    def test_change_range_by_explicit_regrant_on_older_server(self):
        from datetime import timedelta
        self.enroll()
        prior=auto.grant(self.db)
        earlier=(date.today()-timedelta(days=11)).isoformat()
        change=dict(device=prior["device"][:8].upper(),previous=auto.scope_of(prior),
                    first=earlier,scopes=["meals"],confirm=True,target="copy")
        with self.assertRaises(ValueError):
            self.pc.command("renew",dict(change,confirm=False))
        self.pc.command("renew",change)
        self.pc.command("cancel",{})
        self.assertEqual(auto.grant(self.db),prior)
        data=self.pc.command("renew",change)
        self.assertEqual(data["code"],"browserGrant")
        proposal=self.send("claim",ticket=data["loginUrl"].split(".")[-1],identity=ACCESS)
        self.assertFalse(proposal["existing"])
        self.assertEqual(proposal["scopes"],["meals"])
        self.assertNotEqual(prior["device"],proposal["device"])
        self.assertEqual(auto.grant(self.db),prior)
        approved={**ACCESS,"device":proposal["device"],"scopes":["meals"],"first":earlier}
        self.assertEqual(self.send("approve",result=approved)["code"],"connected")
        self.assertEqual(auto.grant(self.db)["first"],earlier)
        self.assertEqual(auto.grant(self.db)["scopes"],["meals"])
        self.assertEqual(auto.grant(self.db)["account"],prior["account"])

    def test_reconnect_after_applied_policy_loses_reply(self):
        self.enroll()
        config=auto.grant(self.db)
        with self.db:
            self.db.execute("INSERT INTO diary_policy VALUES(2,?,?)",(TODAY,'["training"]'))
        self.pc.reload_grant()
        invitation=self.pc.command("login",dict(target="copy"))
        tab=secrets.token_hex(32)
        proposal=self.send("claim",ticket=invitation["loginUrl"].split(".")[-1],identity=ACCESS,tab=tab)
        self.assertTrue(proposal["existing"])
        self.assertEqual(proposal["pendingPolicy"]["scopes"],["training"])
        out=self.send("approve",tab=tab,result={**self.result,"scopes":["training"]})
        self.assertEqual(out["code"],"connected")
        # Pairing is not the grant receipt. Probe first before any exchange.
        self.assertEqual(auto.grant(self.db),config)
        self.assertTrue(auto.pending_policy(self.db))
