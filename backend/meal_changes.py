"""Local, revision-checked meal writes. Request receipts never archive meals or photos."""
from datetime import date
import re
from secrets import token_hex
from time import time

from . import diary_guard, meal_plans
from .diary_records import compact
from .diary_sync import digest


class StaleMeal(ValueError):
    """A different record or revision is now visible. The caller should refresh."""


STALE = "这餐已更改或删除，请刷新后核对。"
CHANGED = "这一天的记录或同步状态已变化，请刷新核对，避免覆盖新记录。"
REQUEST_ID = re.compile(r"[a-zA-Z0-9_-]{8,80}")
UNDO_SECONDS = 300


SCHEMA = """
CREATE TABLE IF NOT EXISTS meal_revisions(
    meal_id INTEGER PRIMARY KEY REFERENCES meals(id) ON DELETE CASCADE, revision TEXT NOT NULL
);
-- One nutrition label is the only accounting entry. These local breakdown
-- rows disappear even when an edit replaces the label under the same meal ID.
CREATE TABLE IF NOT EXISTS meal_photo_parts(
    meal_id INTEGER PRIMARY KEY REFERENCES diary_meal_labels(meal_id) ON DELETE CASCADE,
    parts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meal_day_revisions(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, revision TEXT NOT NULL,
    PRIMARY KEY(user_id,date)
);
CREATE TABLE IF NOT EXISTS meal_requests(
    user_id INTEGER NOT NULL REFERENCES users(id), request_hash TEXT NOT NULL, signature TEXT NOT NULL,
    meal_id INTEGER NOT NULL, revision TEXT, undo_hash TEXT, PRIMARY KEY(user_id,request_hash)
);
CREATE TABLE IF NOT EXISTS meal_retired_ids(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, meal_id INTEGER NOT NULL,
    PRIMARY KEY(user_id,meal_id)
);
CREATE TRIGGER IF NOT EXISTS meal_retire_deleted AFTER DELETE ON meals BEGIN
    INSERT OR IGNORE INTO meal_retired_ids VALUES(OLD.user_id, OLD.id);
END;
INSERT INTO meal_revisions
    SELECT id,lower(hex(randomblob(16))) FROM meals
    WHERE NOT EXISTS (SELECT 1 FROM meal_revisions WHERE meal_id=meals.id);
"""
# SQLite can reuse a deleted integer ID. Reissue a random revision even if the
# visible values are identical, for every writer (including diary sync).
for _table in ("meals", "meal_days", "planned_meals", "meal_dishes", "meal_items", "diary_meal_labels"):
    for _op, _refs in (("INSERT", ("NEW",)), ("DELETE", ("OLD",)), ("UPDATE", ("OLD", "NEW"))):
        _body = ""
        if _table == "meals" and _op != "DELETE":
            _body += """
            INSERT INTO meal_revisions VALUES(NEW.id,lower(hex(randomblob(16))))
                ON CONFLICT(meal_id) DO UPDATE SET revision=excluded.revision;
            """
        for _ref in _refs:
            if _table in ("meals", "meal_days", "planned_meals"):
                _body += f"""
                INSERT INTO meal_day_revisions VALUES({_ref}.user_id,{_ref}.date,lower(hex(randomblob(16))))
                    ON CONFLICT(user_id,date) DO UPDATE SET revision=excluded.revision;
                """
            else:
                _body += f"UPDATE meal_revisions SET revision=lower(hex(randomblob(16))) WHERE meal_id={_ref}.meal_id;"
        SCHEMA += f"CREATE TRIGGER IF NOT EXISTS meal_rev_{_table}_{_op} AFTER {_op} ON {_table} BEGIN {_body} END;"


def snapshot(db, uid):
    """A late chart cannot authorize a completion for another window's meals."""
    revision = db.execute("SELECT date,revision FROM meal_day_revisions WHERE user_id=? ORDER BY date", (uid,))
    entries = db.execute("SELECT m.id,v.revision FROM meals m JOIN meal_revisions v ON v.meal_id=m.id "
                         "WHERE m.user_id=? ORDER BY m.id", (uid,))
    return _versioned_digest(db, uid, [uid, [list(r) for r in revision], [list(r) for r in entries]])


