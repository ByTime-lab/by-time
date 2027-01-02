"""Consent-gated, per-day three-way merge. No outbound networking or access tokens."""
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import re
from uuid import uuid4

from . import diary_records as records, diary_reviews
from .diary_records import SCOPES, NAMES, require, fields, KEY_RE

PROTOCOL="bytime/1"
ORIGIN=re.compile(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)*\.chatgpt\.site")
DIGEST=re.compile(r"[a-f0-9]{64}")
SCHEMA="""
CREATE TABLE IF NOT EXISTS diary_consent(
 user_id INTEGER PRIMARY KEY REFERENCES users(id), origin TEXT NOT NULL, account TEXT NOT NULL, granted TEXT NOT NULL
);
-- A desktop slot cannot represent multiple simultaneous sources. Keep
-- its merge baseline intact, but never act on the last clock while held.
CREATE TABLE IF NOT EXISTS diary_training_holds(
 user_id INTEGER NOT NULL REFERENCES diary_consent(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, PRIMARY KEY(user_id,day)
);
-- Only remember whether the agreed slot carried an explicit duration.
-- A reduced projection cannot prove a subsequent removal of that value.
CREATE TABLE IF NOT EXISTS diary_window_baseline(
 user_id INTEGER NOT NULL REFERENCES diary_consent(user_id) ON DELETE CASCADE,
 day TEXT NOT NULL, PRIMARY KEY(user_id,day)
);
CREATE TABLE IF NOT EXISTS diary_work_splits(
 user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,day TEXT NOT NULL,
 actual INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
 remainder INTEGER NOT NULL UNIQUE REFERENCES workouts(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS diary_remainder_version(
 actual INTEGER PRIMARY KEY REFERENCES diary_work_splits(actual) ON DELETE CASCADE,
 version TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS diary_split_redate AFTER UPDATE OF date ON workouts WHEN NEW.date<>OLD.date
BEGIN
 DELETE FROM diary_work_splits WHERE actual=OLD.id OR remainder=OLD.id;
END;
CREATE TABLE IF NOT EXISTS diary_base(
 user_id INTEGER NOT NULL REFERENCES users(id),day TEXT NOT NULL,kind TEXT NOT NULL,
 local_id TEXT NOT NULL, remote_id TEXT NOT NULL, fingerprint TEXT NOT NULL, server_hash TEXT NOT NULL, protected INTEGER NOT NULL,
 PRIMARY KEY(user_id,day,kind,local_id),UNIQUE(user_id,day,kind,remote_id)
);
CREATE TABLE IF NOT EXISTS diary_head(
 user_id INTEGER NOT NULL REFERENCES users(id),day TEXT NOT NULL, scope TEXT NOT NULL,
 version INTEGER NOT NULL, fingerprint TEXT NOT NULL, synced TEXT NOT NULL,
 PRIMARY KEY(user_id,day)
);
CREATE TABLE IF NOT EXISTS diary_outbox(
 user_id INTEGER NOT NULL REFERENCES users(id),batch TEXT NOT NULL,day TEXT NOT NULL,
 state TEXT NOT NULL, PRIMARY KEY(user_id,day)
);
""" + diary_reviews.SCHEMA
for _event, _row in (("INSERT","NEW"),("DELETE","OLD")):
    SCHEMA += f"""
    CREATE TRIGGER IF NOT EXISTS diary_training_hold_{_event} AFTER {_event} ON diary_training_holds
    BEGIN
        INSERT INTO daily_task_revisions VALUES({_row}.user_id,{_row}.day,'training',lower(hex(randomblob(16))))
        ON CONFLICT(user_id,date,task) DO UPDATE SET revision=excluded.revision;
        UPDATE reminder_delivery SET superseded=superseded+1
        WHERE user_id={_row}.user_id AND date={_row}.day AND task='training'
        AND EXISTS (SELECT 1 FROM reminder_state WHERE user_id={_row}.user_id AND date={_row}.day
                    AND task='training' AND status='later');
    END;
    """
EMPTY="absent"
# A comparable snapshot can still have the old, inseparable daily meal total.
# Keep this local-only tag distinct from EMPTY (retry) and from a clean digest.
LEGACY_MEALS="legacy-meals:"


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(",",":"))


def canonical(x):
    if isinstance(x,dict):
        return {k:canonical(v) for k,v in x.items()}
    if isinstance(x,list):
        return [canonical(v) for v in x]
    if isinstance(x,float) and x.is_integer():
        return int(x)
    return x


def digest(x):
    return sha256(encode(canonical(x)).encode()).hexdigest() if x is not None else EMPTY


def sync_scope(config, assistant=False):
    # A snapshot from a pre-assistant client omits move descriptions even
    # when the source day version is current. Re-read those dates just once.
    profile = [config["scopes"],config["analysis"]]
    if assistant and "reviews" in config["scopes"]:
        profile.append("review-assistant/1")
    if "schedule" in config["scopes"]:
        profile.append("training-clock/1")
    return digest(profile)


def local_digest(rows,hidden,day):
    return digest([sorted((k,i,v) for (k,i),v in rows.items()),
                   sorted((k,i) for d,k,i in hidden if d==day)])


def site_hint(directory):
    """Optional local default, never included in a build or pushed to the project."""
    file=directory/"diary-site.txt"
    if file.is_file() and file.resolve().parent==directory.resolve() and file.stat().st_size<256:
        origin=file.read_text(encoding="utf-8-sig").strip().rstrip("/")
        if ORIGIN.fullmatch(origin):
            return origin
    return ""


def require_site(obj):
    require(obj.get("protocol")==PROTOCOL and isinstance(obj.get("origin"),str) and
            ORIGIN.fullmatch(obj["origin"]) and isinstance(obj.get("account"),str)
            and DIGEST.fullmatch(obj["account"]),"请使用已登录的步时私有站点生成连接信息。")


def authorize(db,uid,obj):
    require_site(obj)
    current=db.execute("SELECT origin,account FROM diary_consent WHERE user_id=?",(uid,)).fetchone()
    if current:
        require(tuple(current)==(obj["origin"],obj["account"]),"站点或账号不同，请切回已授权账号。")
    else:
        require(obj.get("confirm") is True,"请先确认私有日记账号。")
        db.execute("INSERT INTO diary_consent VALUES(?,?,?,?)",(uid,obj["origin"],obj["account"],stamp()))


