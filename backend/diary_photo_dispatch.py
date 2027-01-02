"""One explicit grant for one saved meal, never a general photo-upload scope.

The durable queue holds references and revision digests, not another copy of
the food, model result, image or account. Ordinary auto-sync still excludes
every photo estimate, including later changes to an acknowledged meal.
"""
from datetime import date
import json
import re
from unicodedata import normalize

from . import diary_auto as auto, diary_guard, diary_records as records, diary_reviews, diary_sync as sync
from . import meal_plans
from .diary_records import require
from .nutrition_totals import KEYS

UID = auto.UID
OPERATION = "confirmedPhotoMeal"
UNAVAILABLE = "这餐暂不能同步，请先核对日记连接、授权范围和当天记录。"
STALE = "这餐或同步授权已变化，请重新核对。"
OCCUPIED = "同一餐次已有记录，请在日记中核对后再安排同步。"

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_photo_dispatch(
    user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    meal_id INTEGER NOT NULL UNIQUE REFERENCES meals(id) ON DELETE CASCADE,
    stable_id TEXT NOT NULL, revision TEXT NOT NULL, day_revision TEXT NOT NULL,
    grant_stamp TEXT NOT NULL, version INTEGER NOT NULL, request_digest TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('queued','sending','stale')),
    PRIMARY KEY(user_id,day)
);
"""


def pending(db, uid, day):
    return db.execute("""SELECT 1 FROM diary_photo_dispatch WHERE user_id=? AND day=?
                      AND state IN ('queued','sending')""", (uid, day)).fetchone() is not None


def _grant_issue(db, uid, day):
    """Explain a local-only preview without disclosing the binding or policy values."""
    from .store import day as valid_day
    try:
        if type(uid) is not int or uid != UID or valid_day(day) > date.today().isoformat():
            return "local"
    except ValueError:
        return "local"
    cfg = auto.grant(db)
    if not cfg or not diary_guard.stamp(db, uid):
        return "disabled"
    if diary_guard.changing(db, uid):
        return "policy"
    if day < cfg["first"]:
        return "date"
    if "meals" not in cfg["scopes"]:
        return "scope"
    if auto.features(db).get(OPERATION) is not True:
        return "capability"
    return None


def _version(db, day):
    if db.execute("""SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?
            UNION ALL SELECT 1 FROM diary_decision WHERE user_id=? AND day=? AND state='queued'""",
                  (UID, day, UID, day)).fetchone():
        return None
    head = db.execute("SELECT version,fingerprint FROM diary_head WHERE user_id=? AND day=?",
                      (UID, day)).fetchone()
    if head is None:
        return 0
    if head[1] != sync.EMPTY and 0 <= head[0] < 2**53 - 1:
        return head[0]
    return None


def unavailable_reason(db, uid, day):
    reason = _grant_issue(db, uid, day)
    if reason:
        return reason
    if _version(db, day) is None or pending(db, uid, day):
        return "pending"
    return None


def offer(db, uid, day):
    return unavailable_reason(db, uid, day) is None


def menu_issue(db, uid, day, slot, *, review=False):
    """Consent to complete a plan applies only to a previously matched menu."""
    if not auto.features(db).get("reviewMealTask" if review else "photoMealTask"):
        return "menuCapability"
    row = db.execute("""SELECT fingerprint,server_hash FROM diary_base
        WHERE user_id=? AND day=? AND kind='menu' AND local_id=? AND remote_id=? AND NOT protected""",
        (uid, day, slot, slot)).fetchone()
    plan = next((v for _, k, v in meal_plans.entries(db, uid, day, day) if k==slot), None)
    if not row or not plan or row[0]!=row[1] or row[0]!=sync.digest(dict(plan, status="planned")):
        return "menuPending"
    return None


def _menu(db, uid, day, meal_id):
    return db.execute("""SELECT slot,identity,data FROM meal_plan_links JOIN planned_meals
        USING(user_id,date,slot) WHERE user_id=? AND date=? AND meal_id=?
        AND receipt LIKE 'photo:%' AND json_extract(data,'$.status')='done'""",
        (uid, day, meal_id)).fetchone()


def _disclosure(db, uid, day, meal_id):
    # Preserve queued standalone grants. Bind a completion to the exact
    # local plan identity, so removing and recreating cannot replay it.
    actual = _actual_meals(db, uid, day)
    menu = _menu(db, uid, day, meal_id)
    if not menu:
        return actual
    require(menu_issue(db, uid, day, menu[0]) is None, STALE)
    return sync.digest([actual, list(menu)])


def _actual_meals(db, uid, day):
    # A completion checkmark or an unconsumed plan is not a change to this
    # disclosure. Bind the grant to every actual meal and its edit revision.
    rows = db.execute("""SELECT m.id,r.revision FROM meals m
            JOIN meal_revisions r ON r.meal_id=m.id
            WHERE m.user_id=? AND m.date=? ORDER BY m.id""", (uid, day))
    return sync.digest([uid, day, [list(row) for row in rows]])


def status(db, uid, day):
    enabled = _grant_issue(db, uid, day) is None
    row = db.execute("SELECT state FROM diary_photo_dispatch WHERE user_id=? AND day=?",
                     (uid, day)).fetchone() if enabled else None
    waiting = bool(row and row[0] != "stale")
    return dict(canSend=enabled and not waiting and _version(db, day) is not None, pending=waiting,
                stale=bool(row and row[0] == "stale"))


def _project(store, db, day, meal_id, key, version):
    from .meal_photo_estimate import _PRIVATE
    rows = store.records(db, UID, "meals", day, day)
    row = next((r for r in rows if r["id"] == meal_id), None)
    require(row and row["name"] in records.MEALS and row["totalsKnown"], UNAVAILABLE)
    require(all(r["id"] == meal_id or meal_plans.canonical_slot(r["name"], None)
                not in (None, row["name"]) for r in rows), OCCUPIED)
    meal = records.meal_wire(row)
    records.ensure_safe_text(meal)
    records.check_value("meal", key, meal, day, True)
    require("mealName" not in meal and 1 <= len(meal["dishes"]) <= 12, UNAVAILABLE)
    for dish in meal["dishes"]:
        require(dish.get("amountSource") == "photo" and "ingredients" not in dish
                and "portionGrams" in dish, UNAVAILABLE)
        name = normalize("NFKC", dish["name"])
        require(not _PRIVATE.search(name) and not re.search(r"(?:\d[ ()-]*){10}", name),
                "请先从菜名中移除私人信息。")
    if "nutrients" in meal:
        require(meal.get("source") == "照片估算" and meal["nutrients"].keys() == set(KEYS), UNAVAILABLE)
    totals = {k: row["totals"][k] for k in KEYS}
    for k, hi in zip(KEYS, (30000, 2000, 5000, 2000)):
        require(records.numeric(totals[k], 0, hi) == totals[k], UNAVAILABLE)
    args = dict(operation=OPERATION, confirm=True, date=day, id=key, version=version, meal=meal, totals=totals)
    menu = _menu(db, UID, day, meal_id)
    if menu:
        require(meal_plans.SLOTS[menu[0]] == row["name"], STALE)
        args["completeMenu"] = True
    return args, row["revision"]


def enqueue(store, db, uid, meal, day, *, plan=None):
    """Insert the reviewed meal in this transaction. Never take an existing ID.

    An ordinary sync can skip a private row without ever giving it an
    identity. Absence of an identity is therefore not evidence of consent.
    """
    require(db.in_transaction and isinstance(meal, dict) and meal.get("date") == day
            and meal.keys() <= {"date", "name", "dishes", "labelSource", "labelValues"}
            and offer(db, uid, day), UNAVAILABLE)
    require(meal_plans.photo_candidate(db,uid,day,meal.get("name")) == plan, STALE)
    result = store.write(db, uid, "meals", "POST", None, meal)
    meal_id = result["id"]
    if plan:
        meal_plans.bind_photo(db, uid, day, plan, meal_id)
    require(not db.execute("""SELECT 1 FROM diary_identity
            WHERE user_id=? AND kind='meal' AND local_id=?""", (uid, str(meal_id))).fetchone(), STALE)
    version = _version(db, day)
    args, revision = _project(store, db, day, meal_id, "pending", version)
    key = args["id"] = records.local_key(db, uid, "meal", meal_id)
    db.execute("DELETE FROM diary_photo_dispatch WHERE user_id=? AND day=? AND state='stale'", (uid, day))
    db.execute("""INSERT INTO diary_photo_dispatch VALUES(?,?,?,?,?,?,?,?,?,'queued')""",
               (uid, day, meal_id, key, revision, _disclosure(db, uid, day, meal_id),
                diary_guard.stamp(db, uid), version, sync.digest(args)))
    db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (uid, day))
    db.execute("UPDATE diary_auto SET revision=revision+1 WHERE user_id=?", (uid,))
    return {**result, "photoQueued": True}


def _current(db, row):
    day, key = row["day"], row["stable_id"]
    require(_grant_issue(db, UID, day) is None and row["grant_stamp"] == diary_guard.stamp(db, UID)
            and row["version"] == _version(db, day)
            and row["day_revision"] == _disclosure(db, UID, day, row["meal_id"])
            and re.fullmatch("[0-9a-f]{32}", key), STALE)
    require(db.execute("""SELECT 1 FROM meals m JOIN meal_revisions v ON m.id=v.meal_id
            JOIN diary_identity i ON i.user_id=m.user_id AND i.kind='meal' AND i.local_id=CAST(m.id AS TEXT)
            WHERE m.user_id=? AND m.id=? AND m.date=? AND v.revision=? AND i.stable_id=?""",
            (UID, row["meal_id"], day, row["revision"], key)).fetchone(), STALE)
    require(not db.execute("""SELECT 1 FROM diary_base WHERE user_id=? AND day=? AND kind='meal'
            AND (local_id=? OR remote_id=?)""", (UID, day, key, key)).fetchone(), STALE)


def before_send(db, args):
    """Repeat the small local checks at the last handoff to the signed-in transport."""
    require(isinstance(args, dict) and args.get("operation") == OPERATION
            and isinstance(args.get("date"), str), STALE)
    row = db.execute("""SELECT * FROM diary_photo_dispatch WHERE user_id=? AND day=?
                     AND state='sending'""", (UID, args["date"])).fetchone()
    require(row and row["request_digest"] == sync.digest(args), STALE)
    _current(db, row)


def _hidden_slots(cycle, day, reviews, hidden, slot):
    """Only known, different slots can coexist with another protected estimate."""
    if not hidden:
        return
    known = {}
    with cycle.locked() as db:
        rows = db.execute("""SELECT b.remote_id,m.id,b.fingerprint FROM diary_base b
                JOIN diary_identity i ON i.user_id=b.user_id AND i.kind=b.kind AND i.stable_id=b.local_id
                JOIN meals m ON m.user_id=i.user_id AND CAST(m.id AS TEXT)=i.local_id AND m.date=b.day
                WHERE b.user_id=? AND b.day=? AND b.kind='meal' AND b.protected=1""", (UID, day))
        meals = {m["id"]: m for m in cycle.store.records(db, UID, "meals", day, day)}
        for key, mid, fingerprint in rows:
            # The old protected remote slot cannot be inferred from a local
            # meal that has since moved to another slot or changed contents.
            if key in hidden and mid in meals and sync.digest(records.meal_wire(meals[mid])) == fingerprint:
                known[key] = meal_plans.canonical_slot(meals[mid]["name"], None)
    for review in reviews:
        if review["kind"] == "餐食照片" and len(review["recordIds"]) == 1:
            mid, = review["recordIds"]
            require(known.setdefault(mid, review["slot"]) == review["slot"], OCCUPIED)
    require(all(known.get(mid) not in (None, slot) for mid in hidden), OCCUPIED)


def _remote(cycle, row, args):
    """Require the indexed version and an owner-checked snapshot before disclosing any values."""
    day, key, expected = row["day"], row["stable_id"], row["version"]
    version = cycle.latest.get(day, 0)
    retry = row["state"] == "sending" and version == expected + 1
    require(version == expected or retry, STALE)
    bundle, _, _ = cycle.download(day)
    require(isinstance(bundle, dict), STALE)
    sync.require_site(bundle)
    require(bundle["origin"] == cycle.cfg["origin"] and bundle["account"] == cycle.cfg["account"]
            and sync.parse_config(bundle) == auto.one(cycle.cfg, day)
            and not bundle.get("unchanged") and isinstance(bundle["days"], list)
            and len(bundle["days"]) == 1, STALE)
    cloud, = bundle["days"]
    records.fields(cloud, ("date", "version", "records", "hidden", "warnings", "profileHash", "reviews"),
                   ("date", "version", "records"))
    require(cloud["date"] == day and type(cloud["version"]) is int
            and cloud["version"] == version and not cloud.get("warnings")
            and isinstance(cloud["records"], list) and isinstance(cloud.get("hidden", []), list)
            and len(cloud["records"]) + len(cloud.get("hidden", [])) <= 2000
            and ("reviews" in cloud) == ("reviews" in cycle.cfg["scopes"]), STALE)
    allowed = {kind for scope in cycle.cfg["scopes"] for kind in records.SCOPES[scope]}
    reviews = diary_reviews.validate(cloud.get("reviews", []))
    hidden, visible = set(), set()
    menu_slot = next((k for k, name in meal_plans.SLOTS.items() if name == args["meal"]["slot"]), None)
    menus = []
    for item in cloud.get("hidden", []):
        records.fields(item, ("kind", "id"), ("kind", "id"))
        require(item["kind"] in allowed and records.KEY_RE.fullmatch(item["id"]), STALE)
        require(item["kind"] != "menu" or item["id"] != menu_slot, STALE)
        if item["kind"] == "meal":
            require(item["id"] not in hidden, STALE)
            hidden.add(item["id"])
    for record in cloud["records"]:
        records.fields(record, ("kind", "id", "value"), ("kind", "id", "value"))
        require(record["kind"] in allowed and records.KEY_RE.fullmatch(record["id"]), STALE)
        if record["kind"]=="menu" and record["id"]==menu_slot:
            records.check_value("menu", menu_slot, record["value"], day, False)
            menus.append(record["value"])
        if record["kind"] == "meal":
            value = record["value"]
            records.check_value("meal", record["id"], value, day, False)
            slot = meal_plans.canonical_slot(value.get("mealName", value["slot"]), None)
            require(value["slot"] in ("其他", slot) and record["id"] not in visible
                    and record["id"] not in hidden and record["id"] != key
                    and slot not in (None, args["meal"]["slot"]), OCCUPIED)
            visible.add(record["id"])
    if args.get("completeMenu"):
        require(len(menus)==1 and menus[0]["status"]==("done" if retry else "planned"), STALE)
        with cycle.locked() as db:
            saved = _menu(db, UID, day, row["meal_id"])
            require(saved and saved[0]==menu_slot and sync.digest(json.loads(saved[2]))==
                    sync.digest(dict(menus[0], status="done")), STALE)
    else:
        require(not any(menu["status"]=="planned" for menu in menus), STALE)
    # Hidden rows expose no slot. The site must also reject a same-slot
    # insertion atomically. A lost reply may be replayed only for our ID.
    require(retry == (key in hidden), STALE)
    _hidden_slots(cycle, day, reviews, hidden - {key}, args["meal"]["slot"])


def _send(cycle, row):
    day, key = row["day"], row["stable_id"]
    with cycle.locked() as db:
        require(cycle.flags.get(OPERATION) is True, UNAVAILABLE)
        _current(db, row)
        args, _ = _project(cycle.store, db, day, row["meal_id"], key, row["version"])
        require(not args.get("completeMenu") or cycle.flags.get("photoMealTask") is True, STALE)
        require(row["request_digest"] == sync.digest(args), STALE)
    _remote(cycle, row, args)
    with cycle.locked() as db:
        db.execute("""UPDATE diary_photo_dispatch SET state='sending' WHERE user_id=? AND day=?
                    AND request_digest=? AND state='queued'""", (UID, day, row["request_digest"]))
        before_send(db, args)
    reply = cycle.request("upload", args=args)
    require(reply.get("operation") == OPERATION and reply.get("date") == day and reply.get("id") == key
            and reply.get("status") == "ok" and type(reply.get("version")) is int
            and reply.get("menuCompleted") is args.get("completeMenu")
            and reply["version"] == row["version"] + 1, STALE)
    cycle.latest[day] = reply["version"]
    with cycle.locked() as db:
        before_send(db, args)
        digest = sync.digest(args["meal"])
        db.execute("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,1)",
                   (UID, day, "meal", key, key, digest, digest))
        if args.get("completeMenu"):
            slot, _, raw = _menu(db, UID, day, row["meal_id"])
            mark = sync.digest(json.loads(raw))
            require(db.execute("""UPDATE diary_base SET protected=1,fingerprint=?,server_hash=?
                WHERE user_id=? AND day=? AND kind='menu' AND local_id=? AND remote_id=?""",
                (mark, mark, UID, day, slot, slot)).rowcount == 1, STALE)
        db.execute("DELETE FROM diary_photo_dispatch WHERE user_id=? AND day=?", (UID, day))
        db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (UID, day))
        db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
        cycle.outgoing += 1


def deliver(cycle):
    with cycle.locked() as db:
        rows = db.execute("""SELECT * FROM diary_photo_dispatch WHERE user_id=?
                AND state IN ('queued','sending') ORDER BY day DESC""", (UID,)).fetchall()
    for row in rows:
        try:
            _send(cycle, row)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError, RecursionError, auto.LinkError) as exc:
            # A definite rejection consumes this permission. A transport
            # interruption instead propagates to the normal retry machinery.
            if isinstance(exc, auto.LinkError) and str(exc) not in ("invalid", "size"):
                raise
            with cycle.locked() as db:
                changed = db.execute("""UPDATE diary_photo_dispatch SET state='stale' WHERE user_id=?
                        AND day=? AND request_digest=? AND state!='stale'""",
                        (UID, row["day"], row["request_digest"])).rowcount
                if changed:
                    db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
                if (changed and "meals" in cycle.cfg["scopes"] and row["day"] >= cycle.cfg["first"]
                        and row["day"] not in cycle.check_meals):
                    cycle.check_meals.append(row["day"])
