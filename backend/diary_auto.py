"""Incremental desktop sync with a separately authorized, signed-in Site.

Only the native bridge drives this module. No login credentials in SQLite or
the desktop API, no database locks while waiting on the network.
"""
from contextlib import closing, contextmanager
from datetime import date
import json
import re
from uuid import uuid4

from . import diary_sync as sync, diary_records as records, daily_tasks
from .diary_records import require
from .diary_sync import digest, encode, EMPTY

UID = 2
AUTO = "bytime-auto/1"
SCOPES = set(records.SCOPES) - {"personal"}
DEVICE = re.compile("[0-9a-f]{32}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_auto(
 user_id INTEGER PRIMARY KEY REFERENCES diary_consent(user_id) ON DELETE CASCADE,
 device TEXT NOT NULL, first TEXT NOT NULL, scopes TEXT NOT NULL, checked TEXT, generation INTEGER NOT NULL DEFAULT 0,
 revision INTEGER NOT NULL DEFAULT 0
);
-- Capabilities belong to a live grant. A missing flag means unsupported.
CREATE TABLE IF NOT EXISTS diary_features(
 user_id INTEGER PRIMARY KEY REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 features TEXT NOT NULL
);
-- Only the requested scope is queued. No cookies or browser tickets. Do
-- not exchange journal rows until this computer has a matching receipt.
CREATE TABLE IF NOT EXISTS diary_policy(
 user_id INTEGER PRIMARY KEY REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 first TEXT NOT NULL, scopes TEXT NOT NULL
);
-- One reviewed correction at a time. Deleting the device cancels it too.
CREATE TABLE IF NOT EXISTS diary_decision(
 user_id INTEGER PRIMARY KEY REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, review_id TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL
);
UPDATE diary_decision SET payload='{}' WHERE state='stale' AND payload<>'{}';
CREATE TABLE IF NOT EXISTS diary_dirty(
 user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, PRIMARY KEY(user_id,day)
);
-- Optional local browser transport. Never store a Site cookie, login URL or
-- the browser's random tab key. Removing the grant also invalidates the tab.
CREATE TABLE IF NOT EXISTS diary_browser(
 user_id INTEGER PRIMARY KEY REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 device TEXT NOT NULL, tab_digest TEXT NOT NULL, desktop_id TEXT NOT NULL
);
"""
# Both the old and new date matter when moving an entry. Track commits made
# from any writer, including plan acceptance, imports and the local web UI.
DATED = {
    "reviews": (),
    "meals": ("meals", "planned_meals", "meal_days"),
    "training": ("workouts",),
    "recovery": ("body_metrics",),
    "performance": ("performance_benchmarks",),
    "schedule": ("busy_spans", "daily_tasks"),
    "goals": ("energy_targets", "meal_macro_targets", "meal_macro_confirmations",
              "diary_macro_changes", "diary_target_modes", "user_profiles", "meal_suggestion_preferences"),
}


def _column(table, ref=""):
    if table in ("user_profiles", "meal_suggestion_preferences"):
        return "date('now','localtime')"
    return "substr("+ref+"start,1,10)" if table == "busy_spans" else ref+"date"


for _scope, _tables in DATED.items():
    for _table in _tables:
        for _op, _refs in (("INSERT", ["NEW"]), ("DELETE", ["OLD"]), ("UPDATE", ["OLD","NEW"])):
            _body = ""
            for _ref in _refs:
                _key = _column(_table, _ref+".")
                _body += f"""
 INSERT INTO diary_dirty (user_id,day)
 SELECT user_id,{_key} FROM diary_auto WHERE user_id={_ref}.user_id AND {_key}>=first
 AND instr(scopes,'"{_scope}"')>0 ON CONFLICT(user_id,day) DO NOTHING;
 UPDATE diary_auto SET revision=revision+1 WHERE user_id={_ref}.user_id AND {_key}>=first
 AND instr(scopes,'"{_scope}"')>0;
