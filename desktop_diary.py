"""Opt-in Windows journal sync. All WebView calls stay on the main STA."""
from concurrent.futures import Future, TimeoutError
from datetime import date, datetime, timezone
from contextlib import closing
import json
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from backend import diary_auto as auto, diary_sync as sync
from backend.lift_decode import Clip
from desktop_browser import BrowserTab

PAGE = "/sync/desktop"
POLL = 90
SETTLE = 2
ERRORS = {
    "login":"登录已过期，请重新登录。",
    "account":"登录的账号与绑定账号不一致，已暂停同步。",
    "scope":"授权范围发生变化，已暂停同步。",
    "revoked":"已撤销这台电脑的授权。",
    "offline":"连接中断，恢复后自动重试。",
    "invalid":"有记录暂时无法交换，请核对同步详情。",
    "unavailable":"暂时无法连接私有日记，将自动重试。",
    "cancel":"已取消连接。",
    "manual":"请先处理手动同步的待确认批次。",
    "renew":"站点需要重新授权，旧范围已暂停。",
    "browser":"等待浏览器连接，改动已留在本机。",
    "expired":"登录链接已过期，请重新生成。",
}


def valid_navigation(url, origin):
    try:
        u = urlsplit(url)
        return (u.scheme=="https" and u.netloc and not u.username and not u.password and
                ("https://"+u.netloc==origin or u.netloc in (
                    "chatgpt.com","chat.openai.com","auth.openai.com","auth0.openai.com",
                    "accounts.google.com","appleid.apple.com","login.microsoftonline.com","login.live.com")
                 or u.netloc.endswith((".openai.com",".chatgpt.com"))))
    except ValueError:
        return False


def unpack_message(url, source, current, raw):
    """Both the sending document and the current top-level document must match."""
    if source != url or current != url or not isinstance(raw,str) or len(raw)>4_000_000:
        return None
    try:
        value=json.loads(raw)
        if isinstance(value,dict) and value.get("version")==auto.AUTO:
            return value
    except (ValueError,RecursionError):
        pass
    return None