def parse_config(obj):
    from .store import day
    require(isinstance(obj,dict))
    first,last=day(obj.get("first")),day(obj.get("last"))
    require(0<=(date.fromisoformat(last)-date.fromisoformat(first)).days<31,"每次请选择一至三十一天。")
    scopes=obj.get("scopes")
    require(isinstance(scopes,list) and 1<=len(scopes)<=len(SCOPES) and
            all(isinstance(s,str) and s in SCOPES for s in scopes) and len(set(scopes))==len(scopes),
            "请至少选择一类日记。")
    require(type(obj.get("analysis")) is bool)
    return dict(first=first,last=last,scopes=sorted(scopes),analysis=obj["analysis"])


def status(db,uid):
    from . import training_methods, training_planner, performance
    labels={**training_planner.BODY_PARTS, **{k:v["name"] for k,v in training_planner.GOAL_BY_ID.items()},
            **{k:v[0] for k,v in training_planner.SPLITS.items()}, **{k:v["name"] for k,v in training_methods.BY_ID.items()},
            **{k:v["title"]+"（"+v["unit"]+"）" for k,v in performance.METRICS.items()}, "auto":"自动匹配",**records.next_meal.EQUIPMENT}
    auth=db.execute("SELECT origin,account,granted FROM diary_consent WHERE user_id=?",(uid,)).fetchone()
    pending=db.execute("SELECT batch,count(*) AS days FROM diary_outbox WHERE user_id=? "
                       "AND json_extract(state,'$.auto') IS NULL GROUP BY batch",(uid,)).fetchall()
    from .store import FOOD_MAP, diet_patterns
    labels.update({v["id"]:v["title"] for v in diet_patterns.library()["patterns"]})
    return dict(protocol=PROTOCOL,labels=labels,foods={k:f["name"] for k,f in FOOD_MAP.items()},connection=dict(auth) if auth else None,pending=[dict(r) for r in pending],
                last=db.execute("SELECT max(synced) FROM diary_head WHERE user_id=?",(uid,)).fetchone()[0])


def local(store,db,uid,config):
    return records.collect(store,db,uid,config["first"],config["last"],config["scopes"],config["analysis"])


def changes_request(store,db,uid,config):
    rows,hidden=local(store,db,uid,config)
    profile=sync_scope(config)
    known={}
    for r in db.execute("SELECT * FROM diary_head WHERE user_id=? AND day BETWEEN ? AND ?",
                        (uid,config["first"],config["last"])):
        d=r["day"]
        if "goals" in config["scopes"] and d==date.today().isoformat():
            continue
        if "reviews" in config["scopes"] and not diary_reviews.visible(db, uid, d):
            # Re-authorising a previously hidden day must retrieve a full
            # snapshot, even when its public diary version has not changed.
            continue
        if r["scope"]==profile and r["fingerprint"]==local_digest(rows.get(d,{}),hidden,d):
            known[d]=r["version"]
    return {**config,"known":known}


def match_value(kind,v):
    if kind=="meal":
        # A legacy direct-ingredient meal and its dish projection may have the same weighed portions.
        if v.get("dishes") and all(d.get("items") and not d.get("yieldGrams") and not d.get("ingredients")
                                   and not d.get("amountSource") for d in v["dishes"]):
            return digest([v["slot"],sorted((i["foodId"],i["grams"]) for d in v["dishes"] for i in d["items"])])
    return digest(v)


def workout_identity(v):
    """Loose link only for first contact with legacy rows missing exercise details."""
    core = ("name", "phase", "measure", "sets", "completedSets", "reps", "kg", "seconds",
            "distanceM", "perSide", "failed", "side", "failedReps")
    return digest([v.get(k) for k in core])


def check_review_collisions(db, uid, day, fresh, reviews, local_hidden, remote_hidden):
    """Only compare unpaired, first-contact rows. Never infer a deletion from a hidden entry."""
    by_slot = {rid: r["slot"] for r in reviews if r["kind"] == "餐食照片" for rid in r["recordIds"]}
    reviewed = {rid for r in reviews if r["kind"] == "训练内容" for rid in r["recordIds"]}
    # Photo estimates excluded by the grant cannot be shown or sent in a conflict.
    # Hold the possible counterpart for a manual exchange with explicit consent.
    cloud_slots = {by_slot.get(rid) for k, rid in remote_hidden if k == "meal"}
    local_slots = set()
    if any(k == "meal" for k, _ in local_hidden):
        for stable, revision, name in db.execute("""SELECT i.stable_id, v.revision, m.name FROM meals m
            JOIN meal_revisions v ON v.meal_id=m.id LEFT JOIN diary_identity i
            ON m.user_id=i.user_id AND i.kind='meal' AND i.local_id=CAST(m.id AS TEXT)
            WHERE m.user_id=? AND m.date=?""", (uid, day)):
            if ("meal", records.hidden_meal_key(stable, revision)) in local_hidden:
                local_slots.add(records.meal_plans.canonical_slot(name, None))
    buckets = {}
    held = False
    for p in fresh:
        if p["action"] not in ("push", "pull") or "group" in p:
            continue
        v = p["local"] or p["cloud"]
        if p["kind"] == "meal":
            slots = cloud_slots if p["local"] else local_slots
            slot=records.meal_plans.canonical_slot(v.get("mealName",v["slot"]), None)
            if slots and (slot is None or slot in slots or None in slots):
                p["held"] = held = True
                continue
            sig = ("meal", slot or "其他")
        elif p["kind"] == "work" and reviewed and v["completedSets"]:
            sig = ("work", diary_reviews.exercise_key(v["name"]), v["phase"], v["measure"])
        else:
            continue
        buckets.setdefault(sig, []).append(p)
    for sig, items in buckets.items():
        if not any(p["local"] for p in items) or not any(p["cloud"] for p in items):
            continue
        if not any((records.has_analysis("meal", p["local"] or p["cloud"]) or
                    p["cloud"] and p["remoteId"] in by_slot) if sig[0] == "meal"
                   else p["cloud"] and p["remoteId"] in reviewed for p in items):
            continue
        for p in items:
            p["group"] = day + "/review/" + digest(sig)
    return held


def _dose_class(value):
    kind = "failed" if value.get("failed") else "actual" if value["completedSets"] else "plan"
    return diary_reviews.exercise_key(value["name"]), value["measure"], value["phase"], kind


