"""本机单人数据存储。演示和个人档案通过独立用户编号隔离。"""
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
import json
import sqlite3
from unicodedata import category

from .allergens import classify_allergens
from .catalog_reference import MAX_FOOD_ID, load_reference_foods
from .dish_reference import dish_name_key, load_dish_references
from .formulas import (NUTRIENTS, divided_recipe, ingredient_ratio_total, ingredient_weights, meal_totals,
                       number, training_stats)
from .planning import GOALS
from . import exercise_catalog, daily_tasks, fitnessmedia, device_data, schedule, reminders
from . import journal, metric_changes, diary_guard, bench_feedback
from . import mealmedia, meal_changes, nutrition_totals, diary_photo_dispatch
from . import next_meal, meal_plans, diet_patterns
from . import performance
from . import workout_sets, diary_records, diary_sync, diary_targets, diary_auto, diary_reviews, focus_clock

ROOT = Path(__file__).resolve().parent.parent
LEGACY_FOODS = [dict(zip(("id","name",*NUTRIENTS,"aliases"), row))
                for row in json.loads((ROOT/"data/foods.json").read_text(encoding="utf-8"))]
REFERENCE_FOODS = load_reference_foods(ROOT/"data/nutrition_reference.csv")
FOODS = [*LEGACY_FOODS, *REFERENCE_FOODS]
for food in FOODS:
    food["allergen_info"] = classify_allergens(food["name"], [food["name"]])
EXERCISES = [dict(zip(("id","name","kind","equipment","bodyPart","goals"), row))
             for row in json.loads((ROOT/"data/exercises.json").read_text(encoding="utf-8"))]
INGREDIENT_MAP = {f["id"]:f for f in FOODS}
DISH_REFERENCES = {**load_dish_references(ROOT/"data/chinese_dishes_reference.json"),
                   **load_dish_references(ROOT/"data/research_dishes_reference.json", research=True)}
if INGREDIENT_MAP.keys() & DISH_REFERENCES.keys():
    raise ValueError("食材和菜品编号重复。")
