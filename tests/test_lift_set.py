"""Offline set review. Only generated RGB buffers and fake model traffic."""
from base64 import b64decode
from contextlib import nullcontext
import json
import struct
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from backend import desktop_lift_model as single, desktop_lift_set as group
from desktop_diary import DesktopDiary
from test_lift_report import offer


def packet(speeds=(1, 1.2, 1.2, .98, .95)):
    rows = []
    for i, speed in enumerate(speeds):
        row = offer()
        row.pop("confirm")
        row.update(flags=["occlusion"], midProgress=60, crossing=False,
                   relative={"mean":speed,"peak":speed+.3} if speed is not None else None)
        for frame in row["frames"]:
            frame["time"] += 2*i
        rows.append(row)
    return dict(confirm=True, scope="set", reps=rows)


def advice(n=5):
    return dict(
        focus=[dict(kind="adjust",title="起拉先稳住肩髋",
                    a=dict(rep=1,stage=1),b=dict(rep=1,stage=2),
                    observation="离地前腰带升高，肩部却没有同步上移。",cue="先把杠拉紧，再让肩髋一起升。",
                    verify="从下一次的离地画面核对腰带和杠铃是否同时上移。")],
        reps=[dict(rep=i,stage=2,posture="手臂自然下垂。") for i in range(1,n+1)],
        fatigue=dict(early=1,late=n,stage=2,state="possible",visible="后几次髋抬起更早。",
                     tempo="后两次均速降低，可能与疲劳有关。"),
        camera=dict(view="人物近侧面。",issue="小腿被圆片挡住。",impact="难以核对杠腿距离。",
                    fix="固定在髋高，补拍斜侧面。"))


def encoded(data):
    return json.dumps(data, ensure_ascii=False)