def _reserve_equal_steps(remaining, remote_rows, local_steps, suffixes, blocked, pairs):
    """Break ties between identical single sets without retaining a revoked identity.

    Projection order is the recorded order on each side. Match *only* exact
    values at the same position first. Otherwise a changed second set in
    [a,b,b] can steal the third set's identity on reconnection. A different
    load still goes through the ordinary explicit overlap decision.
    """
    def positions(rows, excluded):
        by_class = {}
        for (kind, key), value in rows.items():
            if (kind == "work" and key not in excluded and (kind, key) not in blocked and
                    value["sets"] == value["completedSets"] == 1):
                by_class.setdefault(_dose_class(value), []).append((kind, key))
        return by_class
    cloud = positions(remote_rows, suffixes)
    changed_local, changed_cloud = set(), set()
    for signature, left in positions(remaining, local_steps).items():
        right = cloud.get(signature, ())
        if len(left) < 2 or len(left) != len(right):
            continue
        for local, remote in zip(left, right):
            if match_value("work", remaining[local]) == match_value("work", remote_rows[remote]):
                pairs.append(("work", local[1], remote[1], EMPTY, EMPTY,
                              remaining.pop(local), remote_rows.pop(remote)))
            elif workout_identity(remaining[local]) != workout_identity(remote_rows[remote]):
                # An old import can omit just rest or effort. Leave these
                # equal-dose rows available to match complete details first.
                # Comparing the unordered loads would silently hide a swap.
                # Leave these unmatched for the ordered overlap preview.
                changed_local.add(local)
                changed_cloud.add(remote)
    return changed_local, changed_cloud


def check_unmatched_sets(day, fresh, reserved):
    """After an identity reset a changed load can be the same set.

    Exact occurrences have already been matched once. Do not collapse
    unrelated warmups into working sets, or plans into performed work.
    Only compare unmatched rows outside an active continuation.
    """
    groups = {}
    for p in fresh:
        if p["kind"] != "work" or "group" in p or p["remoteId"] in reserved:
            continue
        value = p["cloud"] or p["local"]
        groups.setdefault(_dose_class(value), []).append(p)
    for sig, items in groups.items():
        if not any(p["local"] for p in items) or not any(p["cloud"] for p in items):
            continue
        # Replacing multiple individual steps can detach an existing
        # scheduled movement. Preserve identifiers for one-to-one changes.
        key = day + "/dose/" + digest([sig, sorted((p["id"], p["remoteId"]) for p in items)])
        for p in items:
            p["group"] = key


def _step_partition(day, baseline, local_rows, remote_rows, links, blocked, protected, analysis):
    """Never expose part of a private exercise or absorb an unrelated, identical set.

    Acknowledged rows are independent. Only a *new* successor belongs to its
    predecessor. On first contact both sides must still be able to match an
    equivalent occurrence after the prior grant and identities were removed.
    """
    owners = {r["local_id"]:r["remote_id"] for r in baseline if r["kind"] == "work"}
    shared = set(owners.values())
    excluded = {r["remote_id"] for r in baseline if r["kind"] == "work" and r["protected"] and not analysis}
    excluded.update(owners.get(i,i) for k,i in blocked if k == "work")
    excluded.update(i for k,i in protected if k == "work")
    candidates = {i for k,i in remote_rows if k == "work"} | excluded
    candidates.update(owners.get(i,i) for k,i in local_rows if k == "work")
    candidates.update(shared)
    neighbours = {}
    for key in candidates:
        child = digest(["remaining/1",day,key])[:32]
        if child in candidates and child not in shared:
            neighbours.setdefault(key,set()).add(child)
            neighbours.setdefault(child,set()).add(key)
    for a,b in links.items():
        left, right = owners.get(a,a), owners.get(b,b)
        neighbours.setdefault(left,set()).add(right)
        neighbours.setdefault(right,set()).add(left)

    def connected(seeds):
        todo, seen = list(seeds), set(seeds)
        while todo:
            for other in neighbours.get(todo.pop(),()):
                if other not in seen:
                    todo.append(other)
                    seen.add(other)
        return seen

    if excluded:
        withheld = connected(excluded)
        protected.update(("work",key) for key in withheld)
        blocked.update(("work",lid) for lid,rid in owners.items() if rid in withheld)
        blocked.update(("work",key) for key in withheld if key not in shared)
        for key in withheld:
            remote_rows.pop(("work",key),None)
        for k,i in blocked:
            if k == "work":
                local_rows.pop((k,i),None)
    return connected(shared | {owners.get(a,a) for a in links}) - shared