def _versioned_digest(db, uid, parts):
    # Existing local-only previews remain valid after upgrade.
    if stamp := diary_guard.stamp(db, uid):
        parts.append(stamp)
    return digest(parts)


def day_revisions(db, uid, dates):
    """Read one contiguous chart window with the same wire tokens as a single-day edit."""
    if not dates:
        return {}
    bounds = (uid, min(dates), max(dates))
    epochs = dict(db.execute("SELECT date,revision FROM meal_day_revisions WHERE user_id=? AND date BETWEEN ? AND ?",
                             bounds))
    rows = {}
    for day, version in db.execute("""SELECT date,revision FROM meals JOIN meal_revisions ON meal_id=id
            WHERE user_id=? AND date BETWEEN ? AND ? ORDER BY date,id""", bounds):
        rows.setdefault(day, []).append(version)
    stamp = diary_guard.stamp(db, uid)
    return {day: digest([uid, day, epochs.get(day), rows.get(day, [])] + ([stamp] if stamp else []))
            for day in dates}


def day_revision(db, uid, day):
    epoch = db.execute("SELECT revision FROM meal_day_revisions WHERE user_id=? AND date=?", (uid, day)).fetchone()
    rows = db.execute("""SELECT revision FROM meals JOIN meal_revisions ON meal_id=id
        WHERE user_id=? AND date=? ORDER BY id""", (uid, day))
    return _versioned_digest(db, uid, [uid, day, epoch[0] if epoch else None, [r[0] for r in rows]])


def protect_source(db, meal_id, dishes, source):
    """An ordinary edit cannot turn private estimates into automatic uploads."""
    old_label = db.execute("SELECT source FROM diary_meal_labels WHERE meal_id=?", (meal_id,)).fetchone()
    old = list(db.execute("SELECT name,amount_source FROM meal_dishes WHERE meal_id=? ORDER BY id", (meal_id,)))
    protected = {i: name for i, (name, kind) in enumerate(old) if kind == "photo"}
    if old_label and old_label[0] == "照片估算":
        protected[0] = old[0][0] if old else None
    if not protected:
        return
    keep = {i for i, dish in enumerate(dishes) if dish[4] == "photo"}
    if source == "照片估算" and len(dishes) == 1:
        keep.add(0)
    if (not protected.keys() <= keep or source not in (None, "照片估算")
            or any(dish[0] in protected.values() and i not in keep and
                   (i >= len(old) or dish[0] != old[i][0]) for i, dish in enumerate(dishes))):
        raise ValueError("请保留照片估算来源。可直接修改原菜品的名称和分量。")


def _meal(db, uid, rec):
    return db.execute("""SELECT date,revision FROM meals JOIN meal_revisions ON meal_id=id
        WHERE user_id=? AND id=?""", (uid, rec)).fetchone()


def _identity(db, uid, rec):
    row = db.execute("SELECT stable_id FROM diary_identity WHERE user_id=? AND kind='meal' AND local_id=?",
                     (uid, str(rec))).fetchone()
    return row[0] if row else None


def _pending(db, uid, day):
    return db.execute("""SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?
        UNION ALL SELECT 1 FROM diary_decision WHERE user_id=? AND day=? AND state='queued'""", (uid, day, uid, day)).fetchone()


def check_move(db, uid, rec, first, last):
    # Cross-day deletes and creates are not atomic across two diary packets.
    if (diary_guard.changing(db, uid) or _identity(db, uid, rec)
            or _pending(db, uid, first) or _pending(db, uid, last)):
        raise StaleMeal("这餐已关联私有日记或正在同步，暂不能跨日移动。请先核对两天的记录。")


