"""Browser relay for the signed-in private diary, on the existing loopback server.

The user copies a short-lived grant invitation, not a ChatGPT session. The Site
tab authenticates *each* request to the Site. Nothing here accepts a Site cookie
or gives a web page a general desktop command, SQL or file interface.
"""
from concurrent.futures import Future, TimeoutError
from contextlib import closing
from hmac import compare_digest
from ipaddress import ip_address
from secrets import token_hex
from threading import Event
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from backend import diary_auto as auto, diary_sync as sync
from server import Problem, forwarded_request

ROUTE = "/api/desktop/diary-browser"
LINK_LIFETIME = 600
WAIT = 14
HEARTBEAT_LIMIT = 50


class BrowserRelay:
    """Only a live, explicitly selected private Site may reach this one route."""

    def __init__(self):
        self.current = None

    def serve(self, handler):
        h = handler.headers
        origin = h.get("Origin", "")
        tab = self.current
        try:
            if (not tab or tab.closed or handler.path != ROUTE or
                    handler.command not in ("POST", "OPTIONS") or
                    not ip_address(handler.client_address[0]).is_loopback or
                    forwarded_request(h) or h.get_all("Host") != [f"127.0.0.1:{handler.server.server_port}"] or
                    h.get_all("Origin") != [tab.origin] or h.get("Transfer-Encoding") or
                    not sync.ORIGIN.fullmatch(origin)):
                raise Problem(403, "请从步时生成新的登录链接。")
            headers = {"Access-Control-Allow-Origin": origin, "Vary": "Origin"}
            if handler.command == "OPTIONS":
                names = {x.strip().lower() for x in h.get("Access-Control-Request-Headers", "").split(",")}
                if h.get("Access-Control-Request-Method") != "POST" or names != {"content-type", "x-bytime"}:
                    raise Problem(403, "不支持此请求。")
                headers.update({"Access-Control-Allow-Methods":"POST",
                                "Access-Control-Allow-Headers":"Content-Type, X-ByTime"})
                if h.get("Access-Control-Request-Private-Network") == "true":
                    headers["Access-Control-Allow-Private-Network"] = "true"
                handler.bytes_out(204, b"", "text/plain", headers)
                return
            if (h.get_all("X-ByTime") != ["browser-1"] or h.get("Cookie") or h.get("Authorization") or
                    len(h.get_all("Content-Length", [])) != 1 or h.get("Sec-Fetch-Mode") not in (None,"cors")):
                raise Problem(403, "请在原浏览器中重试。")
            message = handler.data(4_000_000)
            result = tab.exchange(message)
            handler.json_out(200, result, headers)
        except Problem as exc:
            handler.json_out(exc.status, {"code":"denied"})
        except (ConnectionError, OSError):
            pass
        except Exception:
            # Do not write any URLs, invitations or browser responses to the log.
            handler.json_out(400, {"code":"invalid"})