class WholeSet(TestCase):
    def test_one_immutable_native_preview_and_one_structured_turn(self):
        data = packet()
        seen = []
        def confirm(pictures, caption):
            seen.append((pictures,caption))
            data["reps"].clear()
            return True
        channel = Mock()
        channel.send.return_value = {"turn":{"id":"turn"}}
        with patch.object(group.host,"_channel",return_value=nullcontext(channel)) as connected,\
                patch.object(group.host,"_start",return_value="thread") as start,\
                patch.object(group.host,"_answer",return_value=encoded(advice())),\
                patch.object(single,"infer") as old:
            reply = single.review(data,confirm,lambda:True)
        self.assertEqual(reply,{"setReport":advice()})
        self.assertEqual(len(seen),1)
        self.assertTrue(connected.call_args.kwargs["set_review"])
        self.assertIn("动作指导",start.call_args.kwargs["motion_instructions"])
        old.assert_not_called()
        pics, caption = seen[0]
        self.assertEqual(len(pics),5)
        self.assertTrue(all(struct.unpack(">II",image[16:24])==(252,80) for image in pics))
        for label in ["共 20 帧","第 2、3 次","第 5 次","片径每秒","提拉中段","60%","-5.0%","-20.8%"]:
            self.assertIn(label,caption)
        self.assertEqual(channel.send.call_count,1)
        method, payload = channel.send.call_args.args
        self.assertEqual(method,"turn/start")
        self.assertEqual(payload["input"][0],{"type":"text","text":caption})
        self.assertEqual(tuple(b64decode(x["url"].split(",")[1]) for x in payload["input"][1:]),pics)
        self.assertEqual(payload["environments"],[])
        self.assertEqual(payload["outputSchema"],group._SCHEMA)

    def test_malformed_or_incomplete_group_cannot_open_confirmation(self):
        for mutate in (
                lambda p:p.update(confirm=1),lambda p:p.update(extra="text"),lambda p:p.update(scope="all"),
                lambda p:p.update(reps=p["reps"][:1]),lambda p:p.update(reps=p["reps"]*9),
                lambda p:p["reps"].reverse(),lambda p:p["reps"][0].update(midProgress=101),
                lambda p:p["reps"][0].update(confirm=True),lambda p:p["reps"][0].update(filename="bad.mov"),
                lambda p:p["reps"][2]["frames"].pop(),lambda p:p["reps"][1]["frames"][2].update(rgb="broken"),
                lambda p:p["reps"][1]["frames"][3].update(width=35),
                lambda p:p["reps"][2].update(kind="bench",source="pose",relative=None,midProgress=None),
                lambda p:p["reps"][0].update(diameter=45,speed=.6,peak=.8,relative=None)):
            data = packet()
            mutate(data)
            check = Mock(return_value=True)
            with patch.object(group,"infer") as infer,patch.object(single,"infer") as old:
                self.assertIn("error",single.review(data,check,lambda:True))
                infer.assert_not_called()
                old.assert_not_called()
                check.assert_not_called()
        with patch.object(group,"MAX_PIXELS",30000),self.assertRaises(ValueError):
            group.prepare(packet())

    def test_no_model_without_positive_one_time_decision(self):
        with patch.object(group,"infer") as infer:
            for ok in (False, None, 1):
                self.assertEqual(single.review(packet(),lambda *_:ok,lambda:True),{"error":group.REJECTED})
            status=iter([True,False])
            self.assertIn("error",single.review(packet(),lambda *_:True,lambda:next(status)))
            infer.assert_not_called()

    def test_real_bridge_routes_to_set_window_and_checks_profile_epoch(self):
        with patch.object(DesktopDiary,"reload_grant"):
            diary=DesktopDiary(None,None,"http://localhost/")
        diary.host=SimpleNamespace(Visible=True,IsDisposed=False,Invoke=lambda run:run())
        def switch(*_):
            diary.epoch+=1
            return True
        with patch.dict("sys.modules",{"System":SimpleNamespace(Action=lambda f:f)}),\
                patch.object(diary,"local",return_value=True),\
                patch.object(group,"confirm_window",side_effect=switch) as dialog,\
                patch.object(single,"confirm_window") as old,patch.object(group,"infer") as infer:
            self.assertIn("error",diary.review_lift(packet(),str(uuid4())))
            dialog.assert_not_called()
            diary.personal=True
            self.assertIn("error",diary.review_lift(packet(),str(uuid4())))
            self.assertEqual(len(dialog.call_args.args[1]),5)
            self.assertEqual(dialog.call_count,1)
            self.assertFalse(diary._lift_active)
            old.assert_not_called()
            infer.assert_not_called()

    def test_late_reply_incomplete_response_and_timeout_are_not_retried(self):
        for raw in ("{}",encoded(advice(4)),encoded(advice())+"!"):
            with patch.object(group,"infer",return_value=raw) as infer:
                self.assertEqual(single.review(packet(),lambda *_:True,lambda:True),{"error":group.INVALID})
                self.assertEqual(infer.call_count,1)
        with patch.object(group,"infer",side_effect=group.host.Unavailable(group.host._TIMEOUT)) as infer:
            self.assertIn("超时",single.review(packet(),lambda *_:True,lambda:True)["error"])
            self.assertEqual(infer.call_count,1)
        status=iter([True,True,False])
        with patch.object(group,"infer",return_value=encoded(advice())):
            self.assertEqual(single.review(packet(),lambda *_:True,lambda:next(status)),{"error":single.CANCELLED})

    def test_camera_alone_filler_false_measurements_bad_refs_and_missing_reps_rejected(self):
        for change in (
                lambda x:x.pop("camera"),lambda x:x["camera"].pop("impact"),
                lambda x:x["focus"].clear(),lambda x:x["focus"][0].update(title="下次改拍"),
                lambda x:x["focus"][0].update(cue="注意姿势。"),lambda x:x["focus"][0].update(verify=""),
                lambda x:x["focus"][0]["b"].update(rep=2),lambda x:x["focus"][0]["b"].update(stage=1),
                lambda x:x["focus"][0].update(observation="膝盖角度是 120°。"),
                lambda x:x["reps"].reverse(),lambda x:x["reps"][4].update(stage=5),
                lambda x:x["reps"][2].update(posture="角度 <img>"),lambda x:x["reps"][0].update(rep=True),
                lambda x:x["fatigue"].update(early=4),lambda x:x["fatigue"].update(visible="确定是疲劳。"),
                lambda x:x["fatigue"].update(state="confirmed")):
            result=advice()
            change(result)
            with self.assertRaises(ValueError):
                group.parse(encoded(result),packet()["reps"])
        with self.assertRaises(ValueError):
            group.parse('{"focus": [],'+encoded(advice())[1:],packet()["reps"])

    def test_isolated_slowdown_missing_speed_motion_and_mismatched_phases_are_inconclusive(self):
        for speeds in ((1,1.2,1,.8),(1,None,.9),(None,None,None),(1,.7)):
            rows=packet(speeds)["reps"]
            report=group.parse(encoded(advice(len(rows))),rows)
            self.assertEqual(report["fatigue"]["state"],"mixed")
        data=packet()
        data["reps"][3]["flags"].append("camera")
        self.assertEqual(group.parse(encoded(advice()),data["reps"])["fatigue"]["state"],"mixed")
        data=packet()
        data["reps"][0]["crossing"]=True
        result=advice()
        result["fatigue"]["stage"]=3
        self.assertEqual(group.parse(encoded(result),data["reps"])["fatigue"]["state"],"mixed")
        self.assertIn("没有足够",group.prepare(packet([None,None]))[1])
