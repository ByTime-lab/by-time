"""Apply a paired, ordinary meal correction without pooling day access.

An optional *native-only* hint can bind exactly two days of an existing grant.
No new transport, meal fields, permissions, outbox or durable journal.
"""
from datetime import date

from . import diary_auto as auto, diary_sync as sync, diary_records as records
from .diary_records import require
from .store import day as valid_day

UID = auto.UID


def remember(cycle, day, response):
    """Validate before using the peer date in another read."""
    cycle.meal_pairs.pop(day, None)
    require(response.get("mealPairs") == "paired/1")
    if "mealPair" not in response:
        return
    fields = ("day", "version", "id", "peer", "key", "foodId")
    hint = records.fields(response["mealPair"], fields, fields)
    peer = valid_day(hint["day"])
    require(cycle.cfg["first"] <= peer <= date.today().isoformat() and peer != day)
    require(type(hint["version"]) is int and 0 < hint["version"] < 2**53)
    require(type(hint["foodId"]) is int and 0 < hint["foodId"] < 2**31)
    require(all(isinstance(hint[k], str) and records.KEY_RE.fullmatch(hint[k]) for k in ("id", "peer")))
    require(isinstance(hint["key"], str) and auto.DEVICE.fullmatch(hint["key"]))
    cycle.meal_pairs[day] = hint


def _hold(cycle, days):
    for day in days:
        if day not in cycle.wait_pairs:
            cycle.wait_pairs.append(day)
        if day not in cycle.holds:
            cycle.holds.append(day)
    return False


def _pending(db, day):
    from . import diary_photo_dispatch
    return (diary_photo_dispatch.pending(db, UID, day) or
            db.execute("SELECT 1 FROM diary_outbox WHERE user_id=? AND day=?", (UID, day)).fetchone())


def _read(cycle, db, day, data, marker):
    config = auto.one(cycle.cfg, day)
    cfg, plans, _ = sync.compare(cycle.store, db, UID, {**config, "bundle":data})
    require(len(plans) == 1 and plans[0]["version"] == cycle.latest.get(day))
    plan = plans[0]
    # The linked meal must be an ordinary, visible row on this exact day.
    rows = [p for p in plan["pairs"] if p["kind"] == "meal" and p["remoteId"] == marker["id"]]
    if len(rows) != 1 or plan["warnings"]:
        return None
    row = rows[0]
    require(row["cloud"] and not records.has_analysis("meal", row["cloud"]))
    # Leave all training, reminders, photo releases, and unrelated corrections
    # to the usual per-day merge, with its existing rules and receipt checks.
    meals = {**plan,"pairs":[p for p in plan["pairs"] if p["kind"] == "meal"]}
    return meals, cfg, row


def _pick(cycle, db, meals, cfg, row, context):
    filtered, choices, conflicts = auto.split_plan(meals, cfg, cycle.choices, db, meal_context=context)
    if conflicts:
        return None
    related = [p for p in filtered["pairs"] if p is row or
               ("group" in row and p.get("group") == row["group"])]
    if not related:
        return None
    pulls, pushes, bases = sync.select_ops({**meals, "pairs":related}, choices)
    # A local choice still travels through the original outbox. Do not forge
    # a remote acknowledgement for it. Same rows need no second local write.
    if pushes or not pulls:
        return ()
    # A new PC can have several independent local servings overlapping
    # the same remote meal. Only an explicit choice covers the entire group.
    if len(pulls) > 1:
        require("group" in row and choices.get(row["group"]) == "cloud")
        require(all(not records.has_analysis("meal", value) for p in related
                    for value in (p["local"], p["cloud"]) if value))
    require(len(pulls) == len(bases) and
            sum(base[2] == row["remoteId"] and op["value"] == row["cloud"]
                for op, base in zip(pulls, bases)) == 1)
    return pulls, bases


