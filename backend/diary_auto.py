"""Incremental desktop sync with a separately authorized, signed-in Site.

Only the native bridge drives this module. No login credentials in SQLite or
the desktop API, no database locks while waiting on the network.
"""
from contextlib import closing, contextmanager
from datetime import date
import json
import re
from uuid import uuid4

from . import diary_sync as sync, diary_records as records, daily_tasks, diary_failed_set
from .diary_failed_set import retry_choices, retry_feedback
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
-- A reviewed portion can replace only the exact local version previously
-- released to this device. No meal, account, task or analysis text is stored.
CREATE TABLE IF NOT EXISTS diary_meal_receipts(
 user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 meal_id INTEGER PRIMARY KEY REFERENCES meals(id) ON DELETE CASCADE,
 version INTEGER NOT NULL, proof TEXT NOT NULL
);
UPDATE diary_decision SET payload='{}' WHERE state='stale' AND payload<>'{}';
CREATE TABLE IF NOT EXISTS diary_dirty(
 user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, PRIMARY KEY(user_id,day)
);
-- Acknowledged remote withdrawal of unperformed sets after a failed attempt.
-- Keep only the previous comparison digest, never a copy of an exercise.
CREATE TABLE IF NOT EXISTS diary_training_remainder(
 user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, version INTEGER NOT NULL, fingerprint TEXT NOT NULL,
 PRIMARY KEY(user_id,day)
);
-- Only a hold caused solely by this device's missing capability can be
-- released on disconnect. Unknown, manual and ambiguous clocks stay held.
CREATE TABLE IF NOT EXISTS diary_auto_window_wait(
 user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, PRIMARY KEY(user_id,day),
 FOREIGN KEY(user_id,day) REFERENCES diary_training_holds(user_id,day) ON DELETE CASCADE
);
-- Optional local browser transport. Never store a Site cookie, login URL or
-- the browser's random tab key. Removing the grant also invalidates the tab.
CREATE TABLE IF NOT EXISTS diary_browser(
 user_id INTEGER PRIMARY KEY REFERENCES diary_auto(user_id) ON DELETE CASCADE,
 device TEXT NOT NULL, tab_digest TEXT NOT NULL, desktop_id TEXT NOT NULL
);
"""
SCHEMA += diary_failed_set.SCHEMA
# Both the old and new date matter when moving an entry. Track commits made
# from any writer, including plan acceptance, imports and the local web UI.
DATED = {
    "reviews": (),
    "meals": ("meals", "planned_meals", "meal_days"),
    "training": ("workouts",),
    "recovery": ("body_metrics",),
    "performance": ("performance_benchmarks",),
    "schedule": ("busy_spans", "daily_tasks", "training_windows"),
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
                **({"mealPairs":True} if flags.get("mealPairs")=="paired/1" else {}),
                **({"trainingSessions":True} if flags.get("failedSetRetry")=="explicit/1" and
                   flags.get("trainingSessions")=="positions/1" else {}),
                **({"trainingRest":True} if flags.get("failedSetRetry")=="explicit/1" and
                   flags.get("trainingSessions")=="positions/1" and flags.get("trainingRest")=="plan/1" else {}),
                trainingClock=flags.get("trainingClock") is True,
                **({"trainingMinutes":True} if flags.get("trainingClock") is True and
                   flags.get("trainingMinutes")=="explicit/1" else {}),
                checkBatch=flags.get("checkBatch") is True,
                trainingSteps=flags.get("trainingSteps") is True,
                stepCorrections=flags.get("stepCorrections") is True,
                assistant=flags.get("movementDescriptions") is True,
                review=flags.get("reviewConfirmation") is True and flags.get("movementDescriptions") is True,
                perMeal=flags.get("reviewMealRelease")=="per-meal-device",
                 **({"revisedPhotoMeal":True} if flags.get("revisedPhotoMeal")=="reviewed/1" and
                    flags.get("reviewMealTask")=="explicit/1" and
                    flags.get("movementDescriptions") is True and
                    flags.get("reviewMealRelease")=="per-meal-device" else {}),
                confirmedPhotoMeal=flags.get("confirmedPhotoMeal")=="single-use/1",
                **{name:True for name in ("reviewMealTask","photoMealTask","attemptDetails","failedSetRetry")
                   if flags.get(name)=="explicit/1"})


def uses_attempt_details(pairs):
    # Check the old value as well as its replacement. Deletions have no
    # outgoing value and a downgraded reader can project a partial record.
    return any(p["kind"]=="work" and p["action"]!="same" and
               any(v and ("side" in v or "failedReps" in v) for v in (p["local"],p["cloud"]))
               for p in pairs)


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
        db.execute("DELETE FROM diary_work_splits WHERE user_id=? AND (day<? OR ?)",
                   (UID,first,"training" not in target["scopes"]))
        db.execute("DELETE FROM diary_training_remainder WHERE user_id=? AND (day<? OR ?)",
                   (UID,first,"training" not in target["scopes"]))
        db.execute("DELETE FROM diary_retry_link WHERE user_id=? AND (day<? OR ?)",
                   (UID,first,"training" not in target["scopes"]))
        db.execute("DELETE FROM diary_training_positions WHERE user_id=? AND (day<? OR ?)",
                   (UID,first,"training" not in target["scopes"]))
        db.execute("DELETE FROM diary_planned_positions WHERE user_id=? AND (day<? OR ?)",
                   (UID,first,"training" not in target["scopes"]))
        release_window_waits(db,first,"schedule" not in target["scopes"])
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


def release_window_waits(db,first,all_days):
    db.execute("""DELETE FROM diary_training_holds WHERE user_id=? AND (day<? OR ?)
                  AND day IN (SELECT day FROM diary_auto_window_wait WHERE user_id=?)""",
               (UID,first,all_days,UID))


def disable(db):
    # Manual file transfers have separate consent. Do not remove their receipts.
    db.execute("DELETE FROM diary_outbox WHERE user_id=? AND json_extract(state,'$.auto') IS NOT NULL", (UID,))
    release_window_waits(db,"",True)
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


def _step_chains(db, plan):
    """Collect both sides up to the next acknowledged prescription.

    Even a deleted local row has a shared baseline. A previously synced
    actual, on the other hand, is independent of its now-shared successor.
    """
    day = plan["date"]
    links = dict(sync.step_links(db, UID, day))
    local = {p["id"]: p for p in plan["pairs"] if p["kind"] == "work"}
    if not local and not links:
        return
    remote = {p["remoteId"]: p for p in local.values()}
    bases = {lid: (fingerprint, server_hash) for lid, fingerprint, server_hash in db.execute(
        "SELECT local_id,fingerprint,server_hash FROM diary_base WHERE user_id=? AND day=? AND kind='work'",
        (UID, day))}
    links = {a:b for a,b in links.items() if a in local or b in local}
    require(all(a in local and b in local for a,b in links.items()),
            "有关联的训练余组尚未核对，请先检查本机记录。")
    roots = set(links) - set(links.values())
    visited = set()
    for key, first in local.items():
        if key not in bases and key not in roots:
            continue
        chain = [first]
        while True:
            current = chain[-1]
            child = local.get(links.get(current["id"]))
            cloud = current["cloud"]
            if cloud and cloud["completedSets"] == cloud["sets"] == 1:
                other = remote.get(digest(["remaining/1", day, current["remoteId"]])[:32])
                if other and other["cloud"] and other["id"] not in bases:
                    require(child is None or child is other)
                    child = other
            if not child:
                break
            require(child["id"] not in visited and child is not first and "group" not in child)
            visited.add(child["id"])
            chain.append(child)
        if len(chain) > 1:
            yield chain, bases.get(key)
    require(set(links.values()) <= visited)


def _continued_step(group, baseline):
    """Return the unambiguous direction, requiring the original prescription on the shorter side."""
    if not baseline:
        return None
    for index, step in enumerate(group):
        if step["action"] == "same":
            continue
        if not index:
            return None
        for short, long, signature, action in (("local","cloud",baseline[0],"pull"),
                                               ("cloud","local",baseline[1],"push")):
            pending = step[short]
            if not pending or pending["completedSets"] or pending.get("failed"):
                continue
            if any(p[short] for p in group[index+1:]):
                continue
            tail = [p[long] for p in group[index:]]
            if not all(tail) or tail[0]["completedSets"] != 1:
                continue
            if any(w["sets"] != 1 or w["completedSets"] != 1 or w.get("failed") for w in tail[:-1]):
                continue
            if sum(w["sets"] for w in tail) != pending["sets"]:
                continue
            # Never discard a concurrent change to the weight, rest, or reps.
            original = dict(pending, sets=index + pending["sets"])
            if digest(original) != signature:
                continue
            last = tail[-1]
            if last.get("failed") or (last["completedSets"] and last["sets"] != 1):
                continue
            if not last["completedSets"] and digest(dict(last,sets=original["sets"])) != signature:
                continue
            return action
        # A later difference in progress must never decide the first
        # disagreement between two already performed sets.
        return None
    return None


def _withdrawn_remainder(store, db, day, state):
    """Recognise only a *remote* stop; a desktop deletion grants nothing."""
    if state.get("partial") or any(x["kind"] == "work" for x in state["pushes"]):
        return None
    removed = [x for x in state["pulls"] if x["kind"] == "work"]
    if not removed or any(x["value"] is not None for x in removed):
        return None
    rows, hidden = sync.local(store, db, UID, one(state["config"], day))
    if any(d == day and k == "work" for d, k, _ in hidden):
        return None
    actual = {lid: row for (kind, lid), row in rows.get(day, {}).items() if kind == "work"}
    pending = [actual.get(x["id"]) for x in removed]
    if any(not x or x["completedSets"] or x.get("failed") for x in pending):
        return None
    def exercise(x):
        return x["name"], x.get("phase", "正式"), x.get("side"), bool(x.get("perSide"))
    failed = {exercise(x) for x in actual.values() if x.get("failed")}
    if not any(exercise(x) in failed for x in pending):
        return None
    previous = list(db.execute(
        "SELECT local_id,remote_id,fingerprint,server_hash FROM diary_base "
        "WHERE user_id=? AND day=? AND kind='work'", (UID,day)))
    if len(previous) != len(actual) or any(digest(actual.get(lid)) != fp for lid, _, fp, _ in previous):
        return None
    return digest(sorted((rid, signature) for _, rid, _, signature in previous))


def _restored_remainder(db, plan):
    """Only the exact, previously withdrawn ledger can reappear automatically."""
    proof = db.execute("SELECT version,fingerprint FROM diary_training_remainder WHERE user_id=? AND day=?",
                       (UID,plan["date"])).fetchone()
    if not proof or plan["version"] <= proof[0]:
        return False
    signatures = []
    for p in plan["pairs"]:
        if p["kind"] != "work":
            continue
        cloud = p["cloud"]
        if not cloud or "group" in p:
            return False
        if p["action"] == "same":
            if not p["local"]:
                return False
        elif p["action"] != "pull" or p["local"] or cloud["completedSets"] or cloud.get("failed"):
            return False
        signatures.append((p["remoteId"],digest(cloud)))
    return digest(sorted(signatures)) == proof[1]


def grouped_steps(db, plan, choices, consent):
    """Resolve an actual and its complete offline continuation as a unit."""
    issues = []
    restored = None
    for group, baseline in _step_chains(db, plan):
        if all(p["action"] == "pull" for p in group):
            continue
        if not features(db).get("trainingSteps"):
            issues.append(dict(date=plan["date"],kind="work",action="split",
                 token=digest(["pending-steps", plan["version"], group]),
                 local=[p["local"] for p in group if p["local"]],
                 cloud=[p["cloud"] for p in group if p["cloud"]],
                 label="当前日记暂不支持逐组同步，已暂停"))
            for p in group:
                p["action"]="defer"
            continue
        if all(p["action"] == "push" for p in group):
            continue
        if group[-1]["action"] == "pull" and all(p["action"] == "same" for p in group[:-1]):
            if restored is None:
                restored = _restored_remainder(db, plan)
            if restored:
                continue
        settled = [a["id"] for a,b in zip(group,group[1:]) if a["cloud"] and b["cloud"] and
                   a["cloud"]["completedSets"] == 1 and
                   b["remoteId"] == digest(["remaining/1",plan["date"],a["remoteId"]])[:32]]
        direction = _continued_step(group, baseline)
        if all(p["action"] == "same" for p in group) or direction:
            plan.setdefault("settledSteps", []).extend(settled)
            for p in group:
                if p["action"] != "same":
                    p["action"] = direction
            continue
        ids = [[p["id"],p["remoteId"]] for p in group]
        local = [p["local"] for p in group if p["local"]]
        cloud = [p["cloud"] for p in group if p["cloud"]]
        item = dict(date=plan["date"],kind="work",action="split",local=local,cloud=cloud,label="原计划和关联余组")
        token = digest([consent,plan["version"],ids,item])
        choice = choices.get(token)
        if choice == "local":
            # A timed plan cannot be restored by deleting its performed
            # rows one at a time. A legacy server must keep the conflict.
            index = next((i for i, p in enumerate(group)
                          if p["cloud"] and p["cloud"]["completedSets"] and
                          (not p["local"] or not p["local"]["completedSets"])), None)
            if index is not None:
                affected = [p["remoteId"] for p in group[index:] if p["cloud"]]
                if not features(db).get("stepCorrections"):
                    item["label"] = "私有日记需更新后才能恢复本机版本"
                    choice = None
                else:
                    plan.setdefault("stepCorrections", []).append(affected)
        if choice not in ("local","cloud"):
            issues.append({**item,"token":token})
        else:
            plan.setdefault("settledSteps",[]).extend(settled)
        for p in group:
            if choice in ("local","cloud") and p["action"] == "same" and settled:
                continue
            p["action"] = "push" if choice == "local" else "pull" if choice == "cloud" else "defer"
    return issues


def conflict_token(consent, version, item):
    # A remove/edit/revert sequence can restore all the visible values. Never
    # apply a previous selection to another day version or a renewed grant.
    return digest([consent,version,{k:v for k,v in item.items() if k!="token"}])


def split_plan(plan, cfg, choices, db, *, meal_context=None):
    """Keep unresolved pairs on their old baseline, even on partially synced days."""
    from . import diary_guard
    consent = diary_guard.stamp(db,UID)
    options = {}
    conflicts = grouped_steps(db,plan,choices,consent) if "training" in cfg["scopes"] else []
    for item in sync.summary([plan], cfg, 0)["changes"]:
        if item["action"] not in ("overlap", "conflict", "delete"):
            continue
        key = item["key"]
        if item["action"] == "delete":
            options[key] = "local" if item["local"] is None else "cloud"
        else:
            token = conflict_token(consent,plan["version"],item)
            if meal_context and item["kind"] == "meal":
                # Do not reuse a single-day decision for a paired change or
                # vice versa. The client still receives only an opaque token.
                token = digest([meal_context, token])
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
        if p["action"]=="defer":
            continue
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
    sync.consume_step_links(db,UID,day,state)
    diary_failed_set.seal_submitted(db,UID,day,state)
    keys = {(op["kind"],op["id"]) for op in state["pushes"]}
    if state.get("trainingMinutes"):
        for op in state["pushes"]:
            if (op["kind"],op["id"])==("slot","training"):
                sync.remember_window(db,UID,day,op["value"])
    for kind,lid,rid,signature,protected in state["bases"]:
        if (kind,rid) not in keys:
            continue
        when = "profile" if kind == "setting" else day
        db.execute("DELETE FROM diary_base WHERE user_id=? AND day=? AND kind=? AND local_id=?",
                   (UID,when,kind,lid))
        if signature != EMPTY:
            db.execute("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,?)",
                       (UID,when,kind,lid,rid,signature,signature,protected))


def hold_unacknowledged_deletions(db, day, state, visible):
    """Keep a first upload's identity when a local delete raced a cloud edit.

    A legacy service may lack batch receipts. If the same desktop-assigned
    ID exists there, do not import it as a fresh record or assume the delete
    won. An opaque marker unequal to any record's digest forces the ordinary
    conflict path until the owner decides. Never replace a real baseline.
    """
    sent = {(op["kind"],op["id"]) for op in state["pushes"] if op["value"] is not None}
    for kind,lid,rid,signature,protected in state["bases"]:
        if (kind not in records.TABLES or protected or lid!=rid or not DEVICE.fullmatch(lid)
                or (kind,rid) not in sent or (kind,rid) not in visible
                or records.local_id(db,UID,kind,lid) is not None):
            continue
        marker = digest(["unacknowledged-delete",day,kind,lid,signature])
        db.execute("INSERT OR IGNORE INTO diary_base VALUES(?,?,?,?,?,?,?,?)",
                   (UID,day,kind,lid,rid,marker,marker,0))


def mark_ready(db, day):
    db.execute("DELETE FROM diary_dirty WHERE user_id=? AND day=?", (UID,day))


class Cycle:
    """One bounded, serial pass. transport runs on a separate STA via a queue."""

    def __init__(self, store, config, transport, *, choices=None, active=lambda:True):
        self.store, self.cfg, self.transport = store, config, transport
        self.active = active
        self.choices = choices or {}
        self.conflicts, self.legacy, self.invalid, self.holds = [], set(), [], []
        self.check_meals = []
        self.wait_pairs = []
        self.meal_pairs = {}
        self.pair_index = {}
        self.pair_context = {}
        self.checked_pairs = set()
        self.wait_details = []
        self.wait_minutes = []
        self.wait_retries = []
        self.retry_metadata = None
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
            if action=="upload" and params.get("args",{}).get("operation")=="confirmedPhotoMeal":
                from . import diary_photo_dispatch
                require(self.flags.get("confirmedPhotoMeal") is True)
                if params["args"].get("completeMenu"):
                    require(self.flags.get("photoMealTask") is True)
                diary_photo_dispatch.before_send(db,params["args"])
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
            page_start = cursor
            for item in rows:
                records.fields(item, ("day","version"), ("day","version"))
                when = valid_day(item["day"])
                version = item["version"]
                require(when>cursor and when>=self.cfg["first"] and type(version) is int and 0<version<2**53)
                versions[when] = version
                cursor = when
            if self.flags.get("mealPairs") and "meals" in self.cfg["scopes"]:
                listed = body.get("paired")
                require(isinstance(listed,list) and len(listed)<=len(rows))
                for pair in listed:
                    records.fields(pair,("day","peer"),("day","peer"))
                    when,peer = valid_day(pair["day"]),valid_day(pair["peer"])
                    require(page_start<when<=cursor and when in versions and when not in self.pair_index and
                            when!=peer and self.cfg["first"]<=peer<=date.today().isoformat())
                    self.pair_index[when]=peer
            if not more:
                for when,peer in self.pair_index.items():
                    require(self.pair_index.get(peer)==when)
                return versions

    def candidates(self, versions):
        first = self.cfg["first"]
        with self.locked() as db:
            dirty = {r[0] for r in db.execute("SELECT day FROM diary_dirty WHERE user_id=?", (UID,))}
            existing = {r["day"]:r for r in db.execute(
                "SELECT * FROM diary_head WHERE user_id=? AND day>=?", (UID,first))}
            profile = sync.sync_scope(one(self.cfg,first),assistant=self.flags.get("assistant"))
            # An unchanged version skips download. A prior warning still
            # prevents the desktop from reporting all entries as verified.
            if "meals" in self.cfg["scopes"]:
                self.legacy.update(day for day,row in existing.items() if row["scope"]==profile and
                                   row["version"]==versions.get(day) and
                                   row["fingerprint"].startswith(sync.LEGACY_MEALS))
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
            if self.held_batch(day,state):
                return True
            rows,hidden = sync.local(self.store,db,UID,state["config"])
            changed = (sync.local_digest(rows.get(day,{}),hidden,day)!=state["localHash"]
                       or self.latest.get(day,0)!=state["version"]
                       or (self.flags.get("trainingMinutes") and not state.get("trainingMinutes")
                           and any(kind=="slot" and lid=="training" for kind,lid,*_ in state["bases"])))
            if not changed:
                packet = sync.outgoing(self.store,db,UID,pending["batch"],True)
        if changed:
            # Never resend an obsolete payload to recover its receipt.
            # If all pushed IDs and values are present in the read-back,
            # only those exact values become the prior shared baseline.
            remote=None
            if state["pushes"] and self.latest.get(day,0)>state["version"]:
                probe=None
                if self.flags.get("checkBatch") and any(op["kind"]=="work" or
                        (state.get("trainingMinutes") and op["kind"]=="slot" and op["id"]=="training")
                        for op in state["pushes"]):
                    require(DEVICE.fullmatch(pending["batch"]) and type(state["version"]) is int and state["version"]>=0)
                    probe=dict(batch=pending["batch"],version=state["version"])
                remote,_,applied=self.download(day,probe)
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
                    equal = all((p["kind"],p["id"]) not in hidden and
                                digest(values.get((p["kind"],p["id"])))==digest(p["value"])
                                for p in state["pushes"])
                    if (cloud["version"]>state["version"] and not cloud.get("warnings") and (applied or equal)):
                        remember_pushes(db,day,state)
                    elif state.get("failedRetries"):
                        # An interrupted write may already have been accepted
                        # and deliberately undone. Never infer rejection from
                        # absence of a marker on a reader that did not check.
                        if applied:
                            diary_failed_set.seal_submitted(db,UID,day,state)
                        elif applied is not False:
                            self.holds.append(day)
                            self.wait_retries.append(day)
                            return True
                    elif applied is None and cloud["version"]>state["version"]:
                        hold_unacknowledged_deletions(db,day,state,values.keys()-hidden)
                abort_outbox(db,day)
            return False
        self.send(day, packet)
        # Force another comparison in case previous replies were lost during resolution.
        return False

    def held_batch(self,day,state):
        # A hold on this date's training must not block a fresh meal-only batch.
        held = False
        for field, flag, affected in (("attemptDetails","attemptDetails",self.wait_details),
                                      ("trainingMinutes","trainingMinutes",self.wait_minutes),
                                      ("failedRetries","failedSetRetry",self.wait_retries)):
            if state.get(field) and not self.flags.get(flag):
                if day not in affected:
                    affected.append(day)
                held = True
        if held and day not in self.holds:
            self.holds.append(day)
        return held

    def send(self, day, packet, *, releases=None):
        if not packet["days"]:
            return
        require(len(packet["days"])==1 and packet["days"][0]["date"]==day and not packet["analysis"])
        extra={}
        if {"training","schedule"}.intersection(self.cfg["scopes"]):
            with self.locked() as db:
                pending=db.execute("SELECT state FROM diary_outbox WHERE batch=? AND day=? AND user_id=?",
                                   (packet["batch"],day,UID)).fetchone()
                require(pending)
                state=json.loads(pending[0])
                if state.get("trainingMinutes"):
                    require("schedule" in self.cfg["scopes"])
                    extra["trainingMinutes"]=1
                if self.held_batch(day,state):
                    return
                if state.get("failedRetries"):
                    if not diary_failed_set.verify_intents(db, UID, day, state):
                        self.holds.append(day)
                        self.wait_retries.append(day)
                        return
                    extra.update(failedSetRetry=1,failedRetries=state["failedRetries"])
                if state.get("stepCorrections") or state.get("workSplits") or state.get("attemptDetails"):
                    require("training" in self.cfg["scopes"])
                if state.get("stepCorrections"):
                    require(self.flags.get("stepCorrections"))
                    submitted = {c["id"]: c["value"] for c in packet["days"][0]["changes"] if c["kind"] == "work"}
                    seen = set()
                    for ids in state["stepCorrections"]:
                        require(0 < len(ids) <= 100 and ids[0] in submitted and not (submitted[ids[0]] or {}).get("completedSets"))
                        for i,key in enumerate(ids):
                            require(key not in seen and key in submitted)
                            if i:
                                require(submitted[key] is None and key == digest(["remaining/1",day,ids[i-1]])[:32])
                            seen.add(key)
                    extra["stepCorrections"] = state["stepCorrections"]
                if state.get("workSplits"):
                    require(self.flags.get("trainingSteps"),"私有日记暂不支持关联余组，已保留本机记录。")
                    expected=sync._linked_steps(db,UID,day,packet["days"][0]["changes"],state["bases"],state.get("settledSteps",()))
                    require(expected and expected==state["workSplits"])
                    extra["workSplits"]=expected
        response=self.request("upload",args=packet,**extra)
        if extra.get("failedSetRetry"):
            require(response.get("failedSetRetry")=="explicit/1","未收到失败重试的确认，请先核对。")
        if extra.get("trainingMinutes"):
            require(response.get("trainingMinutes")=="explicit/1","训练时长回执不完整，请稍后重试。")
        result=response.get("result")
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
            stopped = _withdrawn_remainder(self.store,db,day,state)
            status = sync.acknowledge(self.store, db, UID, result)
            if status["stale"]:
                if state.get("failedRetries") and receipt["status"]=="stale":
                    # Keep the original batch for a device-specific read-back.
                    # A duplicate receipt can be stale after a subsequent edit.
                    self.again=True
                    return
                if receipt["status"]=="ok" and state["pushes"] and receipt["version"]==state["version"]+1:
                    remember_pushes(db,day,state)
                abort_outbox(db,day)
                self.again=True
                return
            if any(x["kind"]=="work" for x in state["pulls"]+state["pushes"]):
                db.execute("DELETE FROM diary_training_remainder WHERE user_id=? AND day=?", (UID,day))
            if stopped:
                db.execute("INSERT INTO diary_training_remainder VALUES(?,?,?,?)",
                           (UID,day,receipt["version"],stopped))
            diary_failed_set.remember(db,UID,day,receipt["version"],state)
            if sync.needs_workout_readback(state):
                state["partial"]=True
                self.again=True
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
            if state["pushes"] and receipt["version"]==state["version"]+1 and self.conflicts:
                # This exact batch may have changed unrelated fields on the
                # same day. Display choices against its acknowledged version.
                from . import diary_guard
                consent = diary_guard.stamp(db,UID)
                for issue in self.conflicts:
                    if (issue["date"]==day and issue["action"] in ("conflict","overlap")
                            and issue["token"]==conflict_token(consent,state["version"],issue)):
                        issue["token"]=conflict_token(consent,receipt["version"],issue)
            self.incoming += len(state["pulls"])+accepted
            self.outgoing += len(state["pushes"])
            if state["pulls"] or "reviews" in state or accepted or clock_changed:
                db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
            mark_ready(db,day)

    def download(self, day, probe=None):
        cfg=one(self.cfg,day)
        permission=None
        args={**cfg,"known":{},"account":self.cfg["account"],"protocol":sync.PROTOCOL}
        extra={"assistant":1} if self.flags.get("assistant") and "reviews" in cfg["scopes"] else {}
        if extra and self.flags.get("perMeal") and "meals" in cfg["scopes"]:
            extra["reviewMeals"]=1
            if self.flags.get("reviewMealTask"):
                extra["menuLinks"]=1
                if self.flags.get("revisedPhotoMeal"):
                    from . import diary_guard
                    with self.locked() as db:
                        permission=diary_guard.stamp(db,UID)
                    if permission:
                        extra["revisedPhotoMeal"]=1
        if probe:
            extra["checkBatch"]=probe
        if not probe and self.flags.get("mealPairs") and "meals" in cfg["scopes"]:
            extra["mealPairs"]=1
        if self.flags.get("trainingMinutes") and "schedule" in cfg["scopes"]:
            extra["trainingMinutes"]=1
        if self.flags.get("failedSetRetry") and "training" in cfg["scopes"]:
            extra["failedSetRetry"]=1
            if self.flags.get("trainingSessions"):
                extra["trainingSessions"]=1
                if self.flags.get("trainingRest"):
                    extra["trainingRest"]=1
        reply=self.request("download",args=args,**extra)
        if extra.get("mealPairs"):
            from . import diary_pair
            diary_pair.remember(self,day,reply)
        if extra.get("revisedPhotoMeal"):
            require(reply.get("revisedPhotoMeal")=="reviewed/1","未收到单餐更正确认。")
        if extra.get("trainingSessions"):
            require(reply.get("trainingSessions")=="positions/1","未收到本次训练组次核对信息。")
        if extra.get("trainingRest"):
            require(reply.get("trainingRest")=="plan/1","未收到本次计划组次与休息依据。")
        if extra.get("failedSetRetry"):
            require(reply.get("failedSetRetry")=="explicit/1","未收到失败组核对信息。")
        if extra.get("trainingMinutes"):
            require(reply.get("trainingMinutes")=="explicit/1","私有日记尚未核对训练时长。")
        applied=None
        if probe is not None:
            if reply.get("applied")==probe and type(reply["applied"]["version"]) is int:
                applied=True
            elif (extra.get("failedSetRetry") and reply.get("checkedRetryBatch")==probe and
                  type(reply["checkedRetryBatch"]["version"]) is int and "applied" not in reply):
                applied=False
        data=reply.get("result")
        self.retry_metadata=diary_failed_set.extract(data, day, extra.get("failedSetRetry")==1,
                window=extra.get("trainingMinutes")==1,sessions=extra.get("trainingSessions")==1,
                planning=extra.get("trainingRest")==1)
        approvals=[]
        if isinstance(data,dict) and isinstance(data.get("days"),list):
            for cloud in data["days"]:
                if not isinstance(cloud,dict) or "releasedMeals" not in cloud:
                    continue
                require(extra.get("reviewMeals")==1 and len(data["days"])==1)
                from . import diary_assistant
                approvals=diary_assistant.checked_releases(cloud,cloud.pop("releasedMeals"),day,
                                                          menu_links=extra.get("menuLinks")==1,
                                                          correction_grant=permission)
        # A paired correction can stop before the normal comparison. Report
        # a warning only for the requested, indexed day of this exact grant.
        if (extra.get("mealPairs") and day in self.pair_index and isinstance(data,dict)
                and isinstance(data.get("days"),list) and len(data["days"])==1):
            row=data["days"][0]
            if isinstance(row,dict) and row.get("warnings")==["legacy-meals"]:
                sync.require_site(data)
                require(data["account"]==self.cfg["account"] and data["origin"]==self.cfg["origin"]
                        and sync.parse_config(data)==cfg and row.get("date")==day
                        and type(row.get("version")) is int and row["version"]==self.latest[day])
                self.legacy.add(day)
        return data,approvals,applied

    def process(self, day):
        from . import diary_photo_dispatch
        if day in self.wait_pairs:
            # Today runs first. A pending receipt on its peer can otherwise
            # block that same peer on every restart. Drain only pre-existing
            # automatic batches, then re-read both dates from a fresh index.
            with self.locked() as db:
                pending = db.execute("SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?",
                                     (UID,day)).fetchone()
            if pending:
                if not self.resume(day):
                    self.again=True
            elif day in self.pair_index and self.pair_index[day] not in self.meal_pairs:
                # The reciprocal index is validated in index(). An old daily
                # total suppresses *both* hints. Inspect this in-scope candidate
                # for its warning only, never commit either side of the pair.
                self.download(day)
            return
        cfg = one(self.cfg,day)
        if self.resume(day):
            return
        data,releases,_ = self.download(day)
        if day in self.pair_index or day in self.meal_pairs:
            from . import diary_pair
            if not diary_pair.receive(self,day,data):
                return
        with self.locked() as db:
            # The user may have saved a new photo estimate during the download.
            # Don't advance its comparison point before the single-use pass.
            if diary_photo_dispatch.pending(db, UID, day):
                self.again=True
                return
            if db.execute("SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?", (UID,day)).fetchone():
                self.holds.append(day)
                return
            config,plans,blocked = sync.compare(self.store,db,UID,{**cfg,"bundle":data})
            if blocked and self.retry_metadata:
                self.retry_metadata.pop("projection",None)
            if not plans:
                mark_ready(db,day)
                return
            plan=plans[0]
            if "schedule" in config["scopes"]:
                if self.flags.get("trainingMinutes"):
                    plan["trainingMinutes"]=True
                elif sync.has_window(db,UID,plan):
                    self.wait_minutes.append(day)
            if "training" in config["scopes"] and uses_attempt_details(plan["pairs"]):
                if self.flags.get("attemptDetails"):
                    plan["attemptDetails"]=True
                else:
                    self.wait_details.append(day)
            if "training" in config["scopes"] and not diary_failed_set.prepare(
                    db,UID,plan,self.retry_metadata):
                self.wait_retries.append(day)
            waiting=day in self.wait_minutes or day in self.wait_details or day in self.wait_retries
            capability_only=waiting and not plan.get("trainingTimeHeld") and not any(
                p["kind"]=="slot" and p["id"]=="training" and p["action"] in ("conflict","defer")
                for p in plan["pairs"])
            if waiting:
                self.holds.append(day)
                db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)",(UID,day))
                # Do not present a conflict against an incomplete projection.
                # An unrelated meal can still proceed on the same day.
                plan["pairs"]=[p for p in plan["pairs"] if p["kind"]!="work" and
                               not (p["kind"]=="slot" and p["id"]=="training")]
                plan.pop("attemptDetails",None)
                plan.pop("failedRetries",None)
                plan.pop("retryMetadata",None)
                if "trainingTimeHeld" in plan:
                    plan["trainingTimeHeld"]=True
            plan,options,issues = split_plan(plan,config,self.choices,db,meal_context=self.pair_context.get(day))
            self.conflicts.extend(issues)
            if waiting:
                plan["partial"]=True
            # Even if no other operation can commit, an unresolved or
            # ambiguous clock must retire the stale local reminder now.
            if plan.get("trainingTimeHeld") and sync.hold_training(db,UID,day,True):
                if capability_only:
                    db.execute("INSERT INTO diary_auto_window_wait VALUES(?,?)",(UID,day))
                db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
            if plan.get("trainingTimeHeld") and not capability_only:
                db.execute("DELETE FROM diary_auto_window_wait WHERE user_id=? AND day=?",(UID,day))
            if "meals" in config["scopes"] and plan["version"] and "legacy-meals" in plan["warnings"]:
                self.legacy.add(day)
            if "check-meals" in plan["warnings"] and day not in self.check_meals:
                self.check_meals.append(day)
            if ((issues or waiting and not releases or "check-meals" in plan["warnings"])
                    and "reviews" not in plan
                    and not any(p["action"]!="same" or "group" in p for p in plan["pairs"])):
                db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (UID,day))
                return
            if releases:
                # A lost receipt before the protected pull must trigger
                # a new owner-checked read, not silently mark this day up to date.
                plan["releaseRead"]=True
                if any(i["kind"]=="meal" for i in issues):
                    releases=[]
            packet = sync.stage(self.store,db,UID,config,[plan],options,device=self.cfg["device"],
                                assistant=self.flags.get("assistant",False),training_steps=self.flags.get("trainingSteps",False))
        self.send(day,packet,releases=releases)

    def run(self):
        # Only a fresh owner/device/scope-checked read may unlock writes.
        self.latest = self.index()
        with self.locked() as db:
            previous=features(db)
            if previous!=self.flags:
                if ("training" in self.cfg["scopes"] and any(self.flags.get(x) and not previous.get(x)
                                                             for x in ("failedSetRetry","trainingSessions","trainingRest"))):
                    db.execute("INSERT OR IGNORE INTO diary_dirty SELECT user_id,day FROM diary_head "
                               "WHERE user_id=? AND day>=?",(UID,self.cfg["first"]))
                if ("schedule" in self.cfg["scopes"] and
                        (self.flags.get("trainingClock") and not previous.get("trainingClock") or
                         self.flags.get("trainingMinutes")!=previous.get("trainingMinutes"))):
                    db.execute("INSERT OR IGNORE INTO diary_dirty SELECT user_id,day FROM diary_head "
                               "WHERE user_id=? AND day>=?",(UID,self.cfg["first"]))
                if ({"meals","reviews"}<=set(self.cfg["scopes"]) and
                        any(self.flags.get(k) and not previous.get(k) for k in ("perMeal","revisedPhotoMeal"))):
                    # Re-evaluate protected rows once after an upgrade, even if
                    # ordinary snapshots already have the current version.
                    db.execute("INSERT OR IGNORE INTO diary_dirty SELECT user_id,day FROM diary_reviews "
                               "WHERE user_id=? AND source='diary' AND day>=?", (UID,self.cfg["first"]))
                db.execute("INSERT OR REPLACE INTO diary_features VALUES(?,?)",(UID,encode(self.flags)))
        if "reviews" in self.cfg["scopes"]:
            from . import diary_assistant
            diary_assistant.deliver(self)
        from . import diary_photo_dispatch
        diary_photo_dispatch.deliver(self)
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
                    invalid=self.invalid,legacy=sorted(self.legacy,reverse=True),holds=self.holds,checkMeals=self.check_meals,again=self.again,
                    **({"waitAttempts":self.wait_details} if self.wait_details else {}),
                    **({"waitRetries":self.wait_retries} if self.wait_retries else {}),
                    **({"waitPairs":self.wait_pairs} if self.wait_pairs else {}),
                    **({"waitMinutes":self.wait_minutes} if self.wait_minutes else {}))