def merge_day(db,uid,day,config,local_rows,hidden,remote):
    from .store import day as valid_day
    selected={k for s in config["scopes"] for k in SCOPES[s]}
    require(valid_day(day)==day and config["first"]<=day<=config["last"])
    is_today=day==date.today().isoformat()
    if not is_today:
        selected.discard("setting")
    fields(remote,("date","version","records","hidden","warnings","profileHash","reviews"),("date","version","records"))
    if "profileHash" in remote:
        require("setting" in selected and isinstance(remote["profileHash"],str) and DIGEST.fullmatch(remote["profileHash"]))
    warnings=remote.get("warnings",[])
    require(isinstance(warnings,list) and all(v=="legacy-meals" for v in warnings))
    if "legacy-meals" in warnings:
        selected.difference_update(("meal","complete"))
        local_rows={k:v for k,v in local_rows.items() if k[0] in selected}
    require(type(remote["version"]) is int and 0<=remote["version"]<2**53 and remote["date"]==day)
    prior=db.execute("SELECT version FROM diary_head WHERE user_id=? AND day=?",(uid,day)).fetchone()
    require(not prior or remote["version"]>=prior[0],"日记包比上次同步的版本更早，请重新读取。")
    require(isinstance(remote["records"],list) and isinstance(remote.get("hidden",[]),list) and
            len(remote["records"])+len(remote.get("hidden",[]))<=2000)
    blocked={(k,i) for d,k,i in hidden if d==day}
    protected=set()
    for entry in remote.get("hidden",[]):
        fields(entry,("kind","id"),("kind","id"))
        if "legacy-meals" in warnings and entry["kind"] in ("meal","complete"):
            continue
        require(entry["kind"] in selected and isinstance(entry["id"],str) and KEY_RE.fullmatch(entry["id"]))
        protected.add((entry["kind"],entry["id"]))
    remote_rows={}
    for item in remote["records"]:
        fields(item,("kind","id","value"),("kind","id","value"))
        kind,key,v=item["kind"],item["id"],item["value"]
        require(isinstance(kind,str) and kind in selected and v is not None)
        records.check_value(kind,key,v,day,config["analysis"])
        require((kind,key) not in remote_rows and (kind,key) not in protected,"日记里存在重复编号。")
        remote_rows[kind,key]=v
    local_rows=local_rows.copy()
    pairs=[]
    # Profile preferences persist when today's date rolls over. Nutrient targets remain dated.
    baseline = list(db.execute("SELECT * FROM diary_base WHERE user_id=? AND ((day=? AND kind<>'setting') "
                               "OR (day='profile' AND kind='setting' AND ?)) ORDER BY kind,local_id",(uid,day,is_today)))
    links = dict(step_links(db,uid,day)) if "work" in selected else {}
    suffixes = (_step_partition(day,baseline,local_rows,remote_rows,links,blocked,protected,config["analysis"])
                if "work" in selected else set())
    unmatched_local=blocked.copy()
    unmatched_cloud=protected.copy()
    for r in baseline:
        kind,lid,rid=r["kind"],r["local_id"],r["remote_id"]
        if kind not in selected:
            continue
        unmatched_local.discard((kind,lid))
        unmatched_cloud.discard((kind,rid))
        a,b=local_rows.pop((kind,lid),None),remote_rows.pop((kind,rid),None)
        if (kind,lid) in blocked or (kind,rid) in protected or (r["protected"] and not config["analysis"]):
            continue
        pairs.append((kind,lid,rid,r["fingerprint"],r["server_hash"],a,b))
    # Pair each occurrence once, reserving exact IDs before equivalent entries. Only then
    # try a coarser key for old imports. Missing details require an explicit conflict choice.
    remaining={k:v for k,v in local_rows.items() if k not in protected}
    for key in list(remaining):
        if key in remote_rows:
            kind,lid=key
            pairs.append((kind,lid,lid,EMPTY,EMPTY,remaining.pop(key),remote_rows.pop(key)))
    local_steps = set(links.values())
    ordered_local, ordered_cloud = _reserve_equal_steps(
        remaining, remote_rows, local_steps | set(links), suffixes, blocked, pairs)
    for loose in (False,True):
        candidates={}
        for (kind,rid),b in remote_rows.items():
            # Independently numbered servings may be two real meals. Compare
            # them after privacy exclusions, with the option to retain both.
            if kind=="work" and (rid in suffixes or (kind,rid) in ordered_cloud):
                continue
            if kind=="meal" or kind not in records.TABLES or loose and kind!="work" or (kind,rid) in blocked:
                continue
            sig=workout_identity(b) if loose else match_value(kind,b)
            candidates.setdefault((kind,sig),[]).append(rid)
        for (kind,lid),a in list(remaining.items()):
            if kind=="work" and (lid in local_steps or (kind,lid) in ordered_local):
                continue
            if kind=="meal" or kind not in records.TABLES or loose and kind!="work":
                continue
            sig=workout_identity(a) if loose else match_value(kind,a)
            matches=candidates.get((kind,sig))
            if matches:
                rid=matches.pop(0)
                remaining.pop((kind,lid))
                pairs.append((kind,lid,rid,EMPTY,EMPTY,a,remote_rows.pop((kind,rid))))
    for (kind,lid),a in remaining.items():
        pairs.append((kind,lid,lid,EMPTY,EMPTY,a,None))
    for (kind,rid),b in remote_rows.items():
        if (kind,rid) not in blocked:
            # Server IDs are scoped to a date. Local identities span the entire table.
            # Give independent days independent keys even when the same ID is reused.
            lid=digest([day,kind,rid]) if kind in records.TABLES else rid
            pairs.append((kind,lid,rid,EMPTY,EMPTY,None,b))

    result=[]
    fresh=[]
    for kind,lid,rid,base,remote_base,a,b in pairs:
        left,right=digest(a),digest(b)
        if left==right or (left==base and right==remote_base) or (
                base==EMPTY and a is not None and b is not None and match_value(kind,a)==match_value(kind,b)):
            action="same"
        elif base!=EMPTY and (a is None or b is None):
            action="delete" if left==base or right==remote_base else "conflict"
        elif left==base:
            action="pull"
        elif right==remote_base:
            action="push"
        else:
            action="conflict"
        result.append(dict(kind=kind,id=lid,remoteId=rid,action=action,local=a,cloud=b))
        if base==EMPTY and (a is None or b is None):
            fresh.append(result[-1])
    # A grouped log and the same sets typed one at a time have no 1:1 identifier.
    # Never silently add their volumes or discard the per-set detail.
    groups={}
    for p in result:
        if p["kind"]!="work" or p["action"] not in ("push","pull") or (p["local"] and p["cloud"]):
            continue
        if p["remoteId"] in suffixes or p["id"] in local_steps:
            continue
        v=p["local"] or p["cloud"]
        if v.get("failed") or v["completedSets"] not in (0,v["sets"]):
            continue
        sig=workout_identity(dict(v,sets=1,completedSets=int(bool(v["completedSets"]))))
        groups.setdefault(sig,[]).append(p)
    for sig,items in groups.items():
        counts=[sorted(p[k]["sets"] for p in items if p[k]) for k in ("local","cloud")]
        if all(counts) and counts[0]!=counts[1] and sum(counts[0])==sum(counts[1]):
            for p in items:
                p["group"]=day+"/group/"+sig
    held=check_review_collisions(db,uid,day,fresh,remote.get("reviews",[]),unmatched_local,unmatched_cloud)
    check_unmatched_sets(day, fresh, suffixes | local_steps)
    records.meal_plans.flag_overlaps(day,fresh)
    if held:
        result=[p for p in result if not p.get("held") and p["kind"]!="complete"]
    # A changed meal list always invalidates a previous "finished" flag, unless copying an entire new day.
    meals=[r for r in result if r["kind"]=="meal"]
    complete=next((r for r in result if r["kind"]=="complete"),None)
    if complete and any(r["action"]!="same" for r in meals) and (
        any(r["local"] for r in meals) and any(r["cloud"] for r in meals) or
        any(r["action"] in ("delete","conflict") for r in meals)
    ):
        complete["action"]="clear"
    return result,held