def _sync_state(db, uid, days):
    """Only send a digest to the caller. Do not include an account or remote ID."""
    if diary_guard.changing(db, uid):
        return None
    state = []
    for day in sorted(days):
        if _pending(db, uid, day):
            return None
        state.extend(list(row) for row in db.execute(
            "SELECT day,scope,version,fingerprint FROM diary_head WHERE user_id=? AND day=?", (uid, day)))
        state.extend(list(row) for row in db.execute("""SELECT day,kind,local_id,remote_id,fingerprint,server_hash,protected
            FROM diary_base WHERE user_id=? AND day=? AND kind IN ('meal','complete','menu') ORDER BY kind,local_id""",
            (uid, day)))
    return _versioned_digest(db, uid, state)


def _snapshot(row):
    """An allowlist of editable meal values, without media, analysis, or profile data."""
    data = compact(row, ("date", "name", "labelValues", "labelSource"))
    if not row["dishes"]:
        data["items"] = [compact(i, ("foodId","grams")) for i in row["items"]]
        return data
    data["dishes"] = []
    for dish in row["dishes"]:
        entry = compact(dish, ("name", "portionGrams", "weightBasis", "referenceDishId", "amountSource"))
        if dish["ingredients"] is not None:
            entry["ingredients"] = [compact(i, ("name","ratio","foodId")) for i in dish["ingredients"]]
        elif not entry.get("referenceDishId"):
            batch = dish.get("batch")
            if batch:
                entry["yieldGrams"] = batch["yieldGrams"]
            entry["items"] = [compact(i, ("foodId","grams")) for i in (batch or dish)["items"]]
        data["dishes"].append(entry)
    return data


def _before(store, db, uid, rec, day, days, request_hash, deleting):
    from . import shortcuts
    if day > date.today().isoformat():
        return None
    fence = _sync_state(db, uid, days)
    if not fence:
        return None
    stable = _identity(db, uid, rec)
    if deleting and stable and not db.execute("""SELECT 1 FROM diary_base WHERE user_id=?
            AND day=? AND kind='meal' AND local_id=?""", (uid, day, stable)).fetchone():
        return None
    row = next(r for r in store.records(db, uid, "meals", day, day) if r["id"] == rec)
    complete = [d for d in sorted(days) if db.execute(
        "SELECT 1 FROM meal_days WHERE user_id=? AND date=?", (uid, d)).fetchone()]
    undo = dict(original=request_hash, nonce=token_hex(16), at=int(time()), meal=_snapshot(row), complete=complete,
                plan=meal_plans.undo_anchor(db, uid, rec), sync=fence,
                identity=digest([uid, day, stable]) if stable else None)
    parts = db.execute("SELECT parts FROM meal_photo_parts WHERE meal_id=?", (rec,)).fetchone()
    if parts:
        # Returned to this window as part of the single-use undo packet.
        # The persistent receipt contains only a digest.
        undo["photoParts"] = parts[0]
    local_price = shortcuts.comparison(db, uid, rec, for_undo=True)
    if local_price is not None:
        undo["localPrice"] = local_price
    return undo


