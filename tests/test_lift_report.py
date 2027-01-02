"""Offline only. All pixels, statements and measurements are synthetic."""
from contextlib import contextmanager
import base64
import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from backend import desktop_lift_model as vision
from desktop_diary import DesktopDiary

PIC = dict(width=60,height=80,rgb=base64.b64encode(bytes([0,55,25])*60*80).decode())


def offer():
    return dict(confirm=True,kind='deadlift',manual=False,crossing=True,source='plate',relative=None,
                diameter=None,duration=1.1,speed=None,peak=None,flags=['occlusion','camera'],
                frames=[dict(**PIC,time=t,hidden=['踝'] if i==0 else [],estimated=False,
                      angles=dict(trunk=25,hip=105,knee=None,shin=None,arm=None,elbow=None))
                        for i,t in enumerate([.3,.7,1.2,1.8])])


def advice():
    return dict(summary='预拉到起拉衔接连续。',tempo='过膝后继续伸髋。',priority='先固定相机。',
                frames=[dict(stage=i,observation='躯干逐渐直立。',limit='脚踝被挡。',cue='核对脚的位置。')
                        for i in range(1,5)],
                camera=dict(relative='大致侧面。',height='难以确定。',distance='取景偏紧。',
                    problems=[dict(stage=1,part='踝部',issue='杠铃片挡住脚。',impact='无法看清脚跟。',fix='调整相机位置。')],
                    position='相机对着人的正侧面。',level='镜头靠近髋高。',spacing='后退到全身入镜。',
                    framing='从头到脚留出空间。',check='先拍一次空杆动作。'))