class AccountWindow:
    """A dedicated WebView2 with no pywebview host, script injection or global API."""

    def __init__(self, owner, origin, interactive):
        self.owner, self.origin, self.url = owner, origin, origin+PAGE
        self.form = self.browser = None
        self.interactive = interactive
        self.ready = self.disposed = False
        self.pending = None

    def create(self):
        from System.Drawing import Color, Size
        from System.Windows import Forms
        from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2
        self.form = form = Forms.Form()
        form.Text = "步时 · 连接私有日记"
        form.Icon = self.owner.host.Icon
        form.StartPosition = Forms.FormStartPosition.CenterScreen
        form.ClientSize = Size(548,696)
        form.MinimumSize = Size(400,500)
        form.FormClosing += self.closing
        self.browser = view = WebView2()
        props = CoreWebView2CreationProperties()
        props.UserDataFolder = str(self.owner.profile)
        props.set_IsInPrivateModeEnabled(False)
        view.CreationProperties = props
        view.DefaultBackgroundColor = Color.FromArgb(255,11,18,19)
        view.Dock = Forms.DockStyle.Fill
        form.Controls.Add(view)
        view.CoreWebView2InitializationCompleted += self.initialized
        view.WebMessageReceived += self.receive
        view.NavigationStarting += self.start
        view.NavigationCompleted += self.complete
        if self.interactive:
            self.show()
        else:
            # Create the native handles without showing or activating a login window.
            _ = form.Handle, view.Handle
        view.EnsureCoreWebView2Async(None)

    def show(self):
        self.interactive = True
        self.form.Show()
        self.form.Activate()

    def hide(self):
        self.interactive=False
        self.form.Hide()

    def initialized(self,sender,args):
        if self.disposed:
            return
        if not args.IsSuccess:
            self.owner.fail("unavailable")
            return
        try:
            core=sender.CoreWebView2
            options=core.Settings
            options.AreHostObjectsAllowed=False
            options.IsWebMessageEnabled=True
            options.AreDevToolsEnabled=False
            options.AreDefaultContextMenusEnabled=False
            options.AreDefaultScriptDialogsEnabled=False
            options.IsStatusBarEnabled=False
            core.NewWindowRequested += self.popup
            core.DownloadStarting += self.cancel_download
            core.ProcessFailed += self.process_failed
            core.Navigate(self.url)
        except Exception:
            self.owner.fail("unavailable")

    def popup(self, sender, event):
        event.Handled=True
        if self.interactive and valid_navigation(str(event.Uri), self.origin):
            sender.Navigate(str(event.Uri))

    @staticmethod
    def cancel_download(sender,event):
        event.Cancel=True

    def process_failed(self,*_):
        if not self.disposed:
            self.owner.fail("offline")

    def start(self,sender,event):
        if self.disposed:
            return
        self.ready=False
        url=str(event.Uri)
        if not valid_navigation(url,self.origin) or not self.interactive and url!=self.url:
            event.Cancel=True
            self.owner.fail("login")
            return
        self.owner.deadline=monotonic()+(600 if self.interactive else 40)
        if self.interactive:
            self.form.Text="步时 · "+urlsplit(url).netloc

    def complete(self,sender,event):
        if self.disposed:
            return
        status=getattr(event,"HttpStatusCode",0)
        if status in (401,403):
            # The Site gateway serves a sign-in document on 401. WebView2 can
            # report IsSuccess=False even though its login page is interactive.
            # Keep that page open only in a user-initiated sign-in window.
            if not self.interactive:
                self.owner.fail("login")
            return
        if not event.IsSuccess or status>=500:
            self.owner.fail("offline")
        elif self.interactive and str(sender.Source).rstrip("/")==self.origin:
            sender.CoreWebView2.Navigate(self.url)

    def post(self, kind, value, future=None):
        if (not self.ready or self.disposed or self.pending or
                str(self.browser.Source)!=self.url or str(self.browser.CoreWebView2.Source)!=self.url):
            raise auto.LinkError("login")
        ident=uuid4().hex
        self.pending=(ident,kind,future)
        try:
            self.browser.CoreWebView2.PostWebMessageAsJson(sync.encode(dict(kind=kind,id=ident,value=value)))
        except Exception:
            self.pending=None
            raise auto.LinkError("offline") from None

    def receive(self,sender,event):
        if self.disposed or self.owner.link is not self:
            return
        msg=unpack_message(self.url,str(event.Source),str(sender.Source),str(event.WebMessageAsJson))
        if not msg:
            return
        kind,value=msg.get("kind"),msg.get("value")
        try:
            if kind=="ready" and not self.ready and not self.pending:
                self.ready=True
                self.owner.connected(value)
                return
            if not self.pending:
                if kind=="error" and not self.ready:
                    self.owner.fail(value if value in ("login","offline") else "unavailable")
                return
            ident,action,future=self.pending
            if ident!=msg.get("id"):
                return
            if kind=="error":
                self.pending=None
                code=value if isinstance(value,str) and value in ERRORS else "invalid"
                if future:
                    future.set_exception(auto.LinkError(code))
                else:
                    self.owner.fail(code)
            elif kind=="response" and action=="request" and future:
                self.pending=None
                future.set_result(value)
            elif action=="propose" and kind in ("authorized","cancel"):
                self.pending=None
                if kind=="authorized":
                    self.owner.authorized(value)
                else:
                    self.owner.fail("cancel")
        except auto.LinkError as error:
            self.owner.fail(str(error))
        except Exception:
            self.owner.fail("invalid")

    def closing(self,_,event):
        if self.disposed:
            return
        from System.Windows.Forms import CloseReason
        if event.CloseReason == CloseReason.UserClosing:
            event.Cancel=True
            self.owner.fail("cancel")

    def close(self):
        if self.disposed:
            return
        self.disposed=True
        if self.pending and self.pending[2] and not self.pending[2].done():
            self.pending[2].set_exception(auto.LinkError("cancel"))
        if self.form is not None:
            self.form.Hide()
            # Defer disposal until the current COM callback has returned.
            from System import Action
            if not self.owner.host.IsDisposed and not self.owner.closed:
                self.owner.host.BeginInvoke(Action(self.form.Dispose))
            else:
                self.form.Dispose()


