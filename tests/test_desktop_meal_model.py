"""Offline contract checks for the Windows meal host.

Every picture, account reply, path and subprocess in this suite is synthetic.
No model, credential store, personal journal or network connection is used.
"""
import base64
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zlib

from backend import desktop_meal_model as host


MARKER = "synthetic-private-boundary"
THREAD, TURN = "local-contract", "test-analysis"
RGB = bytes((12, 89, 231)) * (16 * 17)
PLATE = dict(confirm=True, width=16, height=17,
             rgb=base64.b64encode(RGB).decode("ascii"), netGrams=225.75)
OUTPUT = json.dumps({"dishes": [
    dict(name="米饭", grams=100, per100=dict(kcal=150, protein=5, carbs=28, fat=2)),
    dict(name="合成样例菜", grams=50, per100=dict(kcal=112, protein=14, carbs=5, fat=4))
]}, ensure_ascii=False)


def item(text=OUTPUT, *, tid=THREAD, turn=TURN, kind="agentMessage", phase="final_answer"):
    return dict(method="item/completed", params=dict(threadId=tid, turnId=turn,
                item=dict(type=kind, phase=phase, text=text)))


def completed(**kwargs):
    return dict(method="turn/completed", params=dict(threadId=THREAD,
                turn={"id": TURN, "status": "completed", **kwargs}))


class SimulatedHost:
    """A fixed stdio peer, recording only these test inputs in memory."""

    def __init__(self):
        self.calls = {}
        self.events = [item(), completed()]
        self.responses = {
            "initialize": {}, "initialized": None,
            "account/read": {"account": {"type": "chatgpt", "email": MARKER}},
            "modelProvider/list": dict(defaultProviderId="openai", data=[dict(id="openai")]),
            "account/rateLimits/read": dict(ordinaryUsageAllowed=True, rateLimits={
                "primary": {"usedPercent": 5}, "secondary": {"usedPercent": 4}}),
            "thread/start": dict(thread=dict(id=THREAD, ephemeral=True), isolatedDynamicTools=True,
                                 modelProvider="openai", approvalPolicy="never", instructionSources=[],
                                 sandbox=dict(type="readOnly", networkAccess=False)),
            "turn/start": dict(turn=dict(id=TURN))
        }

    @contextmanager
    def open(self, folder, active):
        self.folder = Path(folder)
        self.active = active
        yield self

    def send(self, method, params, *, notify=False):
        if not self.active():
            raise host.Unavailable(host._STOP)
        self.calls[method] = params
        return self.responses[method]

    def next(self):
        if not self.events:
            raise host.Unavailable(host._UNAVAILABLE)
        return self.events.pop(0)