class BrowserTab:
    """One owner on the UI thread. Only HTTP workers wait for long polls."""

    def __init__(self, owner, origin, *, invite):
        self.owner = owner
        self.origin = origin
        self.closed = self.ready = False
        self.pending = self.packet = self.last_reply = None
        self.wake = Event()
        self.last_seen = 0
        self.ticket = token_hex(32) if invite else ""
        self.until = monotonic() + LINK_LIFETIME if invite else 0
        self.binding = None if invite else owner.browser_binding
        self.pairing = invite
        self.awaiting = False
        self.polling = False
        self.last_identity = None

    @property
    def url(self):
        if not self.ticket or monotonic() >= self.until or self.closed:
            raise ValueError("此链接已失效，请重新生成。")
        # A fragment stays out of request paths, referrers, and Site logs.
        return self.origin+"/sync/browser#"+str(urlsplit(self.owner.url).port)+"."+self.ticket

    def show(self):
        import webbrowser
        try:
            if webbrowser.open_new_tab(self.url):
                return
        except (OSError, webbrowser.Error):
            pass
        raise ValueError("未能打开浏览器，请点「复制登录链接」。")

    def hide(self):
        self.pairing = False
        self.awaiting = False
        self.until = 0

    def close(self):
        self.closed = True
        self.ticket = ""
        self.wake.set()
        if self.pending and self.pending[1] and not self.pending[1].done():
            self.pending[1].set_exception(auto.LinkError("cancel"))
        self.packet = self.pending = None

    def post(self, kind, value, future=None):
        if self.closed or not self.ready or self.pending:
            raise auto.LinkError("offline")
        if kind != "request" or value.get("action") not in ("index", "download", "upload", "forget"):
            raise auto.LinkError("invalid")
        ident = uuid4().hex
        self.pending = (ident, future)
        self.packet = {"id":ident, "request":value}
        self.wake.set()

    def on_ui(self, callback):
        result = Future()
        def invoke():
            if not result.set_running_or_notify_cancel():
                return
            try:
                if self.closed or self.owner.link is not self or not self.owner.personal or not self.owner.local():
                    result.set_result({"code":"closed"})
                else:
                    result.set_result(callback())
            except (auto.LinkError, ValueError) as exc:
                code = str(exc) if isinstance(exc, auto.LinkError) else "invalid"
                self.owner.fail(code)
                result.set_result({"code":code})
            except Exception:
                self.owner.fail("unavailable")
                result.set_result({"code":"unavailable"})
        if self.closed or self.owner.closed:
            return {"code":"closed"}
        self.owner.dispatch(invoke)
        try:
            return result.result(timeout=5)
        except TimeoutError:
            result.cancel()
            return {"code":"retry"}

    def exchange(self, message):
        response = self.on_ui(lambda: self.accept(message))
        if response is not None:
            return response
        # A pending response remains queued until its matching receipt. A lost
        # HTTP reply can never advance the local outbox or authorize a new tab.
        self.wake.wait(WAIT)
        return self.on_ui(self.take)

    def _withdraw(self, error):
        """Drop the packet before waking the worker. Keep the tab connected."""
        future = self.pending[1]
        self.packet = self.pending = None
        self.wake.clear()
        if future and not future.done():
            future.set_exception(error)
        return {"code":"idle"}

    def missed_heartbeat(self, now):
        return self.ready and self.last_seen != 0 and now-self.last_seen > HEARTBEAT_LIMIT

    def _heartbeat(self, now):
        # A tab can wake before the desktop's timer. Test the old timestamp
        # before touching it, including when a suspended long poll returns.
        if self.missed_heartbeat(now) and self.owner.grant:
            self.owner.browser_gap(self)
            if self.pending:
                self._withdraw(auto.LinkError("offline"))
            self.last_reply = None
        self.last_seen = now

    def take(self):
        self.polling = False
        self._heartbeat(monotonic())
        if self.packet:
            # A manual disconnect may have happened while a request was queued.
            request = self.packet["request"]
            if request["action"] != "forget":
                with closing(self.owner.store.connect()) as db:
                    db.execute("PRAGMA busy_timeout=75")
                    auto.require_current(db, self.owner.grant)
                    args = request.get("args", {})
                    if auto.pending_policy(db) and request["action"] != "index" and args.get("operation") != "policy":
                        return self._withdraw(auto.LinkError("editing"))
                    if self.owner.editing and request["action"]=="upload" and not args.get("operation")=="policy":
                        return self._withdraw(auto.LinkError("editing"))
                    if auto.browser_binding(db, self.owner.grant) != self.binding:
                        raise auto.LinkError("browser")
                    # post() only queues the packet. The record could have
                    # changed or been deleted before this poll or a retry.
                    try:
                        sync.before_handoff(self.owner.store, db, self.owner.grant, request)
                    except (ValueError,auto.LinkError) as exc:
                        return self._withdraw(exc)
            return {"code":"request", "desktop":self.binding[1], **self.packet}
        return {"code":"idle"}

    def accept(self, msg):
        kind, key = msg.get("kind"), msg.get("tab")
        now = monotonic()
        if not isinstance(key, str) or not sync.DIGEST.fullmatch(key):
            return {"code":"denied"}
        # A lost first HTTP reply may be retried by that exact same browser
        # instance. Another tab cannot use the consumed ticket.
        if kind == "claim" and self.awaiting and compare_digest(sync.digest(key), self.binding[0]):
            kind = "resume"
        if kind == "claim":
            t = msg.get("ticket")
            if (not self.ticket or now >= self.until or not isinstance(t, str) or
                    not sync.DIGEST.fullmatch(t) or not compare_digest(t, self.ticket)):
                return {"code":"expired"}
            config = self.owner.proposal or self.owner.grant
            auto.validate_access(config, msg.get("identity"), identity=True)
            self.ticket = ""
            self.binding = (sync.digest(key), token_hex(32))
            self.last_identity = msg["identity"]["account"]
            self.awaiting = True
        if not self.binding or not compare_digest(sync.digest(key), self.binding[0]):
            return {"code":"denied"}
        self._heartbeat(now)
        if self.pairing and now >= self.until:
            self.owner.fail("expired")
            return {"code":"expired"}
        if kind == "probe":
            return {"code":"available"}
        if kind == "cancel":
            if self.pairing and self.owner.grant:
                self.owner.terminate()
                self.owner.next=0
            else:
                self.owner.fail("cancel" if self.pairing else "browser")
            return {"code":"closed"}
        if self.awaiting:
            config = self.owner.proposal or self.owner.grant
            if kind in ("claim", "resume"):
                auto.validate_access({**config,"account":self.last_identity}, msg.get("identity"), identity=True)
                return {"code":"propose", "desktop":self.binding[1], "existing":bool(self.owner.grant and not self.owner.proposal),
                        "device":config["device"], "first":config["first"], "scopes":config["scopes"],
                        **({"pendingPolicy":self.owner.policy} if getattr(self.owner,"policy",None) and not self.owner.proposal else {})}
            if kind != "approve":
                return {"code":"denied"}
            approved = msg.get("result")
            expected={**config, "account":self.last_identity}
            try:
                auto.validate_access(expected, approved)
            except auto.LinkError as error:
                # A dropped reply can leave this tab one range ahead. Accept
                # only the exact pending request, then probe before any rows.
                if str(error)!="scope" or self.owner.proposal or not self.owner.policy:
                    raise
                with closing(self.owner.store.connect()) as db:
                    auto.require_current(db,config)
                    pending=auto.pending_policy(db)
                    if not pending or pending!=self.owner.policy:
                        raise
                    auto.validate_access({**expected,**pending},approved)
            self.ready = True
            if self.owner.proposal:
                self.owner.proposal["account"] = self.last_identity
                self.owner.authorized(approved)
            else:
                with auto.transaction(self.owner.store) as db:
                    auto.bind_browser(db, config, self.binding)
                self.owner.browser_binding = self.binding
                self.owner.connected(approved)
            return {"code":"connected", "desktop":self.binding[1]}
        if kind in ("resume","approve"):
            config = self.owner.grant
            if not config:
                return {"code":"closed"}
            identity = msg.get("identity") if kind == "resume" else msg.get("result")
            auto.validate_access(config, identity, identity=True)
            if not self.ready:
                self.ready = True
                self.owner.connected(identity)
            return {"code":"connected", "desktop":self.binding[1]}
        if not self.ready:
            return {"code":"resume"}
        if kind == "reply":
            ident = msg.get("id")
            if self.last_reply and self.last_reply == ident:
                return {"code":"ok"}
            if not self.pending or self.pending[0] != ident:
                return {"code":"stale"}
            _, future = self.pending
            self.last_reply = ident
            self.packet = self.pending = None
            reason = msg.get("error")
            if reason:
                if reason not in ("offline","login","invalid","unavailable","account","scope","revoked"):
                    reason = "invalid"
                future.set_exception(auto.LinkError(reason))
            else:
                future.set_result(msg.get("value"))
            return {"code":"ok"}
        if kind == "poll":
            if self.polling:
                return {"code":"retry"}
            if self.packet:
                return self.take()
            self.wake.clear()
            self.polling = True
            return None
        return {"code":"denied"}
