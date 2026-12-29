"""Read-only placement of verified open sets in the active workout.

An unfinished movement is one row even when there are several holes. The
first hole is the next set number, not a reason to renumber other actuals.
No names, loads, notes, service task IDs or clock values belong here.
"""
from collections import Counter, defaultdict

from .diary_records import KEY_RE, fields, require

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_planned_positions(
    user_id INTEGER NOT NULL REFERENCES diary_auto(user_id) ON DELETE CASCADE,
    day TEXT NOT NULL, version INTEGER NOT NULL, remote_id TEXT NOT NULL,
    session INTEGER NOT NULL, movement INTEGER NOT NULL, first_open INTEGER NOT NULL,
    total INTEGER NOT NULL, members INTEGER NOT NULL, stamp TEXT NOT NULL,
    PRIMARY KEY(user_id,day,remote_id)
);
-- Ephemeral layout for sets explicitly confirmed on this computer while
-- offline, or acknowledged but not yet returned by the journal.
CREATE TABLE IF NOT EXISTS diary_focus_positions(
    workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL, day TEXT NOT NULL, remote_id TEXT NOT NULL,
    stamp TEXT NOT NULL, position INTEGER NOT NULL, local_order INTEGER NOT NULL,
    FOREIGN KEY(user_id,day,remote_id)
        REFERENCES diary_planned_positions(user_id,day,remote_id) ON DELETE CASCADE
);
"""


def extract(row, records, positions):
    """Resolve 1-based numbers in the workout projection only, not all diary rows."""
    values = row.pop("plannedPositions", None)
    require(isinstance(values, list) and len(values) <= len(records))
    if any(isinstance(r, dict) and r.get("kind") == "work" for r in row.get("hidden", ())):
        return []
    occupied, attempted = defaultdict(set), defaultdict(set)
    for entry in positions:
        if "session" not in entry:
            continue
        group = (entry["session"], entry["movementNumber"])
        attempted[group].add(entry["setNumber"])
        if not records[entry["id"]].get("failed"):
            occupied[group].add(entry["setNumber"])
    keys = list(records)
    entries, seen, groups = [], set(), set()
    names = ("recordNumber", "session", "movementNumber", "firstOpenSet", "totalSets")
    for value in values:
        fields(value, names, names)
        number, session, movement, first, total = (value[k] for k in names)
        require(all(type(n) is int and 1 <= n <= limit for n, limit in
                    zip((number, session, movement, first, total), (len(keys), len(keys), 40, 100, 100))))
        key, group = keys[number-1], (session, movement)
        w = records[key]
        require(isinstance(key, str) and KEY_RE.fullmatch(key) and key not in seen and group not in groups)
        require(isinstance(w, dict) and w.get("completedSets") == 0 and not w.get("failed") and
                type(w.get("sets")) is int and w["sets"] > 0)
        filled = occupied[group]
        require(max(attempted[group], default=0) <= total and w["sets"] + len(filled) == total)
        require(first == next(n for n in range(1, total+1) if n not in filled))
        seen.add(key)
        groups.add(group)
        entries.append(dict(id=key, session=session, movementNumber=movement, firstOpenSet=first, totalSets=total))
    return entries


def remember(db, uid, day, version, state, meta):
    """Only an acknowledged, complete training projection can prescribe order."""
    if not meta or "plannedPositions" not in meta:
        return
    plans = meta["plannedPositions"]
    writes = {p["id"] for p in state["pushes"] if p["kind"] == "work"}
    if plans and writes and not any(p["kind"] == "work" for p in state["pulls"]):
        # A successful split receipt is followed by an authoritative
        # read-back. Keep the stamped, explicitly local placement until then.
        # Never transfer it to a different remote snapshot or an unrelated edit.
        trusted = {r[0] for r in db.execute("""
            SELECT b.remote_id FROM diary_focus_positions f
            JOIN diary_planned_positions p USING(user_id,day,remote_id)
            JOIN workout_stamps s ON s.workout_id=f.workout_id AND s.version=f.stamp
            JOIN diary_identity i ON i.user_id=p.user_id AND i.kind='work' AND i.local_id=CAST(f.workout_id AS TEXT)
            JOIN diary_base b ON b.user_id=p.user_id AND b.day=p.day AND b.kind='work' AND b.local_id=i.stable_id
            WHERE p.user_id=? AND p.day=? AND p.version=? AND b.protected=0""", (uid, day, state["version"]))}
        if writes <= trusted and version == state["version"] + 1:
            db.execute("UPDATE diary_planned_positions SET version=? WHERE user_id=? AND day=? AND version=?",
                       (version, uid, day, state["version"]))
            return
    db.execute("DELETE FROM diary_planned_positions WHERE user_id=? AND day=?", (uid, day))
    if not plans or writes:
        return
    checked = {rid for kind, _, rid, _, protected in state["bases"] if kind == "work" and not protected}
    stamps = dict(db.execute("""
        SELECT b.remote_id,s.version FROM diary_base b
        JOIN diary_identity i ON i.user_id=b.user_id AND i.kind=b.kind AND i.stable_id=b.local_id
        JOIN workouts w ON w.id=CAST(i.local_id AS INTEGER) AND w.user_id=b.user_id AND w.date=b.day
        JOIN workout_stamps s ON s.workout_id=w.id
        WHERE b.user_id=? AND b.day=? AND b.kind='work' AND b.protected=0""", (uid, day)))
    counts = Counter(p["session"] for p in plans)
    counts.update(p["session"] for p in meta["positions"] if "session" in p)
    db.executemany("INSERT INTO diary_planned_positions VALUES(?,?,?,?,?,?,?,?,?,?)",
                   [(uid, day, version, p["id"], p["session"], p["movementNumber"], p["firstOpenSet"],
                     p["totalSets"], counts[p["session"]], stamps[p["id"]])
                    for p in plans if p["id"] in checked and p["id"] in stamps])


def after_step(db, uid, before, row, action):
    """Extend only an exact active slot, in the same transaction as its confirmed local step."""
    if uid != 2 or not row.get("flowAnchor") or action not in ("complete","correct","undo"):
        return
    day, ident = row["date"], row["id"]
    parent = db.execute("""
        SELECT p.remote_id FROM diary_planned_positions p
        JOIN diary_head h ON h.user_id=p.user_id AND h.day=p.day AND h.version=p.version
        JOIN diary_base b ON b.user_id=p.user_id AND b.day=p.day AND b.kind='work' AND b.remote_id=p.remote_id
        JOIN diary_identity i ON i.user_id=p.user_id AND i.kind='work' AND i.stable_id=b.local_id
        LEFT JOIN diary_focus_positions f ON f.user_id=p.user_id AND f.day=p.day AND f.remote_id=p.remote_id
        WHERE p.user_id=? AND p.day=? AND b.protected=0 AND (i.local_id=? OR f.workout_id=?)""",
        (uid, day, str(ident), ident)).fetchone()
    if not parent:
        return
    # A stale or unrelated edit cannot produce a flowAnchor. Never infer
    # the slot from matching exercise names, loads or the latest row ID.
    def mark(workout_id, position, order):
        db.execute("""INSERT OR REPLACE INTO diary_focus_positions
                      SELECT workout_id,?,?,?,version,?,? FROM workout_stamps WHERE workout_id=?""",
                   (uid,day,parent[0],position,order,workout_id))
    if action == "undo":
        mark(ident,row["flowPosition"],0)
        return
    order = row.get("historyOrder") or max((r.get("historyOrder",0) for r in before if r["date"]==day), default=0)+1
    mark(ident,row["flowPosition"],order)
    if action != "complete":
        return
    child = db.execute("SELECT remainder FROM diary_work_splits WHERE user_id=? AND day=? AND actual=?",
                       (uid, day, ident)).fetchone()
    if child:
        taken = {r["flowPosition"] for r in before if r["date"]==day and r.get("flowAnchor")==row["flowAnchor"]
                 and r["flowMove"]==row["flowMove"] and r.get("completedSets") and not r.get("failed")}
        taken.add(row["flowPosition"])
        next_slot = next((n for n in range(1,row["flowSize"]+1) if n not in taken), None)
        if next_slot:
            mark(child[0],next_slot,0)


def _complete_projection(members, local, totals, group):
    """A missing stamp on an otherwise occupied movement must invalidate all of it."""
    filled, pending = defaultdict(set), Counter()
    for row, movement, position in members:
        if not row.get("failed"):
            filled[movement].add(position)
    for row, movement, position, order in local:
        if order:
            if position in filled[movement]:
                return False
            filled[movement].add(position)
    for row, movement, position, order in local:
        if order:
            continue
        total = totals[group, movement]
        first = next((n for n in range(1, total+1) if n not in filled[movement]), None)
        if movement in pending or position != first:
            return False
        pending[movement] = row["sets"]
    return all(len(filled[m]) + pending[m] == totals[group,m] for m in {m for _,m,_,_ in local})


def annotate(db, uid, rows):
    """Join positions only inside a fully evidenced day/session, ahead of the legacy fallback."""
    if uid != 2 or not rows:
        return
    by_id = {}
    sessions = defaultdict(list)
    for r in rows:
        if r.get("setGroup"):
            continue
        if r.get("historySession"):
            sessions[r["date"], r["historySession"]].append((r, r["historyMovement"], r["historySet"]))
        elif not r.get("failed"):
            by_id[r["id"]] = r
    if not by_id:
        return
    expected, totals, roots, locals_by_group = {}, {}, defaultdict(set), defaultdict(list)
    for p in db.execute("""
        SELECT p.*,s.workout_id AS local,f.local_order,f.position FROM diary_planned_positions p
        JOIN diary_auto a ON a.user_id=p.user_id AND a.first<=p.day AND instr(a.scopes,'"training"')>0
        JOIN diary_features cap ON cap.user_id=p.user_id AND json_extract(cap.features,'$.trainingSessions')=1
          AND json_extract(cap.features,'$.trainingRest')=1
        JOIN diary_head h ON h.user_id=p.user_id AND h.day=p.day AND h.version=p.version
        JOIN diary_base b ON b.user_id=p.user_id AND b.day=p.day AND b.kind='work' AND b.remote_id=p.remote_id
        JOIN diary_identity i ON i.user_id=b.user_id AND i.kind=b.kind AND i.stable_id=b.local_id
        LEFT JOIN diary_focus_positions f ON f.user_id=p.user_id AND f.day=p.day AND f.remote_id=p.remote_id
        JOIN workout_stamps s ON s.workout_id=COALESCE(f.workout_id,CAST(i.local_id AS INTEGER))
          AND s.version=COALESCE(f.stamp,p.stamp)
        WHERE p.user_id=? AND p.day BETWEEN ? AND ? AND b.protected=0
          AND NOT EXISTS(SELECT 1 FROM diary_policy WHERE user_id=p.user_id)""",
        (uid, rows[0]["date"], rows[-1]["date"])):
        row = by_id.get(p["local"])
        if not row or row["date"] != p["day"] or bool(row.get("completedSets")) != bool(p["local_order"]):
            continue
        group = p["day"], p["session"]
        expected[group] = p["members"]
        totals[group, p["movement"]] = p["total"]
        roots[group].add(p["remote_id"])
        locals_by_group[group].append((row,p["movement"],p["position"] or p["first_open"],p["local_order"]))
    for group, size in expected.items():
        members = sessions[group]
        if len(members) + len(roots[group]) != size:
            # E.g. one of the local rows was just changed, removed or regrouped.
            continue
        provisional = locals_by_group[group]
        if not _complete_projection(members, provisional, totals, group):
            continue
        for row, movement, position, order in provisional:
            if order:
                row.update(historySession=group[1],historyMovement=movement,historySet=position,
                           historyOrder=order,historyPending=True)
            members.append((row,movement,position))
        anchors, maximum, finished = {}, {}, Counter()
        for row, movement, position in members:
            anchors[movement] = min(anchors.get(movement, row["id"]), row["id"])
            if row.get("completedSets") or row.get("failed"):
                maximum[movement] = max(maximum.get(movement, 0), position)
                if not row.get("failed"):
                    finished[movement] += 1
        anchor = min(anchors.values())
        for row, movement, position in members:
            row.update(flowAnchor=anchor, flowMove=movement, flowStart=anchors[movement],
                       flowPosition=position, flowSize=totals.get((group, movement), maximum.get(movement,position)))
            # The ceiling may move down only as far as the last performed
            # slot. A missing set before it cannot be removed by trimming.
            holes=maximum.get(movement,0)-finished[movement]
            if holes>0 and not row.get("completedSets") and not row.get("failed"):
                row["minimumOpenSets"]=holes