"""
            SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS auto_{_table}_{_op} AFTER {_op} ON {_table}
WHEN {_refs[0]}.user_id=2 BEGIN {_body} END;
"""


class LinkError(Exception):
    """Non-sensitive transport error code only."""


def validate_policy(origin, first, scopes):
    from .store import day
    require(isinstance(origin, str) and sync.ORIGIN.fullmatch(origin), "请填写私有站点的安全地址。")
    require(day(first) <= date.today().isoformat(), "请选择今天或更早的开始日期。")
    require(isinstance(scopes, list) and 1 <= len(scopes) <= len(SCOPES) and
            all(isinstance(s, str) and s in SCOPES for s in scopes) and len(set(scopes)) == len(scopes),
            "请选择自动同步的日记类别。")


def new_grant(origin, first, scopes):
    validate_policy(origin,first,scopes)
    return dict(device=uuid4().hex, first=first, scopes=sorted(scopes), origin=origin)


def validate_access(config, result, *, identity=False):
    if not isinstance(result, dict):
        raise LinkError("invalid")
    sync.require_site(result)
    if (result.get("autoVersion") != AUTO or result["origin"] != config["origin"] or
            config.get("account", result["account"]) != result["account"]):
        raise LinkError("account")
    if not identity and any(result.get(k) != config[k] for k in ("first", "scopes", "device")):
        raise LinkError("scope")


def grant(db):
    row = db.execute("SELECT a.device,a.first,a.scopes,c.origin,c.account FROM diary_auto a "
                     "JOIN diary_consent c ON a.user_id=c.user_id WHERE a.user_id=?", (UID,)).fetchone()
    if not row:
        return None
    result = {**dict(row), "scopes":json.loads(row["scopes"])}
    require(DEVICE.fullmatch(result["device"]) and sync.DIGEST.fullmatch(result["account"]))
    validate_policy(result["origin"],result["first"],result["scopes"])
    return result


def bind(db, proposed, approved):
    validate_access(proposed, approved)
    require(not grant(db), "请先停用原有的自动同步。")
    require(not db.execute("SELECT 1 FROM diary_outbox WHERE user_id=?", (UID,)).fetchone(),
            "请先处理上一次手动同步的回执。")
    sync.authorize(db, UID, {**approved, "confirm":True})
    db.execute("INSERT INTO diary_auto(user_id,device,first,scopes) VALUES(?,?,?,?)",
               (UID, proposed["device"], proposed["first"], encode(proposed["scopes"])))
    # Manual links and paused PCs have a baseline, but no continuous change
    # tracking. Recheck these dates once, including a now-empty local day.
    db.execute("INSERT INTO diary_dirty SELECT user_id,day FROM diary_head WHERE user_id=? AND day>=?",
               (UID,proposed["first"]))
    return grant(db)


def scope_of(cfg):
    return {k:cfg[k] for k in ("first","scopes")}


def pending_policy(db):
    row = db.execute("SELECT first,scopes FROM diary_policy WHERE user_id=?", (UID,)).fetchone()
    if row:
        return dict(first=row[0],scopes=json.loads(row[1]))


def features(db):
    row=db.execute("SELECT features FROM diary_features WHERE user_id=?", (UID,)).fetchone()
    return json.loads(row[0]) if row else {}


def advertised(reply):
    flags=reply.get("features")
    if not isinstance(flags,dict):
        return {}
    return dict(editableRange=flags.get("editableSyncRange") is True,
                trainingClock=flags.get("trainingClock") is True,
                assistant=flags.get("movementDescriptions") is True,
                review=flags.get("reviewConfirmation") is True and flags.get("movementDescriptions") is True,
                perMeal=flags.get("reviewMealRelease")=="per-meal-device")


