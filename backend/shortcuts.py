"""Device-only input preferences. No free text, photos, prices or unit hints on the diary wire."""
from datetime import date, timedelta
import json

from . import canteen, diary_guard
from .diary_sync import digest


def initialize(db):
    """Called in the existing database upgrade transaction. Never use executescript here."""
    db.execute("""CREATE TABLE IF NOT EXISTS shortcut_defaults(
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        field TEXT NOT NULL, value TEXT, source TEXT NOT NULL, updated TEXT NOT NULL,
        revision TEXT NOT NULL, reviewed TEXT, PRIMARY KEY(user_id,field))""")
    db.execute("""CREATE TABLE IF NOT EXISTS shortcut_prices(
        meal_id INTEGER PRIMARY KEY REFERENCES meals(id) ON DELETE CASCADE,
        revision TEXT NOT NULL, cost REAL NOT NULL, base REAL NOT NULL, bowl REAL,
        paid REAL NOT NULL, dish REAL NOT NULL, rice REAL NOT NULL, protein REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS shortcut_imports(
        workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
        revision TEXT NOT NULL, unit TEXT, notation TEXT)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS shortcut_meal_changed AFTER UPDATE OF revision ON meal_revisions
        BEGIN DELETE FROM shortcut_prices WHERE meal_id=OLD.meal_id; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS shortcut_import_changed AFTER UPDATE OF version ON workout_stamps
        BEGIN DELETE FROM shortcut_imports WHERE workout_id=OLD.workout_id; END""")


FIELDS = {
    "canteen": ("食堂单价", "食堂称重", "已记录的食堂称重"),
    "rice": ("每碗米饭", "另付米饭", "已记录的米饭分量"),
    "unit": ("负重单位", "训练速记", "已确认的训练导入"),
    "notation": ("组次顺序", "训练速记", "已确认的训练导入"),
    "equipment": ("常用器械", "动作库筛选", "已完成的训练"),
}
UNITS = {"kg": "公斤", "lb": "磅"}
NOTATION = {"sets": "组数在前", "reps": "次数在前"}


def _equipment():
    from .store import EX_MAP
    return {k: row["equipment"] for k, row in EX_MAP.items()
            if row.get("equipment") not in ("", "未指定", None)}


def validate(field, value):
    if field == "canteen":
        if not isinstance(value, dict) or set(value) != {"yuanPerUnit", "unitGrams"}:
            raise ValueError("请同时填写计价金额和重量。")
        return {k: canteen.hundredths(v) / 100 for k, v in value.items()}
    if field == "rice":
        return canteen.hundredths(value, 2000) / 100
    choices = {"unit": UNITS, "notation": NOTATION, "equipment": _equipment().values()}
    if not isinstance(value, str) or value not in choices[field]:
        raise ValueError("请选择已有的快捷项。")
    return value


def _weigh(hint):
    if (not isinstance(hint, dict) or set(hint) - {"pricing", "amounts", "riceBowls", "reportedProtein"}
            or not isinstance(hint.get("amounts"), list) or not 1 <= len(hint["amounts"]) <= 12):
        raise ValueError("请重新核对食堂计价依据。")
    return canteen.weigh(dict(dishes=[{"yuan": n} for n in hint["amounts"]],
                              **{k: v for k, v in hint.items() if k != "amounts"}))


def remember_price(db, uid, rec, hint):
    """Attach only to an exact confirmed portion, never a draft, photo or nutrition label."""
    row = db.execute("""SELECT r.revision FROM meals m JOIN meal_revisions r ON m.id=r.meal_id
        WHERE m.user_id=? AND m.id=? AND NOT EXISTS
        (SELECT 1 FROM diary_meal_labels WHERE meal_id=m.id)""", (uid, rec)).fetchone()
    amounts = list(db.execute("""SELECT d.portion_grams,d.amount_source,EXISTS(
        SELECT 1 FROM meal_items i WHERE i.dish_id=d.id AND i.food_id=1)
        FROM meal_dishes d WHERE meal_id=? ORDER BY id""", (rec,)))
    result = _weigh(hint)
    expected = [d["grams"] for d in result["dishes"]]
    if result["riceGrams"]:
        expected.append(result["riceGrams"])
    if (not row or expected != [g for g, _, _ in amounts]
            or any(s not in ("estimate", "recipe") for _, s, _ in amounts)
            or result["riceGrams"] and not amounts[-1][2]):
        raise ValueError("食堂分量已变化，请重新核对后保存。")
    pricing = hint["pricing"]
    db.execute("INSERT INTO shortcut_prices VALUES (?,?,?,?,?,?,?,?,?)",
               (rec, row[0], pricing["yuanPerUnit"], pricing["unitGrams"],
                pricing.get("riceGramsPerBowl") if result["riceGrams"] else None,
                sum(canteen.hundredths(n) for n in hint["amounts"]) / 100,
                result["dishGrams"], result["riceGrams"], result.get("reportedProtein")))