def _serving_scope(db, uid, rec):
    """Protect only a new, local serving and the exact task that it completed."""
    row = db.execute("""SELECT p.date,p.slot,l.identity,l.receipt,m.revision
        FROM planned_meals p JOIN meal_plan_links l USING(user_id,date,slot)
        JOIN meals e ON e.id=l.meal_id AND e.user_id=p.user_id AND e.date=p.date
        JOIN meal_revisions m ON m.meal_id=e.id
        WHERE p.user_id=? AND l.meal_id=? AND json_extract(p.data,'$.status')='done'""", (uid, rec)).fetchone()
    if (not row or not row["receipt"] or not row["receipt"].endswith(":"+row["revision"])
            or _identity(db, uid, rec)):
        return None
    day, slot = row["date"], row["slot"]
    sync = _sync_state(db, uid, [day])
    if not sync or db.execute("""SELECT 1 FROM diary_decision WHERE user_id=? AND day=?
            UNION ALL SELECT 1 FROM diary_photo_dispatch WHERE user_id=? AND day=? AND state IN ('sending','queued')""",
            (uid, day, uid, day)).fetchone():
        return None
    # A moved slot, delivery, snooze or quiet-setting change can change what
    # will happen if this task is reopened. Do not restore across such changes.
    marks = db.execute("""SELECT date,revision FROM daily_task_revisions
        WHERE user_id=? AND date IN ('',?) AND task=? ORDER BY date""", (uid,day,slot))
    controls = db.execute("""SELECT date,setting,revision FROM reminder_controls
        WHERE user_id=? AND date IN ('',?,date(?,'+1 day')) AND setting IN ('notifyMeal','quietFrom','quietTo','mute',?)
        ORDER BY date,setting""", (uid,day,day,"silenced:"+slot))
    delivery = db.execute("""SELECT status,fire_at FROM reminder_state
        WHERE user_id=? AND date=? AND task=?""", (uid,day,slot))
    sent = db.execute("""SELECT d.version,superseded,attempts,claimed_at,retry_at,g.task_revision
        FROM reminder_delivery d LEFT JOIN reminder_snooze_guard g USING(user_id,date,task,version)
        WHERE d.user_id=? AND d.date=? AND d.task=?""", (uid,day,slot))
    markers = [[tuple(item) for item in cursor] for cursor in (marks,controls,delivery,sent)]
    scope = digest(["serving", uid, date.today().isoformat(), rec, tuple(row), sync,
                    day_revision(db, uid, day), markers])
    return dict(planMeal=rec, date=day, key=slot, receipt=scope)


def serving_receipt(db, uid, result, *, was_complete=None, marks=None):
    """A retry can return the original undo window but must never extend it."""
    rec, now = result["id"], int(time())
    if was_complete is not None:
        db.execute("""DELETE FROM meal_plan_undo WHERE created<?
            AND meal_id IN (SELECT id FROM meals WHERE user_id=?)""", (now-UNDO_SECONDS,uid))
    scope = _serving_scope(db, uid, rec)
    if not scope:
        return
    if was_complete is not None:
        db.execute("INSERT INTO meal_plan_undo VALUES(?,?,?,?,?,?)",
                   (rec, now, scope["receipt"], was_complete, marks.get("snoozed",False), marks.get("silenced",False)))
    row = db.execute("SELECT created,scope FROM meal_plan_undo WHERE meal_id=?", (rec,)).fetchone()
    if row and row["scope"] == scope["receipt"] and 0 <= now - row["created"] <= UNDO_SECONDS:
        result["undo"] = scope


def _undo_serving(store, db, uid, undo):
    from . import reminders
    rec = undo.get("planMeal")
    if type(rec) is not int or not 0 < rec < 2**63 or _serving_scope(db, uid, rec) != undo:
        raise StaleMeal(CHANGED)
    row = db.execute("SELECT * FROM meal_plan_undo WHERE meal_id=?", (rec,)).fetchone()
    if not row or row["scope"] != undo["receipt"] or not 0 <= int(time()) - row["created"] <= UNDO_SECONDS:
        raise StaleMeal("撤销已失效，请核对当天记录。")
    # The normal delete triggers reopen precisely this plan and retire the
    # local row, its undo proof and its old id, all in the same transaction.
    anchor = meal_plans.undo_anchor(db, uid, rec)
    result = store.write(db, uid, "meals", "DELETE", rec, {})
    reminders.restore_meal_markers(db,uid,anchor["date"],anchor["key"],row)
    if row["was_complete"]:
        db.execute("INSERT INTO meal_days VALUES(?,?)", (uid,undo["date"]))
    token = meal_plans._token(db, uid, anchor["date"], anchor["key"], anchor["identity"])
    return {**result, "removed":True, "planToken":token}


