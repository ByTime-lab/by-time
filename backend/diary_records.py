"""Private diary wire format. Only explicitly mapped values can leave this PC."""
from datetime import date
import json
import math
import re
from unicodedata import category, normalize
from uuid import uuid4

from . import meal_plans, diary_targets, daily_tasks, exercise_catalog, journal, next_meal, performance, planning, training_planner
from .formulas import NUTRIENTS, number

SCHEMA = """
CREATE TABLE IF NOT EXISTS diary_identity (
    user_id INTEGER NOT NULL REFERENCES users(id), kind TEXT NOT NULL, local_id TEXT NOT NULL,
    stable_id TEXT NOT NULL, PRIMARY KEY(user_id,kind,local_id), UNIQUE(user_id,kind,stable_id)
);
CREATE TABLE IF NOT EXISTS diary_meal_labels (
    meal_id INTEGER PRIMARY KEY REFERENCES meals(id) ON DELETE CASCADE, nutrients TEXT NOT NULL, source TEXT NOT NULL
);
"""
# Several existing tables may reuse the largest SQLite rowid after deletion.
TABLES = {"meal": "meals", "work": "workouts", "test": "performance_benchmarks", "busy": "busy_spans"}
for _kind, _table in TABLES.items():
    _day = "start" if _kind=="busy" else "date"
    SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS diary_redate_{_kind} AFTER UPDATE OF {_day} ON {_table}
WHEN substr(OLD.{_day},1,10)<>substr(NEW.{_day},1,10)
BEGIN
 DELETE FROM diary_identity WHERE user_id=OLD.user_id AND kind='{_kind}' AND local_id=CAST(OLD.id AS TEXT);
END;
CREATE TRIGGER IF NOT EXISTS diary_forget_{_kind} AFTER DELETE ON {_table}
BEGIN
 DELETE FROM diary_identity WHERE user_id=OLD.user_id AND kind='{_kind}' AND local_id=CAST(OLD.id AS TEXT);
