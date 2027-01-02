"""Local peers only. No credentials, remote account or real journal."""
from unittest import TestCase
from backend import diary_auto as auto, training_chat, workout_sets
from test_diary_auto import Journal, ORIGIN
from test_diary_planned_positions import PositionJournal
from test_training_chat import ChatFixture, FIRST, SECOND, THIRD, FOURTH, EXPECTED


class ChatSync(ChatFixture,TestCase):
    def bind(self, peer=Journal):
        config = auto.new_grant(ORIGIN,self.today,["training"])
        self.peer = peer(config)
        with self.db:
            self.cfg = auto.bind(self.db,config,self.peer.policy)
        self.read()

    def cycle(self, send=None):
        return auto.Cycle(self.store,self.cfg,send or self.peer).run()

    def test_receipt_required_and_private_fields_stay_local(self):
        self.start()
        self.assertEqual(self.view["sync"],"仅本机")
        self.bind()
        self.say(FIRST)
        self.say(SECOND)
        self.say(THIRD)
        self.say(FOURTH)
        self.assertEqual(self.peer.calls,[])
        self.assertNotIn("已核对",self.view["sync"])
        report = self.cycle()
        self.assertFalse(report["invalid"] or report["conflicts"] or report["holds"])
        remote = list(self.peer.records()["records"].values())
        self.assertEqual(len(remote),18)
        self.assertTrue(all(w["completedSets"] == 0 for w in remote))
        self.assertEqual(sum(w.get("setRole")=="backoff" and w.get("kg")==115 for w in remote),3)
        self.assertEqual(sum(w.get("setRole")=="top" and w.get("kg")==130 for w in remote),1)
        self.assertTrue(any(w.get("targets",{}).get("effort")==[7,7.5] for w in remote))
        for private in ("热真","疲惫感","technique","messages","notes","training_conversations","硬拉力量＋背部"):
            self.assertNotIn(private,str(self.peer.calls))
        self.assertEqual(self.read()["savedText"],EXPECTED)
        self.assertNotIn("已核对",self.view["sync"])  # upload acknowledgement, projection still unread
        self.cycle()
        self.read()
        self.assertIn("已核对",self.view["sync"])
        with self.db:
            self.db.execute("UPDATE diary_head SET fingerprint='absent' WHERE user_id=2 AND day=?",(self.today,))
        self.assertNotIn("已核对",self.read()["sync"])

    def test_same_set_changed_at_both_ends_retains_local_pending_conflict(self):
        self.start()
        self.bind()
        self.cycle()
        self.cycle()
        self.read()
        (kind, key), wire = next((key,value) for key,value in self.peer.records()["records"].items()
                                 if value.get("setRole")=="top")
        self.say("硬拉顶单改到127.5")
        self.peer.change(kind,key,dict(wire,kg=128))
        result = self.cycle()
        self.assertTrue(result["conflicts"])
        self.assertNotIn("已核对",self.read()["sync"])
        self.assertIn("顶单 127.5kg",self.view["savedText"])
        self.assertEqual(self.peer.records()["records"][kind,key]["kg"],128)
        self.assertEqual(self.view["completed"],0)

    def test_lost_ack_blocks_blind_edit_unconfirmed_snapshot_cannot_write(self):
        self.start()
        self.bind()
        def lose(q):
            out = self.peer(q)
            if q["action"] == "upload":
                raise auto.LinkError("offline")
            return out
        with self.assertRaises(auto.LinkError):
            self.cycle(lose)
        before = self.records()
        self.assertTrue(self.read()["held"])
        self.assertNotIn("已核对",self.view["sync"])
        with self.assertRaises(workout_sets.StaleWorkout):
            self.say("卧推第2组加到88")
        self.assertEqual(before,self.records())
        self.cycle()
        self.assertFalse(self.read()["held"])
        self.assertEqual(len(self.peer.records()["records"]),21)

    def test_remote_step_invalidates_draft_and_undo_skips_later_actual(self):
        self.start()
        self.bind()
        self.cycle()
        self.read()
        self.say("卧推第二组改到83")
        self.cycle()
        self.read()
        self.say("深蹲第二组再加一点")
        confirm = self.request(FOURTH)
        (k,key),v = next((k,v) for k,v in self.peer.records()["records"].items() if v.get("kg")==83)
        self.peer.change(k,key,dict(v,completedSets=1,kg=82,reps=3,rpe=9))
        self.cycle()
        with self.assertRaises(workout_sets.StaleWorkout):
            self.post(confirm)
        self.assertTrue(self.read()["stale"])
        self.say(action="discard")
        self.say(action="undo")
        done = [w for w in self.records() if w["completedSets"]]
        self.assertEqual([(w["weight"],w["reps"],w["effort"]) for w in done],[(82,3,9)])
        self.assertIn("停顿卧推",self.view["savedText"])

    def test_session_positions_join_performed_and_pending_slots(self):
        self.bind(PositionJournal)
        self.peer.add("set-first","平板卧推",slot=1,kg=95)
        self.peer.add("second-exercise","哑铃肩推",3,kg=15,movement=2,pending=(1,3))
        self.peer.add("set-third","平板卧推",slot=3,kg=75)
        self.peer.add("remaining","平板卧推",2,kg=70,pending=(2,4))
        report = self.cycle()
        self.assertFalse(report["invalid"] or report["conflicts"])
        view = self.read()
        self.assertEqual(len(view["sessions"]),1)
        self.assertEqual(view["completed"],2)
        self.assertEqual(view["total"],7)
        self.assertEqual([w["weight"] for w in view["rows"]],[95,70,75,70,15])
        self.assertIn("练过",self.say("卧推第三组改到77")["reply"])
        before = self.records()
        with self.assertRaises(workout_sets.StaleWorkout):
            self.say("今天不做卧推")
        self.assertEqual(before,self.records())