def changed_policy(db, cfg, request):
    """Pin the editor to its original grant, even on a legacy re-enrollment."""
    require_current(db, cfg)
    require(request.get("confirm") is True and request.get("previous")==scope_of(cfg)
            and request.get("device")==cfg["device"][:8].upper(),
            "同步范围已经变化，请重新打开设置核对。")
    require(not pending_policy(db), "正在等待上次修改的回执，请连接私有日记。")
    first,scopes = request.get("first"),request.get("scopes")
    validate_policy(cfg["origin"], first, scopes)
    scopes = sorted(scopes)
    require((first,scopes)!=(cfg["first"],cfg["scopes"]), "请先修改起始日期或同步内容。")
    return dict(first=first,scopes=scopes)


def queue_policy(db, cfg, request):
    pending=changed_policy(db,cfg,request)
    require(features(db).get("editableRange"), "当前站点需要重新授权，请在登录页核对新范围。")
    db.execute("INSERT INTO diary_policy VALUES(?,?,?)", (UID,pending["first"],encode(pending["scopes"])))


def apply_policy(store, cfg, pending, transfer, active=lambda:True):
    """Only change local filters on an exact acknowledgement from the same device."""
    validate_policy(cfg["origin"], pending["first"], pending["scopes"])
    target = {**cfg,**pending}
    if not active():
        raise LinkError("cancel")
    with closing(store.connect()) as db:
        require_current(db,cfg)
        if pending_policy(db)!=pending:
            raise LinkError("editing")
    # Probe before sending even a changed scope. A lost receipt may mean
    # that this device already has the new range on the other side.
    probe=transfer(dict(action="index",device=cfg["device"],account=cfg["account"]))
    validate_access(cfg,probe,identity=True)
    if not all(probe.get(k)==target[k] for k in ("device","first","scopes")):
        validate_access(cfg,probe)
        if not advertised(probe).get("editableRange"):
            # Do not resume with the old, possibly broader permissions.
            with transaction(store) as db:
                require_current(db,cfg)
                if active() and pending_policy(db)==pending:
                    db.execute("DELETE FROM diary_features WHERE user_id=?",(UID,))
            raise LinkError("renew")
        with closing(store.connect()) as db:
            require_current(db,cfg)
            if not active() or pending_policy(db)!=pending:
                raise LinkError("editing")
        reply = transfer(dict(action="upload",device=cfg["device"],account=cfg["account"],
                              args=dict(operation="policy",confirm=True,previous=scope_of(cfg),**pending)))
        validate_access(target,reply)
        if reply.get("operation")!="policy":
            raise LinkError("invalid")
    with transaction(store) as db:
        require_current(db,cfg)
        if not active() or pending_policy(db)!=pending:
            raise LinkError("editing")
        first = target["first"]
        changed = target["scopes"]!=cfg["scopes"]
        # Invalidate only automatic batches that the new scope no longer
        # covers. Retain stable row IDs and three-way merge baselines.
        for row in db.execute("SELECT day FROM diary_outbox WHERE user_id=? AND json_extract(state,'$.auto')=? "
                              "AND (day<? OR ?)",(UID,cfg["device"],first,changed)).fetchall():
            abort_outbox(db,row[0])
        db.execute("DELETE FROM diary_dirty WHERE user_id=? AND day<?", (UID,first))
        db.execute("INSERT OR IGNORE INTO diary_dirty SELECT user_id,day FROM diary_head "
                   "WHERE user_id=? AND day>=? AND (day<? OR ?)", (UID,first,cfg["first"],changed))
        if changed:
            db.execute("DELETE FROM diary_decision WHERE user_id=?",(UID,))
        else:
            db.execute("DELETE FROM diary_decision WHERE user_id=? AND day<?",(UID,first))
        db.execute("UPDATE diary_auto SET first=?,scopes=?,checked=NULL,revision=revision+1 WHERE user_id=?",
                   (first,encode(target["scopes"]),UID))
        db.execute("DELETE FROM diary_policy WHERE user_id=?", (UID,))
    return dict(again=True,conflicts=[],incoming=0,outgoing=0)


def disable(db):
    # Manual file transfers have separate consent. Do not remove their receipts.
    db.execute("DELETE FROM diary_outbox WHERE user_id=? AND json_extract(state,'$.auto') IS NOT NULL", (UID,))
    db.execute("DELETE FROM diary_auto WHERE user_id=?", (UID,))