def compare(store,db,uid,payload):
    from .store import day as valid_day
    bundle=payload.get("bundle")
    require(isinstance(bundle,dict))
    authorize(db,uid,bundle)
    config=parse_config(payload)
    require(parse_config(bundle)==config,"两端的日期范围或同步类别不同，请重新核对。")
    if "goals" in config["scopes"] and "profileDate" in bundle:
        require(bundle["profileDate"]==date.today().isoformat(),"两端的当前日期不同。请先取消同步目标，日期一致后再试。")
    requested=changes_request(store,db,uid,config)
    rows,hidden=local(store,db,uid,config)
    require(isinstance(bundle.get("days"),list) and len(bundle["days"])<=31)
    known=bundle.get("unchanged",{})
    require(isinstance(known,dict) and all(type(v) is int and requested["known"].get(d)==v for d,v in known.items()),
            "本机记录已变化，请重新读取差异。")
    days={}
    for row in bundle["days"]:
        require(isinstance(row,dict))
        day=valid_day(row.get("date"))
        require(day not in days and day not in known)
        days[day]=row
    # An empty date must be explicitly versioned too. A truncated response is never a tombstone.
    require(len(days)+len(known)==(date.fromisoformat(config["last"])-date.fromisoformat(config["first"])).days+1,
            "日期清单不完整，已取消本次同步。")
    plans=[]
    blocked=len(hidden)
    for day,cloud in sorted(days.items()):
        local_rows=rows.get(day,{})
        require(("reviews" in cloud)==("reviews" in config["scopes"]),
                "分析授权或数据不完整，请更新私有日记，或暂时取消已保存分析。")
        snapshot=diary_reviews.incoming(db,uid,day,cloud["reviews"]) if "reviews" in cloud else None
        pairs,held=merge_day(db,uid,day,config,local_rows,hidden,cloud)
        blocked+=len(cloud.get("hidden",[]))
        clock_held = {"kind":"slot","id":"training"} in cloud.get("hidden",[])
        if held or pairs or cloud["version"] or local_rows or snapshot is not None or clock_held:
            plans.append(dict(date=day,version=cloud["version"],pairs=pairs,warnings=cloud.get("warnings",[]),
                              profileHash=cloud.get("profileHash"),localHash=local_digest(local_rows,hidden,day)))
            if "schedule" in config["scopes"]:
                plans[-1]["trainingTimeHeld"] = clock_held
            if held:
                plans[-1]["warnings"]=[*plans[-1]["warnings"],"check-meals"]
            if snapshot is not None:
                plans[-1]["reviews"]=snapshot
    return config,plans,blocked


def summary(plans,config,blocked):
    changes=[]
    duplicates=0
    groups={}
    for day in plans:
        for p in day["pairs"]:
            if "group" in p:
                key=p["group"]
                if key not in groups:
                    groups[key]=dict(date=day["date"],kind=p["kind"],action="overlap",key=key,local=[],cloud=[])
                    changes.append(groups[key])
                side="local" if p["local"] else "cloud"
                groups[key][side].append(p[side])
                continue
            if p["action"]=="same":
                duplicates+=int(p["local"] is not None)
                continue
            changes.append({**p,"date":day["date"],"label":NAMES[p["kind"]],"key":choice_key(day,p)})
    return {"token":digest([config,plans]),"changes":changes,"matching":duplicates,"excluded":blocked,
            "reviewDays":[p["date"] for p in plans if "reviews" in p],
            "heldTraining":[p["date"] for p in plans if p.get("trainingTimeHeld")],
            "heldMeals":[p["date"] for p in plans if "check-meals" in p["warnings"]],
            "legacyMeals":[p["date"] for p in plans if "legacy-meals" in p["warnings"]],"days":len(plans)}


def choice_key(day,p):
    return "/".join([day["date"],p["kind"],p["id"]])


def select_ops(plan, choices):
    pulls,pushes,bases=[],[],[]
    # A one-to-one replacement can preserve BOTH stable identifiers (and linked annotations).
    groups={}
    for p in plan["pairs"]:
        if "group" in p and choices.get(p["group"])!="both":
            groups.setdefault(p["group"],[]).append(p)
    replacements = {}
    for key, entries in groups.items():
        left = [p for p in entries if p["local"] is not None]
        right = [p for p in entries if p["cloud"] is not None]
        # The user chose one side. Apply equal-length dose corrections in
        # the same order as the preview. Never replace scheduled step IDs
        # with delete-and-insert pairs for the same set.
        if len(left) == len(right) and (len(left) == 1 or "/dose/" in key):
            replacements[key] = {a["id"]:b for a,b in zip(left,right)}
    for p in plan["pairs"]:
        kind,lid,rid=p["kind"],p["id"],p["remoteId"]
        action=p["action"]
        if "group" in p:
            choice=choices.get(p["group"])
            require(choice in ("local","cloud","both"),"请核对可能重复的记录，选择保留的内容。")
            if choice!="both":
                if p["group"] in replacements:
                    if p["local"] is None:
                        continue
                    other=replacements[p["group"]][lid]
                    rid=other["remoteId"]
                    p={**p,"cloud":other["cloud"]}
                action="push" if choice=="local" else "pull"
        if action in ("conflict","delete"):
            choice=choices.get(choice_key(plan,p))
            require(choice in ("local","cloud"),"请为每一处冲突或删除选择保留的版本。")
            action="push" if choice=="local" else "pull"
        value=None if action=="clear" else p["cloud"] if action=="pull" else p["local"]
        if action=="pull" or (action=="clear" and p["local"]):
            pulls.append(dict(kind=kind,id=lid,value=value))
        if action=="push" or (action=="clear" and p["cloud"]):
            pushes.append(dict(kind=kind,id=rid,value=value))
        remote=p["cloud"] if action=="same" else value
        bases.append([kind,lid,rid,digest(remote),int(value is not None and records.has_analysis(kind,value))])
    return pulls,pushes,bases


def preview_apply(store,db,uid,day,pulls,analysis):
    db.execute("SAVEPOINT validate_diary")
    try:
        records.apply_day(store,db,uid,day,pulls,analysis)
    finally:
        db.execute("ROLLBACK TO validate_diary")
        db.execute("RELEASE validate_diary")


def has_window(db,uid,plan):
    if any(p["kind"]=="slot" and p["id"]=="training" and
           any(v and "minutes" in v for v in (p["local"],p["cloud"])) for p in plan["pairs"]):
        return True
    return bool(db.execute("SELECT 1 FROM diary_window_baseline WHERE user_id=? AND day=?",
                           (uid,plan["date"])).fetchone())


def remember_window(db,uid,day,value):
    if value and "minutes" in value:
        db.execute("INSERT OR IGNORE INTO diary_window_baseline VALUES(?,?)",(uid,day))
    else:
        db.execute("DELETE FROM diary_window_baseline WHERE user_id=? AND day=?",(uid,day))