def _undo(store, db, uid, payload):
    undo = payload.get("undo")
    if set(payload) != {"confirm", "undo"} or payload.get("confirm") is not True or not isinstance(undo, dict):
        raise ValueError("请核对并确认撤销这次修改。")
    if "planMeal" in undo:
        return _undo_serving(store, db, uid, undo)
    if not isinstance(undo.get("original"), str):
        raise ValueError("请核对并确认撤销这次修改。")
    original = undo["original"]
    receipt = db.execute("SELECT * FROM meal_requests WHERE user_id=? AND request_hash=?",
                         (uid, original)).fetchone()
    if not receipt or receipt["undo_hash"] != digest(undo):
        raise StaleMeal("撤销凭据已失效，请刷新后核对。")
    if not 0 <= int(time()) - undo["at"] <= UNDO_SECONDS:
        raise StaleMeal("撤销时间已过，请手动核对这餐。")
    if (_sync_state(db, uid, undo["days"]) != undo["sync"] or
            any(day_revision(db, uid, d) != rev for d, rev in undo["days"].items())):
        raise StaleMeal(CHANGED)
    meal = undo["meal"]
    day = meal["date"]
    restore = receipt["revision"] is None
    rec = None if restore else receipt["meal_id"]
    stable = None
    if restore and undo["identity"]:
        # Reattach the exact original key before the next diary projection.
        # A synced deletion or an in-flight exchange must never become a new row.
        candidates = [key for key, in db.execute(
            "SELECT local_id FROM diary_base WHERE user_id=? AND day=? AND kind='meal'", (uid, day))
            if digest([uid, day, key]) == undo["identity"]]
        if len(candidates) != 1 or db.execute("""SELECT 1 FROM diary_identity
                WHERE user_id=? AND kind='meal' AND stable_id=?""", (uid, candidates[0])).fetchone():
            raise StaleMeal(CHANGED)
        stable = candidates[0]
    if not restore:
        current = _meal(db, uid, rec)
        key = _identity(db, uid, rec)
        if not current or current["revision"] != receipt["revision"] or (
                digest([uid, day, key]) if key else None) != undo["identity"]:
            raise StaleMeal(STALE)
    result = store.write(db, uid, "meals", "POST" if restore else "PUT", rec, meal, _restore_meal=True)
    rec = result["id"]
    if "photoParts" in undo:
        db.execute("INSERT INTO meal_photo_parts VALUES(?,?)", (rec, undo["photoParts"]))
    if "localPrice" in undo:
        from . import shortcuts
        shortcuts.restore_price(db, uid, rec, undo["localPrice"])
    if stable:
        db.execute("INSERT INTO diary_identity VALUES(?,'meal',?,?)", (uid, str(rec), stable))
    meal_plans.restore_anchor(db, uid, undo["plan"], rec)
    for day in undo["complete"]:
        db.execute("INSERT INTO meal_days VALUES(?,?)", (uid, day))
    db.execute("UPDATE meal_requests SET undo_hash=NULL WHERE user_id=? AND request_hash=?", (uid, original))
    return result


def _check_payload(body, method):
    def check_rows(rows, allowed):
        if not isinstance(rows, list) or any(not isinstance(row, dict) or row.keys() - allowed for row in rows):
            raise ValueError("请只提交菜品和食材明细。")
    if (body.keys() - {"date", "name", "dishes", "items", "labelSource", "labelValues"}
            or (method == "DELETE" and body) or ("items" in body and "dishes" in body)
            or ("labelSource" in body) != ("labelValues" in body)
            or "labelValues" in body and not isinstance(body["labelValues"],dict)):
        raise ValueError("请只提交餐食明细。")
    items = {"foodId", "grams"}
    check_rows(body.get("items", []), items)
    dishes = body.get("dishes", [])
    check_rows(dishes, {"name", "portionGrams", "amountSource", "weightBasis", "referenceDishId",
                        "ingredients", "items", "yieldGrams"})
    for dish in dishes:
        if "ingredients" in dish and dish.get("items", []) != []:
            raise ValueError("请选择按比例或按克数填写食材。")
        check_rows(dish.get("items", []), items)
        check_rows(dish.get("ingredients", []), {"name", "foodId", "ratio"})


def _approval(db, uid, request_hash):
    # Keep request IDs stable across grant changes so a retry cannot become
    # another insert. An independent digest allows receipt lookups without a meal.
    stamp = diary_guard.stamp(db, uid)
    return digest([uid, request_hash, stamp]) + ":" if stamp else ""


