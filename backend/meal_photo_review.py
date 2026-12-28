"""One local, revision-bound review. Neither endpoint accepts media or prose."""
from datetime import date
import json

from . import diary_guard, diary_photo_dispatch, diary_records, meal_changes, meal_photo_estimate
from . import meal_plans, meal_preview
from .diary_sync import digest, encode

_FIELDS = {"date", "name", "photoEstimate"}
_SLOTS = ("早餐", "午餐", "晚餐", "加餐", "早午餐")


def _review(store, db, uid, data):
    from .store import day
    if (type(uid) is not int or uid != 2 or not isinstance(data, dict)
            or data.keys() != _FIELDS or data["name"] not in _SLOTS):
        raise ValueError("请在个人档案中核对餐次和菜品。")
    chosen = day(data["date"])
    if chosen > date.today().isoformat():
        raise ValueError("实际用餐不能选未来日期。")
    estimate = meal_photo_estimate.preview(data["photoEstimate"])
    body = dict(name=data["name"], date=chosen, **estimate.pop("body"))
    if "labelValues" in body:
        diary_records.checked_meal(dict(slot="其他", dishes=body["dishes"],
                                       nutrients=body["labelValues"], source=body["labelSource"]), chosen)
    calculated = dict(complete=True, totals=estimate["totals"])
    balance = meal_preview.with_balance(store, db, uid, body, calculated)["dayPreview"]
    existing = db.execute("SELECT name FROM meals WHERE user_id=? AND date=?", (uid, chosen))
    collision = any(meal_plans.canonical_slot(row[0], None) in (None, body["name"]) for row in existing)
    eligible = not collision and body["name"] in diary_records.MEALS
    reason = diary_photo_dispatch.unavailable_reason(db, uid, chosen) if eligible else None
    result = dict(**estimate, dayPreview=balance, collision=collision, canSync=eligible and reason is None)
    if reason:
        result["localReason"] = reason
    # Invalidate edited inputs, a switched profile, changed day and superseded
    # calculation. The digest is a form precondition, not a login credential.
    result["previewId"] = digest(["photo-1", uid, diary_guard.journal_version(db, uid), data, body, result])
    return body, result


def preview(store, db, uid, data):
    return _review(store, db, uid, data)[1]


def verified(store, db, uid, packet):
    if (packet.keys() != _FIELDS | {"previewId", "syncPhotoMeal"}
            or type(packet["syncPhotoMeal"]) is not bool or not isinstance(packet["previewId"], str)):
        raise ValueError("请重新核对这餐的照片估算和同步选择。")
    body, view = _review(store, db, uid, {k: packet[k] for k in _FIELDS})
    if packet["previewId"] != view["previewId"]:
        raise meal_changes.StaleMeal("餐食或当日数据已变化，请重新核算再保存。")
    if packet["syncPhotoMeal"] and not view["canSync"]:
        raise meal_changes.StaleMeal(diary_photo_dispatch.UNAVAILABLE)
    # Store only the reviewed serving values. No raw model response, paths,
    # image bytes, private prompts, or additional ledger entries.
    parts = None
    if view["mode"] == "combined":
        parts = encode([{key: row[key] for key in ("name","grams","totals","source")}
                        for row in view["dishes"]])
    return body, parts


def unchanged_parts(db, uid, rec, body):
    """Re-dating or changing just the slot leaves the nutrition breakdown valid."""
    dishes = body.get("dishes")
    if not isinstance(dishes, list) or len(dishes) != 1:
        return None
    saved = db.execute("""SELECT p.parts,d.name,d.portion_grams,l.nutrients
        FROM meals m JOIN meal_photo_parts p ON p.meal_id=m.id
        JOIN meal_dishes d ON d.meal_id=m.id JOIN diary_meal_labels l ON l.meal_id=m.id
        WHERE m.id=? AND m.user_id=?""", (rec,uid)).fetchone()
    if (saved and saved[1] == dishes[0].get("name") and saved[2] == dishes[0].get("portionGrams")
            and json.loads(saved[3]) == body["labelValues"]):
        return saved[0]
    return None


def decorate(db, uid, meals):
    """Enrich only the desktop diary UI. Not used for export, sync or totals."""
    if uid != 2:
        return
    photos = {m["id"]: m for m in meals if m.get("labelSource") == "照片估算"
              or any(d.get("amountSource") == "photo" for d in m["dishes"])}
    if not photos:
        return
    for mid, parts in db.execute("""SELECT p.meal_id,p.parts FROM meal_photo_parts p
            JOIN meals m ON m.id=p.meal_id WHERE m.user_id=?""", (uid,)):
        if mid in photos:
            photos[mid]["photoParts"] = json.loads(parts)
    # Only expose status. An acknowledged baseline is evidence for the last
    # exchange, not a guarantee that another device has not edited its copy.
    for mid, fingerprint in db.execute("""SELECT m.id,b.fingerprint FROM meals m
            JOIN diary_identity i ON i.user_id=m.user_id AND i.kind='meal' AND i.local_id=CAST(m.id AS TEXT)
            JOIN diary_base b ON b.user_id=i.user_id AND b.kind=i.kind AND b.local_id=i.stable_id
            WHERE m.user_id=? AND b.day=m.date AND b.protected=1""", (uid,)):
        if mid in photos:
            row = photos[mid]
            try:
                current = digest(diary_records.meal_wire(row))
            except ValueError:
                # A valid local edit can be unsuitable for external transfer.
                # Keep the local diary readable without relaxing wire checks.
                current = None
            row["photoSync"] = "acknowledged" if fingerprint == current else "changed"
    for mid, state, rev in db.execute("SELECT meal_id,state,revision FROM diary_photo_dispatch WHERE user_id=?", (uid,)):
        if mid in photos:
            row = photos[mid]
            row["photoSync"] = state if row["revision"] == rev else "stale"