def check_manual_steps(db,uid,config,plans):
    """A manual bundle cannot attach a timed correction or a new step link."""
    if "schedule" in config["scopes"]:
        require(not any(has_window(db,uid,plan) for plan in plans),
                "手动交换无法核对单日训练时长，请改用自动同步，或取消勾选日程。")
    if "training" not in config["scopes"]:
        return
    for plan in plans:
        day = plan["date"]
        require(not next(iter(step_links(db,uid,day)),None),
                "有尚未同步的逐组记录，请先在自动同步中核对余组，或从最后一组开始撤销。")
        work = {p["remoteId"]:p for p in plan["pairs"] if p["kind"] == "work"}
        known = {r[0] for r in db.execute("SELECT remote_id FROM diary_base WHERE user_id=? AND day=? AND kind='work'",
                                          (uid,day))}
        for key,pair in work.items():
            if not pair["cloud"] or pair["action"] not in ("conflict","delete"):
                continue
            child = digest(["remaining/1",day,key])[:32]
            require(child not in work or child in known,
                    "自动同步中有整项训练需要核对，请先解决余组冲突，或暂时取消交换训练。")


def prepare(store,db,uid,data):
    require(data.get("confirm") is True,"请核对差异并确认本次同步。")
    config,plans,_=compare(store,db,uid,data)
    check_manual_steps(db,uid,config,plans)
    require(data.get("token")==digest([config,plans]),"日记有新变更，请重新预览。")
    require(not config["analysis"] or data.get("confirmAnalysis") is True,"请单独确认本次识别结果。")
    choices=data.get("choices",{})
    require(isinstance(choices,dict))
    return stage(store,db,uid,config,plans,choices)


def step_links(db,uid,day):
    return db.execute("""
        SELECT a.stable_id,b.stable_id FROM diary_work_splits s
        JOIN diary_identity a ON a.user_id=s.user_id AND a.kind='work' AND a.local_id=CAST(s.actual AS TEXT)
        JOIN diary_identity b ON b.user_id=s.user_id AND b.kind='work' AND b.local_id=CAST(s.remainder AS TEXT)
        WHERE s.user_id=? AND s.day=? ORDER BY s.actual""",(uid,day))


def consume_step_links(db,uid,day,state):
    if not state.get("workSplits") and not state.get("settledSteps"):
        return
    owners={remote:local for kind,local,remote,_,_ in state["bases"] if kind=="work"}
    db.executemany("""DELETE FROM diary_work_splits WHERE user_id=? AND day=? AND actual=(
                      SELECT CAST(local_id AS INTEGER) FROM diary_identity WHERE user_id=? AND kind='work' AND stable_id=?)""",
                   [(uid,day,uid,owners[join["actual"]]) for join in state.get("workSplits",())] +
                   [(uid,day,uid,key) for key in state.get("settledSteps",()) if key in owners.values()])


def _linked_steps(db,uid,day,pushes,bases,settled=()):
    """Only attach identities already approved for this exact batch."""
    keys={lid:rid for kind,lid,rid,_,_ in bases if kind=="work"}
    values={c["id"]:c["value"] for c in pushes if c["kind"]=="work" and c["value"]}
    if len(values)<2:
        return []
    joins=[]
    for left,right in step_links(db,uid,day):
        source,target=keys.get(left),keys.get(right)
        if left not in settled and source in values and target in values and values[source]["completedSets"]==values[source]["sets"]==1:
            joins.append(dict(actual=source,remainder=target))
    return joins


def stage(store,db,uid,config,plans,choices,*,device=None,assistant=False,training_steps=False):
    """Persist the exact approved delta before crossing the process boundary."""
    batch=uuid4().hex
    for plan in plans:
        day=plan["date"]
        require(not db.execute("SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?",(uid,day)).fetchone(),
                "还有未确认的批次，请先重试或重新比对。")
        pulls,pushes,bases=select_ops(plan,choices)
        preview_apply(store,db,uid,day,pulls,config["analysis"])
        state=dict(config=config,localHash=plan["localHash"],version=plan["version"],
                   profileHash=plan["profileHash"],pulls=pulls,pushes=pushes,bases=bases)
        submitted={c["id"] for c in pushes if c["kind"]=="work"}
        if any(p["kind"]=="work" and p["cloud"] and not p["cloud"]["completedSets"]
               and p["remoteId"] in submitted for p in plan["pairs"]):
            state["projectedWork"]=True
        if "trainingTimeHeld" in plan and "schedule" in config["scopes"]:
            state["trainingTimeHeld"]=plan["trainingTimeHeld"]
        if "reviews" in plan:
            state["reviews"]=plan["reviews"]
        if device:
            state["auto"]=device
            if "training" in config["scopes"] and "retryMetadata" in plan:
                state["retryMetadata"]=plan["retryMetadata"]
                if plan.get("failedRetries"):
                    state["failedRetries"]=plan["failedRetries"]
            if plan.get("attemptDetails"):
                state["attemptDetails"]=True
            if plan.get("trainingMinutes") and any(kind=="slot" and lid=="training"
                                                    for kind,lid,*_ in bases):
                state["trainingMinutes"]=True
            if training_steps and "training" in config["scopes"]:
                if plan.get("stepCorrections"):
                    state["stepCorrections"] = plan["stepCorrections"]
                if plan.get("settledSteps"):
                    state["settledSteps"]=plan["settledSteps"]
                joins=_linked_steps(db,uid,day,pushes,bases,state.get("settledSteps",()))
                if joins:
                    state["workSplits"]=joins
            state["assistant"]=assistant and "reviews" in config["scopes"]
            if plan.get("releaseRead"):
                state["releaseRead"]=True
        state["partial"]=plan.get("partial",False) or "check-meals" in plan["warnings"]
        if "meals" in config["scopes"] and plan["version"] and "legacy-meals" in plan["warnings"]:
            state["legacyMeals"]=True
        require(len(encode(pushes).encode())<330000,"这一天的内容较多，请分开选择同步类别。")
        db.execute("INSERT INTO diary_outbox VALUES(?,?,?,?)",(uid,batch,day,encode(state)))
    return outgoing(store,db,uid,batch,True,check_fresh=False) if plans else {"batch":None,"days":[]}