def _apply(store, db, day, pulls, bases):
    require(len({op["id"] for op in pulls}) == len(pulls))
    for op, (kind, lid, rid, remote_hash, protected) in zip(pulls, bases):
        require(kind == op["kind"] == "meal" and op["id"] == lid and not protected)
        require(remote_hash == sync.digest(op["value"]))
    records.apply_day(store, db, UID, day, pulls, False)
    rows, hidden = records.collect(store, db, UID, day, day, ["meals"], False)
    for kind, lid, rid, remote_hash, _ in bases:
        stored = rows.get(day, {}).get((kind, lid))
        require((stored is None) == (remote_hash == sync.EMPTY) and (day, kind, lid) not in hidden)
        db.execute("DELETE FROM diary_base WHERE user_id=? AND day=? AND kind=? AND local_id=?",
                   (UID, day, kind, lid))
        if stored is not None:
            db.execute("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,?)",
                       (UID, day, kind, lid, rid, sync.digest(stored), remote_hash, 0))
    # The day is still dirty. A normal day receipt must cover any other edits,
    # including an offline change made between this commit and its next read.
    db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)", (UID, day))


def receive(cycle, day, data):
    marker = cycle.meal_pairs.get(day)
    peer = cycle.pair_index.get(day)
    if not marker or marker["day"] != peer:
        return _hold(cycle, (day, peer) if peer else (day,))
    days = (day, peer)
    version = cycle.latest.get(day)
    if marker["version"] != cycle.latest.get(peer) or not version:
        return _hold(cycle, days)
    stamp = (day, version, marker["key"], peer, marker["version"])
    if stamp in cycle.checked_pairs:
        return True
    with cycle.locked() as db:
        if any(_pending(db, d) for d in days):
            return _hold(cycle, days)
        # A completed pair needs no second read when only this PC changed.
        if all(db.execute("SELECT 1 FROM diary_head WHERE user_id=? AND day=? AND version=? AND fingerprint<>?",
                          (UID, d, cycle.latest[d], sync.EMPTY)).fetchone() for d in days):
            return True
    # No SQLite lock while waiting for a transport. The usual training
    # projection belongs to the current day, not the temporary peer read.
    meta = cycle.retry_metadata
    try:
        other, _, _ = cycle.download(peer)
    finally:
        cycle.retry_metadata = meta
    expected = dict(day=day, key=marker["key"], version=version, id=marker["peer"], peer=marker["id"],
                    foodId=marker["foodId"])
    if cycle.meal_pairs.get(peer) != expected:
        return _hold(cycle, days)
    accepted = []
    with cycle.locked() as db:
        if any(_pending(db, d) for d in days):
            return _hold(cycle, days)
        inputs = {}
        slots = []
        for d, packet in ((day, data), (peer, other)):
            inputs[d] = _read(cycle, db, d, packet, cycle.meal_pairs[d])
            if not inputs[d]:
                return _hold(cycle, days)
            meal = inputs[d][2]["cloud"]
            require(sum(i["foodId"] == marker["foodId"] for dish in meal["dishes"]
                        for i in dish.get("items", [])) == 1)
            slots.append(meal["slot"])
        if slots[0] != slots[1]:
            return _hold(cycle, days)
        # Stable even if the next cycle reads the opposite day first. Bind
        # both revisions, local snapshots, row identities and the pairing.
        context = sync.digest(["meal-pair/1", [
            [d, cycle.meal_pairs[d], inputs[d][0]["localHash"], inputs[d][0]["pairs"]]
            for d in sorted(days)]])
        waiting = False
        for d in days:
            patch = _pick(cycle, db, *inputs[d], context)
            if patch is None:
                waiting = True
            elif patch:
                accepted.append((d, *patch))
        if waiting:
            # Both decisions are needed in the same attempt. Return the
            # complete list so a partially selected row stays on screen.
            for d, (meals, cfg, _) in inputs.items():
                _, _, issues = auto.split_plan(meals, cfg, {}, db, meal_context=context)
                cycle.conflicts.extend({**issue, "pairedWith":cycle.meal_pairs[d]["day"]} for issue in issues)
            return _hold(cycle, days)
        for entry in accepted:
            _apply(cycle.store, db, *entry)
        if accepted:
            db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?", (UID,))
    cycle.pair_context.update(dict.fromkeys(days, context))
    cycle.incoming += sum(len(pulls) for _, pulls, _ in accepted)
    cycle.checked_pairs.update((stamp, (peer, marker["version"], marker["key"], day, version)))
    return True