def comparison(db, uid, rec, *, for_undo=False):
    if type(uid) is not int or not 0 < uid < 2**63 or type(rec) is not int or not 0 < rec < 2**63:
        raise ValueError("请核对餐食编号。")
    row = db.execute("""SELECT m.date,p.revision,p.cost,p.base,p.paid,p.dish,p.rice,p.protein,p.bowl
        FROM meals m JOIN shortcut_prices p ON p.meal_id=m.id
        JOIN meal_revisions r ON r.meal_id=m.id AND r.revision=p.revision
        WHERE m.user_id=? AND m.id=?""", (uid, rec)).fetchone()
    if row:
        if for_undo:
            return list(row[2:])
        return dict(zip(("date","revision","yuanPerUnit","unitGrams","paid","dishGrams","riceGrams","reportedProtein"), row))


def restore_price(db, uid, rec, snapshot):
    """Only called after the complete original undo receipt and target record are verified."""
    cost, base, paid, dish, rice, protein, bowl = snapshot
    db.execute("""INSERT INTO shortcut_prices SELECT m.id,r.revision,?,?,?,?,?,?,?
        FROM meals m JOIN meal_revisions r ON m.id=r.meal_id WHERE m.user_id=? AND m.id=?""",
        (cost, base, bowl, paid, dish, rice, protein, uid, rec))


def remember_import(db, uid, rows, ids, individual, hints):
    cursor = 0
    for row, hint in zip(rows, hints, strict=True):
        count = row["sets"] if individual else 1
        group = ids[cursor:cursor+count]
        cursor += count
        if hint is None:
            continue
        facts = {"exerciseId", "sets", "reps", "weight"}
        if (not isinstance(hint, dict) or not facts <= hint.keys() or set(hint)-facts-{"unit", "notation"}
                or any(type(hint[k]) not in (int, float) for k in facts)):
            raise ValueError("请重新核对导入单位。")
        for key in ("unit", "notation"):
            if key in hint:
                validate(key, hint[key])
        if (not row.get("completedSets") or row.get("failed") or row.get("measure") != "reps"
                or any(hint[k] != row.get(k) for k in facts)):
            continue
        for ident in group[:row["completedSets"]]:
            db.execute("""INSERT INTO shortcut_imports SELECT w.id,s.version,?,? FROM workouts w
                JOIN workout_stamps s ON s.workout_id=w.id WHERE w.user_id=? AND w.id=?""",
                (hint.get("unit") if row["weight"] else None, hint.get("notation"), uid, ident))