def _replay(db, uid, receipt):
    approval, separator, _ = receipt["signature"].rpartition(":")
    if approval + separator != _approval(db, uid, receipt["request_hash"]):
        raise StaleMeal(CHANGED)
    current = _meal(db, uid, receipt["meal_id"])
    if (current["revision"] if current else None) != receipt["revision"]:
        return dict(ok=True, replayed=True, changed=True)
    result = dict(ok=True, id=receipt["meal_id"], revision=receipt["revision"], replayed=True)
    if current:
        marker = "manual:" + receipt["request_hash"] + ":" + receipt["revision"]
        # Keep the existing private photo marker. Only an original local
        # serving has a matching undo row; queued photos never acquire one.
        plan = db.execute("""SELECT slot FROM meal_plan_links WHERE user_id=? AND meal_id=? AND
            (receipt=? OR (receipt=? AND meal_id IN (SELECT meal_id FROM meal_plan_undo)))""",
            (uid, receipt["meal_id"], marker, "photo:"+receipt["revision"])).fetchone()
        if plan:
            result["completedPlan"] = plan[0]
            serving_receipt(db, uid, result)
    return result


def check_receipt(db, uid, data):
    if (type(uid) is not int or not 0 < uid < 2**63 or not isinstance(data, dict)
            or not diary_guard.current(db, uid, data)):
        raise StaleMeal(CHANGED)
    key = data.get("requestId")
    if set(data) - {"requestId", "journalVersion"} or not isinstance(key, str) or not REQUEST_ID.fullmatch(key):
        raise ValueError("请核对保存标识。")
    receipt = db.execute("SELECT * FROM meal_requests WHERE user_id=? AND request_hash=?",
                         (uid, digest([uid, key]))).fetchone()
    return _replay(db, uid, receipt) if receipt else {"ok": False}