class DesktopDiary:
    def __init__(self, store, cache, url, factory=AccountWindow, *, relay=None):
        self.relay=relay
        self.store, self.cache, self.url, self.factory=store,cache,url,factory
        self.host=self.timer=self.link=self.proposal=None
        self.pending_changes=False
        self.closed=self.personal=self.busy=False
        self._meal_lock = Lock()
        self._meal_requests = {}
        self._clip = Clip()
        self._lift_lock = Lock()
        self._lift_active = {}
        self.attempt=self.epoch=self.next=self.deadline=self.last_check=0
        # A cached green indicator is not evidence for a new chat request.
        self.passes_started=self.passes_checked=0
        self.last_visible=0
        self.checked_epoch=None
        self.checked_since=None
        self.report={}
        self.error=""
        self.choices={}
        self.rerun=False
        self.grant=None
        self.seen=0
        self.revision=None
        self.editing=False
        self.reload_grant()

    @property
    def profile(self):
        # A single, dedicated user data folder in the application's local cache.
        folder=(self.cache/"diary-webview").resolve()
        if folder.parent!=self.cache.resolve():
            raise ValueError("请检查本机日记缓存路径。")
        folder.mkdir(exist_ok=True,parents=True)
        return folder

    def attach(self,window):
        from System.Windows import Forms
        self.host=window.native
        self.host.FormClosing+=self.closing
        self.host.FormClosed+=self.close
        self.host.Activated+=self.focused
        self.timer=Forms.Timer()
        self.timer.Interval=600
        self.timer.Tick+=self.tick
        self.timer.Start()

    def reload_grant(self):
        with closing(self.store.connect()) as db:
            db.execute("PRAGMA busy_timeout=75")
            self.grant=auto.grant(db)
            self.browser_binding=auto.browser_binding(db,self.grant)
            self.policy=auto.pending_policy(db)
            self.flags=auto.features(db)
            self.pending_changes=bool(self.grant and db.execute(
                "SELECT 1 FROM diary_dirty WHERE user_id=2 UNION ALL "
                "SELECT 1 FROM diary_decision WHERE user_id=2 AND state='queued' LIMIT 1").fetchone())
            row=db.execute("SELECT checked,generation FROM diary_auto WHERE user_id=2").fetchone()
            self.seen=row["generation"] if row else 0
            self.checked=row["checked"] if row else None
            self.bound=db.execute("SELECT origin,account FROM diary_consent WHERE user_id=2").fetchone()

    def terminate(self):
        self.epoch+=1
        self._clip.close()
        self.deadline=0
        self.busy=self.rerun=False
        self.proposal=None
        self.choices={}
        if self.link:
            if self.relay:
                self.relay.current=None
            old,self.link=self.link,None
            old.close()

    def closing(self,_,event):
        # pywebview invokes Application.Exit in FormClosed. Dispose our other
        # form first so it cannot keep the Windows message loop alive.
        if not event.Cancel:
            self.close()

    def close(self,*_):
        if self.closed:
            return
        self.closed=True
        if self.timer is not None:
            self.timer.Stop()
            self.timer.Dispose()
        self.terminate()

    def fail(self,code):
        if self.closed:
            return
        self.terminate()
        self.attempt+=1
        self.error=code if code in ERRORS else "offline"
        if code=="revoked":
            with auto.transaction(self.store) as db:
                if self.grant and auto.grant(db)==self.grant:
                    auto.disable(db)
            self.reload_grant()
            self.report={}
        self.next=monotonic()+min(900,10*(2**min(7,self.attempt-1)))

    def local(self):
        if self.host is None or self.closed or self.host.IsDisposed:
            return False
        from System import UriPartial
        return str(self.host.webview.Source.GetLeftPart(UriPartial.Path))==self.url

    def auto_diary(self, action, data):
        """Diary commands. No arbitrary requests, destinations or script."""
        if self.closed or not self.host or not isinstance(data,dict):
            return None
        from System import Action
        result=[]
        def invoke():
            try:
                if self.local():
                    result.append(self.command(action,data))
            except ValueError as e:
                result.append({"error":str(e)})
            except Exception:
                result.append({"error":"本机同步暂不可用，请稍后重试。"})
        if not self.host.IsDisposed:
            self.host.Invoke(Action(invoke))
        return result[0] if result else None

    def lift_video(self, action, key, data=None):
        """Decode selected local phone video. This method cannot contact a model."""
        if self.closed or not self.host or self.host.IsDisposed:
            return None
        from System import Action
        epoch = self.epoch
        approved = []
        def check():
            if self.local():
                approved.append(True)
        try:
            self.host.Invoke(Action(check))
            if approved:
                return self._clip.command(action, key, data, lambda: not self.closed and self.epoch == epoch)
        except Exception:
            self._clip.close()
        return None

    def cancel_lift_review(self, request_id):
        with self._lift_lock:
            event = self._lift_active.get(request_id) if isinstance(request_id, str) else None
            if event:
                event.set()
        return event is not None

    def review_lift(self, data, request_id):
        """One native decision per request, for one repetition or the whole set."""
        from backend import desktop_lift_model as model
        from backend.lift_decode import KEY
        if not isinstance(request_id,str) or not KEY.fullmatch(request_id):
            return {"error":model.REJECTED}
        epoch = self.epoch
        stop = Event()
        whole = isinstance(data,dict) and data.get('scope')=='set'
        prompt = model.confirm_window
        if whole:
            from backend.desktop_lift_set import confirm_window as prompt

        def active():
            return self.personal and not self.closed and self.epoch==epoch and not stop.is_set()

        def confirm(images, caption):
            from System import Action
            accepted = []
            def show():
                try:
                    if active() and self.local() and self.host.Visible:
                        accepted.append(prompt(self.host,images,caption)
                                        and self.local() and self.host.Visible)
                except Exception:
                    accepted.clear()
            if self.host and not self.host.IsDisposed:
                self.host.Invoke(Action(show))
            return accepted == [True]

        with self._lift_lock:
            if self._lift_active or not active():
                return {"error":model.REJECTED}
            self._lift_active[request_id]=stop
        try:
            return model.review(data,confirm,active)
        finally:
            with self._lift_lock:
                self._lift_active.pop(request_id,None)

    def cancel_meal_photo(self, request_id):
        # A local window may abort only its own, still-running request.
        with self._meal_lock:
            event = self._meal_requests.get(request_id) if isinstance(request_id, str) else None
            if event is not None:
                event.set()
        return event is not None

    def send_training_text(self, selected, data):
        """The desktop UI passes a bound, one-shot text request, never a media grant."""
        from backend import training_chat_model as model
        from backend.store import day
        from backend.workout_sets import StaleWorkout
        from System import Action
        epoch = self.epoch

        def active():
            return self.personal and not self.closed and self.epoch == epoch

        local = []
        def check_window():
            if active() and self.local() and self.host.Visible:
                local.append(True)

        try:
            if (not isinstance(data, dict) or data.get("engine") != "codex"
                    or not self.host or self.host.IsDisposed or not active()):
                return {"error": model.CONSENT}
            self.host.Invoke(Action(check_window))
            if not local:
                return {"error": model.CONSENT}
            with closing(self.store.connect()) as db:
                return model.send(self.store, db, 2, day(selected), data, desktop=True, active=active)
        except StaleWorkout:
            return {"error": "训练或档案已更新，请重新核对。", "status": 409}
        except ValueError as exc:
            public = {model.OFFLINE, model.INVALID, model.CONSENT, model.NOT_SENT}
            return {"error": str(exc) if str(exc) in public else model.INVALID}
        except Exception:
            return {"error": model.OFFLINE}

    def estimate_meal_photo(self, data, request_id=None):
        """Never accept a path or URL. The native owner verifies the exact pixels on every call."""
        from backend import desktop_meal_model as model
        import tempfile
        import re
        epoch = self.epoch
        if request_id is None:
            request_id = str(uuid4())
        if not isinstance(request_id,str) or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", request_id):
            return {"error": "请重新选择餐图。"}
        stop = Event()

        def active():
            return self.personal and not self.closed and self.epoch == epoch and not stop.is_set()

        def confirm(png, grams):
            from System import Action
            accepted = []

            def show():
                try:
                    if active() and self.local() and self.host.Visible:
                        accepted.append(model.confirm_window(self.host, png, grams)
                                        and self.local() and self.host.Visible)
                except Exception:
                    accepted.clear()

            if self.host and not self.host.IsDisposed:
                self.host.Invoke(Action(show))
            return accepted == [True]

        with self._meal_lock:
            if self._meal_requests:
                return {"error": "已有一张餐图正在分析，请稍候。"}
            self._meal_requests[request_id] = stop
        try:
            return model.recognize(data, tempfile.gettempdir(), confirm, active)
        finally:
            with self._meal_lock:
                self._meal_requests.pop(request_id, None)

    def browser_gap(self, tab):
        """Keep the authorized tab, never its old receipt or in-flight work."""
        if self.link is not tab or not self.personal or not self.grant:
            return
        self.epoch+=1
        self.checked_epoch=None
        self.busy=self.rerun=False
        self.choices={}
        self.report={}
        if not self.error:
            self.error="offline"
        self.next=0

    def connection_check(self, code):
        """Evidence for this window only. Never test a remote connection on open."""
        link=self.link
        live=bool(link and link.ready and (not isinstance(link,BrowserTab) or
                  not link.missed_heartbeat(monotonic())))
        try:
            age=(datetime.now(timezone.utc)-datetime.fromisoformat(self.checked)).total_seconds()
            recent=0<=age<=POLL*2
        except (ValueError, TypeError, OverflowError):
            recent=False
        verified=bool(self.grant and self.personal and live and code=="on" and recent and
                      self.checked_epoch==self.epoch and
                      self.report.get("checked")==self.checked and not self.report.get("again") and
                      not any(self.report.get(k) for k in ("invalid","conflicts","holds","legacy","checkMeals")))
        return dict(connected=live and code=="on",verified=verified,
                    steps=bool(self.grant and "training" in self.grant["scopes"] and self.flags.get("trainingSteps")),
                    clock=bool(self.grant and "schedule" in self.grant["scopes"] and self.flags.get("trainingClock")),
                    **({"minutes":True} if self.grant and "schedule" in self.grant["scopes"]
                       and self.flags.get("trainingMinutes") else {}))

    def snapshot(self,detail=False):
        if not self.personal:
            return dict(code="paused",enabled=False)
        enabled=bool(self.grant)
        tab=self.link if isinstance(self.link,BrowserTab) else None
        pairing=bool(tab and tab.pairing)
        if pairing:
            code="browserGrant"
        elif self.proposal:
            code="grant"
        elif self.error:
            code=self.error
        elif not enabled:
            code="off"
        elif self.browser_binding and (not self.link or tab and not tab.ready):
            code="browser"
        elif tab and tab.missed_heartbeat(monotonic()):
            code="offline"
        elif self.busy or self.link and not self.link.ready:
            code="syncing"
        elif self.policy or self.pending_changes or self.choices:
            code="queued"
        else:
            code="on"
        conflicts=self.report.get("conflicts",[])
        changes={k:self.report.get(k,[]) for k in ("invalid","holds","legacy","checkMeals")}
        for key in ("waitAttempts","waitMinutes","waitRetries","waitPairs"):
            if self.report.get(key):
                changes[key]=self.report[key]
        if not detail:
            changes={k:len(v) for k,v in changes.items()}
        info=dict(enabled=enabled,code=code,status=ERRORS.get(code,""),checked=self.checked,
                  browser=bool(tab or self.browser_binding),canBrowser=self.relay is not None,
                  generation=self.seen,updating=bool(self.policy),count=len(conflicts),incoming=self.report.get("incoming",0),
                  outgoing=self.report.get("outgoing",0),**changes)
        state=self.connection_check(code)
        info["verified"]=state["verified"]
        if state["verified"] and self.checked_since:
            info["checkedSince"]=self.checked_since
        if detail:
            info["connectionCheck"]=state
            fields=self.proposal or self.grant or {}
            if pairing:
                info.update(claimed=tab.awaiting,seconds=max(0,int(tab.until-monotonic())))
            info.update(origin=fields.get("origin") or (self.bound["origin"] if self.bound else sync.site_hint(self.cache)),
                        account=(fields.get("account") or (tab and tab.last_identity) or
                                 (self.bound["account"] if self.bound else ""))[:8].upper(),
                        device=fields.get("device","")[:8].upper(),scopes=fields.get("scopes",[]),
                        first=fields.get("first"),policy=self.policy,conflicts=conflicts,
                        editableRange=bool(self.flags.get("editableRange")),
                        renewing=bool(self.proposal and self.grant),canConfirm=bool(self.flags.get("review")))
        return info

    def command(self,action,data):
        target=data.get("target","embedded")
        if action in ("login","enable","renew") and target not in ("copy","browser","embedded"):
            raise ValueError("请选择登录方式。")
        if action=="mode":
            selected=data.get("mode")=="personal"
            if self.personal!=selected:
                self.personal=selected
                self.editing=False
                self.revision=None
                self.error=""
                self.terminate()
                self.report={}
                self.reload_grant()
                self.next=0
            return self.snapshot()
        if not self.personal:
            return None
        if action in ("training-sync","training-status"):
            start=action=="training-sync"
            if start:
                day=data.get("date")
                if (data.get("confirm") is not True or not isinstance(day,str) or len(day)!=10 or
                        not day[0:4].isdigit() or day[4]!="-" or day[7]!="-" or
                        not day[5:7].isdigit() or not day[8:].isdigit()):
                    raise ValueError("请先确认要同步的训练日期。")
                try:
                    date.fromisoformat(day)
                except ValueError:
                    raise ValueError("请核对训练日期。") from None
                if self.editing:
                    raise ValueError("另一个编辑窗口还开着，请先保存或关闭，再同步训练。")
                if (not self.grant or "training" not in self.grant["scopes"] or
                        day<self.grant["first"] or self.policy or self.proposal):
                    raise ValueError("请先在自动同步里核对「训练与计划」授权和起始日期。")
                if self.error not in ("account","login","scope","renew","cancel"):
                    self.error=""
                    self.next=0
                    self.rerun=self.busy
            info=self.snapshot()
            return dict(epoch=self.epoch, target=self.passes_started+int(start), checkedPass=self.passes_checked,
                        code=info["code"], status=info["status"], verified=info["verified"],
                        blocked=bool(info["count"] or info["holds"] or info["invalid"] or self.policy),
                        again=self.rerun or bool(self.report.get("again")), editing=self.editing)
        if action=="editing":
            leaving=self.editing and data.get("open") is False
            self.editing=data.get("open") is True
            if leaving:
                self.last_check=0
            return self.snapshot()
        if action=="open":
            previous=self.grant
            self.reload_grant()
            if previous!=self.grant and not self.proposal:
                self.terminate()
                self.report={}
                self.error=""
        elif action=="enable":
            self.reload_grant()
            if self.grant or self.proposal or data.get("confirm") is not True:
                raise ValueError("请先核对这次自动同步授权。")
            proposal=auto.new_grant(data.get("origin"),data.get("first"),data.get("scopes"))
            if self.bound and self.bound["origin"]!=proposal["origin"]:
                raise ValueError("请先在手动同步中断开原账号。")
            if self.bound:
                proposal["account"]=self.bound["account"]
            with closing(self.store.connect()) as db:
                if db.execute("SELECT 1 FROM diary_outbox WHERE user_id=2").fetchone():
                    raise ValueError("请先处理上一次手动同步的回执。")
            self.terminate()
            self.attempt=0
            self.proposal=proposal
            self.report={}
            return self.start_login(proposal["origin"],target)
        elif action=="renew":
            # Older servers only accept changes via an explicit new grant. Keep
            # the original intact until the same owner approves the replacement.
            if not self.grant or self.proposal or isinstance(self.link,BrowserTab) and self.link.pairing:
                raise ValueError("请先完成当前连接。")
            with closing(self.store.connect()) as db:
                if auto.pending_policy(db) and self.error=="renew":
                    updated=auto.pending_policy(db)
                    if (data.get("confirm") is not True or data.get("device")!=self.grant["device"][:8].upper()
                            or data.get("previous")!=auto.scope_of(self.grant) or
                            data.get("first")!=updated["first"] or data.get("scopes")!=updated["scopes"]):
                        raise ValueError("请重新核对授权范围。")
                else:
                    updated=auto.changed_policy(db,self.grant,data)
                if db.execute("SELECT 1 FROM diary_outbox WHERE user_id=2").fetchone():
                    raise ValueError("请先处理上次同步的回执。")
                if db.execute("SELECT 1 FROM diary_decision WHERE user_id=2 AND state='queued'").fetchone():
                    raise ValueError("请先核对等待同步的分析。")
            self.terminate()
            self.proposal={**auto.new_grant(self.grant["origin"],**updated),"account":self.grant["account"],
                           "replaces":self.grant}
            return self.start_login(self.grant["origin"],target)
        elif action=="policy":
            if not self.grant or self.proposal or isinstance(self.link,BrowserTab) and self.link.pairing:
                raise ValueError("请先完成当前连接。")
            with auto.transaction(self.store) as db:
                auto.queue_policy(db,self.grant,data)
            self.reload_grant()
            self.report={}
            self.choices={}
            self.next=0
            if self.error not in ("login","account","scope"):
                self.error=""
        elif action=="disable" and data.get("confirm") is True:
            previous=self.grant
            link=self.link
            if previous and link and link.ready and not link.pending:
                # Revoke locally first. An offline PC must never depend on a server
                # response to stop synchronizing. Site access can also be removed there.
                with auto.transaction(self.store) as db:
                    auto.disable(db)
                self.epoch+=1
                self.busy=self.rerun=False
                self.grant=None
                self.reload_grant()
                self.choices={}
                self.report={}
                self.error=""
                self.retire(link,previous)
            else:
                self.terminate()
                with auto.transaction(self.store) as db:
                    auto.disable(db)
                self.reload_grant()
                self.report={}
                self.error=""
        elif action=="cancel" and (self.proposal or isinstance(self.link,BrowserTab) and self.link.pairing):
            self.terminate()
            self.next=0
        elif action in ("copy","launch") and isinstance(self.link,BrowserTab) and self.link.pairing:
            return self.invitation(action)
        elif action=="show" and self.proposal and self.link and not isinstance(self.link,BrowserTab):
            self.link.show()
        elif action=="switch-browser" and self.proposal and self.relay and not isinstance(self.link,BrowserTab):
            proposal=self.proposal
            self.terminate()
            self.proposal=proposal
            return self.start_login(proposal["origin"],"copy")
        elif action=="login" and self.grant:
            self.terminate()
            return self.start_login(self.grant["origin"],target)
        elif action=="sync" and self.grant:
            self.error=""
            self.next=0
            if self.busy:
                self.rerun=True
        elif action=="resolve" and self.grant:
            choices=data.get("choices")
            tokens={x["token"] for x in self.report.get("conflicts",[])}
            if not isinstance(choices,dict) or not choices or not all(
                    k in tokens and v in ("local","cloud","both") for k,v in choices.items()):
                raise ValueError("记录已变化，请重新核对。")
            self.choices.update(choices)
            self.next=0
            if self.busy:
                self.rerun=True
        elif action!="status":
            return self.snapshot()
        return self.snapshot(action=="open" or data.get("detail") is True)

    def invitation(self, action):
        info=self.snapshot(True)
        if action=="copy":
            # Only returned to the foreground local UI on a user's request.
            info["loginUrl"]=self.link.url
        else:
            try:
                self.link.show()
            except ValueError as error:
                info["launchError"]=str(error)
        return info

    def start_login(self,origin,target):
        if target=="embedded" or not self.relay:
            self.open_window(origin,True)
            return self.snapshot(True)
        self.open_browser(origin,invite=True)
        return self.invitation("copy" if target=="copy" else "launch")

    def open_browser(self,origin,*,invite):
        self.error=""
        self.link=BrowserTab(self,origin,invite=invite)
        self.relay.current=self.link
        self.deadline=self.link.until

    def dispatch(self,func):
        if not self.closed and not self.host.IsDisposed:
            from System import Action
            self.host.BeginInvoke(Action(func))

    def retire(self,link,previous):
        # Best effort remote revocation. Always detach the old WebView.
        end=Future()
        def finish(_):
            def dispose():
                if self.link is link:
                    self.terminate()
            self.dispatch(dispose)
        end.add_done_callback(finish)
        self.deadline=monotonic()+8
        try:
            link.post("request",dict(action="forget",confirm=True,device=previous["device"],account=previous["account"]),end)
        except auto.LinkError:
            self.terminate()

    def open_window(self,origin,show):
        self.error=""
        self.link=self.factory(self,origin,show)
        self.deadline=monotonic()+(600 if show else 40)
        try:
            self.link.create()
        except Exception:
            self.fail("unavailable")

    def connected(self,identity):
        config=self.proposal or self.grant
        if not config or not self.personal:
            self.terminate()
            return
        auto.validate_access(config,identity,identity=True)
        self.error=""
        if self.proposal:
            self.proposal["account"]=identity["account"]
            self.link.post("propose",{k:self.proposal[k] for k in ("device","account","scopes","first")})
            self.deadline=monotonic()+600
        else:
            if self.browser_binding and not isinstance(self.link,BrowserTab):
                with auto.transaction(self.store) as db:
                    auto.bind_browser(db,self.grant,None)
                self.browser_binding=None
            self.link.hide()
            self.deadline=0
            self.next=0

    def authorized(self,result):
        if not self.proposal or not self.personal:
            raise auto.LinkError("cancel")
        with auto.transaction(self.store) as db:
            if self.proposal.get("replaces"):
                auto.require_current(db,self.proposal["replaces"])
                if db.execute("SELECT 1 FROM diary_outbox WHERE user_id=2 UNION ALL "
                              "SELECT 1 FROM diary_decision WHERE user_id=2 AND state='queued'").fetchone():
                    raise auto.LinkError("manual")
                auto.disable(db)
            config=auto.bind(db,self.proposal,result)
            if isinstance(self.link,BrowserTab):
                auto.bind_browser(db,config,self.link.binding)
        self.proposal=None
        self.reload_grant()
        self.link.hide()
        self.next=self.deadline=0

    def focused(self,*_):
        now=monotonic()
        if now-self.last_visible>20 and self.grant and not self.error and not self.busy:
            self.next=0
        self.last_visible=now

    def tick(self,*_):
        if self.closed or not self.personal:
            return
        now=monotonic()
        try:
            if isinstance(self.link,BrowserTab):
                if self.link.pairing:
                    if now>=self.link.until:
                        self.fail("expired")
                    return
                if self.link.missed_heartbeat(now) and self.grant:
                    self.fail("browser")
                    self.next=0
            if self.deadline and now>=self.deadline:
                if not self.grant and not self.proposal:
                    self.terminate()
                else:
                    self.fail("cancel" if self.proposal else "offline")
            if self.proposal or not self.grant:
                return
            if now>=self.last_check+3:
                self.last_check=now
                with closing(self.store.connect()) as db:
                    db.execute("PRAGMA busy_timeout=50")
                    if self.grant!=auto.grant(db):
                        self.terminate()
                        self.reload_grant()
                        self.report={}
                        self.error=""
                        return
                    # Background writes from other local pages also trigger a pass.
                    revision=db.execute("SELECT revision FROM diary_auto WHERE user_id=2").fetchone()[0]
                    if not self.busy and revision!=self.revision:
                        self.revision=revision
                        dirty=db.execute("SELECT 1 FROM diary_dirty WHERE user_id=2 UNION ALL "
                                         "SELECT 1 FROM diary_decision WHERE user_id=2 AND state='queued' LIMIT 1").fetchone()
                        self.pending_changes=bool(dirty)
                        if dirty and not self.error and now<self.next:
                            self.next=now+SETTLE
            if self.editing or self.busy or self.error in ("login","account","scope","cancel","renew") or now<self.next:
                return
            if not self.local():
                return
            if not self.link:
                if self.browser_binding and self.relay:
                    self.open_browser(self.grant["origin"],invite=False)
                else:
                    self.open_window(self.grant["origin"], False)
            elif self.link.ready and not self.link.pending:
                self.run()
        except Exception:
            self.fail("unavailable")

    def run(self):
        # A remote edit may land between the opening index and the last
        # receipt. The start of this read is the conservative freshness bound.
        since=datetime.now(timezone.utc).isoformat(timespec="seconds")
        epoch=self.epoch
        link=self.link
        config=self.grant
        policy=self.policy
        choices,self.choices=self.choices,{}
        self.passes_started+=1
        serial=self.passes_started
        self.busy=True
        self.rerun=False
        def active():
            return self.personal and not self.closed and self.epoch==epoch and self.link is link

        def transfer(payload):
            pending=Future()
            def send():
                try:
                    if not active() or not self.local():
                        raise auto.LinkError("cancel")
                    if self.editing or self.policy!=policy:
                        raise auto.LinkError("editing")
                    with closing(self.store.connect()) as db:
                        db.execute("PRAGMA busy_timeout=75")
                        auto.require_current(db,config)
                        sync.before_handoff(self.store,db,config,payload)
                    link.post("request",payload,pending)
                except Exception as e:
                    if not pending.done():
                        pending.set_exception(e)
            self.dispatch(send)
            try:
                response=pending.result(timeout=38)
                if self.editing or self.policy!=policy:
                    # Keep the outbox. An editor opened mid-flight must see its
                    # original version until it closes or commits its own change.
                    raise auto.LinkError("editing")
                return response
            except TimeoutError:
                raise auto.LinkError("offline") from None

        def finish(report,code=None):
            if not active():
                return
            if code:
                if code=="editing":
                    self.busy=False
                    if not self.policy:
                        self.choices={**choices,**self.choices}
                    self.next=0
                    return
                self.fail(code)
                if code in ("offline","unavailable"):
                    self.choices.update(choices)
                return
            self.busy=False
            self.report=report
            if not policy:
                self.passes_checked=serial
            self.checked_epoch=epoch
            self.checked_since=since
            self.error=""
            self.attempt=0
            self.next=monotonic()+(SETTLE if self.rerun or report["again"] else POLL)
            try:
                self.reload_grant()
            except Exception:
                self.fail("unavailable")

        def perform():
            try:
                if policy:
                    report=auto.apply_policy(self.store,config,policy,transfer,active)
                else:
                    report=auto.Cycle(self.store,config,transfer,choices=choices,active=active).run()
                self.dispatch(lambda:finish(report))
            except auto.LinkError as e:
                self.dispatch(lambda reason=str(e):finish({},reason))
            except Exception:
                self.dispatch(lambda:finish({},"unavailable"))
        Thread(target=perform,name="ByTimeDiarySync",daemon=True).start()
