"""Last-mile desktop checks against a disposable profile and a local browser relay."""
from concurrent.futures import Future
from unittest import TestCase

from backend import diary_auto as auto, diary_sync as sync
import test_diary_auto as fixture
import test_diary_browser as browser


class QueuedChanges(TestCase):
    def setUp(self):
        b=self.b=browser.BrowserTest()
        self.addCleanup(b.doCleanups)
        b.setUp()
        b.enroll()
        self.db,self.pc=b.db,b.pc
        self.cfg=auto.grant(self.db)
        self.server=fixture.Journal(self.cfg)
        self.day=browser.TODAY

    def respond(self,q):
        r=self.server(q)
        if "result" in r:
            r["result"].update(browser.ACCESS)
        return r

    def cycle(self,transport=None):
        return auto.Cycle(self.b.store,self.cfg,transport or self.respond).run()

    def queue(self):
        pending=Future()
        def transport(q):
            if q["action"]=="upload":
                self.pc.link.post("request",q,pending)
                raise auto.LinkError("offline")
            return self.respond(q)
        with self.assertRaisesRegex(auto.LinkError,"offline"):
            self.cycle(transport)
        self.assertIsNotNone(self.pc.link.packet)
        return pending

    def save(self,weight,record=None):
        with self.db:
            return self.b.store.write(self.db,2,"workouts","PUT" if record else "POST",record,
                dict(date=self.day,exerciseId=4,sets=2,reps=5,weight=weight,done=True))["id"]

    def withdrawn(self,pending):
        self.assertEqual(self.b.send("poll")["code"],"idle")
        self.assertIsNone(self.pc.link.pending)
        self.assertIsNone(self.pc.link.packet)
        self.assertTrue(self.pc.link.ready)
        self.assertIsInstance(pending.exception(timeout=1),auto.LinkError)

    def test_edit_while_waiting_never_sends_the_earlier_value(self):
        record=self.save(55)
        pending=self.queue()
        self.save(48,record)
        self.withdrawn(pending)
        self.assertFalse(self.server.records()["records"])
        self.cycle()
        only,=self.server.records()["records"].values()
        self.assertEqual(48,only["kg"])
        self.assertEqual(1,self.server.records()["version"])

    def test_delete_during_wait_prevents_a_second_poll_and_never_restores_it_on_retry(self):
        record=self.save(55)
        pending=self.queue()
        first=self.b.send("poll")
        self.assertEqual(first["code"],"request")
        with self.db:
            self.b.store.write(self.db,2,"workouts","DELETE",record,{})
        self.withdrawn(pending)
        self.assertEqual(self.b.send("reply",id=first["id"],value=browser.ACCESS)["code"],"stale")
        self.cycle()
        self.assertFalse(self.server.records()["records"])
        self.assertFalse(self.b.store.records(self.db,2,"workouts"))

    def deleted_while_awaiting_receipt(self, change=None):
        record=self.save(55)
        pending=self.queue()
        first=self.b.send("poll")
        reply=self.respond(first["request"])
        (kind,key),=self.server.records()["records"]
        if change is not None:
            value=self.server.records()["records"][kind,key]
            self.server.change(kind,key,{**value,"kg":change})
        with self.db:
            self.b.store.write(self.db,2,"workouts","DELETE",record,{})
        self.withdrawn(pending)
        self.assertEqual(self.b.send("reply",id=first["id"],value=reply)["code"],"stale")
        self.server.calls.clear()
        return kind,key

    def test_accepted_before_loss_local_delete_does_not_recreate_unchanged_value(self):
        self.deleted_while_awaiting_receipt()
        for _ in range(2):
            self.assertFalse(self.cycle()["conflicts"])
            self.assertFalse(self.b.store.records(self.db,2,"workouts"))
            self.assertFalse(self.server.records()["records"])
        pushes=[op for q in self.server.calls if q["action"]=="upload"
                for packet in q["args"]["days"] for op in packet["changes"]]
        self.assertEqual([op["value"] for op in pushes],[None])

    def test_accepted_before_loss_local_delete_vs_remote_edit_requires_confirmation(self):
        kind,key=self.deleted_while_awaiting_receipt(change=72)
        for _ in range(2):
            conflict,=self.cycle()["conflicts"]
            self.assertIsNone(conflict["local"])
            self.assertEqual(conflict["cloud"]["kg"],72)
            self.assertFalse(self.b.store.records(self.db,2,"workouts"))
            self.assertEqual(self.server.records()["records"][kind,key]["kg"],72)
        self.assertFalse([op for q in self.server.calls if q["action"]=="upload"
                          for packet in q["args"]["days"] for op in packet["changes"]])
        def choose(issue,choice):
            return auto.Cycle(self.b.store,self.cfg,self.respond,choices={issue["token"]:choice}).run()
        self.server.change(kind,key,{**conflict["cloud"],"kg":74})
        revised,=choose(conflict,"local")["conflicts"]
        self.assertNotEqual(revised["token"],conflict["token"])
        self.assertFalse(self.b.store.records(self.db,2,"workouts"))
        self.assertEqual(choose(revised,"cloud")["incoming"],1)
        self.assertFalse(self.cycle()["conflicts"])
        saved,=self.b.store.records(self.db,2,"workouts")
        self.assertEqual(saved["weight"],74)

    def test_older_delete_choice_cannot_reapply_after_two_edits_or_reauthorization(self):
        kind,key=self.deleted_while_awaiting_receipt(change=72)
        conflict,=self.cycle()["conflicts"]
        original=conflict["cloud"]
        self.server.change(kind,key,{**original,"kg":78})
        self.server.change(kind,key,original)
        def prefer_deleted(issue):
            return auto.Cycle(self.b.store,self.cfg,self.respond,choices={issue["token"]:"local"}).run()
        current,=prefer_deleted(conflict)["conflicts"]
        self.assertNotEqual(current["token"],conflict["token"])
        self.assertEqual(self.server.records()["records"][kind,key],original)
        with self.db:
            self.db.execute("UPDATE diary_consent SET granted='reconfirmed' WHERE user_id=2")
        again,=prefer_deleted(current)["conflicts"]
        self.assertNotEqual(again["token"],current["token"])
        self.assertEqual(self.server.records()["records"][kind,key],original)
        self.assertEqual(prefer_deleted(again)["outgoing"],1)
        self.assertFalse(self.cycle()["conflicts"])
        self.assertFalse(self.server.records()["records"])
        self.assertFalse(self.b.store.records(self.db,2,"workouts"))

    def test_switch_profile_cancels_queued_requests(self):
        self.save(55)
        pending=self.queue()
        link=self.pc.link
        self.pc.command("mode",dict(mode="demo"))
        self.assertTrue(link.closed)
        self.assertIsNone(link.packet)
        self.assertIsNone(self.b.relay.current)
        self.assertIsInstance(pending.exception(timeout=1),auto.LinkError)
        self.assertFalse(self.pc.snapshot()["enabled"])

    def test_open_editor_delays_a_queued_write_without_closing_the_grant(self):
        self.save(55)
        pending=self.queue()
        self.pc.command("editing",dict(open=True))
        self.withdrawn(pending)
        self.pc.command("editing",dict(open=False))
        self.cycle()
        self.assertEqual(self.server.records()["version"],1)

    def test_outdated_config_cannot_release_the_earlier_packet(self):
        self.save(55)
        pending=self.queue()
        with self.db:
            auto.queue_policy(self.db,self.cfg,dict(first=self.day,scopes=["reviews"],confirm=True,
                previous=auto.scope_of(self.cfg),device=self.cfg["device"][:8].upper()))
        self.withdrawn(pending)
        self.assertFalse(self.server.records()["records"])

    def review(self):
        self.server.records().update(version=1,reviews=[dict(summary="合成",limits="示例",
            state="待确认",recordIds=[],id="test",kind="训练内容",status="已训练",
            moves=[dict(name="平板卧推",sets=2,reps=5,kg=55)])])
        self.cycle()
        data=dict(date=self.day,id="test",decision="确认记入",edits=dict(kind="训练内容",
            moves=[dict(name="平板卧推",sets=2,completedSets=2,reps=5,kg=55,phase="正式")]))
        with self.db:
            result=sync.dispatch(self.b.store,self.db,2,"review-preview",data)
            sync.dispatch(self.b.store,self.db,2,"review-confirm",dict(data,confirm=True,token=result["token"]))

    def test_review_requires_the_same_confirmed_totals_at_browser_poll(self):
        self.review()
        pending=self.queue()
        self.save(50)
        self.withdrawn(pending)
        self.cycle()
        state,=self.db.execute("SELECT state FROM diary_decision").fetchone()
        self.assertEqual(state,"stale")
        only,=self.server.records()["records"].values()
        self.assertEqual(only["kg"],50)

    def test_unchanged_requested_data_replays_exactly(self):
        self.save(55)
        pending=self.queue()
        one=self.b.send("poll")
        two=self.b.send("poll")
        self.assertEqual(one["code"],"request")
        self.assertTrue(one==two)
        result=self.respond(one["request"])
        self.assertEqual(self.b.send("reply",id=one["id"],value=result)["code"],"ok")
        self.assertTrue(pending.result(timeout=1)==result)
        self.cycle()
        self.assertEqual(self.server.records()["version"],1)

    def test_repeated_poll_only_discloses_the_rebuilt_confirmation(self):
        self.review()
        self.queue()
        # The browser relay opens a separate connection on each poll.
        before=self.db.execute("PRAGMA data_version").fetchone()[0]
        decision=self.db.execute("SELECT state,payload FROM diary_decision").fetchone()
        self.assertEqual(decision["state"],"queued")
        first=self.b.send("poll")
        self.assertEqual(first["code"],"request")
        self.assertTrue(first==self.b.send("poll"))
        args=first["request"]["args"]
        self.assertNotIn("localToken",args)
        self.assertEqual(args.get("operation"),"review")
        self.assertEqual(self.db.execute("PRAGMA data_version").fetchone()[0],before)
        self.assertTrue(self.db.execute("SELECT state,payload FROM diary_decision").fetchone()==decision)
