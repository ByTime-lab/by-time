"""Transaction-safe edits of the same diary records used by Focus and Next Training."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import groupby
import json
from time import time

from . import (day_agent, diary_guard, diary_records, focus_clock, next_training, training_sheet as sheet,
               week_agent, workout_import, workout_sets)
from .diary_sync import digest, encode
from .workout_sets import StaleWorkout

SCHEMA = """
CREATE TABLE IF NOT EXISTS training_conversations(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL, session TEXT NOT NULL, revision TEXT NOT NULL, content TEXT NOT NULL,
    PRIMARY KEY(user_id,day,session)
);
CREATE TABLE IF NOT EXISTS training_chat_preferences(
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, ask_first INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS training_chat_feedback(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL,
    feeling TEXT NOT NULL, PRIMARY KEY(user_id,day)
);
CREATE TABLE IF NOT EXISTS training_chat_outline(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, day TEXT NOT NULL,
    goal TEXT NOT NULL, minutes INTEGER, PRIMARY KEY(user_id,day)
);
CREATE TABLE IF NOT EXISTS training_chat_receipts(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, request_key TEXT NOT NULL,
    signature TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY(user_id,request_key)
);
CREATE TABLE IF NOT EXISTS training_chat_inflight(
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL, session TEXT NOT NULL, request_key TEXT NOT NULL,
    PRIMARY KEY(user_id,day,session)
);
"""
STALE = "训练、档案或对话有更新，请重读后再核对这次修改。"
UNSAFE = "这组有其他变动或已关联日记，请核对最新进度。"


def sessions(db, uid, day, records):
    local = dict(db.execute("""SELECT w.id,t.session FROM workouts w JOIN training_sheet_titles t
                               ON t.workout_id=w.id WHERE w.user_id=? AND w.date=?""", (uid, day)))
    groups = defaultdict(list)
    # The verified flow anchor spans the performed prefix AND unperformed
    # positions. Only the prefix is allowed to carry historySession.
    links = {w["flowAnchor"]: w["historySession"] for w in records
             if w.get("flowAnchor") and w.get("historySession")}
    for w in records:
        name = local.get(w["id"])
        source = w.get("historySession") or links.get(w.get("flowAnchor"), w.get("flowAnchor"))
        if not name and source is not None:
            name = "s" + digest([uid, day, source])[:24]
        groups[name or "day"].append(w)
    if not groups:
        groups["day"] = []
    return groups


def focus_sessions(db, uid, state):
    """Attach a read-only projection to local execution, never to an export or sync."""
    day = state["today"]
    groups = sessions(db, uid, day, [w for w in state["workouts"] if w["date"] == day])
    if len(groups) > 1:
        state["trainingSessions"] = {key: [w["id"] for w in sheet.order(rows)] for key, rows in groups.items()}


class Session:
    def __init__(self, store, db, uid, day, session=None, current=None):
        self.store, self.db, self.uid, self.day = store, db, uid, day
        self.catalog = store.exercise_map(db, uid)
        self.today = date.today().isoformat()
        self.profile = store.read_profile(db, uid)
        self.calendar, stamp = next_training._calendar(db, uid, day)
        self.clock = focus_clock.read(db, uid, day)
        self.daily = store.records(db, uid, "workouts", day, day)
        groups = sessions(db, uid, day, self.daily)
        self.choices = [dict(key=k, label=sheet.title_for(db, rows) or (rows[0]["name"] if rows else "当天训练"))
                        for k, rows in groups.items()]
        if not session and not current and self.clock:
            current = self.clock.get("lastId")
        if session and session not in groups:
            raise StaleWorkout(STALE)
        if not session and current:
            session = next((k for k, rows in groups.items() if any(w["id"] == current for w in rows)), None)
        if not session and len(groups) == 1:
            session = next(iter(groups))
        self.session = session
        self.records = groups.get(session, [])
        self.params = (uid, day, session)
        self.original = sheet.atoms(db, uid, self.records)
        self.title = sheet.title_for(db, self.records) or (
            sheet.display(self.original[0], self.catalog) + "训练" if self.original else "训练计划")
        self.ended = self.calendar["status"] in ("skipped", "done") or (
            bool(self.original) and all(r["done"] for r in self.original))
        self.started = bool(len(groups) == 1 and (self.clock or self.calendar["status"] == "active")
                            or any(r["completedSets"] or r.get("failed") for r in self.records))
        self.pending = bool(next_training._sync_pending(db, uid, day))
        self.grant = diary_guard.stamp(db, uid)
        rev = workout_sets._versions(db, uid, [w["id"] for w in self.daily])
        self.base = digest([self.params, stamp, self.grant, rev, self.original,
                            diary_guard.profile_revision(db, uid, planning=True)])
        from . import training_outline
        outline = training_outline.entries(db, uid, day, day)
        self.outline = outline[0] if outline else None
        if self.outline:
            self.base = digest([self.base, self.outline])
        data = db.execute("""SELECT revision,content FROM training_conversations
                             WHERE user_id=? AND day=? AND session=?""", self.params).fetchone()
        self.state = json.loads(data[1]) if data else {}
        pref = db.execute("SELECT ask_first FROM training_chat_preferences WHERE user_id=?", (uid,)).fetchone()
        self.ask_first = bool(pref[0]) if pref else True
        answer = db.execute("SELECT feeling FROM training_chat_feedback WHERE user_id=? AND day=?",
                            (uid, day)).fetchone()
        self.feedback = answer[0] if answer else ""
        metrics = store.records(db, uid, "metrics", day, day)
        self.rating = metrics[0].get("fatigue") if metrics else None
        self.version = digest([self.today, self.base, data and data[0], self.feedback, self.rating, self.ask_first,
                               self.clock and self.clock["version"], self.pending])
        pointer = self.state.get("draft")
        self.draft = None
        if pointer:
            self.draft = next((v for v in reversed(self.state.get("versions", []))
                               if v["index"] == pointer.get("index", self.state.get("index"))), None)
        self.stale = bool(self.draft and self.draft["base"] != self.base)
        self.items = self.draft["items"] if self.draft and not self.stale else self.original
        self.subject = self.draft["title"] if self.draft and not self.stale else self.title

    def save(self, revision):
        self.db.execute("INSERT OR REPLACE INTO training_conversations VALUES(?,?,?,?,?)",
                        (*self.params, revision, encode(self.state)))

    def feedback_update(self, value):
        self.db.execute("INSERT OR REPLACE INTO training_chat_feedback VALUES(?,?,?)",
                        (self.uid, self.day, value))
        self.feedback = value

    def preference(self, ask):
        if type(ask) is not bool:
            raise ValueError("请核对训练偏好。")
        self.db.execute("INSERT OR REPLACE INTO training_chat_preferences VALUES(?,?)", (self.uid, int(ask)))
        self.ask_first = ask

    def recent(self):
        end = min(date.fromisoformat(self.day) - timedelta(days=1), date.today())
        return self.store.records(self.db, self.uid, "workouts", (end-timedelta(days=89)).isoformat(),
                                  end.isoformat())

    def sync_message(self):
        row = self.db.execute("SELECT first,scopes FROM diary_auto WHERE user_id=?", (self.uid,)).fetchone()
        if not row or row[0] > self.day or "training" not in json.loads(row[1]):
            return "仅本机"
        if self.pending or self.calendar.get("timeHeld"):
            return "本机已保存 · 等待同步核对"
        dirty = self.db.execute("SELECT 1 FROM diary_dirty WHERE user_id=? AND day=?", (self.uid, self.day))
        if dirty.fetchone():
            return "本机已保存 · 等待同步"
        if not self.daily:
            return "当天暂无已保存的训练组"
        matched = dict(self.db.execute("""SELECT w.id,b.fingerprint FROM workouts w JOIN diary_identity i ON
              i.user_id=w.user_id AND i.kind='work' AND i.local_id=CAST(w.id AS TEXT)
              JOIN diary_base b ON b.user_id=i.user_id AND b.local_id=i.stable_id AND b.kind='work'
                AND b.day=w.date AND b.protected=0
              JOIN diary_head h ON h.user_id=w.user_id AND h.day=w.date AND h.version>0
              WHERE w.user_id=? AND w.date=? AND length(h.fingerprint)=64""", (self.uid,self.day)))
        try:
            verified = all(not w.get("videoTiming") and matched.get(w["id"]) ==
                           digest(diary_records.work_wire(w,False)) for w in self.daily)
        except ValueError:
            verified = False
        return "日记已核对可同步字段" if verified else "本机已保存 · 待核对"

    def guard(self, *, recording=False):
        if self.pending or self.calendar.get("timeHeld"):
            raise StaleWorkout("当日日记正在同步或有冲突，请先核对。")
        if not recording and self.calendar["locked"]:
            raise StaleWorkout("这次训练已锁定，请先在未来七天解锁。")
        if self.ended:
            raise StaleWorkout("训练已结束或跳过，请先在日历核对。")
        if self.day < self.today and not recording:
            raise StaleWorkout("这里保留历史训练，只能修改今天或未来的计划。")
        if self.stale:
            raise StaleWorkout(STALE)

    def step(self, atom, changes, request, *, failed=False):
        self.guard(recording=True)
        if atom.get("done") or not atom.get("id") or self.draft:
            raise StaleWorkout("请核对已采用的计划和具体未做组，再记实绩。")
        original = next(w for w in self.records if w["id"] == atom["id"])
        if atom["slot"] != original["completedSets"] + 1:
            raise ValueError("这条合并记录前面还有未记组，请先在专注训练核对组号。")
        revision = workout_sets.revision(self.db, self.uid, self.store.records(self.db, self.uid, "workouts"))
        data = dict(date=self.day, requestId=digest(["training-chat", request]), id=atom["id"],
                    revision=revision, action="fail" if failed else "complete", **changes)
        if self.day == self.today:
            data["focusVersion"] = self.clock and self.clock["version"]
        return workout_sets.step(self.store, self.db, self.uid, data)

    def _remove(self, row, undo):
        db, uid, ident = self.db, self.uid, row["id"]
        if (not day_agent._can_reduce(db, uid, row) or row.get("minimumOpenSets")
                or row.get("failed") or row["completedSets"]):
            raise StaleWorkout(UNSAFE)
        raw = db.execute("SELECT data FROM workouts WHERE user_id=? AND id=?", (uid, ident)).fetchone()[0]
        undo["deleted"].append(dict(id=ident, data=raw, stable=diary_records._linked_key(db, uid, "work", ident),
                                     **{k: row[k] for k in ("setGroup", "setIndex", "phaseOverride") if k in row}))
        self.store.write(db, uid, "workouts", "DELETE", ident, {})

    def _replace(self, record, proposed, undo):
        uid, db = self.uid, self.db
        ident = record["id"]
        if record.get("failed") or record["completedSets"] or record.get("videoTiming"):
            raise StaleWorkout(UNSAFE)
        delta = {k: proposed.get(k) for k in sheet.FIELDS if fields_differ(record, proposed, k)}
        if proposed.get("sets", 1) != record["sets"]:
            delta["sets"] = proposed["sets"]
        if not delta:
            return
        if "exerciseId" in delta:
            if not day_agent._can_reduce(db, uid, record):
                raise StaleWorkout(UNSAFE)
            delta.update(sheet.fields(proposed), pain="", notes="", fatigue=None, reserve=None,
                         effort=None, effortMax=None, minutes=None)
        if "weightUnknown" in delta:
            delta["weightUnknown"] = bool(proposed.get("weightUnknown"))
            delta["weight"] = proposed["weight"]
        if "perSide" in delta:
            delta["perSide"] = bool(proposed.get("perSide"))
        for k in ("technique", "targets"):
            if k in delta and not delta[k]:
                delta[k] = {}
        if "targets" in delta and record.get("effort") is not None:
            delta.update(effort=None, effortMax=None)
        before = {k: record.get(k, {} if k in ("targets", "technique") else None) for k in delta}
        if "weightUnknown" in delta:
            before["weightUnknown"] = bool(record.get("weightUnknown"))
        if "perSide" in delta:
            before["perSide"] = bool(record.get("perSide"))
        if "exerciseId" in delta:
            before = json.loads(db.execute("SELECT data FROM workouts WHERE id=? AND user_id=?", (ident, uid)).fetchone()[0])
        self.store.write(db, uid, "workouts", "PUT", ident, delta)
        if record.get("setGroup") and "exerciseId" in delta:
            week_agent._restore_group(db, record)
            undo.setdefault("swaps", {})[record["setGroup"]] = record["exerciseId"]
        undo["changed"].append([ident, before])

    def _separate_movements(self, undo):
        """Native set editors assume one lift per group, including after partial swaps."""
        swaps = undo.pop("swaps", {})
        if not swaps:
            return []
        db, uid = self.db, self.uid
        records = self.store.records(db, uid, "workouts", self.day, self.day)
        moves = undo["moves"] = []
        for group, original in swaps.items():
            block = sorted((w for w in records if w.get("setGroup") == group), key=lambda w:w["setIndex"])
            runs = [list(members) for _,members in groupby(block, key=lambda w:w["exerciseId"])]
            protected = [run for run in runs if any(w["completedSets"] or w.get("failed") or
                         not day_agent._can_reduce(db, uid, w) for w in run)]
            if len(protected) > 1:
                raise StaleWorkout("前后都有实绩，不能拆动这组。请在专注训练核对未做组。")
            keep = protected[0] if protected else next((r for r in runs if r[0]["exerciseId"] == original), None)
            for run in runs:
                if run is keep:
                    continue
                fresh = db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (?)", (uid,)).lastrowid
                for index,w in enumerate(run,1):
                    moves.append(dict(id=w["id"], setGroup=group, setIndex=w["setIndex"],
                                      phaseOverride=w.get("phaseOverride")))
                    db.execute("UPDATE workout_set_members SET session_id=?,position=? WHERE workout_id=?",
                               (fresh,index,w["id"]))
        # A legacy aggregate may have expanded behind later movements by ID.
        # Reject a split if execution order can no longer match the proposed order.
        latest = self.store.records(db,uid,"workouts",self.day,self.day)
        if [w["id"] for w in sheet.order(records)] != [w["id"] for w in sheet.order(latest)]:
            raise StaleWorkout("原记录拆开后会打乱训练顺序。请在专注训练更换整段未做组。")
        return [row["id"] for row in moves]

    def _insert_in_place(self, items, blocks, aliases, undo):
        """Attach new slots to the existing movement, in the order shown in the draft."""
        db, uid = self.db, self.uid
        rows = {w["id"]:w for w in self.store.records(db, uid, "workouts", self.day, self.day)}
        created = set(undo["created"])
        moved = []
        for block in blocks:
            planned = [r for r in items if r["block"] == block]
            ids = [int(aliases[r["key"]][1:].split(".")[0]) if r["key"] in aliases else r["id"]
                   for r in planned]
            members = [rows[i] for i in ids]
            originals = [w for w in members if w["id"] not in created]
            if not originals:
                continue
            if (len(ids) != len(set(ids)) or len(ids)>100 or len({r["exerciseId"] for r in members}) != 1
                    or any(w.get("flowStart") or w.get("flowAnchor") or w["sets"] != 1 for w in members)):
                raise StaleWorkout("这段训练的顺序无法安全调整，请先核对原组。整批未保存。")
            group = originals[0].get("setGroup")
            if group:
                stored = db.execute("SELECT workout_id FROM workout_set_members WHERE session_id=?", (group,))
                if {r[0] for r in stored} != {w["id"] for w in originals}:
                    raise StaleWorkout(UNSAFE)
            elif len(originals) == 1:
                group = db.execute("INSERT INTO workout_set_sessions(user_id) VALUES (?)", (uid,)).lastrowid
            else:
                raise StaleWorkout(UNSAFE)
            for position, w in enumerate(members, 1):
                if w.get("setGroup") == group and w["setIndex"] == position:
                    continue
                if w["id"] not in created:
                    if w["completedSets"] or w.get("minimumOpenSets") or not day_agent._can_reduce(db, uid, w):
                        raise StaleWorkout("不能在已练或关联记录前插组。实绩和计划已保留。")
                    undo.setdefault("moves", []).append(dict(id=w["id"], setGroup=w.get("setGroup"),
                        setIndex=w.get("setIndex"), phaseOverride=w.get("phaseOverride"), insertedInto=group))
                    moved.append(w["id"])
                db.execute("""INSERT INTO workout_set_members VALUES (?,?,?,?)
                              ON CONFLICT(workout_id) DO UPDATE SET
                              session_id=excluded.session_id,position=excluded.position""",
                           (w["id"],group,position,w.get("phaseOverride")))
        # Compare against the native read path before the transaction can commit.
        current = self.store.records(db, uid, "workouts", self.day, self.day)
        selected = sessions(db, uid, self.day, current).get(self.session, [])
        actual = sheet.atoms(db, uid, selected)
        if ([(r["key"], sheet.fields(r)) for r in actual] !=
                [(aliases.get(r["key"], r["key"]), sheet.fields(r)) for r in items]):
            raise StaleWorkout("保存顺序与草稿不一致，整批已撤回。请重新核对场次和组次。")
        return moved

    def _compact_changes(self, items, aliases):
        """Resize a whole uniform, unperformed line without splitting its shared diary key."""
        blocks = defaultdict(list)
        for item in items:
            blocks[item["block"]].append(item)
        compact = {}
        for old in self.records:
            ident = old["id"]
            rows = blocks.get(f"w{ident}")
            if (not rows or len(rows) == old["sets"] or old["sets"] <= 1 or
                    old["completedSets"] or old.get("minimumOpenSets") or old.get("flowAnchor") or
                    old.get("flowStart") or old.get("setGroup") or old.get("videoTiming") or
                    not day_agent._can_reduce(self.db, self.uid, old)):
                continue
            # A weight ladder or an unrelated replacement still needs the exact
            # position checks in the normal insert/split path.
            if (not any(r.get("id") == ident for r in rows) or
                    any(r.get("id") not in (None, ident) or r.get("done") or
                        r["exerciseId"] != old["exerciseId"] or
                        sheet.fields(r) != sheet.fields(rows[0]) for r in rows)):
                continue
            compact[ident] = dict(rows[0], sets=len(rows))
            for index, row in enumerate(rows, 1):
                aliases[row["key"]] = f"w{ident}.{index}"
        return compact

    def apply(self, items, title):
        """Patch only changed pending slots. Never delete and recreate the entire day."""
        self.guard()
        db, uid = self.db, self.uid
        by_key = {r["key"]: r for r in items}
        if (len(by_key) != len(items) or len(items) > 500 or
                any(r["done"] and by_key.get(r["key"]) != r for r in self.original)):
            raise StaleWorkout(UNSAFE)
        existing = {r["key"] for r in self.original}
        new = [r for r in items if r["key"] not in existing]
        if any(r.get("id") or r.get("done") for r in new):
            raise StaleWorkout(UNSAFE)
        aliases = {}
        compact = self._compact_changes(items, aliases)
        new = [r for r in new if r["key"] not in aliases]
        extending = {r["block"] for r in new} & {r["block"] for r in self.original}
        if self.session.startswith("s"):
            # A local edit can invalidate a remote position certificate. Retain
            # its last verified grouping for this local plan, never as wire data.
            sheet.label(db, [w["id"] for w in self.records], self.title, self.session)
        undo = dict(changed=[], deleted=[], created=[], grant=self.grant, title=sheet.title_for(db, self.records),
                    until=int(time()) + next_training.UNDO_SECONDS)
        groups = defaultdict(list)
        for atom in self.original:
            groups[atom["id"]].append(atom)
        # Allocate first so a removed row ID cannot be mistaken for a new set.
        if new:
            prepared = [dict(sheet.fields(r), date=self.day, sets=1, completedSets=0) for r in new]
            undo["created"] = workout_import._store_prescriptions(db, uid, self.store, prepared, True)
            sheet.label(db, undo["created"], title, self.session)
            aliases.update({r["key"]:f"w{ident}.1" for r,ident in zip(new,undo["created"],strict=True)})
        to_remove = []
        clock = dict(self.clock) if self.clock else None
        split_actual = False
        for record in self.records:
            if record["id"] in compact:
                self._replace(record, compact[record["id"]], undo)
                continue
            before = groups[record["id"]]
            if not before or all(r["done"] for r in before):
                continue
            updated = [by_key.get(r["key"]) for r in before]
            expand = len(before)>1 and before[0]["block"] in extending
            if not expand and all(u and sheet.fields(r) == sheet.fields(u) for r, u in zip(before, updated)):
                continue
            if not any(updated):
                to_remove.append(record)
                continue
            if (not expand and not record["completedSets"] and all(updated)
                    and all(sheet.fields(z) == sheet.fields(updated[0]) for z in updated)):
                self._replace(record, dict(updated[0], sets=record["sets"]), undo)
                continue
            # In a shared aggregate the native editor alone knows how to split
            # a pending step. Incompatible transfers must be resolved first.
            group = workout_sets._split_legacy(self.store, db, uid, record)
            expanded = [w for w in self.store.records(db, uid, "workouts", self.day, self.day)
                        if w.get("setGroup") == group]
            expanded.sort(key=lambda x: x["setIndex"])
            sheet.label(db, [w["id"] for w in expanded], undo["title"], self.session)
            if len(expanded) != len(updated):
                raise StaleWorkout(STALE)
            for prior, actual, wanted in zip(before, expanded, updated):
                aliases[prior["key"]] = f'w{actual["id"]}.1'
                if prior["done"] != bool(actual["completedSets"]):
                    raise StaleWorkout(UNSAFE)
                if actual["completedSets"]:
                    split_actual = True
                    if (clock and clock["lastId"] == record["id"]
                            and prior["slot"] == record["completedSets"]):
                        clock["lastId"] = actual["id"]
                    continue
                if wanted is None:
                    to_remove.append(actual)
                else:
                    self._replace(actual, dict(wanted, sets=1), undo)
        for row in to_remove:
            self._remove(row, undo)
        if split_actual and clock:
            # Only a legacy representation changed. Keep the original wall clock.
            focus_clock._write(db,uid,self.day,clock["startedAt"],clock["lastId"],clock["restUntil"])
        for field in ("focus", "changed"):
            if field in self.state:
                self.state[field] = [aliases.get(k,k) for k in self.state[field]]
        ids = undo["created"] + [i for i, _ in undo["changed"]] + self._separate_movements(undo)
        if extending or compact:
            ids += self._insert_in_place(items, extending, aliases, undo)
        undo["stamps"] = dict(workout_sets._versions(db, uid, ids))
        if ids or undo["deleted"]:
            self.state["undo"] = undo
        return bool(ids or undo["deleted"])

    def undo(self):
        """Undo pending doses only. Performed rows and later edits are never written back."""
        db, uid = self.db, self.uid
        undo = self.state.get("undo")
        if not undo or undo["until"] < time() or undo["grant"] != self.grant:
            raise StaleWorkout("没有可撤销的近期计划修改，请核对最新训练单。")
        if self.pending or self.calendar.get("timeHeld") or self.calendar["locked"]:
            raise StaleWorkout("训练已锁定或仍在同步，请核对后再试。")
        current = {w["id"]: w for w in self.records}
        stamps = dict(workout_sets._versions(db, uid, list(current)))
        def unchanged(ident):
            row = current.get(ident)
            return (row and not row["completedSets"] and not row.get("failed")
                    and stamps[ident] == undo["stamps"].get(str(ident)))
        skipped = 0
        moves = {m["id"]:m for m in undo.get("moves", [])}
        # A performed replacement must stay in its own block. Do not move
        # the following sets around it, even if their doses were unchanged.
        held = {m["setGroup"] for i,m in moves.items() if not unchanged(i)}
        occupied = {current[i].get("setGroup") for i in undo["created"] if i in current and not unchanged(i)}
        for ident, old in undo["changed"]:
            if not unchanged(ident):
                skipped += 1
                continue
            self.store.write(db, uid, "workouts", "PUT", ident, old)
            if "exerciseId" in old and ident not in moves:
                week_agent._restore_group(db, current[ident])
        for ident, before in moves.items():
            if before["setGroup"] in held or before.get("insertedInto") in occupied:
                continue
            db.execute("DELETE FROM workout_set_members WHERE workout_id=?", (ident,))
            week_agent._restore_group(db, before)
        for ident in undo["created"]:
            if not unchanged(ident) or not day_agent._can_reduce(db, uid, current[ident]):
                skipped += 1
                continue
            self.store.write(db, uid, "workouts", "DELETE", ident, {})
        for info in undo["deleted"]:
            target, stable = info["id"], info["stable"]
            if (db.execute("SELECT 1 FROM workouts WHERE id=?", (target,)).fetchone() or
                    stable and diary_records.local_id(db, uid, "work", stable) is not None):
                raise StaleWorkout(UNSAFE)
            old = json.loads(info["data"])
            if (old["date"] != self.day or old.get("completedSets") or old.get("failed")
                    or old["exerciseId"] not in self.catalog):
                raise StaleWorkout(STALE)
            db.execute("INSERT INTO workouts VALUES(?,?,?,?)", (target, uid, self.day, info["data"]))
            db.execute("""INSERT INTO edits(user_id,kind,object_id,action,recorded_at,fields)
                       VALUES(?,'workouts',?,'create',?,?)""",
                       (uid, target, datetime.now().astimezone().isoformat(), encode(sorted(old))))
            week_agent._restore_group(db, info)
            if stable:
                db.execute("INSERT INTO diary_identity VALUES(?,'work',?,?)", (uid, str(target), stable))
            sheet.label(db, [target], undo["title"], self.session)
        del self.state["undo"]
        return skipped


def fields_differ(record, proposal, field):
    return sheet.fields(record).get(field) != sheet.fields(proposal).get(field)