class TestLiftReview(unittest.TestCase):
    def test_speed_caption_does_not_confuse_plate_units_with_metres(self):
        req=offer()
        req['relative']={'mean':1.05,'peak':1.88}
        caption=vision.prepare(req)[1]
        self.assertIn('1.05 片径每秒',caption)
        self.assertIn('未标定',caption)
        req.update(relative=None,diameter=45,speed=.47,peak=.85)
        caption=vision.prepare(req)[1]
        self.assertIn('45 厘米',caption)
        self.assertIn('0.47 米每秒',caption)
        self.assertNotIn('片径每秒',caption)

    def test_native_review_rejects_demo_busy_stale_and_cancelled_calls(self):
        with patch.object(DesktopDiary,'reload_grant'):
            desktop=DesktopDiary(None,None,'http://localhost/')
        key='11111111-2222-3333-4444-555555555555'
        with patch.object(vision,'infer') as infer:
            self.assertIn('error',desktop.review_lift(offer(),key))
            desktop.personal=True
            for bad in (None,{},1,'/not-a-request'):
                self.assertIn('error',desktop.review_lift(offer(),bad))
            self.assertIn('error',desktop.review_lift(offer(),key))
            infer.assert_not_called()
        def verify(request,confirm,active):
            self.assertTrue(active())
            self.assertIn('error',desktop.review_lift(offer(),key))
            self.assertFalse(desktop.cancel_lift_review('unknown'))
            self.assertTrue(desktop.cancel_lift_review(key))
            self.assertFalse(active())
            return {'error':'已取消'}
        with patch.object(vision,'review',side_effect=verify):
            self.assertEqual(desktop.review_lift(offer(),key),{'error':'已取消'})
        self.assertFalse(desktop.cancel_lift_review(key))
        def replace(request,confirm,active):
            self.assertTrue(active())
            desktop.terminate()
            self.assertFalse(active())
            raise RuntimeError('故障')
        with patch.object(vision,'review',side_effect=replace),self.assertRaises(RuntimeError):
            desktop.review_lift(offer(),key)
        self.assertFalse(desktop._lift_active)

    def test_native_cancel_does_not_start_model_even_with_visible_window(self):
        with patch.object(DesktopDiary,'reload_grant'):
            desktop=DesktopDiary(None,None,'http://localhost/')
        desktop.personal=True
        desktop.host=SimpleNamespace(Visible=True,IsDisposed=False,Invoke=lambda run:run())
        key='22222222-2222-4444-8888-444444444444'
        with patch.dict('sys.modules',{'System':SimpleNamespace(Action=lambda run:run)}),\
                patch.object(desktop,'local',return_value=True),\
                patch.object(vision,'confirm_window',return_value=False) as prompt,\
                patch.object(vision,'infer') as infer:
            self.assertIn('error',desktop.review_lift(offer(),key))
            self.assertEqual(len(prompt.call_args.args[1]),4)
            desktop.host.Visible=False
            self.assertIn('error',desktop.review_lift(offer(),key))
            self.assertEqual(prompt.call_count,1)
            infer.assert_not_called()

    def test_exactly_four_validated_previews_without_extras(self):
        data=offer()
        images,caption=vision.prepare(data)
        self.assertEqual(len(images),4)
        self.assertTrue(all(pic.startswith(b'\x89PNG\r\n\x1a\n') for pic in images))
        for word in ['预拉','起拉','过膝','锁定','遮挡','膝','未测']:
            self.assertIn(word,caption)
        self.assertNotIn(data['frames'][0]['rgb'],caption)
        data['crossing']=False
        self.assertIn('提拉中段',vision.prepare(data)[1])
        self.assertNotIn('过膝附近',vision.prepare(data)[1])

    def test_malformed_camera_grant_never_calls_model(self):
        for change in [
            lambda x:x.update(confirm=1), lambda x:x.update(kind='file:///untrusted'),
            lambda x:x.update(source='raw'),lambda x:x.update(speed=1.4),
            lambda x:x.update(relative=dict(mean=2,peak=1)),lambda x:x.update(relative=2),
            lambda x:x.update(relative=dict(mean=1,peak=2),diameter=45,speed=.6,peak=.8),
            lambda x:x.update(kind='press',source='plate'),
            lambda x:x.update(userId=2),lambda x:x.update(flags=['path']),
            lambda x:x['frames'].pop(),lambda x:x['frames'][0].update(width=2000),
            lambda x:x['frames'][0].update(rgb='broken'),lambda x:x['frames'][0].update(time=.8),
            lambda x:x['frames'][1].update(url='file:raw'),lambda x:x['frames'][1]['angles'].update(hip=True),
            lambda x:x['frames'][1]['angles'].update(knee=181),
            lambda x:x['frames'][2]['angles'].update(knee=float('nan')),
        ]:
            value=offer()
            change(value)
            with patch.object(vision,'infer') as infer:
                self.assertIn('error', vision.review(value,lambda *_:True,lambda:True))
                infer.assert_not_called()

    def test_new_consent_each_time_and_no_request_after_cancel(self):
        with patch.object(vision,'infer',return_value=json.dumps(advice(),ensure_ascii=False)) as infer:
            self.assertIn('error',vision.review(offer(),lambda *_:False,lambda:True))
            self.assertIn('error',vision.review(offer(),lambda *_:True,lambda:False))
            infer.assert_not_called()
            seen=[]
            def agree(frames,summary):
                seen.append((frames,summary))
                return True
            actual=vision.review(offer(),agree,lambda:True)
            self.assertEqual(actual['report'],advice())
            self.assertEqual(infer.call_args[0][:2],seen[0])
            self.assertIn('error',vision.review(offer(),lambda *_:False,lambda:True))
            self.assertEqual(infer.call_count,1)

    def test_missing_capture_advice_and_unsupported_output_do_not_pass(self):
        for change in [
            lambda a:a.pop('camera'),lambda a:a['camera'].pop('level'),
            lambda a:a['camera'].update(framing=''),lambda a:a['camera']['problems'][0].update(stage=5),
            lambda a:a.update(extra='link'),lambda a:a['frames'][1].update(stage=1),
            lambda a:a['frames'][2].update(cue='https://example.invalid/secret'),
            lambda a:a.update(summary='你必须用 125kg 进行深蹲。'),
            lambda a:a.update(summary='测到膝角 118°'),
            lambda a:a.update(summary='<img src=x onerror=alert(1)>'),
        ]:
            reply=advice()
            change(reply)
            with self.assertRaises(ValueError):
                vision.parse(json.dumps(reply,ensure_ascii=False))

    def test_single_turn_schema_includes_camera_rubric_and_four_images(self):
        frames,summary=vision.prepare(offer())
        messages=[]
        class Wire:
            def send(self,method,params):
                messages.append((method,params))
                return {}
        @contextmanager
        def channel(*args):yield Wire()
        with patch.object(vision.host,'_channel',channel), patch.object(vision.host,'_start',return_value='isolated') as setup, \
                patch.object(vision.host,'_answer',return_value='reply'):
            self.assertEqual(vision.infer(frames,summary,lambda:True),'reply')
        self.assertEqual(len(messages),1)
        self.assertEqual(messages[0][0],'turn/start')
        self.assertIn('机位',setup.call_args.kwargs['motion_instructions'])
        data=messages[0][1]
        self.assertEqual(data['threadId'],'isolated')
        self.assertEqual([x['type'] for x in data['input']],['text','image','image','image','image'])
        self.assertIn('camera',data['outputSchema']['required'])
        self.assertEqual(data['input'][0]['text'],summary)
        self.assertTrue(all(x['url'].startswith('data:image/png;base64,') for x in data['input'][1:]))

    def test_cancellation_and_failure_do_not_disclose_raw_error_or_result(self):
        active=[True]
        def respond(*_):
            active[0]=False
            return json.dumps(advice(),ensure_ascii=False)
        with patch.object(vision,'infer',side_effect=respond):
            self.assertNotIn('report',vision.review(offer(),lambda *_:True,lambda:active[0]))
        with patch.object(vision,'infer',side_effect=RuntimeError('private-video')):
            response=vision.review(offer(),lambda *_:True,lambda:True)
            self.assertIn('error',response)
            self.assertNotIn('private-video',str(response))