END;
"""
SCOPES = {"reviews": (), "personal": ("bio",), "meals": ("meal", "complete", "menu"), "training": ("work",), "recovery": ("metric",),
          "performance": ("test",), "schedule": ("busy", "slot"), "goals": ("target", "setting","mode")}
METRICS = dict(weight="weightKg", sleep="sleepHours", bodyFat="bodyFatPct", waist="waistCm",
               hrv="hrvMs", activeEnergy="activeKcal")
PHASES = {"work": "正式", "warmup": "热身", "mobility": "活动度"}
WORK = dict(weight="kg", rest="restSeconds", effort="rpe", effortMax="rpeMax", reserve="rir", fatigue="fatigue",
            minutes="minutes", durationSeconds="seconds", distanceMeters="distanceM",
            setRole="setRole", targets="targets", side="side", failedReps="failedReps")
SOURCES = {"标签": "label", "估算": "estimate", "照片估算": "photo", "实测": "weighed"}
MEALS = ("早餐", "午餐", "晚餐", "加餐", "其他")
PROFILE_WIRE = {"targetWaistCm":"targetWaist","minutes":"sessionMinutes","sleepHours":"sleepGoal",
                "bedtime":"bedGoal","wakeTime":"wakeGoal","diet":"dietPattern","canteen":"canteenPrice"}
SETTING_KEYS = {*PROFILE_WIRE,"trainingDays", "goal", "split", "customDays", "method", "emphasis",
                "experienced", "equipment", "avoid", "allergens", "targetWeightKg",
                "pantry","cookMinutes","budget","kitchen","prices","priorities"}
TARGET_KEYS = ("kcal", "protein", "carbs", "fat")
KEY_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
NAMES = {"bio":"身体档案","mode":"配餐方式","menu":"用餐计划", "meal":"餐食", "complete":"记完确认", "work":"训练", "test":"体能成绩", "busy":"忙碌时段",
         "slot":"日程", "target":"营养目标", "metric":"身体与恢复", "setting":"目标与偏好"}


def require(condition, message="请检查同步记录格式和范围。"):
    if not condition:
        raise ValueError(message)


def fields(value, allowed, required=()):
    require(isinstance(value, dict) and value.keys() <= set(allowed) and set(required) <= value.keys())
    return value


def numeric(value, lo, hi, integer=False):
    require(type(value) in (float, int) and math.isfinite(value))
    return number(value, "同步数值", lo, hi, integer)


_TEXT_ERROR = "含有不适合同步的文字，请检查名称、链接或私人信息。"
# Check the projection, not the private source record. These are safeguards
# against accidental pastes into an otherwise permitted field. They cannot
# determine from free text whether an ordinary name identifies a person.
_PRIVATE_TEXT = re.compile(
    r"[<>\\]|://|//|(?:data|file|blob|mailto|javascript):|base64\s*,"
    r"|[a-z]:/|(?:^|[\s(])(?:/|[.~]{1,2}/)[^/\s]|/(?:users|private|tmp|home|appdata)/"
    r"|\.(?:jpe?g|png|gif|webp|heic|bmp|tiff?|mp4|webm|mkv|avi|mov|m4v|sqlite3?|db|pem|pfx)(?![a-z0-9])"
    r"|@(?!r(?:pe|ir)(?:\d|\b))[a-z_][a-z0-9_-]{2,}|(?:[a-z0-9_-]+\.)+[a-z]{2,}(?![a-z0-9])"
    r"|localhost(?::[0-9]+|/)"
    r"|(?:[0-9]{1,3}\.){3}[0-9]{1,3}"
    r"|(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)|\d{11,}"
    r"|\+(?:[ ().-]{0,3}\d){10,15}|(?<!\d)0\d{2,3}[ -]\d{3,4}[ -]?\d{4}(?!\d)"
    r"|bearer\b|private[ _-]?key|(?:api[ _-]?key|(?:access[ _-]?|refresh[ _-]?)?token|authorization|cookie|"
    r"password|secret|密钥|秘钥|口令|密码|验证码|身份证号?)(?:\s*[:=]|\s+[a-z0-9_-]{6,})"
    r"|(?:sk[-_](?:[a-z]+-)?|gh[opsur]_|github_pat_|xox[baprs]-|(?-i:AIza|AKIA|ASIA))[a-z0-9_-]{8,}"
    r"|-----BEGIN|[a-z0-9_-]{8,}\.[a-z0-9_-]{8,}\.[a-z0-9_-]{6,}|[a-z0-9_+/=-]{32,}",
    re.I | re.ASCII,
)
_ROW_ID = re.compile(r"[0-9a-f]{32}(?:[0-9a-f]{32})?|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)


def ensure_safe_text(value):
    """Check nested diary projections, including a previously queued batch."""
    if isinstance(value, dict):
        for key, child in value.items():
            # IDs are opaque fields, never a reason to trust a label with the same contents.
            if key == "id" and isinstance(child, str) and _ROW_ID.fullmatch(child):
                continue
            ensure_safe_text(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            ensure_safe_text(child)
    elif isinstance(value, str):
        require(len(value) <= 1024 and not any(category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value),
                _TEXT_ERROR)
        require(not _PRIVATE_TEXT.search(normalize("NFKC", value)), _TEXT_ERROR)


def title(raw, limit=60):
    require(isinstance(raw, str) and 1 <= len(raw.strip()) <= limit, _TEXT_ERROR)
    ensure_safe_text(raw)
    return raw.strip()


def _linked_key(db, uid, kind, row_id):
    value = db.execute("SELECT stable_id FROM diary_identity WHERE user_id=? AND kind=? AND local_id=?",
                       (uid,kind,str(row_id))).fetchone()
    return value[0] if value else None


def hidden_meal_key(stable, revision):
    # Local comparison only. The prefix cannot be a wire ID. The revision
    # changes when SQLite reuses an integer ID or the user edits the meal.
    return stable or "~hidden:" + revision


def local_key(db, uid, kind, row_id):
    ident = _linked_key(db, uid, kind, row_id)
    if ident:
        return ident
    ident = uuid4().hex
    db.execute("INSERT INTO diary_identity VALUES(?,?,?,?)",(uid,kind,str(row_id),ident))
    return ident


def local_id(db, uid, kind, key):
    row = db.execute("SELECT local_id FROM diary_identity WHERE user_id=? AND kind=? AND stable_id=?",
                     (uid,kind,key)).fetchone()
    return int(row[0]) if row else None


def compact(row, keys):
    return {k: row[k] for k in keys if row.get(k) is not None}


def meal_wire(row):
    value = {"slot":row["name"] if row["name"] in MEALS else "其他", "dishes":[]}
    if row["name"] not in MEALS:
        value["mealName"] = title(row["name"])
    for dish in row["dishes"]:
        item = {"name":title(dish["name"]), **compact(dish, ("portionGrams","amountSource","referenceDishId"))}
        if dish.get("ingredients") is not None:
            item["ingredients"] = [{"name":title(x["name"]), **compact(x, ("ratio","foodId"))}
                                   for x in dish["ingredients"]]
        elif not dish.get("referenceDishId"):
            batch = dish.get("batch")
            if batch:
                item["yieldGrams"] = batch["yieldGrams"]
            item["items"] = [compact(x, ("foodId","grams")) for x in (batch or dish)["items"]]
        value["dishes"].append(item)
    if not row["dishes"]:
        value["dishes"] = [{"name":title(x["name"]), "items":[compact(x,("foodId","grams"))]} for x in row["items"]]
    if row.get("labelValues"):
        value["nutrients"] = compact(row["labelValues"], NUTRIENTS)
        value["source"] = row["labelSource"]
    return value


def work_wire(row, analysis):
    value = {"name":title(row["name"]), "sets":row["sets"], "completedSets":row["completedSets"],
             "phase":PHASES[row.get("phase","work")], "measure":row.get("measure","reps")}
    if value["measure"] == "reps":
        value["reps"] = row["reps"]
    for native, key in WORK.items():
        if native=="weight" and row.get("weightUnknown"):
            continue
        if row.get(native) is not None:
            value[key] = row[native]
    for key in ("failed","perSide"):
        if row.get(key):
            value[key] = True
    if analysis and row.get("videoTiming") and row["completedSets"] == 1:
        obj = row["videoTiming"]
        value["timing"] = {"source":obj["source"], "segments":[compact_segment(s) for s in obj["segments"]]}
    return value


def compact_segment(row):
    return {key:row[key] for key in ("descent","hold","ascent")}


def profile_values(store, db, uid):
    p = store.read_profile(db, uid)
    pref = next_meal.preferences(db,uid)
    plan = training_planner.settings(p)
    goal = plan.get("goal") or next((training_planner.GOAL_BY_LEGACY[g]["id"] for g in p.get("goals",[])
                                      if g in training_planner.GOAL_BY_LEGACY),None)
    values = {"trainingDays":p.get("trainingDays"), "goal":goal,"priorities":p.get("goals",[]), "targetWeightKg":p.get("targetWeight"),
              "avoid":[title(x,40) for x in pref["dislikes"]], "allergens":pref["allergens"],
              "pantry":[title(x,40) for x in pref["pantry"]], "cookMinutes":pref["maxMinutes"],
              "budget":pref["budget"],"kitchen":pref["equipment"],
              "prices":[{"foodId":int(k),"value":v} for k,v in sorted(pref["prices"].items())]}
    for key,field in PROFILE_WIRE.items():
        if p.get(field) is not None:
            values[key]=p[field]
    if p.get("equipment"):
        values["equipment"] = sorted(planning.available_equipment(p["equipment"],store.exercises(db,uid)))
    if p.get("experience"):
        values["experienced"] = planning.has_experience(p["experience"])
    if p.get("trainingPlanner"):
        split = plan["split"]
        if split!="legacy":
            values["split"]=split
        if plan["method"]!="auto":
            values["method"]=plan["method"]
        if split == "custom" or split in plan["splitDays"]:
            values["customDays"] = plan["splitDays"].get(split,plan["customDays"])
        if plan["specialtyExerciseId"]:
            values["emphasis"] = store.exercise_map(db,uid)[plan["specialtyExerciseId"]]["name"]
    return {k:v for k,v in values.items() if v is not None and v!=[] and (k!="trainingDays" or v)}


def has_analysis(kind, v):
    return kind=="work" and "timing" in v or kind=="meal" and (
        v.get("source")=="照片估算" or any(d.get("amountSource")=="photo" for d in v.get("dishes",[])))


def collect(store, db, uid, first, last, scopes, analysis):
    """Project live native rows, including writes made outside the main CRUD routes."""
    from .store import METRIC_NUMS
    output, hidden = {}, set()
    def add(day, kind, key, value):
        # Some projected fields, for example a specialty or preset name, do
        # not pass through the meal/workout label helpers.
        ensure_safe_text(value)
        output.setdefault(day,{})[(kind,key)] = value
    if "meals" in scopes:
        private_menus = set() if analysis else set(tuple(row) for row in db.execute("""
            SELECT date,slot FROM meal_plan_links WHERE user_id=? AND date BETWEEN ? AND ?
            AND meal_id IS NOT NULL AND receipt LIKE 'photo:%'""", (uid, first, last)))
        for day,key,plan in meal_plans.entries(db,uid,first,last):
            if (day,key) in private_menus:
                hidden.add((day,"menu",key))
                continue
            add(day,"menu",key,plan)
        for row in store.records(db,uid,"meals",first,last):
            if not analysis and (row.get("labelSource")=="照片估算" or
                                 any(d.get("amountSource")=="photo" for d in row["dishes"])):
                # Do not mint a sync identity for an unshared, hidden meal.
                # An identity without an acknowledgement blocks safe delete undo.
                key = hidden_meal_key(_linked_key(db, uid, "meal", row["id"]), row["revision"])
                hidden.add((row["date"],"meal",key))
                hidden.add((row["date"],"complete","all"))
                continue
            key = local_key(db,uid,"meal",row["id"])
            add(row["date"],"meal",key,meal_wire(row))
        for day, in db.execute("SELECT date FROM meal_days WHERE user_id=? AND date BETWEEN ? AND ?",(uid,first,last)):
            if (day,"complete","all") not in hidden:
                add(day,"complete","all",True)
    if "training" in scopes:
        for row in store.records(db,uid,"workouts",first,last):
            key=local_key(db,uid,"work",row["id"])
            if row.get("videoTiming") and not analysis:
                hidden.add((row["date"],"work",key))
            else:
                add(row["date"],"work",key,work_wire(row,analysis))
    if "recovery" in scopes:
        for row in store.records(db,uid,"metrics",first,last):
            for field in (*METRIC_NUMS,"bedtime","wakeTime"):
                if row.get(field) is not None:
                    add(row["date"],"metric",METRICS.get(field,field),row[field])
    if "performance" in scopes:
        for row in performance.records(db,uid,last):
            if row["date"]>=first:
                add(row["date"],"test",local_key(db,uid,"test",row["id"]),compact(row,("metric","value","loadKg")))
    if "schedule" in scopes:
        for row in db.execute("SELECT * FROM busy_spans WHERE user_id=? AND substr(start,1,10) BETWEEN ? AND ?",
                              (uid,first,last)):
            if row["start"][:10]==row["end"][:10] and row["start"][11:16]<row["end"][11:16]:
                add(row["start"][:10],"busy",local_key(db,uid,"busy",row["id"]),
                    {"start":row["start"][11:16],"end":row["end"][11:16]})
        # A shortened session may still use the profile's usual start. Only
        # synchronize explicit day overrides, never a guessed clock or duration.
        windows=dict(db.execute("SELECT date,minutes FROM training_windows WHERE user_id=? AND date BETWEEN ? AND ?",
                                (uid,first,last)))
        for r in db.execute("SELECT * FROM daily_tasks WHERE user_id=? AND date BETWEEN ? AND ?",(uid,first,last)):
            value={k:r[k] for k in ("clock","status") if r[k]}
            if r["task"]=="training" and r["date"] in windows:
                value["minutes"]=windows.pop(r["date"])
            if value:
                # The private diary projects an implicit open session as
                # planned. Both sides must hash that same value after a lost
                # acknowledgement, including before the follow-up read.
                if r["task"]=="training":
                    value.setdefault("status","planned")
                add(r["date"],"slot",r["task"],value)
        for day,length in windows.items():
            add(day,"slot","training",{"minutes":length,"status":"planned"})
    if "personal" in scopes:
        diary_targets.collect(db,uid,store.read_profile(db,uid),first,last,add,hidden)
    if "goals" in scopes:
        for d,m in db.execute("SELECT date,mode FROM diary_target_modes WHERE user_id=? AND date BETWEEN ? AND ?",(uid,first,last)):
            add(d,"mode","nutrition",m)
        for r in db.execute("SELECT * FROM energy_targets WHERE user_id=? AND date BETWEEN ? AND ?",(uid,first,last)):
            if r["source"] not in ("初始参考","升级时的目标"):
                add(r["date"],"target","kcal",r["kcal"])
        for r in db.execute("SELECT * FROM meal_macro_targets WHERE user_id=? AND date BETWEEN ? AND ?",(uid,first,last)):
            if next_meal.explicit_macros(db,uid,r):
                for k in TARGET_KEYS[1:]:
                    add(r["date"],"target",k,r[k])
        for day,k,value in db.execute("SELECT date,nutrient,amount FROM diary_macro_changes "
                                      "WHERE user_id=? AND date BETWEEN ? AND ?",(uid,first,last)):
            add(day,"target",k,value)
        today=date.today().isoformat()
        if first<=today<=last:
            for key, value in profile_values(store,db,uid).items():
                add(today,"setting",key,value)
    return output, hidden


def checked_meal(v, day):
    from .store import clean_meal
    fields(v, ("slot","mealName","dishes","nutrients","source"), ("slot","dishes"))
    require(v["slot"] in MEALS and isinstance(v["dishes"],list))
    data={"name":title(v.get("mealName",v["slot"])),"date":day,"dishes":v["dishes"]}
    for d in v["dishes"]:
        fields(d, ("name","portionGrams","amountSource","referenceDishId","items","ingredients","yieldGrams"), ("name",))
        title(d["name"])
        for k in ("portionGrams","yieldGrams","referenceDishId"):
            if k in d:
                numeric(d[k],.01,2**31-1,k=="referenceDishId")
        for k in ("items","ingredients"):
            if k not in d:
                continue
            require(isinstance(d[k],list))
            for part in d[k]:
                if k=="ingredients":
                    fields(part,("foodId","ratio","name"),("name",))
                    title(part["name"])
                    if "ratio" in part:
                        numeric(part["ratio"],.01,100)
                else:
                    fields(part,("foodId","grams"),("foodId","grams"))
                    numeric(part["grams"],.1,10000)
                if "foodId" in part:
                    numeric(part["foodId"],1,2**31-1,True)
    _,_,dishes=clean_meal(data)
    if "nutrients" in v:
        require(isinstance(v.get("source"),str) and v["source"] in SOURCES
                and len(dishes)==1 and not dishes[0][1] and not dishes[0][3])
        require(dishes[0][4] in (None,SOURCES[v["source"]]))
        fields(v["nutrients"],NUTRIENTS,("kcal",))
        for k,limit in zip(NUTRIENTS,(30000,2000,5000,2000,1000)):
            if k in v["nutrients"]:
                require(numeric(v["nutrients"][k],0,limit)==v["nutrients"][k],"营养标签最多保留两位小数。")
    else:
        require("source" not in v)
    return data


def checked_work(v, day, analysis):
    from .store import TRAIN_NUMS
    fields(v, {*WORK.values(),"name","phase","measure","sets","reps","completedSets","perSide","failed","timing"},
           ("name","phase","measure","sets","completedSets"))
    require(v["phase"] in PHASES.values() and v["measure"] in ("reps","seconds","activity"))
    require("timing" not in v or analysis, "本次未同意交换动作节奏。")
    require(v["measure"]!="reps" or "reps" in v)
    if "side" in v:
        require(v["measure"]=="reps" and v["side"] in ("left","right") and not v.get("perSide"))
    if "failedReps" in v:
        require(v["measure"]=="reps" and type(v["failedReps"]) is int and 1<=v["failedReps"]<=500 and
                v["sets"]==1 and v["completedSets"]==int(not v.get("failed")))
    title(v["name"])
    data={"phase":next(k for k,val in PHASES.items() if val==v["phase"]), "date":day, "measure":v["measure"],
          "sets":v["sets"],"reps":v.get("reps",1),"completedSets":v["completedSets"],
          "perSide":v.get("perSide",False),"failed":v.get("failed",False),
          **{name:v.get(k,0 if name=="weight" else None) for name,k in WORK.items()}}
    if "kg" not in v and v["measure"]=="reps":
        data["weightUnknown"]=True
    data["targets"]=data["targets"] or {}
    for field in (*TRAIN_NUMS,"completedSets","distanceMeters","durationSeconds"):
        if data.get(field) is not None:
            require(type(data[field]) in (int,float))
    if "timing" in v:
        fields(v["timing"],("source","segments"),("source","segments"))
        data["videoTiming"]=v["timing"]
    if v["completedSets"] or v.get("failed"):
        require(day<=date.today().isoformat(),"未来日期仅可同步计划。")
    return data


def check_value(kind, key, value, day, analysis):
    from .store import METRIC_NUMS, EX_MAP, prepare_workout
    require(kind in NAMES and isinstance(key,str) and KEY_RE.fullmatch(key))
    if kind=="bio":
        require(day<=date.today().isoformat() and key in diary_targets.FIELDS)
        if key=="sex":
            require(value in ("男","女"))
        elif key=="age":
            numeric(value,18,110,True)
        else:
            numeric(value,80,260)
    elif kind=="mode":
        require(key=="nutrition" and value in diary_targets.VALUES)
    elif kind=="metric":
        local=next((k for k in METRIC_NUMS if METRICS.get(k,k)==key),None)
        require(day<=date.today().isoformat())
        if key in ("bedtime","wakeTime"):
            daily_tasks.minutes(value)
        else:
            require(local)
            numeric(value,*METRIC_NUMS[local][1:])
    elif kind=="menu":
        meal_plans.validate(key,value)
        require(day<=date.today().isoformat() or value["status"]!="done")
    elif kind=="complete":
        require(key=="all" and value is True and day<=date.today().isoformat())
    elif kind=="meal":
        require(day<=date.today().isoformat())
        checked_meal(value,day)
    elif kind=="work":
        record=checked_work(value,day,analysis)
        eid=next((i for i,e in EX_MAP.items() if e["name"]==value["name"]),4)
        prepare_workout({**record,"exerciseId":eid})
    elif kind=="test":
        fields(value,("metric","value","loadKg"),("metric","value"))
        require(day<=date.today().isoformat())
        require(isinstance(value["metric"],str) and value["metric"] in performance.METRICS)
        numeric(value["value"],0,1_000_000)
        if "loadKg" in value:
            numeric(value["loadKg"],0,1200)
    elif kind=="busy":
        fields(value,("start","end"),("start","end"))
        require(daily_tasks.minutes(value["start"])<daily_tasks.minutes(value["end"]))
    elif kind=="slot":
        fields(value,("status","clock","minutes") if key=="training" else ("status","clock"))
        require(key in daily_tasks.SLOTS and value and value.get("status") in ("done","planned","active","skipped",None))
        if "status" in value:
            require(value["status"] is not None)
        if "clock" in value:
            daily_tasks.minutes(value["clock"])
        if "minutes" in value:
            # Same bounds as the same-day planner. No boolean, decimal or
            # implicit midnight rollover. This is not an exercise duration.
            require(type(value["minutes"]) is int and 1<=value["minutes"]<=360)
            if "clock" in value:
                require(daily_tasks.minutes(value["clock"])+value["minutes"]<1440)
    elif kind=="target":
        from .store import PROFILE_NUMS
        require(key in TARGET_KEYS)
        numeric(value,*PROFILE_NUMS[("energy" if key=="kcal" else key)+"Target"][1:])
    elif kind=="setting":
        require(day==date.today().isoformat() and key in SETTING_KEYS)
        if key in PROFILE_WIRE:
            from .store import optional_goals
            require(value not in (None,""))
            if key in ("minutes","sleepHours","targetWaistCm"):
                require(type(value) in (int,float))
            field=PROFILE_WIRE[key]
            require(optional_goals({field:value})[field]==value)
        elif key=="experienced":
            require(type(value) is bool)
        elif key in ("trainingDays","targetWeightKg"):
            numeric(value,1 if key=="trainingDays" else 20,7 if key=="trainingDays" else 450,key=="trainingDays")
        elif key in ("cookMinutes","budget"):
            numeric(value,5 if key=="cookMinutes" else 0,240 if key=="cookMinutes" else 10000,key=="cookMinutes")
        elif key=="priorities":
            require(isinstance(value,list) and len(value)<=len(planning.GOALS)
                    and all(item in planning.GOALS for item in value))
        elif key=="prices":
            require(isinstance(value,list) and len(value)<=144)
            for item in value:
                fields(item,("foodId","value"),("foodId","value"))
                numeric(item["foodId"],1,2**31-1,True)
                numeric(item["value"],0,1000)
        elif key in ("avoid","allergens","equipment","customDays","pantry","kitchen"):
            require(isinstance(value,list) and len(value)<=24)
            for row in value:
                if key=="customDays":
                    require(isinstance(row,list) and len(row)<=15)
                    for field in row:
                        title(field,40)
                else:
                    title(row,40)
        else:
            title(value,80)
    require(analysis or not has_analysis(kind,value),"未选择同步识别结果。")


def apply_profile(store, db, uid, changes):
    from .store import profile_update, pack, EX_MAP
    p=store.read_profile(db,uid)
    plan=training_planner.settings(p)
    update, prefs = {},{}
    for key,v in changes.items():
        if key in PROFILE_WIRE:
            update[PROFILE_WIRE[key]]=v
        elif key=="goal":
            plan["goal"]=v
        elif key=="priorities":
            update["goals"]=v or []
        elif key in ("split","method"):
            plan[key]=v or training_planner.DEFAULT_SETTINGS[key]
        elif key=="emphasis":
            chosen=next((i for i,m in EX_MAP.items() if m["name"]==v),None)
            require(not v or chosen,"找不到对应的专项动作。")
            plan["specialtyExerciseId"]=chosen
        elif key in ("avoid","allergens","pantry","kitchen"):
            prefs[{"avoid":"dislikes","kitchen":"equipment"}.get(key,key)]=v or []
        elif key=="prices":
            prefs["prices"]={str(x["foodId"]):x["value"] for x in (v or [])}
        elif key in ("cookMinutes","budget"):
            prefs["maxMinutes" if key=="cookMinutes" else key]=v
        elif key=="equipment":
            require(set(v or []) <= {e["equipment"] for e in EX_MAP.values()})
            update["equipment"]="、".join(v or [])
        elif key=="experienced":
            update["experience"]="" if v is None else "有经验" if v else "新手"
        elif key in ("trainingDays","targetWeightKg"):
            update["trainingDays" if key=="trainingDays" else "targetWeight"]=v
    if "customDays" in changes:
        days=changes["customDays"] or []
        if plan["split"]=="custom":
            plan["customDays"]=days
        else:
            overrides=plan["splitDays"].copy()
            if days:
                overrides[plan["split"]]=days
            else:
                overrides.pop(plan["split"],None)
            plan["splitDays"]=overrides
    if {"customDays","split","method","emphasis","goal"} & changes.keys():
        update["trainingPlanner"]=plan
    if prefs:
        next_meal.save_preferences(db,uid,prefs)
    if update:
        db.execute("UPDATE user_profiles SET data=? WHERE user_id=?",(pack(profile_update(p,update)),uid))


def apply_targets(store, db, uid, day, changes):
    from .store import pack
    p=store.read_profile(db,uid)
    db.execute("INSERT OR IGNORE INTO diary_target_coverage VALUES(?,?)",(uid,day))
    if "kcal" in changes:
        if changes["kcal"] is None:
            db.execute("DELETE FROM energy_targets WHERE user_id=? AND date=?",(uid,day))
        else:
            journal.write_target(db,uid,day,changes["kcal"],"私有日记")
    if any(k in changes for k in TARGET_KEYS[1:]):
        # Preserve individual target effective dates. Do not fill an absent field with a template.
        old=db.execute("SELECT * FROM meal_macro_targets WHERE user_id=? AND date=?",(uid,day)).fetchone()
        row={k:old[k] for k in next_meal.MACROS} if old and next_meal.explicit_macros(db,uid,old) else {}
        row.update(db.execute("SELECT nutrient,amount FROM diary_macro_changes WHERE user_id=? AND date=?",(uid,day)))
        row.update({k:changes[k] for k in next_meal.MACROS if k in changes})
        row={k:v for k,v in row.items() if v is not None}
        db.execute("DELETE FROM diary_macro_changes WHERE user_id=? AND date=?",(uid,day))
        if len(row)==len(next_meal.MACROS):
            next_meal.write_targets(db,uid,day,{k+"Target":v for k,v in row.items()})
        else:
            if old and next_meal.explicit_macros(db,uid,old):
                db.execute("DELETE FROM meal_macro_targets WHERE user_id=? AND date=?",(uid,day))
            db.executemany("INSERT INTO diary_macro_changes VALUES(?,?,?,?)",
                           [(uid,day,k,v) for k,v in row.items()])
    if day<=date.today().isoformat():
        active=next_meal.dated_targets(db,uid,date.today().isoformat())
        for k,v in active.items():
            if v is not None:
                p[("energy" if k=="kcal" else k)+"Target"]=v
        db.execute("UPDATE user_profiles SET data=? WHERE user_id=?",(pack(p),uid))


def apply_day(store, db, uid, day, operations, analysis):
    """Apply to the same native tables and validators as manual entry, in a caller transaction."""
    from .store import METRIC_NUMS, pack
    from .workout_import import ALIAS_KEYS
    changes = {k:{} for k in ("metric","target","setting","complete","mode","bio")}
    for op in operations:
        kind, key, v=op["kind"],op["id"],op["value"]
        if v is not None:
            check_value(kind,key,v,day,analysis)
        if kind in changes:
            changes[kind][key]=v
            continue
        if kind=="menu":
            meal_plans.set_plan(db,uid,day,key,v)
            continue
        if kind=="slot":
            if key=="training":
                from .week_agent import _window
                _window(db,uid,day,(v or {}).get("minutes"))
            if v is None:
                db.execute("DELETE FROM daily_tasks WHERE user_id=? AND date=? AND task=?",(uid,day,key))
            else:
                daily_tasks.update(db,uid,day,{"task":key,"clock":v.get("clock"),"status":v.get("status")})
            continue
        rid=local_id(db,uid,kind,key)
        if rid is not None:
            col="substr(start,1,10)" if kind=="busy" else "date"
            require(db.execute(f"SELECT 1 FROM {TABLES[kind]} WHERE user_id=? AND id=? AND {col}=?",
                               (uid,rid,day)).fetchone(),"这条记录已改期，请重新核对两天的记录。")
        if v is None and rid is None:
            continue
        method="DELETE" if v is None else "POST" if rid is None else "PUT"
        if kind=="busy":
            if rid is not None:
                db.execute("DELETE FROM busy_spans WHERE id=? AND user_id=?",(rid,uid))
            if v is None:
                continue
            args=(uid,day+"T"+v["start"]+":00",day+"T"+v["end"]+":00")
            require(not db.execute("SELECT 1 FROM busy_spans WHERE user_id=? AND start=? AND end=?",args).fetchone(),
                    "这个忙碌时段已存在，请重新比对。")
            rid=db.execute("INSERT INTO busy_spans(user_id,start,end,origin) VALUES(?,?,?,'manual')",args).lastrowid
        elif kind=="work":
            data={}
            if v is not None:
                data=checked_work(v,day,analysis)
                catalog=store.exercises(db,uid)
                name=exercise_catalog.key(v["name"])
                by_name={exercise_catalog.key(x["name"]): x["id"] for x in catalog}
                eid=by_name.get(name) or by_name.get(ALIAS_KEYS.get(name))
                if not eid:
                    eid=exercise_catalog.register(db,uid,{"name":v["name"],"confirm":True},catalog,ALIAS_KEYS)
                data["exerciseId"]=eid
                if analysis and "timing" not in v:
                    data["videoTiming"]=None
            rid=store.write(db,uid,"workouts",method,rid,data)["id"]
        elif kind=="meal":
            data=checked_meal(v,day) if v is not None else {}
            if v and "nutrients" in v:
                data.update(labelValues=v["nutrients"],labelSource=v["source"])
            rid=store.write(db,uid,"meals",method,rid,data)["id"]
        elif kind=="test":
            old=db.execute("SELECT note FROM performance_benchmarks WHERE user_id=? AND id=?",(uid,rid)).fetchone()
            rid=performance.write(db,uid,method,rid,{"date":day,"note":old[0] if old else "",**(v or {})})["id"]
        if method!="DELETE" and local_id(db,uid,kind,key) is None:
            db.execute("INSERT INTO diary_identity VALUES(?,?,?,?)",(uid,kind,str(rid),key))

    if changes["metric"]:
        row=db.execute("SELECT id,data FROM body_metrics WHERE user_id=? AND date=?",(uid,day)).fetchone()
        metrics=json.loads(row[1]) if row else {"date":day}
        columns=(*METRIC_NUMS,"bedtime","wakeTime")
        for k in columns:
            wire=METRICS.get(k,k)
            if wire in changes["metric"]:
                metrics[k]=changes["metric"][wire]
        if any(metrics.get(k) is not None for k in columns):
            store.write(db,uid,"metrics","PUT" if row else "POST",row[0] if row else None,metrics)
        elif row:
            store.write(db,uid,"metrics","DELETE",row[0],{})
    if changes["bio"]:
        diary_targets.apply_observations(store,db,uid,day,changes["bio"])
    if "nutrition" in changes["mode"]:
        diary_targets.set_mode(db,uid,day,changes["mode"]["nutrition"])
        if changes["mode"]["nutrition"]=="固定" and not changes["target"]:
            # Suppress first-run defaults without deleting confirmed goals.
            db.execute("INSERT OR IGNORE INTO diary_target_coverage VALUES(?,?)",(uid,day))
    if changes["target"]:
        apply_targets(store,db,uid,day,changes["target"])
    if changes["setting"]:
        apply_profile(store,db,uid,changes["setting"])
    if "all" in changes["complete"]:
        if changes["complete"]["all"]:
            require(db.execute("SELECT 1 FROM meals WHERE user_id=? AND date=?",(uid,day)).fetchone(),
                    "当天没有餐食，无法标记记完。")
            db.execute("INSERT OR IGNORE INTO meal_days VALUES(?,?)",(uid,day))
        else:
            db.execute("DELETE FROM meal_days WHERE user_id=? AND date=?",(uid,day))