FOOD_MAP = {**INGREDIENT_MAP, **DISH_REFERENCES}
EX_MAP = {e["id"]:e for e in EXERCISES}
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, mode TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS user_profiles (user_id INTEGER PRIMARY KEY REFERENCES users(id), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meals (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meal_items (id INTEGER PRIMARY KEY, meal_id INTEGER NOT NULL REFERENCES meals(id) ON DELETE CASCADE, food_id INTEGER NOT NULL, grams REAL NOT NULL CHECK(grams>0));
CREATE TABLE IF NOT EXISTS meal_dishes (id INTEGER PRIMARY KEY, meal_id INTEGER NOT NULL REFERENCES meals(id) ON DELETE CASCADE, name TEXT NOT NULL, portion_grams REAL, ingredients_json TEXT);
CREATE TABLE IF NOT EXISTS workouts (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, data TEXT NOT NULL);
-- Only old local clients use this narrow progress/update path. A write by
-- another editor invalidates the stamp, even if values subsequently revert.
CREATE TABLE IF NOT EXISTS workout_legacy_forms (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, workout_id INTEGER NOT NULL,
    version TEXT, PRIMARY KEY(user_id,workout_id)
);
-- An old client has only a numeric id. A recycled id must never be promoted
-- back to an unversioned form, including after an independent sync deletion.
CREATE TRIGGER IF NOT EXISTS workout_legacy_retired AFTER DELETE ON workouts BEGIN
    INSERT OR REPLACE INTO workout_legacy_forms VALUES(OLD.user_id,OLD.id,NULL);
END;
CREATE TABLE IF NOT EXISTS workout_imports (user_id INTEGER NOT NULL REFERENCES users(id), request_key TEXT NOT NULL, signature TEXT NOT NULL, record_ids TEXT NOT NULL, PRIMARY KEY(user_id,request_key));
CREATE TABLE IF NOT EXISTS body_metrics (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(user_id,date));
CREATE TABLE IF NOT EXISTS edits (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), kind TEXT NOT NULL, object_id INTEGER NOT NULL, action TEXT NOT NULL, recorded_at TEXT NOT NULL, fields TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_meals_day ON meals(user_id,date);
CREATE INDEX IF NOT EXISTS ix_workouts_day ON workouts(user_id,date);
"""
DEFAULT_PROFILE = dict(name="", age=None, sex="未填写", height=None, weight=None, targetWeight=None,
    goal="", goals=[], viewMode="record", energyTarget=2000, proteinTarget=100, carbsTarget=250, fatTarget=65,
    experience="",equipment="",diet="",deadline="",performanceGoal="",trainingDays=None)
PROFILE_NUMS = {"age":("年龄",18,110,True), "height":("身高",70,260,False), "weight":("体重",20,450,False),
    "targetWeight":("目标体重",20,450,False), "energyTarget":("能量目标",1200,8000,True),
    "proteinTarget":("蛋白质目标",10,400,False),"carbsTarget":("碳水目标",10,1000,False),
    "fatTarget":("脂肪目标",10,350,False),"trainingDays":("每周训练天数",0,7,True)}
TRAIN_NUMS = {"sets":("组数",1,100,True),"reps":("次数",1,500,True),"weight":("训练重量",0,1200,False),
    "effort":("主观强度",1,10,False),"effortMax":("主观强度上限",1,10,False),"reserve":("剩余次数",0,10,True),"rest":("组间休息",0,3600,True),
    "minutes":("训练时长",0,1440,False),"fatigue":("主观疲劳",1,10,True)}
METRIC_NUMS = {"weight":("体重",20,450,False),"sleep":("睡眠时长",0,24,False),
    "fatigue":("主观疲劳",1,10,True),"bodyFat":("体脂率",1,75,False),"waist":("腰围",30,300,False),
    "soreness":("肌肉酸痛",1,10,True),"motivation":("训练意愿",1,10,True),"pulse":("静息心率",20,240,True),
    "sleepQuality":("睡眠质量",1,10,True), "respiratoryRate":("呼吸频率",1,100,False),
    "hrv":("心率变异性",0,2000,False), "steps":("日常步数",0,300000,True),
    "activeEnergy":("活动能量",0,30000,False), "activeMinutes":("运动时长",0,1440,False),
    "completedWorkouts":("已完成运动",0,100,True)}


class Missing(ValueError):
    pass


def pack(x):
    return json.dumps(x, ensure_ascii=False, separators=(",",":"),allow_nan=False)


def day(x):
    if not isinstance(x, str):
        raise ValueError("日期格式有误，请重新选择。")
    try:
        out = date.fromisoformat(x)
        if out.isoformat() != x or out.year < 1900:
            raise ValueError
    except ValueError:
        raise ValueError("日期格式有误，请重新选择。") from None
    return x


def label(x, limit=120):
    if not isinstance(x,str) or len(x.strip()) > limit:
        raise ValueError(f"文字内容应在 {limit} 字以内。")
    return x.strip()


EXTRA_GOALS = {
    "sessionMinutes":("单次训练时长",5,180,True),
    "targetWaist":("目标腰围",30,300,False),
    "sleepGoal":("睡眠目标",.01,24,False),
}


def optional_goals(data):
    result = {}
    for k,args in EXTRA_GOALS.items():
        if k in data:
            result[k] = number(data[k],*args) if data[k] not in (None,"") else None
    for k in ("bedGoal","wakeGoal"):
        if k in data:
            if data[k] not in (None,""):
                daily_tasks.minutes(data[k])
            result[k]=data[k] or None
    if "dietPattern" in data:
        key=data["dietPattern"]
        if key not in (None,"") and (not isinstance(key,str) or diet_patterns.select(key)["recommendation_mode"]!="meal_filter"):
            raise ValueError("请选择可用于配餐的饮食模式。")
        result["dietPattern"]=key or None
    if "canteenPrice" in data:
        item=data["canteenPrice"]
        if item is not None:
            required={"yuanPerUnit","unitGrams"}
            if not isinstance(item,dict) or not required<=item.keys()<=required|{"riceGramsPerBowl"}:
                raise ValueError("请同时填写食堂计价金额和克数。")
            for k,x in item.items():
                if type(x) not in (int,float) or number(x,"食堂计价",.01,2000 if k=="riceGramsPerBowl" else 10000)!=x:
                    raise ValueError("请核对食堂计价数值，最多保留两位小数。")
        result["canteenPrice"]=item
    return result


def profile_update(old, data):
    p = dict(old)
    for k,v in optional_goals(data).items():
        if v is None:
            p.pop(k,None)
        else:
            p[k]=v
    if "trainingPlanner" in data:
        from .training_planner import update_settings

        p["trainingPlanner"] = update_settings(old,data["trainingPlanner"],EX_MAP)
    if "viewMode" in data:
        if data["viewMode"] not in ("record","goal"):
            raise ValueError("请选择记录模式或目标模式。")
        p["viewMode"]=data["viewMode"]
    for k in ("name","experience","equipment","diet","performanceGoal"):
        if k in data:
            p[k] = label(data[k],40 if k == "name" else 240)
    for k,args in PROFILE_NUMS.items():
        if k in data:
            if data[k] in (None, "") and k in ("age","height","weight","targetWeight","trainingDays"):
                p[k] = None
            else:
                p[k] = number(data[k], *args)
    if "deadline" in data:
        p["deadline"] = day(data["deadline"]) if data["deadline"] else ""
    if "sex" in data:
        if data["sex"] not in ("男","女","未填写"):
            raise ValueError("请选择有效的性别选项。")
        p["sex"] = data["sex"]
    if "goals" in data or "goal" in data:
        goals = data.get("goals", [data.get("goal","")])
        if not isinstance(goals,list) or len(goals)>8:
            raise ValueError("目标最多可设置八项。")
        p["goals"] = list(dict.fromkeys(s for g in goals if (s:=label(g,40))))
        if any(g not in GOALS for g in p["goals"]):
            raise ValueError("请从提供的七种运动目标中选择。")
        p["goal"] = p["goals"][0] if p["goals"] else ""
    return p


def _target_ranges(targets, measure):
    """Keep the prescription separate from measurements made when training."""
    if not isinstance(targets, dict) or targets.keys() - {"weight", "reps", "durationSeconds", "effort", "rest"}:
        raise ValueError("训练目标格式无效。")
    result = {}
    for field, span in targets.items():
        if (not isinstance(span, list) or len(span) not in ((1, 2) if field == "effort" else (2,))
                or any(type(v) not in (int, float) for v in span)):
            raise ValueError("请核对计划的目标区间。")
        bounds = TRAIN_NUMS[field] if field in TRAIN_NUMS else ("训练计时", .01, 86400)
        values = [number(v, *bounds) for v in span]
        if values[-1] < values[0]:
            raise ValueError("计划区间应从小到大填写。")
        if (field == "reps" and measure != "reps") or (field == "durationSeconds" and measure != "seconds"):
            continue
        result[field] = values
    return result


def prepare_workout(data, old=None, *, catalog=None):
    catalog = EX_MAP if catalog is None else catalog
    old = old or {}
    w = {**old, **data}
    eid = number(w.get("exerciseId"), "动作编号", 1, 1_000_000, True)
    if eid not in catalog:
        raise ValueError("所选动作不在动作库中。")
    result = {"exerciseId":eid,"name":catalog[eid]["name"],"date":day(w.get("date",date.today().isoformat())),
              "pain":label(w.get("pain") or "",240),"done":w.get("done",False)}
    if type(result["done"]) is not bool:
        raise ValueError("完成状态无效。")
    for k,args in TRAIN_NUMS.items():
        val = w.get(k, {"sets":1,"reps":1,"weight":0}.get(k))
        if val in (None,"") and k not in ("sets","reps","weight"):
            result[k] = None
        else:
            result[k] = number(val,*args)
    same_lift = old.get("exerciseId")==eid and old.get("measure","reps")==w.get("measure","reps")
    if "weight" not in data and not same_lift:
        result["weight"]=0
    implied = old.get("weightUnknown",False) if same_lift else workout_sets._needs_weight(catalog[eid],w.get("measure","reps"))
    if implied and "weight" not in data and data.get("weightUnknown") is False:
        raise ValueError("请填写实际重量，或将负重留空。")
    unknown=data.get("weightUnknown",implied and "weight" not in data)
    if type(unknown) is not bool or unknown and (result["weight"]!=0 or w.get("measure","reps")!="reps"):
        raise ValueError("请核对负重，未记录与明确为零需分开填写。")
    if unknown:
        result["weightUnknown"]=True
    if result["effortMax"] is not None and (result["effort"] is None or result["effortMax"]<result["effort"]):
        raise ValueError("主观强度区间需要同时填写下限，上限不能低于下限。")
    for key, allowed in (("phase", ("work","warmup","mobility")), ("measure", ("reps","seconds","activity"))):
        if key in w:
            if w[key] not in allowed:
                raise ValueError("请选择有效的训练阶段和计量方式。")
            result[key] = w[key]
    for key, title, bound in (("durationSeconds","训练计时",86400), ("distanceMeters","训练距离",200000)):
        if key in w:
            result[key] = None if w[key] is None else number(w[key],title,.01,bound)
    if result.get("measure") == "seconds" and not result.get("durationSeconds"):
        raise ValueError("计时动作需要填写每组秒数。")
    for key in ("failed", "perSide"):
        if key in w:
            if type(w[key]) is not bool:
                raise ValueError("训练尝试或单侧标记无效。")
            result[key] = w[key]
    if "notes" in w:
        result["notes"] = label(w["notes"],500)
    # Replacing a movement must not transfer its prescription to the new one.
    prescription = w if old.get("exerciseId", eid) == eid else data
    if "technique" in prescription:
        from .training_sheet import validate_technique
        details = validate_technique(prescription["technique"], eid)
        if details:
            result["technique"] = details
    role = prescription.get("setRole")
    if role is not None:
        if role not in ("top", "backoff"):
            raise ValueError("正式组类型无效。")
        if result.get("phase", "work") == "work":
            result["setRole"] = role
    if "targets" in prescription:
        targets = _target_ranges(prescription["targets"], result.get("measure", "reps"))
        if targets:
            result["targets"] = targets
    total=result["sets"]
    if "completedSets" in data:
        completed=number(data["completedSets"],"已完成组数",0,total,True)
    elif "done" in data or "completedSets" not in old:
        completed=total if result["done"] else 0
    else:
        completed=min(total,old["completedSets"])
    if result.get("failed") and completed:
        raise ValueError("失败尝试的已完成组数应为零。")
    attempt = w if not old or same_lift else data
    if attempt.get("side") is not None:
        if (attempt["side"] not in ("left","right") or result.get("perSide")
                or result.get("measure","reps")!="reps"):
            raise ValueError("单侧记录请指定左侧或右侧，不能同时选择每侧。")
        result["side"]=attempt["side"]
    if attempt.get("failedReps") is not None:
        misses=attempt["failedReps"]
        if (type(misses) is not int or not 1<=misses<=500 or total!=1 or not (completed or result.get("failed"))
                or result.get("measure","reps")!="reps" or not attempt.get("reps")):
            raise ValueError("请在单组实绩中分别填写成功次数和未完成次数。")
        result["failedReps"]=misses
    result.update(completedSets=completed,done=completed==total)
    explicit_timing = "videoTiming" in data
    timing = data.get("videoTiming")
    timing_work = result.get("phase", "work") == "work" and result.get("measure", "reps") == "reps"
    if not explicit_timing and timing_work and all(result[k] == old.get(k) for k in ("exerciseId", "sets", "reps")):
        timing = old.get("videoTiming")
    if timing is not None:
        from .next_training import SQUAT_EXERCISES, video_timing

        if eid not in SQUAT_EXERCISES or total != 1 or not timing_work or (explicit_timing and completed != 1):
            raise ValueError("逐次节奏只可附加到已完成的一组正式深蹲。")
        result["videoTiming"] = video_timing(timing, result["reps"])
    return result


def prepare_metric(data, old=None):
    values = {**(old or {}), **data}
    result = {k:(None if values.get(k) in (None,"") else number(values[k],*args)) for k,args in METRIC_NUMS.items()}
    for clock in ("bedtime","wakeTime"):
        if values.get(clock) not in ("",None):
            daily_tasks.minutes(values[clock])
            result[clock] = values[clock]
    if not any(v is not None for v in result.values()):
        raise ValueError("请至少填写一项身体或恢复记录。")
    result["date"] = day(values.get("date", date.today().isoformat()))
    return result


GENERIC_MEAL_NAMES = {"早餐", "午餐", "晚餐", "加餐", "餐食", "早饭", "午饭", "晚饭", "早午餐", "中餐", "夜宵", "未命名", "其他"}


def clean_items(items):
    if not isinstance(items,list) or len(items)>100:
        raise ValueError("食材列表格式无效，最多一百项。")
    result=[]
    for item in items:
        if not isinstance(item,dict):
            raise ValueError("食材格式无效。")
        fid=number(item.get("foodId"),"食物编号",1,MAX_FOOD_ID,True)
        if fid not in INGREDIENT_MAP:
            raise ValueError("所选食材不在食物库中。")
        result.append((fid,number(item.get("grams"),"食物重量",0.1,10000)))
    return result


def clean_ingredients(raw, portion):
    if not isinstance(raw, list) or len(raw) > 30:
        raise ValueError("每道菜最多记录三十项食材比例。")
    ingredients = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("食材比例格式无效。")
        name = label(entry.get("name", ""), 60)
        if not name or any(category(char).startswith("C") for char in name):
            raise ValueError("请填写每项食材的名称，不要包含控制字符。")
        ratio = entry.get("ratio")
        if ratio is not None:
            ratio = number(ratio, "食材占比", 0.01, 100)
        food_id = entry.get("foodId")
        if food_id is not None:
            food_id = number(food_id, "食物编号", 1, MAX_FOOD_ID, True)
            if food_id not in INGREDIENT_MAP:
                raise ValueError("所选食材不在食物库中。")
        ingredients.append(dict(name=name, ratio=ratio, foodId=food_id))
    if ingredient_ratio_total(ingredients) > 10000:
        raise ValueError("同一道菜的食材占比合计不能超过百分之一百。")
    rows = ingredient_weights(ingredients, portion)
    items = [(i["foodId"], i["grams"]) for i in rows if i["foodId"] is not None and i["grams"]]
    return ingredients, items


def clean_meal(data):
    name = label(data.get("name","餐食"),60)
    if not name:
        raise ValueError("请填写餐食名称。")
    dishes=data.get("dishes")
    if "dishes" in data:
        if not isinstance(dishes,list) or not 1<=len(dishes)<=30:
            raise ValueError("每餐需要填写一至三十道菜。")
        prepared=[]
        for dish in dishes:
            if not isinstance(dish,dict):
                raise ValueError("菜品格式无效。")
            dish_name=label(dish.get("name",""),60)
            if not dish_name:
                raise ValueError("请填写每道菜的名称。")
            if "weightBasis" in dish and (dish.get("amountSource") != "photo" or
                    dish["weightBasis"] not in ("weighed","label","portion","recipe","estimate")):
                raise ValueError("请核对照片的重量依据。")
            portion=dish.get("portionGrams")
            if portion is not None:
                portion=number(portion,"菜品分量",0.1,10000)
            raw_ingredients = dish.get("ingredients")
            if raw_ingredients == [] and dish.get("items", []) != []:
                raise ValueError("请选择按克数或按比例填写食材。")
            reference = dish.get("referenceDishId")
            batch = None
            cooked = dish.get("yieldGrams")
            if cooked is not None and (reference is not None or raw_ingredients is not None):
                raise ValueError("整锅分餐仅用于按克数填写的实际食材。")
            if reference is not None:
                reference = number(reference, "菜品参考编号", 1, MAX_FOOD_ID, True)
                match = DISH_REFERENCES.get(reference)
                if portion is None or not match or not any(
                    dish_name_key(dish_name)==dish_name_key(name) for name in [match["name"], *match["aliases"]]
                ):
                    raise ValueError("菜名与参考菜品不匹配，或缺少有效分量。")
                if raw_ingredients is not None or dish.get("items", []) != []:
                    raise ValueError("请为这道菜选择参考配方或食材明细。")
                ingredients, items = None, [(reference, portion)]
            elif raw_ingredients is not None:
                ingredients, items = clean_ingredients(raw_ingredients, portion)
            else:
                ingredients = None
                items = clean_items(dish.get("items", []))
                if cooked is not None:
                    cooked = number(cooked, "成品总重", .1, 100000)
                    if not items or portion is None:
                        raise ValueError("分餐时请填写整锅食材和实际吃下的分量。")
                    if portion > cooked:
                        raise ValueError("吃下的分量不能超过成品总重。")
                    batch = {"yieldGrams": cooked, "items": [{"foodId": i, "grams": g} for i,g in items]}
                    items = divided_recipe(items, portion, cooked)
            source = next_meal.amount_source(dish.get("amountSource"), reference is not None, raw_ingredients is not None)
            prepared.append((dish_name, items, portion, ingredients, source, batch))
        if sum(len(items) if ingredients is None else len(ingredients) for _,items,_,ingredients,_,_ in prepared)>100:
            raise ValueError("每餐最多添加一百项食材。")
    else:
        items=clean_items(data.get("items"))
        if not items:
            raise ValueError("请填写菜品或添加食材。")
        prepared=[(None,items,None,None,None,None)]
    return day(data.get("date",date.today().isoformat())),name,prepared


def name_demo_dishes(db):
    # Only recognize the known, unedited seed recipes. Personal records are untouched.
    examples={
        "早餐":{5:"香蕉牛奶燕麦粥",4:"香蕉牛奶燕麦粥",7:"香蕉牛奶燕麦粥",3:"水煮蛋"},
        "午餐":{1:"鸡胸肉西兰花盖饭",2:"鸡胸肉西兰花盖饭",6:"鸡胸肉西兰花盖饭",8:"鸡胸肉西兰花盖饭"},
        "晚餐":{1:"鸡肉蔬菜饭",2:"鸡肉蔬菜饭",6:"鸡肉蔬菜饭",8:"鸡肉蔬菜饭"},
    }
    candidates=db.execute("""SELECT id,name FROM meals m WHERE user_id=1
        AND NOT EXISTS (SELECT 1 FROM meal_dishes d WHERE d.meal_id=m.id)
        AND NOT EXISTS (SELECT 1 FROM edits e WHERE e.user_id=1 AND e.kind='meals' AND e.object_id=m.id)""").fetchall()
    for meal_id,name in candidates:
        recipe=examples.get(name,{})
        items=db.execute("SELECT id,food_id FROM meal_items WHERE meal_id=? ORDER BY id",(meal_id,)).fetchall()
        if set(recipe)!={food for _,food in items}:
            continue
        for dish in dict.fromkeys(recipe.values()):
            dish_id=db.execute("INSERT INTO meal_dishes(meal_id,name) VALUES(?,?)",(meal_id,dish)).lastrowid
            db.executemany("UPDATE meal_items SET dish_id=? WHERE id=?",[(dish_id,i) for i,food in items if recipe[food]==dish])


def can_move_workout(db,uid,first,last,rec=None):
    """Two days cannot be updated atomically over the private diary protocol."""
    if first==last:
        return True
    if diary_guard.changing(db,uid):
        return False
    if db.execute("""SELECT 1 FROM diary_identity i JOIN workouts w
                      ON i.user_id=w.user_id AND i.local_id=CAST(w.id AS TEXT)
                      WHERE w.user_id=? AND w.date=? AND i.kind='work'
                      AND (? IS NULL OR w.id=?) LIMIT 1""",(uid,first,rec,rec)).fetchone():
        return False
    return not db.execute("""SELECT 1 FROM diary_outbox WHERE user_id=? AND day IN (?,?)
                      UNION ALL SELECT 1 FROM diary_decision WHERE user_id=?
                      AND day IN (?,?) AND state='queued' LIMIT 1""",
                          (uid,first,last,uid,first,last)).fetchone()


class Store:
    def __init__(self,path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        from . import next_training, week_agent, day_agent, shortcuts, training_chat, training_sheet
        with closing(self.connect()) as con,con:
            con.execute("PRAGMA journal_mode=WAL")
            # executescript commits a pending transaction before it starts.
            # Begin inside the script so schema, legacy data and setup either
            # commit together on context exit or all roll back on failure.
            con.executescript("BEGIN IMMEDIATE;\n"+SCHEMA+journal.TABLES+mealmedia.SCHEMA+fitnessmedia.SCHEMA+performance.SCHEMA
                              +next_meal.SCHEMA+meal_plans.SCHEMA+workout_sets.SCHEMA+bench_feedback.SCHEMA+next_training.SCHEMA+daily_tasks.SCHEMA+device_data.SCHEMA
                              +schedule.SCHEMA+reminders.SCHEMA+exercise_catalog.SCHEMA
                              +diary_records.SCHEMA+diary_sync.SCHEMA+diary_targets.SCHEMA+diary_auto.SCHEMA
                              +meal_changes.SCHEMA+metric_changes.SCHEMA+diary_guard.SCHEMA+diary_photo_dispatch.SCHEMA
                              +week_agent.SCHEMA+day_agent.SCHEMA+focus_clock.SCHEMA
                              +training_sheet.SCHEMA+training_chat.SCHEMA)
            shortcuts.initialize(con)
            if "dish_id" not in {r["name"] for r in con.execute("PRAGMA table_info(meal_items)")}:
                con.execute("ALTER TABLE meal_items ADD COLUMN dish_id INTEGER REFERENCES meal_dishes(id)")
            dish_columns = {r["name"] for r in con.execute("PRAGMA table_info(meal_dishes)")}
            if "portion_grams" not in dish_columns:
                con.execute("ALTER TABLE meal_dishes ADD COLUMN portion_grams REAL")
            if "ingredients_json" not in dish_columns:
                con.execute("ALTER TABLE meal_dishes ADD COLUMN ingredients_json TEXT")
            if "amount_source" not in dish_columns:
                con.execute("ALTER TABLE meal_dishes ADD COLUMN amount_source TEXT")
            if "weight_basis" not in dish_columns:
                con.execute("ALTER TABLE meal_dishes ADD COLUMN weight_basis TEXT")
            if "batch_json" not in dish_columns:
                con.execute("ALTER TABLE meal_dishes ADD COLUMN batch_json TEXT")
            for uid,mode in [(1,"demo"),(2,"personal")]:
                fresh=not con.execute("SELECT 1 FROM users WHERE id=?",(uid,)).fetchone()
                if fresh:
                    con.execute("INSERT INTO users VALUES (?,?)",(uid,mode))
                    p = dict(DEFAULT_PROFILE)
                    if mode=="demo":
                        p.update(name="林舟",age=29,sex="男",height=181,weight=86.4,targetWeight=84,
                                 goal="提升力量",goals=["提升力量","减脂"],energyTarget=2800,proteinTarget=180,
                                 carbsTarget=320,fatTarget=80,trainingDays=4,experience="两年",equipment="杠铃、哑铃")
                    con.execute("INSERT INTO user_profiles VALUES (?,?)",(uid,pack(p)))
                    if mode=="demo":
                        self.seed(con)
                if diary_targets.first_exchange(con,uid):
                    continue
                if not con.execute("SELECT 1 FROM energy_targets WHERE user_id=?",(uid,)).fetchone():
                    p=self.read_profile(con,uid)
                    today=date.today().isoformat()
                    # Seed dates are recoverable only for an untouched demonstration profile.
                    seed_demo=mode=="demo" and not con.execute("SELECT 1 FROM edits WHERE user_id=? AND kind IN ('profile','meals') LIMIT 1",(uid,)).fetchone()
                    first=con.execute("SELECT MIN(date) FROM meals WHERE user_id=?",(uid,)).fetchone()[0] if seed_demo else None
                    journal.write_target(con,uid,first or today,p["energyTarget"],"演示目标" if seed_demo else ("初始参考" if fresh else "升级时的目标"))
                    if first:
                        con.execute("INSERT OR IGNORE INTO meal_days SELECT DISTINCT user_id,date FROM meals WHERE user_id=? AND date<?",(uid,today))
                next_meal.ensure_targets(con,uid,date.today().isoformat(),self.read_profile(con,uid))
            name_demo_dishes(con)

    def connect(self):
        c = sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        return c

    @staticmethod
    def seed(db):
        today = date.today()
        days = [87.6,87.48,87.44,87.51,87.53,87.40,87.32,87.37,87.33,87.26,87.19,87.22,87.30,87.19,87.10,87.07,87.04,87.10,87.14,87.01,86.90,86.95,87.00,86.88,86.79,86.82,86.87,86.72,86.55,86.40]
        for pos,v in enumerate(days):
            d = (today-timedelta(days=len(days)-1-pos)).isoformat()
            m = prepare_metric(dict(date=d,weight=v,sleep=round(7.4+(pos%4-2)*.2,1),fatigue=3+pos%3,soreness=2,motivation=7))
            db.execute("INSERT INTO body_metrics(user_id,date,data) VALUES (1,?,?)",(d,pack(m)))
        meals = [("早餐",[(5,65),(4,250),(7,100),(3,100)]),("午餐",[(1,250),(2,160),(6,100),(8,10)]),
                 ("晚餐",[(1,257),(2,162),(6,100),(8,13)])]
        for offset in range(7):
            d = (today-timedelta(days=offset)).isoformat()
            for name,items in meals:
                mid = db.execute("INSERT INTO meals(user_id,date,name) VALUES(1,?,?)",(d,name)).lastrowid
                db.executemany("INSERT INTO meal_items(meal_id,food_id,grams) VALUES(?,?,?)",
                               [(mid,i,round(g*[1,1.34,1.6,1.18,1.35,1.32,1.10][offset],1)) for i,g in items])
        for offset in [0,3,6]:
            d = (today-timedelta(days=offset)).isoformat()
            for i,sets,reps,weight,done in [(1,4,5,80,True),(2,3,8,60,True),(3,3,10,16,False),(11,3,12,0,False)]:
                w = prepare_workout(dict(exerciseId=i,sets=sets,reps=reps,weight=weight,date=d,done=done or offset>0))
                db.execute("INSERT INTO workouts(user_id,date,data) VALUES(1,?,?)",(d,pack(w)))

    @staticmethod
    def exercises(db, uid):
        return EXERCISES + exercise_catalog.entries(db, uid)

    @staticmethod
    def exercise_map(db, uid):
        return {**EX_MAP, **{row["id"]: row for row in exercise_catalog.entries(db, uid)}}

    @staticmethod
    def records(db,uid,kind,first=None,last=None):
        table = {"meals":"meals","workouts":"workouts","metrics":"body_metrics"}[kind]
        bounds = [(sym,v) for sym,v in ((">=",first),("<=",last)) if v]
        where = " WHERE user_id=?"+"".join(f" AND date{sym}?" for sym,_ in bounds)
        params = (uid, *(day(v) for _,v in bounds))
        if bounds and first and last and first>last:
            raise ValueError("开始日期不能晚于结束日期。")
        if kind == "workouts":
            catalog = Store.exercise_map(db, uid)
            rows = db.execute(
                "SELECT w.*, m.session_id, m.position, m.phase_override, json_extract(r.prescription,'$.rest') plan_rest "
                "FROM (SELECT * FROM workouts" + where + ") w LEFT JOIN workout_set_members m ON m.workout_id=w.id "
                "LEFT JOIN workout_stamps s ON w.id=s.workout_id "
                "LEFT JOIN workout_step_restore r ON r.workout_id=w.id AND r.stamp=s.version AND r.user_id=w.user_id "
                "ORDER BY w.date,w.id", params,
            ).fetchall()
        elif kind=="meals":
            rows = db.execute("SELECT m.*, v.revision FROM meals m JOIN meal_revisions v ON v.meal_id=m.id"
                              +where+" ORDER BY date,id",params).fetchall()
        else:
            rows = db.execute(f"SELECT * FROM {table}"+where+" ORDER BY date,id",params).fetchall()
        out=[]
        if kind=="meals":
            # One joined read also handles a history larger than SQLite's bind limit.
            detail = db.execute("SELECT i.* FROM meal_items i INNER JOIN (SELECT id FROM meals"+where+") m ON m.id=i.meal_id ORDER BY i.id", params)
            grouped = {}
            dish_items={}
            for r in detail:
                item={"foodId":r["food_id"],"name":FOOD_MAP[r["food_id"]]["name"],"grams":r["grams"]}
                grouped.setdefault(r["meal_id"],[]).append(item)
                if r["dish_id"] is not None:
                    dish_items.setdefault(r["dish_id"],[]).append(item)
            dishes_by_meal={}
            # Read-local only. Never retain food preferences or ingredients between profiles.
            allergen_cache = {}
            for r in db.execute("SELECT d.* FROM meal_dishes d INNER JOIN (SELECT id FROM meals"+where+") m ON m.id=d.meal_id ORDER BY d.id",params):
                dish=dish_items.get(r["id"],[])
                portion = r["portion_grams"]
                parts = json.loads(r["ingredients_json"]) if r["ingredients_json"] is not None else None
                batch = json.loads(r["batch_json"]) if r["batch_json"] is not None else None
                known = bool(dish)
                if parts is not None:
                    known = known and ingredient_ratio_total(parts) == 10000 and all(
                        i["foodId"] is not None and i["ratio"] is not None for i in parts
                    )
                ingredients = ingredient_weights(parts, portion) if parts is not None else None
                reference = dish[0]["foodId"] if len(dish)==1 and dish[0]["foodId"] in DISH_REFERENCES else None
                photos = r["amount_source"] == "photo"
                if reference is not None:
                    allergy = DISH_REFERENCES[reference]["allergen_info"]
                elif ingredients is not None:
                    allergy = classify_allergens(r["name"], ingredients, recipe_reference=photos)
                else:
                    key = (r["name"], tuple(item["name"] for item in dish), photos)
                    allergy = allergen_cache.get(key)
                    if allergy is None:
                        allergy = classify_allergens(r["name"], dish, recipe_reference=photos)
                        if len(allergen_cache) < 256:
                            allergen_cache[key] = allergy
                allergy = {**allergy, "contains": list(allergy["contains"]), "possible": list(allergy["possible"])}
                dishes_by_meal.setdefault(r["meal_id"],[]).append(dict(
                    name=r["name"], portionGrams=portion, items=dish, ingredients=ingredients,
                    totalsKnown=known, totals=meal_totals(dish,FOOD_MAP) if dish else None, amountSource=r["amount_source"],
                    allergen_info=allergy,
                    **({"weightBasis":r["weight_basis"]} if r["weight_basis"] else {}),
                    **({"batch": batch} if batch else {}),
                    **({"referenceDishId":reference} if reference is not None else {})
                ))
            labels = {r["meal_id"]:r for r in db.execute(
                "SELECT n.* FROM diary_meal_labels n INNER JOIN (SELECT id FROM meals"+where+") m ON m.id=n.meal_id",params)}
            for r in rows:
                items = grouped.get(r["id"],[])
                dishes=dishes_by_meal.get(r["id"],[])
                names=[d["name"] for d in dishes]
                if not dishes and r["name"] not in GENERIC_MEAL_NAMES:
                    names=[r["name"]]
                totals = (dict(dishes[0]["totals"]) if items and len(dishes) == 1 and dishes[0]["items"] == items
                          else meal_totals(items, FOOD_MAP))
                known=bool(items) and all(d["totalsKnown"] for d in dishes)
                extra={}
                if r["id"] in labels:
                    entry=labels[r["id"]]
                    nutrients=json.loads(entry["nutrients"])
                    totals.update(nutrients)
                    known=all(k in nutrients for k in ("kcal","protein","carbs","fat"))
                    extra=dict(labelValues=nutrients,labelSource=entry["source"])
                    if dishes:
                        dishes[0].update(totals=totals,totalsKnown=known,
                                         amountSource=diary_records.SOURCES[entry["source"]],**extra)
                out.append(dict(id=r["id"],date=r["date"],name=r["name"],items=items,totals=totals,revision=r["revision"],
                                dishes=dishes,dishNames=names,totalsKnown=known,**extra))
        else:
            for r in rows:
                v = {**json.loads(r["data"]), "id":r["id"],"date":r["date"]}
                if kind=="workouts":
                    if r["session_id"] is not None:
                        v.update(setGroup=r["session_id"],setIndex=r["position"],phaseOverride=r["phase_override"])
                    v.setdefault("completedSets",v["sets"] if v["done"] else 0)
                    if r["plan_rest"] is not None and (v["completedSets"] or v.get("failed")):
                        v["planRestSeconds"]=r["plan_rest"]
                    working = (v["completedSets"] > 0 and not v.get("failed")
                               and v.get("phase", "work") == "work" and v.get("measure", "reps") == "reps")
                    v["volume"],v["e1rm"] = training_stats(v["weight"],v["completedSets"],v["reps"],working)
                    if v.get("perSide"):
                        v["volume"] *= 2
                    if v.get("weightUnknown") or v.get("side") or v.get("failedReps") or catalog[v["exerciseId"]]["kind"] != "力量":
                        v["e1rm"] = None
                out.append(v)
        if kind=="workouts":
            workout_sets.annotate_steps(db,uid,out)
        return out

    @staticmethod
    def read_profile(db,uid):
        profile={**DEFAULT_PROFILE,**json.loads(db.execute("SELECT data FROM user_profiles WHERE user_id=?",(uid,)).fetchone()[0])}
        current=diary_targets.mode_on(db,uid,date.today().isoformat())
        if current:
            profile["nutritionMode"]=current
        else:
            profile.pop("nutritionMode",None)
        return profile

    def state(self,db,uid,selected):
        from .coach import evaluate
        profile=self.read_profile(db,uid)
        meals,workouts,metrics=[self.records(db,uid,k) for k in ("meals","workouts","metrics")]
        today_work=[w for w in workouts if w["date"]==selected]
        day_meals=[m for m in meals if m["date"]==selected]
        summary=nutrition_totals.summarize(day_meals)
        summary.update({k:v if v is not None else 0 for k,v in summary["known"].items()})
        summary["fiber"]=round(sum(m["totals"]["fiber"] for m in day_meals),2)
        summary["missingMacros"]=[k for k in next_meal.MACROS if day_meals and not summary["completeByNutrient"][k]]
        summary["nutritionIncomplete"]=bool(summary["unknownMeals"])
        start=(date.fromisoformat(selected)-timedelta(days=29)).isoformat()
        weights=[m["weight"] for m in metrics if start<=m["date"]<=selected and m["weight"] is not None]
        from .workout_summary import load_totals
        summary.update(done=sum(w["done"] for w in today_work),total=len(today_work),
                       **load_totals(today_work),
                       weightChange=round(weights[-1]-weights[0],2) if len(weights)>1 else None)
        daily_targets,mode,reason=next_meal.planning_targets(db,uid,selected)
        return dict(dailyTargets=daily_targets,nutritionMode=mode,nutritionReason=reason,mode="demo" if uid==1 else "personal",today=date.today().isoformat(),selectedDate=selected,
                    pendingReviews=diary_reviews.pending_counts(db,uid,selected) if uid!=1 else None,
                    profile=profile,mealPatterns=[{"id":v["id"],"title":v["title"]} for v in diet_patterns.library()["patterns"]
                                                  if v["recommendation_mode"]=="meal_filter"],foods=FOODS,dishReferences=list(DISH_REFERENCES.values()),exercises=self.exercises(db,uid),meals=meals,workouts=workouts,metrics=metrics,
                    completedMealDays=[r[0] for r in db.execute("SELECT date FROM meal_days WHERE user_id=? ORDER BY date",(uid,))],
                    goalOptions=GOALS,targetHistory=journal.history(db,uid),energyDay=journal.energy_days(db,uid,meals,selected,1)[0],
                    plannedMeals=meal_plans.display(db,uid,meals),
                    liftTests=[{k:r[k] for k in ("date","metric","value")} for r in performance.records(db,uid,date.today().isoformat())
                               if r["metric"] in ("squat-max","bench-max","deadlift-max")],
                    mealPhotos=mealmedia.list_images(db,uid),mealPhotoConsent=mealmedia.consent(db,uid),
                    summary=summary,coach=evaluate(profile,summary,metrics,today_work,selected),
                    ai={"configured":False,"photo":False,"message":"未连接外部模型，当前使用本地规则。"})

    def single_workout(self,db,uid,method,rec,data,*,versioned):
        """HTTP single-row editor. Internal set and sync writers have their own guards."""
        fields = {"date","exerciseId","pain","done","completedSets","phase","measure","weightUnknown",
                  "durationSeconds","distanceMeters","failed","failedReps","side","perSide","notes","setRole","targets",
                  "videoTiming","technique",*TRAIN_NUMS}
        if data.keys()-fields or (method=="DELETE" and data) or (method!="DELETE" and not data):
            raise ValueError("请核对单条训练的内容。")
        if "videoTiming" in data:
            timing=data["videoTiming"]
            if (method!="POST" or not isinstance(timing,dict) or set(timing)!={"source","segments"}
                    or timing["source"]!="manual"):
                raise ValueError("请从动作视频分析入口核对后保存。")
        old={}
        if rec is not None:
            row=db.execute("SELECT data FROM workouts WHERE user_id=? AND id=?",(uid,rec)).fetchone()
            if not row:
                raise Missing("未找到这条记录。")
            old=json.loads(row["data"])
            grouped=db.execute("SELECT 1 FROM workout_set_members WHERE workout_id=?",(rec,)).fetchone()
            linked=db.execute("""SELECT 1 FROM bench_feedback WHERE user_id=? AND workout_id=?
                UNION ALL SELECT 1 FROM diary_review_links WHERE user_id=? AND kind='work' AND row_id=?""",
                              (uid,rec,uid,rec)).fetchone()
            if workout_sets.pending_step(db, uid, rec) and (
                    method=="DELETE" or {"date","sets","completedSets","done","failed","exerciseId"} & data.keys()):
                raise workout_sets.StaleWorkout("有关联余组尚未同步，请先同步或从最后一组开始撤销。")
            if uid==2 and (method=="DELETE" or "sets" in data) and not old.get("completedSets"):
                open_count=0 if method=="DELETE" else number(data["sets"],"组数",1,100,True)
                if open_count<old["sets"]:
                    items=self.records(db,uid,"workouts",old["date"],old["date"])
                    if any(w["id"]==rec and w.get("minimumOpenSets",0)>open_count for w in items):
                        raise workout_sets.StaleWorkout("中间有缺组，请先核对原组号，保留后面已练的组。")
            progress=not (data.keys()-{"done","completedSets"})
            if not versioned and (not progress or grouped or linked or old.get("videoTiming")
                    or db.execute("SELECT 1 FROM diary_identity WHERE user_id=? AND kind='work' AND local_id=?",
                                  (uid,str(rec))).fetchone()
                    or not db.execute("""SELECT 1 FROM workout_legacy_forms JOIN workout_stamps USING(workout_id,version)
                                         WHERE user_id=? AND workout_id=?""",(uid,rec)).fetchone()):
                raise workout_sets.StaleWorkout("请刷新训练后重新核对这条记录。")
            if method=="PUT":
                if data.get("exerciseId",old["exerciseId"])!=old["exerciseId"]:
                    raise ValueError("请从训练组中更换动作。")
                if old.get("videoTiming") or (grouped or linked) and not progress:
                    raise workout_sets.StaleWorkout("请打开对应训练组或动作分析进行修改。")
        if "completedSets" in data and "done" in data:
            total=number(data.get("sets",old.get("sets",1)),"组数",1,100,True)
            if data["done"] is not (number(data["completedSets"],"已完成组数",0,total,True)==total):
                raise ValueError("完成状态和实做组数不一致，请重新核对。")
        result=self.write(db,uid,"workouts",method,rec,data)
        if method!="DELETE":
            rid=result["id"]
            if versioned:
                db.execute("UPDATE workout_legacy_forms SET version=NULL WHERE user_id=? AND workout_id=?",(uid,rid))
            elif not db.execute("SELECT 1 FROM edits WHERE user_id=? AND kind='workouts' AND object_id=? AND action='delete'",
                                (uid,rid)).fetchone():
                db.execute("""INSERT INTO workout_legacy_forms SELECT ?,workout_id,version
                    FROM workout_stamps WHERE workout_id=? ON CONFLICT(user_id,workout_id)
                    DO UPDATE SET version=excluded.version WHERE workout_legacy_forms.version IS NOT NULL""",(uid,rid))
        return result

    def write(self,db,uid,kind,method,rec,data,*,_restore_meal=False):
        if kind=="meals" and ("requestId" in data or "revision" in data):
            return meal_changes.change(self,db,uid,method,rec,data)
        def mark(rid,action):
            # Track changed fields only. User data is removed on deletion.
            db.execute("INSERT INTO edits(user_id,kind,object_id,action,recorded_at,fields) VALUES(?,?,?,?,?,?)",
                       (uid,kind,rid,action,datetime.now().astimezone().isoformat(),pack(sorted(data.keys()))))
        if kind=="profile":
            data=dict(data)
            previous=self.read_profile(db,uid)
            today=date.today().isoformat()
            # An older client posts the whole template. A dated editor displays
            # only known goals, which can differ from the old profile after midnight.
            confirm_fixed=data.get("nutritionMode")=="固定" and previous.get("nutritionMode")!="固定"
            dated="fixedTargetDate" in data
            if dated:
                fields = {"energyTarget":"kcal", **{k+"Target":k for k in next_meal.MACROS}}
                supplied = fields.keys() & data.keys()
                if (data.pop("fixedTargetDate")!=today or not supplied
                        or (data.get("nutritionMode") or previous.get("nutritionMode"))=="自动"
                        or any(type(data[k]) not in (int,float) for k in supplied)):
                    raise ValueError("请重新核对今天的固定营养目标。")
                current,evidence=next_meal.dated_targets(db,uid,today,with_evidence=True)
                # Switching back from automatic mode should not move existing
                # goal dates. Only a deliberate adoption can confirm references.
                for field in supplied:
                    key=fields[field]
                    source=(evidence[key] or {}).get("source")
                    if data[field]==current[key] and not (confirm_fixed and source in {"初始参考","升级时的目标"}):
                        data.pop(field)
            # Saving an unrelated field must not turn suggested macros into explicit goals.
            elif not confirm_fixed:
                for field in next_meal.TARGET_FIELDS:
                    if field in data and type(data[field]) in (int,float) and data[field]==previous[field]:
                        data.pop(field)
            p = profile_update(previous,data)
            diary_targets.track_edit(db,uid,today,previous,p)
            if data.get("nutritionMode")=="自动" and previous.get("nutritionMode")!="自动":
                # A legacy undated profile is usable from the explicit opt-in date only.
                for field,key in diary_targets.FIELDS.items():
                    if p[key] not in (None,"未填写") and not db.execute(
                        "SELECT 1 FROM diary_personal_fields WHERE user_id=? AND field=?",(uid,field)).fetchone():
                        diary_targets.remember(db,uid,today,field,p[key])
            if "nutritionMode" in data and data["nutritionMode"]!=previous.get("nutritionMode"):
                diary_targets.set_mode(db,uid,today,data["nutritionMode"] or None)
            if "energyTarget" in data and (dated or confirm_fixed or p["energyTarget"]!=previous["energyTarget"]):
                journal.write_target(db,uid,today,p["energyTarget"],"手动设置")
            changed_macros = {k.removesuffix("Target"):p[k] for k in next_meal.TARGET_FIELDS
                              if k in data and (dated or confirm_fixed or p[k] != previous[k])}
            if changed_macros:
                since = diary_targets.first_exchange(db,uid)
                if since and since <= today and len(changed_macros) < len(next_meal.MACROS):
                    # A local edit to one exchanged goal must not confirm the
                    # untouched template values. The legacy edit log otherwise
                    # makes today's first-run row look explicitly confirmed.
                    initial = db.execute("SELECT * FROM meal_macro_targets WHERE user_id=? AND date=?",
                                         (uid,today)).fetchone()
                    if initial and not next_meal.explicit_macros(db,uid,initial):
                        db.execute("DELETE FROM meal_macro_targets WHERE user_id=? AND date=?", (uid,today))
                    diary_records.apply_targets(self,db,uid,today,changed_macros)
                else:
                    next_meal.write_targets(db,uid,today,p)
            db.execute("UPDATE user_profiles SET data=? WHERE user_id=?",(pack(p),uid))
            mark(uid,"update")
            return {"ok":True}
        table={"meals":"meals","workouts":"workouts","metrics":"body_metrics"}[kind]
        old=None
        if rec is not None:
            old=db.execute(f"SELECT * FROM {table} WHERE user_id=? AND id=?",(uid,rec)).fetchone()
            if old is None:
                raise Missing("未找到这条记录。")
            if method=="DELETE":
                if kind=="meals":
                    db.execute("DELETE FROM meal_days WHERE user_id=? AND date=?",(uid,old["date"]))
                db.execute(f"DELETE FROM {table} WHERE user_id=? AND id=?",(uid,rec))
                mark(rec,"delete")
                return {"ok":True,"id":rec}
        if kind=="meals":
            d,name,dishes=clean_meal(data)
            if d>date.today().isoformat():
                raise ValueError("实际用餐不能选未来日期，可先加入用餐计划。")
            if (("labelSource" in data) != ("labelValues" in data)
                    or "labelValues" in data and not isinstance(data["labelValues"],dict)):
                raise ValueError("请同时填写营养数值和来源。")
            label_values=data.get("labelValues")
            if old and not _restore_meal:
                meal_changes.protect_source(db,rec,dishes,data.get("labelSource") if label_values is not None else None)
            if label_values is not None:
                if len(dishes)!=1 or not dishes[0][0] or dishes[0][1] or dishes[0][3] or dishes[0][5]:
                    raise ValueError("同一餐请选择营养标签或食材明细。")
                diary_records.checked_meal({"slot":"其他","dishes":data["dishes"],
                                            "nutrients":label_values,"source":data.get("labelSource")},d)
            db.execute("DELETE FROM meal_days WHERE user_id=? AND date IN (?,?)",(uid,d,old["date"] if old else d))
            if old:
                db.execute("UPDATE meals SET date=?,name=? WHERE id=?",(d,name,rec))
                db.execute("DELETE FROM diary_meal_labels WHERE meal_id=?",(rec,))
                db.execute("DELETE FROM meal_items WHERE meal_id=?",(rec,))
                db.execute("DELETE FROM meal_dishes WHERE meal_id=?",(rec,))
            else:
                rec=db.execute("INSERT INTO meals(user_id,date,name) VALUES(?,?,?)",(uid,d,name)).lastrowid
            for pos,(dish,items,portion,ingredients,source,batch) in enumerate(dishes):
                dish_id = None
                if dish:
                    stored_ingredients = pack(ingredients) if ingredients is not None else None
                    dish_id = db.execute(
                        "INSERT INTO meal_dishes(meal_id,name,portion_grams,ingredients_json,amount_source,batch_json,weight_basis) VALUES(?,?,?,?,?,?,?)",
                        (rec,dish,portion,stored_ingredients,source,pack(batch) if batch else None,
                         data["dishes"][pos].get("weightBasis")),
                    ).lastrowid
                db.executemany("INSERT INTO meal_items(meal_id,food_id,grams,dish_id) VALUES(?,?,?,?)",[(rec,i,g,dish_id) for i,g in items])
            if label_values is not None:
                db.execute("INSERT INTO diary_meal_labels VALUES(?,?,?)",(rec,pack(label_values),data["labelSource"]))
            if old:
                meal_plans.recheck_link(db,uid,rec)
        else:
            if kind=="metrics" and not old:
                d=day(data.get("date",date.today().isoformat()))
                old=db.execute("SELECT * FROM body_metrics WHERE user_id=? AND date=?",(uid,d)).fetchone()
                if old:
                    rec=old["id"]
            previous=json.loads(old["data"]) if old else {}
            v = (prepare_metric(data, previous) if kind=="metrics" else
                 prepare_workout(data, previous, catalog=self.exercise_map(db,uid)))
            if kind=="workouts" and v["date"]>date.today().isoformat() and (v["completedSets"] or v.get("failed")):
                raise ValueError("实做和失败尝试不能记在未来，请先保存训练计划。")
            if kind=="workouts" and old and not can_move_workout(db,uid,old["date"],v["date"],rec):
                raise workout_sets.StaleWorkout("训练已关联日记或正在同步，暂不能跨日移动。")
            if old and kind == 'metrics':
                # A form editing another field must preserve device precision and attribution.
                for key in METRIC_NUMS:
                    if previous.get(key) is not None and (key not in data or previous[key] == data[key]):
                        v[key]=previous[key]
                for key in device_data.UNITS:
                    if previous.get(key) != v.get(key) or old['date'] != v['date']:
                        db.execute('DELETE FROM device_readings WHERE user_id=? AND metric_id=? AND field=?',
                                   (uid,rec,key))
            try:
                if old:
                    db.execute(f"UPDATE {table} SET date=?,data=? WHERE id=?",(v["date"],pack(v),rec))
                    if kind=="workouts" and (v["date"]!=old["date"] or v["exerciseId"]!=previous["exerciseId"]
                                              or v["sets"]!=1):
                        db.execute("DELETE FROM workout_set_members WHERE workout_id=?",(rec,))
                else:
                    rec=db.execute(f"INSERT INTO {table}(user_id,date,data) VALUES(?,?,?)",(uid,v["date"],pack(v))).lastrowid
            except sqlite3.IntegrityError:
                raise ValueError("当天已有身体记录，请修改已有记录。") from None
        mark(rec,"update" if old else "create")
        return {"ok":True,"id":rec}
