"""Incremental desktop sync with a separately authorized, signed-in Site.

Only the native bridge drives this module. No login credentials in SQLite or
the desktop API, no database locks while waiting on the network.
"""
from contextlib import closing, contextmanager
from datetime import date
import json
import re
from uuid import uuid4

from . import diary_sync as sync, diary_records as records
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
    kept = []
    for p in plan["pairs"]:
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

    def guard(self):
        if not self.active():
            raise LinkError("cancel")

    @contextmanager
    def locked(self):
        self.guard()
        with transaction(self.store) as db:
            require_current(db, self.cfg)
            yield db
            self.guard()

    def request(self, action, **params):
        # Only a narrow request set crosses the native message channel.
        self.guard()
        with closing(self.store.connect()) as db:
            require_current(db, self.cfg)
        r = self.transport(dict(action=action, device=self.cfg["device"], account=self.cfg["account"], **params))
        self.guard()
        validate_access(self.cfg, r)
        return r

    def index(self):
        from .store import day as valid_day
        versions, cursor = {}, ""
        while True:
            body = self.request("index", **({"after":cursor} if cursor else {}))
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
            profile = digest([self.cfg["scopes"],False])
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
            changed = sync.local_digest(rows.get(day,{}),hidden,day)!=state["localHash"]
            if changed and self.latest.get(day,0)==state["version"]:
                # A stale packet must not be sent after an offline edit.
                abort_outbox(db,day)
                return False
            packet = sync.outgoing(self.store,db,UID,pending["batch"],True,check_fresh=False)
        self.send(day, packet)
        # Force another comparison in case previous replies were lost during resolution.
        return False

    def send(self, day, packet):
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
            status = sync.acknowledge(self.store, db, UID, result)
            if status["stale"]:
                if receipt["status"]=="ok" and state["pushes"] and receipt["version"]==state["version"]+1:
                    remember_pushes(db,day,state)
                abort_outbox(db,day)
                self.again=True
                return
            self.incoming += len(state["pulls"])
            self.outgoing += len(state["pushes"])
            if state["pulls"] or "reviews" in state:
                db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
            mark_ready(db,day)

    def process(self, day):
        cfg = one(self.cfg,day)
        if self.resume(day):
            return
        args = {**cfg,"known":{},"account":self.cfg["account"],"protocol":sync.PROTOCOL}
        data = self.request("download",args=args).get("result")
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
            if "legacy-meals" in plan["warnings"]:
                self.legacy.append(day)
            if "check-meals" in plan["warnings"]:
                self.check_meals.append(day)
            if (issues or "check-meals" in plan["warnings"]) and "reviews" not in plan and not any(p["action"]!="same" or "group" in p for p in plan["pairs"]):
                db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (UID,day))
                return
            packet = sync.stage(self.store,db,UID,config,[plan],options,device=self.cfg["device"])
        self.send(day,packet)

    def run(self):
        self.latest = self.index()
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