def browser_binding(db, config):
    if config:
        row = db.execute("SELECT tab_digest,desktop_id FROM diary_browser WHERE user_id=? AND device=?",
                         (UID, config["device"])).fetchone()
        if row:
            return tuple(row)


def bind_browser(db, config, binding):
    require_current(db, config)
    db.execute("DELETE FROM diary_browser WHERE user_id=?", (UID,))
    if binding:
        db.execute("INSERT INTO diary_browser VALUES(?,?,?,?)", (UID, config["device"], *binding))


def dates_with_records(db, cfg):
    dates = set()
    for s in cfg["scopes"]:
        for table in DATED[s]:
            col = _column(table)
            dates.update(r[0] for r in db.execute(
                f"SELECT DISTINCT {col} FROM {table} WHERE user_id=? AND {col}>=?", (UID,cfg["first"])))
    return dates


def one(cfg, day):
    return dict(first=day, last=day, scopes=cfg["scopes"], analysis=False)


def require_current(db, cfg):
    if grant(db) != cfg:
        raise LinkError("revoked")


def split_plan(plan, cfg, choices):
    """Keep unresolved pairs on their old baseline, even on partially synced days."""
    options, conflicts = {}, []
    for item in sync.summary([plan], cfg, 0)["changes"]:
        if item["action"] not in ("overlap", "conflict", "delete"):
            continue
        key = item["key"]
        if item["action"] == "delete":
            options[key] = "local" if item["local"] is None else "cloud"
        else:
            token = digest(item)
            chosen = choices.get(token)
            allowed = ("local","cloud","both") if item["action"] == "overlap" else ("local","cloud")
            if chosen in allowed:
                options[key] = chosen
            else:
                conflicts.append({**item, "token":token})
    # A day's completion flag depends on all meal rows. A partial sync
    # cannot decide that flag until the user has resolved the meal conflict.
    if any(c["kind"]=="slot" and c["id"]=="training" for c in conflicts):
        plan = {**plan, "trainingTimeHeld": True}
    defer_meals=any(c["kind"]=="meal" for c in conflicts)
    kept = []
    for p in plan["pairs"]:
        if defer_meals and p["kind"] in ("meal","complete","menu"):
            continue
        key = p.get("group") or sync.choice_key(plan,p)
        if key not in options and ("group" in p or p["action"] in ("conflict","delete")):
            continue
        kept.append(p)
    return {**plan, "pairs":kept, "partial":bool(conflicts)}, options, conflicts


@contextmanager
def transaction(store):
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def abort_outbox(db, day):
    db.execute("DELETE FROM diary_outbox WHERE user_id=? AND day=? AND json_extract(state,'$.auto') IS NOT NULL",
               (UID, day))
    db.execute("UPDATE diary_head SET fingerprint=? WHERE user_id=? AND day=?", (EMPTY, UID, day))
    db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (UID,day))


def remember_pushes(db, day, state):
    # A save may race with a successful upload. If so, the version just sent
    # (not the newer local edit) is the new common ancestor, for pushes only.
    keys = {(op["kind"],op["id"]) for op in state["pushes"]}
    for kind,lid,rid,signature,protected in state["bases"]:
        if (kind,rid) not in keys:
            continue
        when = "profile" if kind == "setting" else day
        db.execute("DELETE FROM diary_base WHERE user_id=? AND day=? AND kind=? AND local_id=?",
                   (UID,when,kind,lid))
        if signature != EMPTY:
            db.execute("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,?)",
                       (UID,when,kind,lid,rid,signature,signature,protected))


def mark_ready(db, day):
    db.execute("DELETE FROM diary_dirty WHERE user_id=? AND day=?", (UID,day))