def _history(db, uid, today):
    """Two consecutive recorded days within eight weeks. A thirty-set session is just one day."""
    since = (today - timedelta(days=55)).isoformat()
    args = uid, since, today.isoformat()
    observations = {k: {} for k in FIELDS}
    stamps = {k: [] for k in FIELDS}

    def observe(field, day, value, stamp):
        if value is not None:
            days = observations[field]
            if len(days) < 2 or day in days:
                days.setdefault(day, set()).add(value)
                stamps[field].append(stamp)

    for day, cost, unit, bowl, rev in db.execute("""SELECT m.date,p.cost,p.base,p.bowl,p.revision FROM meals m
        JOIN shortcut_prices p ON p.meal_id=m.id JOIN meal_revisions r ON r.meal_id=m.id AND r.revision=p.revision
        WHERE m.user_id=? AND m.date BETWEEN ? AND ? ORDER BY m.date DESC,m.id DESC""", args):
        observe("canteen", day, (cost, unit), rev)
        observe("rice", day, bowl, rev)
    gear = _equipment()
    rows = db.execute("""SELECT w.date,json_extract(w.data,'$.exerciseId'),i.unit,i.notation,s.version
        FROM workouts w JOIN workout_stamps s ON w.id=s.workout_id
        LEFT JOIN shortcut_imports i ON i.workout_id=w.id AND i.revision=s.version
        WHERE w.user_id=? AND w.date BETWEEN ? AND ? AND NOT coalesce(json_extract(w.data,'$.failed'),0)
        AND coalesce(json_extract(w.data,'$.completedSets'),json_extract(w.data,'$.done'),0)>0
        ORDER BY w.date DESC,w.id DESC""", args)
    for day, exercise, unit, notation, version in rows:
        observe("unit", day, unit, version)
        observe("notation", day, notation, version)
        observe("equipment", day, gear.get(exercise), version)
    proposals = {}
    for field, entries in observations.items():
        dates = list(entries)[:2]
        if len(dates) < 2:
            continue
        values = entries[dates[0]] & entries[dates[1]]
        if len(values) != 1 or field != "equipment" and any(len(entries[d]) > 1 for d in dates):
            continue
        value, = values
        if field == "canteen":
            value = dict(yuanPerUnit=value[0], unitGrams=value[1])
        proposals[field] = dict(value=validate(field, value), dates=dates, source=FIELDS[field][2])
    return proposals, {field:digest(versions) for field,versions in stamps.items()}


def read(db, uid):
    if type(uid) is not int or not 0 < uid < 2**63:
        raise ValueError("请核对当前档案。")
    today = date.today()
    saved, stamps, reviewed, items = {}, {}, {}, []
    for key, raw, source, updated, revision, previous in db.execute(
            "SELECT field,value,source,updated,revision,reviewed FROM shortcut_defaults WHERE user_id=?", (uid,)):
        stamps[key] = revision
        reviewed[key] = previous
        if raw is not None:
            saved[key] = dict(value=json.loads(raw), source=source, updated=updated)
    proposals, history = _history(db, uid, today)
    for key, (name, scope, _) in FIELDS.items():
        old = saved.get(key)
        candidate = proposals.get(key)
        if candidate and (old and old["value"] == candidate["value"] or reviewed.get(key) == digest(candidate)):
            candidate = None
        items.append(dict(key=key, name=name, scope=scope, saved=old, suggestion=candidate))
    revision = digest([uid, today.isoformat(), diary_guard.profile_revision(db, uid), stamps, proposals, history])
    return dict(items=items, revision=revision, choices=dict(unit=UNITS, notation=NOTATION,
                equipment={v:v for v in sorted(set(_equipment().values()))}))


def change(db, uid, data):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if (not isinstance(data, dict) or data.get("confirm") is not True
            or not isinstance(data.get("key"), str) or data["key"] not in FIELDS
            or data.get("action") not in ("accept", "edit", "reset")
            or set(data) - {"revision", "confirm", "key", "action", "value"}
            or ("value" in data) != (data["action"] == "edit")):
        raise ValueError("请核对并确认要修改的快捷项。")
    view = read(db, uid)
    if data.get("revision") != view["revision"]:
        raise ValueError("快捷项或记录有变化，请刷新后再选择。")
    key = data["key"]
    item = next(x for x in view["items"] if x["key"] == key)
    value = None
    source = "已恢复"
    if data["action"] == "accept":
        proposal = item["suggestion"]
        if not proposal:
            raise ValueError("近期还没有重复的记录。")
        value, source = proposal["value"], proposal["source"]
    elif not item["saved"]:
        raise ValueError("请先确认一项有重复记录的偏好。")
    elif data["action"] == "edit":
        value, source = validate(key, data["value"]), "手动修改"
    candidate = _history(db, uid, date.today())[0].get(key)
    db.execute("""INSERT OR REPLACE INTO shortcut_defaults VALUES (?,?,?,?,?,lower(hex(randomblob(16))),?)""",
               (uid, key, json.dumps(value, ensure_ascii=False) if value is not None else None,
                source, date.today().isoformat(), digest(candidate) if candidate else None))
    return read(db, uid)