def outgoing(store,db,uid,batch,confirmed,*,check_fresh=True):
    require(isinstance(batch,str) and confirmed is True,"请确认发送这次变更。")
    packet={**status(db,uid)["connection"],"protocol":PROTOCOL,"batch":batch,"days":[]}
    packet.pop("granted")
    for day,raw in db.execute("SELECT day,state FROM diary_outbox WHERE user_id=? AND batch=? ORDER BY day",(uid,batch)):
        state=json.loads(raw)
        if check_fresh:
            rows,hidden=local(store,db,uid,{**state["config"],"first":day,"last":day})
            require(local_digest(rows.get(day,{}),hidden,day)==state["localHash"],
                    "待发送的记录已经变化。请放弃旧批次，重新比对后再发送。")
        cfg=parse_config(state["config"])
        require(state["config"]==cfg and cfg["first"]<=day<=cfg["last"])
        allowed={kind for scope in cfg["scopes"] for kind in SCOPES[scope]}
        require(type(state["version"]) is int and 0<=state["version"]<2**53)
        if state.get("profileHash"):
            require("setting" in allowed and isinstance(state["profileHash"],str) and DIGEST.fullmatch(state["profileHash"]))
        # A journal row ID can contain a long run of digits by chance.
        # Only echo a server-generated ID already recorded for this owner
        # and date. Do not relax the label, nested values or free text.
        known_ids={tuple(x) for x in db.execute(
            "SELECT kind,remote_id FROM diary_base WHERE user_id=? AND day=?",(uid,day))}
        for change in state["pushes"]:
            fields(change,("kind","id","value"),("kind","id","value"))
            require(isinstance(change["kind"],str) and change["kind"] in allowed and
                    isinstance(change["id"],str) and KEY_RE.fullmatch(change["id"]))
            if change["value"] is not None:
                records.check_value(change["kind"],change["id"],change["value"],day,state["config"]["analysis"])
            if ((change["kind"],change["id"]) in known_ids and change["kind"] in records.TABLES and
                    re.fullmatch(r"[a-f0-9]{16}(?:_[1-9][0-9]?)?",change["id"])):
                records.ensure_safe_text(change["value"])
            else:
                records.ensure_safe_text(change)
        packet["days"].append({"date":day,"version":state["version"],"changes":state["pushes"]})
        if state.get("profileHash"):
            packet["days"][-1]["profileHash"]=state["profileHash"]
        packet.update(state["config"])
    require(packet["days"],"这次同步已经结束。")
    return packet


def before_handoff(store,db,config,request):
    """Last local check before a queued upload, including a repeated browser poll."""
    if request.get("action")!="upload":
        return
    from . import diary_auto as auto
    args=request.get("args",{})
    require(isinstance(args,dict))
    if "operation" in args and ("failedSetRetry" in request or "failedRetries" in request):
        raise auto.LinkError("editing")
    if args.get("operation")=="confirmedPhotoMeal":
        # A withdrawn photo confirmation expects the existing per-meal
        # failure path. Never turn it into a generic retry.
        from . import diary_photo_dispatch
        diary_photo_dispatch.before_send(db,args)
        return
    try:
        require(config and request.get("device")==config["device"] and request.get("account")==config["account"])
        if args.get("operation")=="policy":
            pending=auto.pending_policy(db)
            require(pending and args==dict(operation="policy",confirm=True,previous=auto.scope_of(config),**pending))
            return
        require(not auto.pending_policy(db))
        if args.get("operation")=="review":
            from . import diary_assistant
            pending=db.execute("SELECT * FROM diary_decision WHERE user_id=? AND state='queued'",(auto.UID,)).fetchone()
            require(pending and encode(diary_assistant.approved_decision(store,db,config,pending))==encode(args))
            return
        batch=args.get("batch")
        require(isinstance(batch,str) and "operation" not in args)
        rows=db.execute("SELECT day,state FROM diary_outbox WHERE user_id=? AND batch=?",
                        (auto.UID,batch)).fetchall()
        require(len(rows)==1)
        day,raw=rows[0]
        state=json.loads(raw)
        require(day>=config["first"] and state.get("auto")==config["device"]
                and state.get("config")==auto.one(config,day))
        if state.get("failedRetries"):
            from . import diary_failed_set
            require(type(request.get("failedSetRetry")) is int and request["failedSetRetry"]==1 and
                    state["failedRetries"]==request.get("failedRetries") and
                    auto.features(db).get("failedSetRetry") is True and
                    diary_failed_set.verify_intents(db,auto.UID,day,state))
        else:
            require("failedSetRetry" not in request and "failedRetries" not in request)
        require(encode(outgoing(store,db,auto.UID,batch,True))==encode(args))
    except (KeyError,TypeError,ValueError,OverflowError) as exc:
        # Keep the exact outbox for the next version comparison. An older
        # in-flight packet may even have been accepted before its reply was lost.
        raise auto.LinkError("editing") from exc


def needs_workout_readback(state):
    # Only plan mutations can materialize extra actuals or new remainder IDs.
    # Editing the load of a completed workout leaves the representation alone.
    return state.get("projectedWork",False) or any(
        c["kind"]=="slot" and c["id"]=="training" or
        c["kind"]=="work" and (not c["value"] or c["value"]["completedSets"]<c["value"]["sets"])
        for c in state["pushes"])


def hold_training(db,uid,day,held):
    if held:
        return db.execute("INSERT OR IGNORE INTO diary_training_holds VALUES(?,?)",(uid,day)).rowcount
    return db.execute("DELETE FROM diary_training_holds WHERE user_id=? AND day=?",(uid,day)).rowcount