class Cycle:
    """One bounded, serial pass. transport runs on a separate STA via a queue."""

    def __init__(self, store, config, transport, *, choices=None, active=lambda:True):
        self.store, self.cfg, self.transport = store, config, transport
        self.active = active
        self.choices = choices or {}
        self.conflicts, self.legacy, self.invalid, self.holds = [], [], [], []
        self.check_meals = []
        self.incoming = self.outgoing = 0
        self.again = False
        self.latest = {}
        self.flags = {}

    def guard(self):
        if not self.active():
            raise LinkError("cancel")

    @contextmanager
    def locked(self):
        self.guard()
        with transaction(self.store) as db:
            require_current(db, self.cfg)
            if pending_policy(db):
                raise LinkError("editing")
            yield db
            self.guard()

    def request(self, action, **params):
        # Only a narrow request set crosses the native message channel.
        self.guard()
        with closing(self.store.connect()) as db:
            require_current(db, self.cfg)
            if pending_policy(db):
                raise LinkError("editing")
        r = self.transport(dict(action=action, device=self.cfg["device"], account=self.cfg["account"], **params))
        self.guard()
        validate_access(self.cfg, r)
        return r

    def index(self):
        from .store import day as valid_day
        versions, cursor = {}, ""
        while True:
            body = self.request("index", **({"after":cursor} if cursor else {}))
            if not cursor:
                self.flags = advertised(body)
            rows, more = body.get("versions"), body.get("more")
            require(isinstance(rows,list) and len(rows)<=512 and type(more) is bool and (not more or len(rows)==512))
            for item in rows:
                records.fields(item, ("day","version"), ("day","version"))
                when = valid_day(item["day"])
                version = item["version"]
                require(when>cursor and when>=self.cfg["first"] and type(version) is int and 0<version<2**53)
                versions[when] = version
                cursor = when
            if not more:
                return versions

    def candidates(self, versions):
        first = self.cfg["first"]
        with self.locked() as db:
            dirty = {r[0] for r in db.execute("SELECT day FROM diary_dirty WHERE user_id=?", (UID,))}
            existing = {r["day"]:r for r in db.execute(
                "SELECT * FROM diary_head WHERE user_id=? AND day>=?", (UID,first))}
            profile = sync.sync_scope(one(self.cfg,first),assistant=self.flags.get("assistant"))
            subset = {k for s in self.cfg["scopes"] for k in records.SCOPES[s]}
            dates = set(versions) | dates_with_records(db,self.cfg) | dirty
            dates.update(day for day,kind in db.execute(
                "SELECT DISTINCT day,kind FROM diary_base WHERE user_id=? AND day>=? AND day<>'profile'",
                (UID,first)) if kind in subset)
            # The journal may have been edited while this app was closed.
            manual = set()
            for day,raw in db.execute("SELECT day,state FROM diary_outbox WHERE user_id=?", (UID,)):
                if json.loads(raw).get("auto") == self.cfg["device"]:
                    dates.add(day)
                    dirty.add(day)
                else:
                    manual.add(day)
            today = date.today().isoformat()
            if "goals" in self.cfg["scopes"]:
                dates.add(today)
                dirty.add(today)
            self.holds = sorted(dates & manual)
            return sorted((day for day in dates-manual if day>=first and (
                day in dirty or day not in existing or existing[day]["scope"]!=profile or
                existing[day]["version"]!=versions.get(day,0) or existing[day]["fingerprint"]==EMPTY)),
                key=lambda d:(d!=today, d not in dirty, -date.fromisoformat(d).toordinal()))

    def resume(self, day):
        with self.locked() as db:
            pending = db.execute("SELECT batch,state FROM diary_outbox WHERE user_id=? AND day=?", (UID,day)).fetchone()
            if not pending:
                return False
            state = json.loads(pending["state"])
            if state.get("auto")!=self.cfg["device"] or state["config"]!=one(self.cfg,day):
                self.holds.append(day)
                return True
            rows,hidden = sync.local(self.store,db,UID,state["config"])
            changed = (sync.local_digest(rows.get(day,{}),hidden,day)!=state["localHash"]
                       or self.latest.get(day,0)!=state["version"])
            if not changed:
                packet = sync.outgoing(self.store,db,UID,pending["batch"],True)
        if changed:
            # Never resend an obsolete payload to recover its receipt.
            # If all pushed IDs and values are present in the read-back,
            # only those exact values become the prior shared baseline.
            remote=None
            if state["pushes"] and self.latest.get(day,0)>state["version"]:
                remote,_=self.download(day)
            with self.locked() as db:
                row=db.execute("SELECT batch FROM diary_outbox WHERE user_id=? AND day=?",(UID,day)).fetchone()
                if not row or row[0]!=pending["batch"]:
                    self.again=True
                    return True
                if remote is not None:
                    cfg=one(self.cfg,day)
                    sync.compare(self.store,db,UID,{**cfg,"bundle":remote})
                    cloud,=remote["days"]
                    values={(x["kind"],x["id"]):x["value"] for x in cloud["records"]}
                    hidden={(x["kind"],x["id"]) for x in cloud.get("hidden",[])}
                    if (cloud["version"]>state["version"] and not cloud.get("warnings") and
                            all((p["kind"],p["id"]) not in hidden and
                                digest(values.get((p["kind"],p["id"])))==digest(p["value"])
                                for p in state["pushes"])):
                        remember_pushes(db,day,state)
                abort_outbox(db,day)
            return False
        self.send(day, packet)
        # Force another comparison in case previous replies were lost during resolution.
        return False

    def send(self, day, packet, *, releases=None):
        if not packet["days"]:
            return
        require(len(packet["days"])==1 and packet["days"][0]["date"]==day and not packet["analysis"])
        result = self.request("upload",args=packet).get("result")
        require(isinstance(result,dict) and result.get("batch")==packet["batch"] and
                isinstance(result.get("receipts"),list) and len(result["receipts"])==1)
        receipt = result["receipts"][0]
        require(isinstance(receipt,dict) and receipt.get("date")==day)
        with self.locked() as db:
            row = db.execute("SELECT state FROM diary_outbox WHERE user_id=? AND day=? AND batch=?",
                             (UID,day,packet["batch"])).fetchone()
            if not row:
                self.again=True
                return
            state = json.loads(row[0])
            require(state.get("auto")==self.cfg["device"])
            clock_changed = ("trainingTimeHeld" in state and state["trainingTimeHeld"] !=
                             daily_tasks.training_time_held(db,UID,day))
            status = sync.acknowledge(self.store, db, UID, result)
            if status["stale"]:
                if receipt["status"]=="ok" and state["pushes"] and receipt["version"]==state["version"]+1:
                    remember_pushes(db,day,state)
                abort_outbox(db,day)
                self.again=True
                return
            accepted=0
            if releases:
                # Only an authenticated, current download has this side channel.
                # It never enters export packets, manual receipts, or the outbox.
                from . import diary_assistant
                accepted,held=diary_assistant.receive_releases(self.store,db,day,releases)
                if held and day not in self.check_meals:
                    self.check_meals.append(day)
                cfg=one(self.cfg,day)
                rows,hidden=sync.local(self.store,db,UID,cfg)
                fingerprint=EMPTY if held or state.get("partial") else sync.local_digest(rows.get(day,{}),hidden,day)
                db.execute("UPDATE diary_head SET fingerprint=? WHERE user_id=? AND day=?", (fingerprint,UID,day))
            self.incoming += len(state["pulls"])+accepted
            self.outgoing += len(state["pushes"])
            if state["pulls"] or "reviews" in state or accepted or clock_changed:
                db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
            mark_ready(db,day)

    def download(self, day):
        cfg=one(self.cfg,day)
        args={**cfg,"known":{},"account":self.cfg["account"],"protocol":sync.PROTOCOL}
        extra={"assistant":1} if self.flags.get("assistant") and "reviews" in cfg["scopes"] else {}
        if extra and self.flags.get("perMeal") and "meals" in cfg["scopes"]:
            extra["reviewMeals"]=1
        data=self.request("download",args=args,**extra).get("result")
        approvals=[]
        if isinstance(data,dict) and isinstance(data.get("days"),list):
            for cloud in data["days"]:
                if not isinstance(cloud,dict) or "releasedMeals" not in cloud:
                    continue
                require(extra.get("reviewMeals")==1 and len(data["days"])==1)
                from . import diary_assistant
                approvals=diary_assistant.checked_releases(cloud,cloud.pop("releasedMeals"),day)
        return data,approvals

    def process(self, day):
        cfg = one(self.cfg,day)
        if self.resume(day):
            return
        data,releases = self.download(day)
        with self.locked() as db:
            if db.execute("SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?", (UID,day)).fetchone():
                self.holds.append(day)
                return
            config,plans,_ = sync.compare(self.store,db,UID,{**cfg,"bundle":data})
            if not plans:
                mark_ready(db,day)
                return
            plan,options,issues = split_plan(plans[0],config,self.choices)
            self.conflicts.extend(issues)
            # Even if no other operation can commit, an unresolved or
            # ambiguous clock must retire the stale local reminder now.
            if plan.get("trainingTimeHeld") and sync.hold_training(db,UID,day,True):
                db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
            if "legacy-meals" in plan["warnings"]:
                self.legacy.append(day)
            if "check-meals" in plan["warnings"]:
                self.check_meals.append(day)
            if (issues or "check-meals" in plan["warnings"]) and "reviews" not in plan and not any(p["action"]!="same" or "group" in p for p in plan["pairs"]):
                db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (UID,day))
                return
            if releases:
                # A lost receipt before the protected pull must trigger
                # a new owner-checked read, not silently mark this day up to date.
                plan["releaseRead"]=True
                if any(i["kind"]=="meal" for i in issues):
                    releases=[]
            packet = sync.stage(self.store,db,UID,config,[plan],options,device=self.cfg["device"],assistant=self.flags.get("assistant",False))
        self.send(day,packet,releases=releases)

    def run(self):
        # Only a fresh owner/device/scope-checked read may unlock writes.
        self.latest = self.index()
        with self.locked() as db:
            previous=features(db)
            if previous!=self.flags:
                if self.flags.get("trainingClock") and not previous.get("trainingClock") and "schedule" in self.cfg["scopes"]:
                    db.execute("INSERT OR IGNORE INTO diary_dirty SELECT user_id,day FROM diary_head "
                               "WHERE user_id=? AND day>=?",(UID,self.cfg["first"]))
                if self.flags.get("perMeal") and not previous.get("perMeal") and {"meals","reviews"}<=set(self.cfg["scopes"]):
                    # Re-evaluate protected rows once after an upgrade, even if
                    # ordinary snapshots already have the current version.
                    db.execute("INSERT OR IGNORE INTO diary_dirty SELECT user_id,day FROM diary_reviews "
                               "WHERE user_id=? AND source='diary' AND day>=?", (UID,self.cfg["first"]))
                db.execute("INSERT OR REPLACE INTO diary_features VALUES(?,?)",(UID,encode(self.flags)))
        if "reviews" in self.cfg["scopes"]:
            from . import diary_assistant
            diary_assistant.deliver(self)
        for day in self.candidates(self.latest):
            self.guard()
            try:
                self.process(day)
            except (ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,LinkError) as error:
                if isinstance(error,LinkError) and str(error) not in ("invalid","size"):
                    raise
                # Never allow a malformed day to block other dates or enroll a new owner.
                with self.locked() as db:
                    if isinstance(error,LinkError):
                        abort_outbox(db,day)
                    self.invalid.append(day)
        with self.locked() as db:
            checked = sync.stamp()
            db.execute("UPDATE diary_auto SET checked=? WHERE user_id=?", (checked,UID))
        return dict(checked=checked,incoming=self.incoming,outgoing=self.outgoing,conflicts=self.conflicts,
                    invalid=self.invalid,legacy=self.legacy,holds=self.holds,checkMeals=self.check_meals,again=self.again)