class DesktopMealModel(unittest.TestCase):
    def setUp(self):
        cache = Path(__file__).resolve().parents[1] / ".cache" / "test-tmp"
        cache.mkdir(parents=True, exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=cache)))
        self.process = self.enterContext(patch.object(host.subprocess, "Popen",
                                                     side_effect=AssertionError("No real subprocess")))
        self.packages = self.enterContext(patch.object(host, "_installed_paths", return_value=[]))
        self.which = self.enterContext(patch.object(host.shutil, "which", return_value=None))
        self.system = SimpleNamespace(name="nt", path=os.path, environ={
            "ProgramFiles": str(self.root / "programs"), "SYSTEMROOT": str(self.root / "system"),
            "PATH": MARKER, "OPENAI_API_KEY": MARKER, "HTTP_PROXY": MARKER,
            "OPENAI_BASE_URL": MARKER, "LOG_TARGET": MARKER, "EXTRA": MARKER})
        self.enterContext(patch.object(host, "os", self.system))

    def analyze(self, peer, *, data=None, allowed=lambda *_: True, active=lambda: True):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out), patch.object(host, "_channel", peer.open):
            result = host.recognize(data if data is not None else PLATE, self.root, allowed, active)
        self.process.assert_not_called()
        self.assertFalse(out.getvalue())
        self.assertFalse(any(token in str(result) for token in
                             (MARKER, str(self.root), "Traceback", "base64", PLATE["rgb"])))
        if hasattr(peer, "folder"):
            self.assertEqual(peer.folder.parent, self.root)
            self.assertFalse(peer.folder.exists())
        return result

    def package(self, version, *, family="2p2nqsd0c76g0", arch="x64", folder="WindowsApps"):
        package = f"OpenAI.Codex_{version}_{arch}__{family}"
        exe = self.root / "programs" / folder / package / "app" / "resources" / "codex.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        return exe

    def test_choose_latest_installed_package_without_relying_on_path(self):
        older = self.package("1.9.0.0")
        newer = self.package("1.10.0.0", arch="arm64")
        self.packages.return_value = [older, newer, self.package("2.0.0.0", family="synthetic")]
        self.which.return_value = str(self.package("3.0.0.0", folder="outside"))
        self.assertEqual(host._client(), newer)
        self.packages.side_effect = OSError(MARKER)
        with self.assertRaises(host.Unavailable):
            host._client()
        self.which.return_value = str(older)
        self.assertEqual(host._client(), older)
        self.system.name = "posix"
        with self.assertRaises(host.Unavailable):
            host._client()

    def test_only_rgb_is_reencoded_as_three_metadata_free_png_chunks(self):
        png, grams = host._pixels(PLATE)
        self.assertEqual(grams, PLATE["netGrams"])
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        chunks, offset = [], 8
        while offset < len(png):
            length, tag = struct.unpack_from(">I4s", png, offset)
            payload = png[offset + 8:offset + 8 + length]
            checksum, = struct.unpack_from(">I", png, offset + 8 + length)
            self.assertEqual(checksum, zlib.crc32(tag + payload))
            chunks.append((tag, payload))
            offset += length + 12
        self.assertEqual(offset, len(png))
        self.assertEqual([tag for tag, _ in chunks], [b"IHDR", b"IDAT", b"IEND"])
        self.assertEqual(struct.unpack(">IIBBBBB", chunks[0][1]), (16, 17, 8, 2, 0, 0, 0))
        self.assertEqual(zlib.decompress(chunks[1][1]), b"".join(b"\x00" + RGB[i:i+48]
                                                                  for i in range(0, len(RGB), 48)))

    def test_reject_unconfirmed_pixels_excess_fields_and_invalid_weight_before_asking(self):
        for change in [dict(confirm=1), dict(confirm=False), dict(filename=MARKER),
                       dict(path=MARKER), dict(width=15), dict(height=761), dict(width=True),
                       dict(rgb=MARKER), dict(rgb="!" * len(PLATE["rgb"])), dict(rgb=PLATE["rgb"][:-1]+"="),
                       dict(netGrams="100"), dict(netGrams=.01), dict(netGrams=12.345),
                       dict(netGrams=float("nan")), dict(netGrams=10001), dict(netGrams=True)]:
            peer, prompt = SimulatedHost(), Mock(return_value=True)
            with self.subTest(fields=list(change)):
                result = self.analyze(peer, data=dict(PLATE, **change), allowed=prompt)
                self.assertEqual(set(result), {"error"})
                prompt.assert_not_called()
                self.assertFalse(peer.calls)

    def test_cancellation_before_prompt_after_prompt_and_busy_guard(self):
        for active, permission, prompts in [(lambda: False, True, 0), (lambda: True, False, 1),
                                             (iter((True, False)).__next__, True, 1)]:
            peer, prompt = SimulatedHost(), Mock(return_value=permission)
            self.assertEqual(self.analyze(peer, active=active, allowed=prompt), {"error": host._STOP})
            self.assertEqual(prompt.call_count, prompts)
            self.assertFalse(peer.calls)
        with host._BUSY:
            prompt = Mock(return_value=True)
            self.assertEqual(self.analyze(SimulatedHost(), allowed=prompt), {"error": host._IN_USE})
            prompt.assert_not_called()
        self.assertIn("totals", self.analyze(SimulatedHost()))

    def test_cancel_after_last_event_or_while_waiting_discards_reply(self):
        peer = SimulatedHost()
        # An editor may close while the model process is shutting down.
        result = self.analyze(peer, active=lambda: bool(peer.events))
        self.assertIn("turn/start", peer.calls)
        self.assertEqual(result, {"error": host._STOP})
        active = iter((True, False))
        proc = Mock(stdin=BytesIO(), stdout=BytesIO(b'{"id":1,"result":{}}\n'))
        pipe = host._Channel(proc, active.__next__, 3)
        pipe.reader.join(1)
        with self.assertRaises(host.Unavailable) as caught:
            pipe.next()
        self.assertEqual(str(caught.exception), host._STOP)

    def test_login_provider_and_usage_checked_before_sending_pixels(self):
        for method, response, public in [
            ("account/read", {}, host._LOGIN),
            ("account/read", {"account": {"type": "apiKey"}}, host._LOGIN),
            ("modelProvider/list", dict(defaultProviderId="external", data=[]), host._UNAVAILABLE),
            ("modelProvider/list", dict(defaultProviderId="openai", data=[
                dict(id="openai", baseUrl="https://invalid.example")]), host._UNAVAILABLE),
            ("modelProvider/list", dict(defaultProviderId="openai", data=[dict(id="openai")]*2), host._UNAVAILABLE),
            ("account/rateLimits/read", {}, host._LIMIT),
            ("account/rateLimits/read", dict(ordinaryUsageAllowed=True), host._LIMIT),
            ("account/rateLimits/read", dict(ordinaryUsageAllowed=True, rateLimits={}), host._LIMIT),
            ("account/rateLimits/read", dict(ordinaryUsageAllowed=1), host._LIMIT),
            ("account/rateLimits/read", dict(ordinaryUsageAllowed=False), host._LIMIT),
            *[("account/rateLimits/read", dict(ordinaryUsageAllowed=True, rateLimits=limits), host._LIMIT)
              for limits in [dict(primary=dict(usedPercent=100)), dict(secondary=dict(usedPercent=100)),
                             dict(primary={}), dict(primary=None,secondary=None),
                             *[dict(primary=dict(usedPercent=p),secondary=dict(usedPercent=3))
                               for p in (False,-1,None,"10",float("nan"),float("inf"))],
                             dict(spendControlReached=True), dict(rateLimitReachedType=MARKER)]]]:
            with self.subTest(method=method):
                peer = SimulatedHost()
                peer.responses[method] = response
                self.assertEqual(self.analyze(peer), {"error": public})
                self.assertNotIn("thread/start", peer.calls)
                self.assertNotIn("turn/start", peer.calls)

    def test_missing_isolation_or_wrong_provider_stops_before_image(self):
        for bad in [dict(isolatedDynamicTools=False), dict(thread=dict(ephemeral=False, id=THREAD)),
                    dict(thread=dict(ephemeral=True)), dict(modelProvider="external"),
                    dict(instructionSources=[MARKER]), dict(approvalPolicy="on-request"),
                    dict(sandbox=dict(type="readOnly", networkAccess=True)),
                    dict(sandbox=dict(type="workspaceWrite", networkAccess=False))]:
            with self.subTest(fields=list(bad)):
                peer = SimulatedHost()
                peer.responses["thread/start"].update(bad)
                self.assertEqual(self.analyze(peer), {"error": host._UNAVAILABLE})
                self.assertNotIn("turn/start", peer.calls)

    def test_only_confirmed_render_is_sent_and_structured_totals_return(self):
        peer, confirm = SimulatedHost(), Mock(return_value=True)
        peer.events[:0] = [item(MARKER, tid="another"), item(MARKER, turn="another"),
                           item(MARKER, phase="commentary"), item(MARKER, kind="reasoning")]
        result = self.analyze(peer, allowed=confirm)
        png, mass = host._pixels(PLATE)
        confirm.assert_called_once_with(png, mass)
        self.assertEqual(list(peer.calls), ["initialize", "initialized", "account/read",
                                           "modelProvider/list", "account/rateLimits/read",
                                           "thread/start", "turn/start"])
        self.assertIs(peer.calls["account/read"]["refreshToken"], False)
        setup = peer.calls["thread/start"]
        self.assertEqual(Path(setup["cwd"]), peer.folder)
        self.assertEqual(setup["sandbox"], "read-only")
        self.assertEqual(setup["approvalPolicy"], "never")
        self.assertEqual(setup["modelProvider"], "openai")
        for k in ("ephemeral", "isolatedDynamicTools"):
            self.assertIs(setup[k], True)
        for k in ("allowProviderModelFallback", "useSearchMcp"):
            self.assertIs(setup[k], False)
        self.assertEqual(setup["environments"], [])
        self.assertEqual(setup["dynamicTools"], [])
        turn = peer.calls["turn/start"]
        self.assertEqual(turn["environments"], [])
        self.assertEqual(turn["threadId"], THREAD)
        self.assertEqual(turn["outputSchema"]["additionalProperties"], False)
        prompt, picture = turn["input"]
        self.assertFalse(MARKER in str(peer.calls))
        self.assertIn("225.75", prompt["text"])
        self.assertEqual(picture, dict(type="image", url="data:image/png;base64,"+
                                      base64.b64encode(png).decode("ascii")))
        self.assertEqual(set(result), {"dishes", "totals", "mode", "totalGrams", "netGrams"})
        self.assertEqual([row["grams"] for row in result["dishes"]], [150.5, 75.25])
        self.assertEqual([row["source"] for row in result["dishes"]], ["library", "model"])
        self.assertEqual(result["totalGrams"], result["netGrams"])
        self.assertEqual(result["totals"]["kcal"], 258.86)

    def test_incomplete_cancelled_ambiguous_or_unrelated_result_cannot_fill_a_meal(self):
        invalid = [
            [completed()], [item(), completed(status="interrupted")], [item(), completed(error=MARKER)],
            [item(tid="other"), completed()], [item(turn="other"), completed()],
            [item(phase="commentary"), completed()], [item(kind="commandExecution"), item(), completed()],
            [item(MARKER), completed()], [item('{"dishes":[]}'), completed()],
            [item('{"dishes":[{"name":"米饭","grams":100}]}'), completed()],
            [item(" " * 16001 + OUTPUT), completed()],
            [item(OUTPUT.replace("米饭", MARKER)), completed()],
            [item(OUTPUT.replace('"grams": 100', '"grams": NaN')), completed()],
            [item(), item(), completed()], [item(None), item(), completed()],
            [item('{"dishes":[],' + OUTPUT[1:]), completed()],
            [item(OUTPUT.replace('"grams": 100', '"grams":0,"grams":100')), completed()],
            [item(OUTPUT.replace('"fat": 4', '"fat":0,"fat":4')), completed()],
        ]
        for events in invalid:
            peer = SimulatedHost()
            peer.events = events
            self.assertEqual(set(self.analyze(peer)), {"error"})

    def test_unweighed_meal_does_not_invent_a_user_weight(self):
        peer = SimulatedHost()
        result = self.analyze(peer, data=dict(PLATE, netGrams=None))
        self.assertIsNone(result["netGrams"])
        self.assertEqual(result["totalGrams"], 150)
        self.assertIn("未称重", peer.calls["turn/start"]["input"][0]["text"])

    def test_stdin_stdio_configuration_cleanup_and_private_failure(self):
        self.packages.return_value = [self.package("1.2.3.4")]
        proc = Mock(stdin=BytesIO(), stdout=BytesIO(b'{"id":1,"result":{}}\n'))
        self.process.side_effect = None
        self.process.return_value = proc
        directory = str(self.root)
        with patch.object(host.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            with host._channel(directory, lambda: True) as pipe:
                self.assertEqual(pipe.send("initialize", {}), {})
        self.process.assert_called_once()
        args = self.process.call_args.args[0]
        opts = self.process.call_args.kwargs
        self.assertEqual(args[args.index("--forced-login-method")+1], "chatgpt")
        self.assertIn("--stdio", args)
        self.assertEqual(args[args.index("--log-dir")+1], directory)
        self.assertTrue({"plugins", "hooks", "shell_tool", "apps", "view_image",
                         "remote_plugin"} <= {args[i+1] for i, a in enumerate(args) if a == "--disable"})
        self.assertTrue({'web_search="disabled"', 'mcp_servers={}', 'model_provider="openai"',
                         'analytics.enabled=false', 'history.persistence="none"', 'notify=[]'} <= set(args))
        self.assertFalse(opts.get("shell", False))
        self.assertEqual(opts["stderr"], host.subprocess.DEVNULL)
        self.assertEqual(opts["cwd"], directory)
        self.assertTrue(opts["close_fds"])
        self.assertFalse({"USERNAME","USERDOMAIN","OPENAI_API_KEY","OPENAI_BASE_URL"} & opts["env"].keys())
        for name in ("TEMP", "TMP", "TMPDIR"):
            self.assertEqual(opts["env"][name], directory)
        self.assertEqual(opts["env"]["RUST_LOG"], "off")
        self.assertFalse(any(k in str((args, opts["env"])) for k in (MARKER, PLATE["rgb"], "base64")))
        self.assertTrue(proc.stdin.closed and proc.stdout.closed)
        proc.wait.assert_called_once()
        self.process.reset_mock()
        peer = SimulatedHost()
        peer.send = Mock(side_effect=RuntimeError(MARKER))
        self.assertEqual(self.analyze(peer), {"error": host._UNAVAILABLE})

    def test_stdio_refuses_calls_reroutes_wrong_response_id_and_deadline(self):
        for message in [{"id": 1, "method": "approval", "params": {"reason": MARKER}},
                        {"id": 2, "result": {}}, {"id": 1, "error": {"message": MARKER}},
                        {"method": "model/rerouted"}, {"method": "error"}]:
            pipe = host._Channel(Mock(stdin=BytesIO(), stdout=BytesIO(json.dumps(message).encode())),
                                 lambda: True, 3)
            pipe.reader.join(1)
            with self.assertRaises(host.Unavailable) as caught:
                pipe.send("initialize", {})
            self.assertEqual(str(caught.exception), host._UNAVAILABLE)
        for timeout, active, error in [(0, True, host._TIMEOUT), (10, False, host._STOP)]:
            pipe = host._Channel(Mock(stdin=BytesIO(), stdout=BytesIO()), lambda: active, timeout)
            pipe.reader.join(1)
            with self.assertRaises(host.Unavailable) as caught:
                pipe.send("turn/start", {})
            self.assertEqual(str(caught.exception), error)
            self.assertFalse(pipe.process.stdin.getvalue())

    def test_entire_stdio_roundtrip_isolated_with_a_synthetic_process(self):
        self.packages.return_value = [self.package("1.2.3.4")]
        peer = SimulatedHost()
        replies = [value for value in peer.responses.values() if value is not None]
        events = [dict(id=i, result=r) for i, r in enumerate(replies, 1)] + peer.events
        stdout = BytesIO(b"".join(json.dumps(e).encode() + b"\n" for e in events))
        calls = []
        proc = Mock(stdin=Mock(), stdout=stdout)
        proc.stdin.write.side_effect = lambda line: calls.append(json.loads(line))
        self.process.side_effect = None
        self.process.return_value = proc
        with patch.object(host.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            result = host.recognize(PLATE, self.root, lambda *_: True, lambda: True)
        self.assertEqual(result["totalGrams"], PLATE["netGrams"])
        self.assertEqual([c["method"] for c in calls], list(peer.responses))
        self.assertEqual([c["id"] for c in calls if "id" in c], list(range(1, len(replies)+1)))
        self.assertFalse("id" in calls[1])
        self.assertFalse(MARKER in str(calls) or MARKER in str(result))
        self.assertFalse("data:image/" in str(calls[:-1]))
        self.assertEqual(str(calls[-1]).count("data:image/"), 1)
        self.assertEqual(len(list(self.root.glob("meal-*"))), 0)
        proc.stdin.close.assert_called_once()
        self.assertTrue(stdout.closed)

    def test_unresponsive_fake_process_is_terminated_without_leaking_its_error(self):
        self.packages.return_value = [self.package("1.2.3.4")]
        proc = Mock(stdin=BytesIO(), stdout=BytesIO())
        proc.wait.side_effect = [host.subprocess.TimeoutExpired(MARKER, 2), None]
        self.process.side_effect = None
        self.process.return_value = proc
        with patch.object(host.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            result = host.recognize(PLATE, self.root, lambda *_: True, lambda: True)
        self.assertEqual(result, {"error": host._UNAVAILABLE})
        proc.terminate.assert_called_once()
        self.assertTrue(proc.stdin.closed and proc.stdout.closed)
        self.assertFalse(list(self.root.glob("meal-*")))