def change(store, db, uid, method, rec, data, *, photo=False):
    """One transaction for the write, request receipt and (optional) undo guard."""
    from .store import day
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if (not isinstance(data, dict) or type(uid) is not int or not 0 < uid < 2**63
            or method not in ("POST", "PUT", "DELETE", "UNDO")
            or (method in ("PUT", "DELETE") and (type(rec) is not int or not 0 < rec < 2**63))
            or (method in ("POST", "UNDO") and rec is not None)):
        raise ValueError("请核对餐食操作。")
    if photo and (uid != 2 or method != "POST" or not data.get("requestId") or not data.get("journalVersion")):
        raise ValueError("请在个人档案中重新打开照片估算。")
    if not diary_guard.current(db, uid, data):
        raise StaleMeal(CHANGED)
    data = dict(data)
    version = data.pop("journalVersion", None)
    if method != "UNDO" and not (version or "requestId" in data or "revision" in data):
        # Legacy clients may only edit untouched local records. Never downgrade
        # a modern receipt or allow a stale bare ID to edit a recycled row.
        if rec and (_identity(db, uid, rec) or db.execute("""
                SELECT 1 FROM meal_requests WHERE user_id=:uid AND meal_id=:rec
                UNION ALL SELECT 1 FROM meal_retired_ids WHERE user_id=:uid AND meal_id=:rec
                UNION ALL SELECT 1 FROM edits WHERE user_id=:uid AND object_id=:rec
                AND kind='meals' AND action='delete' LIMIT 1""", {"uid": uid, "rec": rec}).fetchone()):
            raise StaleMeal(STALE)
        _check_payload(data, method)
        if method == "PUT" and (current := _meal(db, uid, rec)):
            target = day(data.setdefault("date", current["date"]))
            if current["date"] != target:
                check_move(db, uid, rec, current["date"], target)
        return store.write(db, uid, "meals", method, rec, data)
    body = dict(data)
    key = body.pop("requestId", None)
    if not isinstance(key, str) or not REQUEST_ID.fullmatch(key):
        raise ValueError("保存标识无效，请重新打开餐食。")
    request_hash = digest([uid, key])
    signature = _approval(db, uid, request_hash) + digest([uid, key, "PHOTO" if photo else method, rec, body])
    receipt = db.execute("SELECT * FROM meal_requests WHERE user_id=? AND request_hash=?",
                         (uid, request_hash)).fetchone()
    if receipt:
        if receipt["signature"] != signature:
            raise StaleMeal("这次操作已处理，内容发生了变化，请刷新后核对。")
        return _replay(db, uid, receipt)
    undo = parts = plan = None
    if method == "UNDO":
        result = _undo(store, db, uid, body)
    else:
        price_hint = None
        if "shortcutHints" in body:
            if (method != "POST" or photo or "labelValues" in body or not isinstance(body["shortcutHints"], dict)):
                raise ValueError("请在记录新餐食时核对计价依据。")
            price_hint = body.pop("shortcutHints")
        if photo:
            from . import meal_photo_review
            body, parts, plan = meal_photo_review.verified(store, db, uid, body)
        first = None
        if rec is not None:
            current = _meal(db, uid, rec)
            if not current or body.pop("revision", None) != current["revision"]:
                raise StaleMeal(STALE)
            first = current["date"]
            days = {first} if method == "DELETE" else {first, day(body.setdefault("date", first))}
            if len(days) > 1:
                check_move(db, uid, rec, first, next(iter(days - {first})))
            undo = _before(store, db, uid, rec, first, days, request_hash, method == "DELETE")
        manual = None
        if "completeMealPlan" in body:
            if (method!="POST" or photo or not version or "dayRevision" not in body
                    or "budgetRevision" not in body or "date" not in body or "dishes" not in body):
                raise StaleMeal("请重新核对要完成的用餐计划。")
            manual = body.pop("completeMealPlan")
            if not isinstance(manual,str) or not manual:
                raise StaleMeal("请重新核对要完成的用餐计划。")
        if "budgetRevision" in body:
            from . import meal_budget
            target = day(body.get("date"))
            if (method not in ("POST", "PUT") or "dayRevision" not in body or
                    body.pop("budgetRevision") != meal_budget.preview_revision(db, uid, target, previous=first)):
                raise StaleMeal("饮食记录或目标已变化，请重新核对余量。")
        if "dayRevision" in body and method != "DELETE":
            target = day(body.get("date"))
            if body.pop("dayRevision") != day_revision(db, uid, target):
                raise StaleMeal(CHANGED)
        _check_payload(body, method)
        if method == "PUT" and body.get("labelSource") == "照片估算":
            from . import meal_photo_review
            parts = meal_photo_review.unchanged_parts(db, uid, rec, body)
        if manual:
            from . import meal_preview
            # Recalculate against the same locked snapshot as the write. A
            # checkbox for one draft cannot complete another plan or portion.
            view = meal_preview.for_day(store, db, uid, dict(body, completeMealPlan=manual))["dayPreview"]
            slot = view["released"]["key"]
            result = meal_plans.save_serving(store,db,uid,body["date"],slot,body,"manual:"+request_hash,
                                             with_undo=True)
            result["completedPlan"] = slot
        elif photo and data["syncPhotoMeal"]:
            from . import diary_photo_dispatch
            result = diary_photo_dispatch.enqueue(store, db, uid, body, body["date"], plan=plan)
        elif plan:
            result = meal_plans.save_serving(store,db,uid,body["date"],plan["key"],body,"photo",with_undo=True)
        else:
            result = store.write(db, uid, "meals", method, rec, body)
        if plan:
            result["completedPlan"] = plan["key"]
        if price_hint is not None:
            from . import shortcuts
            shortcuts.remember_price(db, uid, result["id"], price_hint)
        if parts:
            db.execute("INSERT INTO meal_photo_parts VALUES(?,?)", (result["id"], parts))
        if undo:
            undo["days"] = {d: day_revision(db, uid, d) for d in sorted(days)}
            result["undo"] = undo
        elif rec is not None:
            result["undoUnavailable"] = True
    rev = None if method == "DELETE" or result.get("removed") else _meal(db, uid, result["id"])["revision"]
    db.execute("INSERT INTO meal_requests VALUES(?,?,?,?,?,?)",
               (uid, request_hash, signature, result["id"], rev, digest(undo) if undo else None))
    return {**result, "revision":rev}