def acknowledge(store,db,uid,obj):
    from .store import day as valid_day
    require(isinstance(obj,dict))
    authorize(db,uid,obj)
    batch=obj.get("batch")
    require(isinstance(batch,str) and KEY_RE.fullmatch(batch) and isinstance(obj.get("receipts"),list)
            and 0<len(obj["receipts"])<=31)
    done,stale,missing=[],[],[]
    review={}
    for receipt in obj["receipts"]:
        fields(receipt,("date","version","status","batch"),("date","version","status","batch"))
        day=valid_day(receipt["date"])
        require(receipt["batch"]==batch and type(receipt["version"]) is int and
                receipt["status"] in ("ok","stale"))
        row=db.execute("SELECT state FROM diary_outbox WHERE user_id=? AND day=? AND batch=?",
                       (uid,day,batch)).fetchone()
        if row is None:
            missing.append(day)
            continue
        state=json.loads(row[0])
        cfg=state["config"]
        day_cfg={**cfg,"first":day,"last":day}
        data,hidden=local(store,db,uid,day_cfg)
        prior=local_digest(data.get(day,{}),hidden,day)
        if (receipt["status"]=="stale" or prior!=state["localHash"] or
                receipt["version"]!=state["version"]+int(bool(state["pushes"]))):
            stale.append(day)
            db.execute("UPDATE diary_head SET fingerprint=? WHERE user_id=? AND day=?",(EMPTY,uid,day))
            if state.get("auto") and state.get("failedRetries") and receipt["status"]=="stale":
                # A lost acceptance followed by a journal correction can also
                # produce this receipt. Keep the batch number for read-back.
                continue
        else:
            consume_step_links(db,uid,day,state)
            records.apply_day(store,db,uid,day,state["pulls"],cfg["analysis"])
            if "schedule" in cfg["scopes"] and "trainingTimeHeld" in state:
                if not state.get("auto") and state["trainingTimeHeld"]:
                    # An independent manual review now owns the unresolved slot.
                    db.execute("DELETE FROM diary_auto_window_wait WHERE user_id=? AND day=?",(uid,day))
                hold_training(db,uid,day,state["trainingTimeHeld"])
            if "reviews" in state:
                diary_reviews.save(db,uid,day,state["reviews"],automatic=bool(state.get("auto")))
            # An undated field in a legacy profile is dated only when its transfer succeeds.
            if day==date.today().isoformat():
                for op in state["pushes"]:
                    if op["kind"]=="bio" and op["value"] is not None:
                        records.diary_targets.remember(db,uid,day,op["id"],op["value"])
            updated,blocked=local(store,db,uid,day_cfg)
            shaped=updated.get(day,{})
            for kind,lid,rid,signature,protected in state["bases"]:
                storage_day="profile" if kind=="setting" else day
                db.execute("DELETE FROM diary_base WHERE user_id=? AND day=? AND kind=? AND local_id=?",
                           (uid,storage_day,kind,lid))
                if kind=="slot" and lid=="training" and state.get("trainingMinutes"):
                    remember_window(db,uid,day,shaped.get((kind,lid)))
                if signature!=EMPTY:
                    # Store only hashes in the long-lived baseline, never archived medical or meal values.
                    require((kind,lid) in shaped,"本机无法完整表示这条日记，已撤回本次写入。")
                    value=shaped[kind,lid]
                    local_signature=digest(value)
                    if (kind=="menu" and value["status"]=="planned" and
                            digest({**value,"status":"done"})==signature):
                        # Pulling a meal deletion or move unlinks its local plan.
                        # This is a new local edit, never part of the receipt.
                        # Compare again before sending it, including concurrent changes.
                        local_signature=signature
                        state["partial"]=True
                    db.execute("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,?)",
                               (uid,storage_day,kind,lid,rid,local_signature,signature,protected))
            # A timed session may project a grouped actual into individual
            # steps plus a remainder, with the same acknowledged version.
            # Never mark that projection as read before seeing it.
            if not state.get("auto"):
                # A receipt acknowledges the submitted delta only. A cloud
                # projection can still split a grouped set at the same version.
                for reason,needed in (("training",needs_workout_readback(state)),
                                      ("trainingTime",state.get("trainingTimeHeld")),
                                      ("legacyMeals",state.get("legacyMeals")),
                                      ("remaining",state.get("partial"))):
                    if needed:
                        review.setdefault(reason,[]).append(day)
            if needs_workout_readback(state):
                state["partial"]=True
            fingerprint=EMPTY
            if not state.get("partial") and not state.get("releaseRead"):
                fingerprint=local_digest(shaped,blocked,day)
                if state.get("legacyMeals"):
                    fingerprint=LEGACY_MEALS+fingerprint
            db.execute("INSERT OR REPLACE INTO diary_head VALUES(?,?,?,?,?,?)",
                       (uid,day,sync_scope(cfg,state.get("assistant",False)),receipt["version"],fingerprint,stamp()))
            done.append(day)
        db.execute("DELETE FROM diary_outbox WHERE user_id=? AND batch=? AND day=?",(uid,batch,day))
    return dict(done=done,stale=stale,already=missing,review=review,pending=status(db,uid)["pending"])


def dispatch(store,db,uid,action,payload):
    require(uid==2,"只有个人档案可以连接私有日记。")
    require(isinstance(payload,dict))
    if action in ("review-preview","review-confirm"):
        from . import diary_assistant
        return diary_assistant.prepare(store,db,action,payload)
    if action in ("reviews","review-link","review-video","review-delete"):
        return diary_reviews.dispatch(store,db,uid,action,payload)
    if action=="status":
        return status(db,uid)
    if action=="authorize":
        require(payload.get("confirm") is True)
        authorize(db,uid,payload)
        return status(db,uid)
    if action=="revoke":
        require(payload.get("confirm") is True,"请先确认断开连接。")
        for table in ("diary_auto","diary_consent","diary_base","diary_head","diary_outbox","diary_identity"):
            db.execute(f"DELETE FROM {table} WHERE user_id=?",(uid,))
        return status(db,uid)
    auth=status(db,uid)["connection"]
    require(auth is not None,"请先连接并确认私有日记。")
    if action=="query":
        return {**changes_request(store,db,uid,parse_config(payload)),"protocol":PROTOCOL,"account":auth["account"]}
    if action=="preview":
        config,plans,blocked=compare(store,db,uid,payload)
        check_manual_steps(db,uid,config,plans)
        for plan in plans:
            if not any("group" in r or r["action"] in ("conflict","delete") for r in plan["pairs"]):
                preview_apply(store,db,uid,plan["date"],select_ops(plan,{})[0],config["analysis"])
        return summary(plans,config,blocked)
    if action=="confirm":
        return prepare(store,db,uid,payload)
    if action in ("retry","receipt","discard"):
        batch=payload.get("batch")
        require(isinstance(batch,str) and not db.execute(
            "SELECT 1 FROM diary_outbox WHERE user_id=? AND batch=? AND json_extract(state,'$.auto') IS NOT NULL",
            (uid,batch)).fetchone(),"自动同步批次由桌面端处理。")
    if action=="retry":
        return outgoing(store,db,uid,payload.get("batch"),payload.get("confirm"))
    if action=="receipt":
        return acknowledge(store,db,uid,payload)
    if action=="discard":
        batch=payload.get("batch")
        require(payload.get("confirm") is True and isinstance(batch,str))
        db.execute("UPDATE diary_head SET fingerprint=? WHERE user_id=? AND day IN (SELECT day FROM diary_outbox "
                   "WHERE user_id=? AND batch=?)",(EMPTY,uid,uid,batch))
        db.execute("DELETE FROM diary_outbox WHERE user_id=? AND batch=?",(uid,batch))
        return status(db,uid)
    raise ValueError("未知的同步操作。")
