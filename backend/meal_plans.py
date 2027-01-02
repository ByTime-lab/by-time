"""Planned meals are separate from consumption. One current plan per date and slot."""
from datetime import date
import json
import re

from . import daily_tasks, diary_guard
from .formulas import meal_totals, number

SCHEMA = """
CREATE TABLE IF NOT EXISTS planned_meals(
    user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL, slot TEXT NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY(user_id,date,slot)
);
-- Local identity and receipts deliberately stay out of planned_meals.data.
-- The diary exchanges only the plan, never a local row or request identifier.
CREATE TABLE IF NOT EXISTS meal_plan_links(
    user_id INTEGER NOT NULL, date TEXT NOT NULL, slot TEXT NOT NULL,
    identity TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))),
    meal_id INTEGER UNIQUE REFERENCES meals(id) ON DELETE SET NULL, receipt TEXT,
    PRIMARY KEY(user_id,date,slot),
    FOREIGN KEY(user_id,date,slot) REFERENCES planned_meals(user_id,date,slot) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS meal_plan_requests(
    user_id INTEGER NOT NULL REFERENCES users(id), request_hash TEXT NOT NULL,
    operation_hash TEXT NOT NULL, identity TEXT NOT NULL,
    PRIMARY KEY(user_id,request_hash)
);
-- Short-lived guard for a newly created serving, never for linking existing food.
-- No meal, grant, notification content or remote references are kept here.
CREATE TABLE IF NOT EXISTS meal_plan_undo(
    meal_id INTEGER PRIMARY KEY REFERENCES meals(id) ON DELETE CASCADE,
    created INTEGER NOT NULL, scope TEXT NOT NULL, was_complete INTEGER NOT NULL,
    snoozed INTEGER NOT NULL, silenced INTEGER NOT NULL
);
INSERT OR IGNORE INTO meal_plan_links(user_id,date,slot)
    SELECT user_id,date,slot FROM planned_meals;
CREATE TRIGGER IF NOT EXISTS meal_plan_insert AFTER INSERT ON planned_meals
BEGIN
    INSERT INTO meal_plan_links(user_id,date,slot) VALUES(NEW.user_id,NEW.date,NEW.slot);
END;
"""

# Keep the anchor identity through edits and deletes. Undo may recreate a meal
# under a different integer id. Updates rebuilding only ingredients do not unlink.
for _event, _when in (("DELETE", "1"), ("UPDATE OF date,name,user_id",
                     "OLD.date<>NEW.date OR OLD.name<>NEW.name OR OLD.user_id<>NEW.user_id")):
    SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS meal_plan_unlink_{_event.split()[0]}
BEFORE {_event} ON meals WHEN ({_when}) AND EXISTS (
    SELECT 1 FROM meal_plan_links WHERE user_id=OLD.user_id AND meal_id=OLD.id)
BEGIN
    UPDATE planned_meals SET data=json_set(data,'$.status','planned')
        WHERE user_id=OLD.user_id AND date=OLD.date AND slot=(
            SELECT slot FROM meal_plan_links WHERE user_id=OLD.user_id AND meal_id=OLD.id)
        AND json_extract(data,'$.status')='done';
    UPDATE meal_plan_links SET meal_id=NULL,receipt=NULL WHERE user_id=OLD.user_id AND meal_id=OLD.id;
END;
"""
SLOTS = {"breakfast":"早餐","lunch":"午餐","dinner":"晚餐","snack":"加餐","other":"其他"}
_ALIASES = {"早饭":"breakfast","午饭":"lunch","中餐":"lunch","晚饭":"dinner","夜宵":"snack"}
_ALIASES.update({name:key for key,name in SLOTS.items()})


def canonical_slot(name, fallback="其他"):
    """Compare common aliases without changing the user's original display name."""
    return SLOTS.get(_ALIASES.get(name.strip()),fallback)



_REQUEST = re.compile(r"[0-9a-f]{32,64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
_STALE = "这餐已有变化，请刷新后再核对。"
_REFRESH = "日程或餐食已更新。"


def validate(key, value):
    from .store import FOOD_MAP
    if key not in SLOTS or not isinstance(value,dict) or value.keys()-{"items","status","start","end"}:
        raise ValueError("请核对餐次和计划内容。")
    items=value.get("items")
    if not isinstance(items,list) or not 1<=len(items)<=30 or value.get("status") not in ("planned","done","skipped"):
        raise ValueError("每餐计划请填写 1 至 30 项食物，确认安排状态。")
    for item in items:
        if (not isinstance(item,dict) or set(item)!={"foodId","grams"} or type(item["foodId"]) is not int
                or item["foodId"] not in FOOD_MAP or type(item["grams"]) not in (int,float)
                or number(item["grams"],"计划份量",.1,10000)!=item["grams"]):
            raise ValueError("请核对食物编号和计划克数。")
    if "start" in value:
        daily_tasks.minutes(value["start"])
    if "end" in value and ("start" not in value or daily_tasks.minutes(value["end"])<=daily_tasks.minutes(value["start"])):
        raise ValueError("用餐计划的结束时间应晚于开始时间。")


def set_plan(db,uid,day,key,value):
    if key not in SLOTS:
        raise ValueError("餐次无效。")
    if value is None:
        db.execute("DELETE FROM planned_meals WHERE user_id=? AND date=? AND slot=?",(uid,day,key))
        return
    validate(key,value)
    if day>date.today().isoformat() and value["status"]=="done":
        raise ValueError("未来的餐食不能提前记为已吃。")
    previous = db.execute("SELECT data FROM planned_meals WHERE user_id=? AND date=? AND slot=?",
                          (uid,day,key)).fetchone()
    if previous and json.loads(previous[0]) == value:
        return
    db.execute("INSERT INTO planned_meals VALUES(?,?,?,?) ON CONFLICT(user_id,date,slot) "
               "DO UPDATE SET data=excluded.data",(uid,day,key,json.dumps(value,sort_keys=True)))
    if previous:
        db.execute("""UPDATE meal_plan_links SET identity=lower(hex(randomblob(16))),meal_id=NULL,receipt=NULL
                      WHERE user_id=? AND date=? AND slot=?""", (uid,day,key))


def undo_anchor(db, uid, meal_id):
    row = db.execute("SELECT date,slot,identity FROM meal_plan_links WHERE user_id=? AND meal_id=?",
                     (uid,meal_id)).fetchone()
    return dict(zip(("date","key","identity"), row)) if row else None


def restore_anchor(db, uid, anchor, meal_id):
    """Called only after authenticating the undo receipt and day revisions."""
    if anchor is None:
        return
    if not isinstance(anchor,dict) or set(anchor)!={"date","key","identity"} or type(meal_id) is not int:
        raise ValueError("用餐计划已更改，请重新核对。")
    day,key,identity = anchor["date"],anchor["key"],anchor["identity"]
    row = db.execute("""SELECT l.meal_id,json_extract(p.data,'$.status')
        FROM meal_plan_links l JOIN planned_meals p USING(user_id,date,slot)
        JOIN meals m ON m.user_id=l.user_id AND m.date=l.date
        WHERE l.user_id=? AND l.date=? AND l.slot=? AND l.identity=? AND m.id=?""",
        (uid,day,key,identity,meal_id)).fetchone()
    if row and row[0] == meal_id and row[1] == "done":
        return
    if not row or row[0] is not None or row[1] != "planned" or undo_anchor(db,uid,meal_id):
        raise ValueError("用餐计划已更改，请重新核对。")
    # A prior explicit photo association stays private after undo, even when
    # SQLite had to allocate a different meal id.
    photo = db.execute("SELECT 1 FROM meal_dishes WHERE meal_id=? AND amount_source='photo'",
                       (meal_id,)).fetchone()
    _complete(db,uid,day,key,meal_id,"photo" if photo else None)


def _meal_revision(db,uid,meal_id):
    row=db.execute("""SELECT revision FROM meal_revisions JOIN meals ON meal_id=id
                      WHERE user_id=? AND meal_id=?""",(uid,meal_id)).fetchone()
    if not row:
        raise ValueError(_STALE)
    return row[0]


def _complete(db,uid,day,key,meal_id,receipt):
    revision=None
    if receipt:
        revision=_meal_revision(db,uid,meal_id)
        receipt+=":"+revision
    db.execute("""UPDATE planned_meals SET data=json_set(data,'$.status','done')
                  WHERE user_id=? AND date=? AND slot=?""", (uid,day,key))
    db.execute("""UPDATE meal_plan_links SET meal_id=?,receipt=?
                  WHERE user_id=? AND date=? AND slot=?""", (meal_id,receipt,uid,day,key))
    return revision


def display_times(db, uid, first, last):
    """Only explicit schedule changes, scoped to outstanding meals on that date.

    The menu and slot can have separate sync permissions. Never copy a changed
    schedule into menu data, a completed serving, or its shared budget.
    """
    by_day = {}
    for day,key,clock in db.execute("""SELECT p.date,p.slot,d.clock FROM planned_meals p
            JOIN meal_plan_links USING(user_id,date,slot)
            JOIN daily_tasks d ON d.user_id=p.user_id AND d.date=p.date AND d.task=p.slot
            WHERE p.user_id=? AND p.date BETWEEN ? AND ? AND d.clock IS NOT NULL
            AND meal_id IS NULL AND json_extract(p.data,'$.status')='planned'""",(uid,first,last)):
        if key in daily_tasks.MEALS:
            by_day.setdefault(day,{})[key] = clock
    return by_day


def _open_plan(db, uid, day, key):
    return db.execute("""SELECT identity,data FROM planned_meals
        JOIN meal_plan_links USING(user_id,date,slot) WHERE user_id=? AND date=? AND slot=?
        AND meal_id IS NULL AND json_extract(data,'$.status')='planned'""", (uid,day,key)).fetchone()


def photo_candidate(db, uid, day, name):
    """A slot is unique locally. The token binds the exact plan and day."""
    key = _ALIASES.get(name)
    row = _open_plan(db,uid,day,key)
    if row:
        start = display_times(db,uid,day,day).get(day,{}).get(key) or json.loads(row[1]).get("start")
        return dict(key=key, name=SLOTS[key], start=start,
                    token=_token(db,uid,day,key,row[0]))


def manual_candidate(db, uid, day, name, prepared, before, complete):
    """Offer completion only for one unambiguous slot and a directly matched food."""
    from .store import FOOD_MAP
    from .diary_sync import digest
    key = _ALIASES.get(name)
    if (key in (None,"other") or day > date.today().isoformat()
            or any(source=="photo" for _,_,_,_,source,_ in prepared)):
        return None
    row = _open_plan(db,uid,day,key)
    if not row:
        return None
    plan = json.loads(row[1])
    task = db.execute("SELECT clock,status FROM daily_tasks WHERE user_id=? AND date=? AND task=?",
                      (uid,day,key)).fetchone()
    ids = list(dict.fromkeys(item["foodId"] for item in plan["items"]))
    info = dict(key=key, name=SLOTS[key], start=(task and task[0]) or plan.get("start"),
                foods=[FOOD_MAP[fid]["name"] for fid in ids], kcal=meal_totals(plan["items"],FOOD_MAP)["kcal"])
    # A shared title, a seasoning in a mixed recipe or a second meal in the
    # same slot does not tell us which meal the user intended to finish.
    if (complete and not (task and task[1] in ("done","skipped"))
            and not any(_ALIASES.get(m["name"].strip()) in (None,"other",key) for m in before)
            and any(len(items)==1 and items[0][0] in ids for _,items,_,_,_,_ in prepared)):
        info["token"] = digest(["manual-serving",_token(db,uid,day,key,row[0]),name,prepared])
    return info


def bind_photo(db, uid, day, plan, meal_id):
    """Called within the verified write. The meal insert itself changes the day token."""
    if not plan:
        return
    key = plan["key"]
    row = db.execute("""SELECT m.name FROM meals m JOIN meal_plan_links l
        ON l.user_id=m.user_id AND l.date=m.date JOIN planned_meals p
        ON p.user_id=l.user_id AND p.date=l.date AND p.slot=l.slot
        WHERE m.user_id=? AND m.date=? AND m.id=? AND l.slot=? AND l.meal_id IS NULL
        AND json_extract(p.data,'$.status')='planned'""", (uid,day,meal_id,key)).fetchone()
    if not db.in_transaction or not row or canonical_slot(row[0])!=SLOTS[key]:
        raise ValueError(_STALE)
    return _complete(db,uid,day,key,meal_id,"photo")


def entries(db,uid,first,last):
    for day,key,data in db.execute("SELECT date,slot,data FROM planned_meals WHERE user_id=? "
                                   "AND date BETWEEN ? AND ? ORDER BY date,slot",(uid,first,last)):
        yield day,key,json.loads(data)


def _foods(plan):
    from .store import FOOD_MAP, dish_name_key
    ids = {item["foodId"] for item in plan["items"]}
    names = {dish_name_key(name) for fid in ids for name in
             (FOOD_MAP[fid]["name"], *FOOD_MAP[fid].get("aliases", []))}
    return ids,names


def _matches(foods, meal):
    """Find potential duplicates by dish or item, never assume amounts prove identity."""
    from .store import dish_name_key
    ids,names = foods
    for dish in meal.get("dishes",[]):
        if (dish.get("referenceDishId") in ids or dish_name_key(dish["name"]) in names
                or len(dish.get("items",[]))==1 and dish["items"][0]["foodId"] in ids):
            return True
    return not meal.get("dishes") and any(item["foodId"] in ids for item in meal.get("items", []))


def _matching(meals, key, plan):
    foods = _foods(plan)
    matches,blocked = [],[]
    for meal in meals:
        if _ALIASES.get(meal["name"].strip(),"other")!=key or not _matches(foods,meal):
            continue
        matches.append(meal["id"])
        # A plan's done status is part of normal diary sync. Linking a private
        # analysis here would disclose that the user ate the food in that plan.
        if meal.get("labelSource")=="照片估算" or any(
                d.get("amountSource")=="photo" for d in meal.get("dishes",[])):
            blocked.append(meal["id"])
    return matches,blocked


def _keeps_link(key, plan, receipt, meal):
    if (receipt or "").startswith("photo:"):
        # Correcting an explicitly linked photo serving does not depend on its ingredients.
        return True
    matches, blocked = _matching([meal], key, plan)
    return bool(matches) and not blocked


def preview_reopen(db, uid, day, edited):
    """Mirror the name/date triggers and the ingredient check, without a trial write."""
    previous = db.execute("""SELECT m.name,l.slot,p.data,l.receipt
        FROM meal_plan_links l JOIN planned_meals p USING(user_id,date,slot)
        JOIN meals m ON m.id=l.meal_id AND m.user_id=l.user_id AND m.date=l.date
        WHERE l.user_id=? AND l.date=? AND l.meal_id=? AND json_extract(p.data,'$.status')='done'""",
        (uid, day, edited["id"])).fetchone()
    if previous:
        original, key, raw, receipt = previous
        plan = json.loads(raw)
        if edited["date"] != day or edited["name"] != original or not _keeps_link(key, plan, receipt, edited):
            return key, plan


def recheck_link(db,uid,meal_id):
    """Keep portion corrections linked, detach substitutions and private results."""
    from .store import Store
    row=db.execute("""SELECT date,slot,data,receipt FROM meal_plan_links JOIN planned_meals
                      USING(user_id,date,slot) WHERE user_id=? AND meal_id=?""",(uid,meal_id)).fetchone()
    if not row:
        return
    day,key,raw,receipt=row
    meal = next((m for m in Store.records(db,uid,"meals",day,day) if m["id"]==meal_id), None)
    if meal and _keeps_link(key, json.loads(raw), receipt, meal):
        return
    db.execute("""UPDATE planned_meals SET data=json_set(data,'$.status','planned')
                  WHERE user_id=? AND date=? AND slot=?""", (uid,day,key))
    db.execute("UPDATE meal_plan_links SET meal_id=NULL, receipt=NULL WHERE user_id=? AND meal_id=?",
               (uid,meal_id))


def flag_overlaps(day, fresh):
    """Ask before merging independently identified servings, even of equal weight.

    Only join across devices. Two portions on one side stay independent unless
    the other side has a matching dish. Shared recipe ingredients (e.g. oil)
    on their own are insufficient evidence of a duplicate.
    """
    from .store import FOOD_MAP, dish_name_key
    from .diary_sync import digest
    candidates = [p for p in fresh if p["kind"]=="meal" and p["action"] in ("pull","push")
                  and "group" not in p and not p.get("held")]
    if len(candidates)<2:
        return
    buckets = {}
    for index,p in enumerate(candidates):
        v = p["local"] or p["cloud"]
        slot = _ALIASES.get(v.get("mealName",v["slot"]).strip(),"other")
        names = set()
        for dish in v["dishes"]:
            names.add(dish_name_key(dish["name"]))
            fid = dish.get("referenceDishId")
            if not fid and len(dish.get("items",[]))==1:
                fid = dish["items"][0]["foodId"]
            if fid in FOOD_MAP:
                names.add(dish_name_key(FOOD_MAP[fid]["name"]))
        for name in names:
            buckets.setdefault((slot,name),[]).append(index)
    # A single meal may cover multiple dishes, but needs just one decision.
    parents = list(range(len(candidates)))
    def root(n):
        while n != parents[n]:
            parents[n] = parents[parents[n]]
            n = parents[n]
        return n
    for indices in buckets.values():
        if len({candidates[i]["action"] for i in indices}) < 2:
            continue
        head = root(indices[0])
        for i in indices[1:]:
            parents[root(i)] = head
    groups = {}
    for i,p in enumerate(candidates):
        groups.setdefault(root(i), []).append(p)
    for group in groups.values():
        if len(group)>1:
            key=day+"/meal/"+digest(sorted((p["action"],p["id"],p["remoteId"]) for p in group))
            for p in group:
                p["group"]=key


def slot_revision(db,uid,day,key):
    """A moved task, even moved back again, needs a new confirmation."""
    row = db.execute("SELECT revision FROM daily_task_revisions WHERE user_id=? AND date=? AND task=?",
                     (uid,day,key)).fetchone()
    return row[0] if row else None


def _token(db,uid,day,key,identity,*,revision=None,slot_mark=None):
    from .diary_sync import digest
    from .meal_changes import day_revision
    if revision is None:
        revision = day_revision(db,uid,day)
        slot_mark = slot_revision(db,uid,day,key)
    return digest([uid,day,key,identity,revision,slot_mark])


def exclusions(plan, excluded):
    """Flag a saved menu against today's exclusions without changing or syncing the menu."""
    from .store import FOOD_MAP
    if not excluded:
        return []
    found = set()
    for item in plan["items"]:
        labels = FOOD_MAP[item["foodId"]]["allergen_info"]
        found.update(labels["contains"], labels["possible"])
    return [label for label in excluded if label in found]


def display(db,uid,meals=None):
    from .store import FOOD_MAP,Store
    from .meal_changes import day_revisions
    from .next_meal import preferences
    plans = db.execute("""SELECT p.date,p.slot,data,identity,t.revision FROM planned_meals p
                          JOIN meal_plan_links USING(user_id,date,slot)
                          LEFT JOIN daily_task_revisions t ON t.user_id=p.user_id AND t.date=p.date AND t.task=p.slot
                          WHERE p.user_id=?
                          AND meal_id IS NULL AND json_extract(data,'$.status')='planned'
                          ORDER BY p.date,p.slot""",(uid,)).fetchall()
    if not plans:
        return []
    revisions=day_revisions(db,uid,{row[0] for row in plans})
    excluded = preferences(db, uid)["allergens"]
    if meals is None:
        meals = Store.records(db,uid,"meals",plans[0][0],plans[-1][0])
    by_day = {}
    for meal in meals:
        by_day.setdefault(meal["date"],[]).append(meal)
    result=[]
    for day,key,raw,identity,slot_mark in plans:
        p=json.loads(raw)
        matches,blocked=_matching(by_day.get(day,[]),key,p)
        conflict = exclusions(p, excluded)
        result.append({"date":day,"key":key,"name":SLOTS[key],"start":p.get("start"),
                       **({"planExclusions":conflict} if conflict else {}),
                       "token":_token(db,uid,day,key,identity,revision=revisions[day],slot_mark=slot_mark),
                       "matchedMealIds":matches,"blockedMealIds":blocked,
                       "items":[{**v,"name":FOOD_MAP[v["foodId"]]["name"]} for v in p["items"]],
                       "totals":meal_totals(p["items"],FOOD_MAP)})
    return sorted(result, key=lambda p:(p["date"], p["start"] or daily_tasks.SLOTS.get(p["key"], ("", "24:00"))[1],
                                        list(SLOTS).index(p["key"])))


def _portions(key, plan, data):
    items=data.get("items",plan["items"])
    # Source is a property of an actual serving. It never belongs to the
    # accepted menu. Old clients omit it; a gram value alone is not evidence.
    if not isinstance(items,list) or len(items)!=len(plan["items"]):
        raise ValueError("请核对每项食物的实吃份量。")
    portions=[]
    for item in items:
        if not isinstance(item,dict) or ("amountSource" in item and item["amountSource"]!="estimate"):
            raise ValueError("请核对实吃份量的依据。")
        portions.append({k:v for k,v in item.items() if k!="amountSource"})
    validate(key,{**plan,"items":portions})
    if [v["foodId"] for v in items]!=[v["foodId"] for v in plan["items"]]:
        raise ValueError("菜品发生变化，请重新核对。")
    return items


def _serving(selected,key,items,extra,matches):
    """Preview and confirmation share the exact dish writer and overlap rules."""
    from .store import FOOD_MAP,DISH_REFERENCES
    if type(extra) is not bool:
        raise ValueError("请确认是否额外吃了一份。")
    if matches and not extra:
        raise ValueError("这餐已有相同食物，请关联已记餐食或确认额外吃了一份。")
    if not matches and extra:
        raise ValueError(_STALE)
    dishes=[]
    for item in items:
        fid=item["foodId"]
        dish=dict(name=FOOD_MAP[fid]["name"],portionGrams=item["grams"])
        if item.get("amountSource"):
            dish["amountSource"]=item["amountSource"]
        if fid in DISH_REFERENCES:
            dish["referenceDishId"]=fid
        else:
            dish["items"]=[dict(foodId=fid,grams=item["grams"])]
        dishes.append(dish)
    return dict(date=selected,name=SLOTS[key],dishes=dishes)


def _preview_id(db,uid,selected,key,token,meal,extra):
    from .diary_sync import digest
    from .meal_budget import version
    return digest(["plan-portion", token, meal, extra, version(db, uid, selected, key)])


def preview(store,db,uid,data):
    """Only the plan seen by this user can release a reservation in this projection."""
    from . import meal_preview, next_meal
    from .meal_changes import StaleMeal
    from .store import day
    if not isinstance(data,dict) or data.keys()-{"date","key","token","items","extra"}:
        raise ValueError("请只核对计划和实吃份量。")
    selected,key=day(data.get("date")),data.get("key")
    if not isinstance(key,str) or key not in SLOTS or selected>date.today().isoformat():
        raise ValueError("请核对实吃日期和餐次。")
    row=_open_plan(db,uid,selected,key)
    if not row or data.get("token")!=_token(db,uid,selected,key,row[0]):
        raise StaleMeal(_REFRESH)
    plan=json.loads(row[1])
    extra=data.get("extra",False)
    matches,_=_matching(store.records(db,uid,"meals",selected,selected),key,plan)
    meal=_serving(selected,key,_portions(key,plan,data),extra,matches)
    totals=meal_preview.for_day(store,db,uid,meal,completing=key)
    labels=exclusions(plan, next_meal.preferences(db,uid)["allergens"])
    return dict(totals=totals["totals"],dayPreview=totals["dayPreview"],planExclusions=labels,
                previewId=_preview_id(db,uid,selected,key,data["token"],meal,extra))


def change(store,db,uid,data):
    from .meal_changes import StaleMeal
    from .store import day
    from .diary_sync import digest
    if not isinstance(data,dict) or data.get("confirm") is not True:
        raise ValueError("请核对日期、餐次和份量后确认。")
    selected=day(data.get("date"))
    key=data.get("key")
    if not isinstance(key,str) or key not in SLOTS:
        raise ValueError("请选择餐次。")
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    previous=db.execute("""SELECT data,identity,meal_id,receipt FROM planned_meals
                        JOIN meal_plan_links USING(user_id,date,slot) WHERE user_id=? AND date=? AND slot=?""",
                        (uid,selected,key)).fetchone()
    plan=json.loads(previous[0]) if previous else None
    action=data.get("action")
    base = {"date","key","action","confirm"}
    stamp=diary_guard.stamp(db,uid)
    if action in ("add","replace"):
        from . import meal_budget
        replacing = action == "replace"
        version_field = "token" if replacing else "budgetVersion"
        if data.keys()-base-{"items","requestId","journalVersion",version_field}:
            raise ValueError("请核对用餐计划。")
        if replacing and ("requestId" not in data or version_field not in data):
            raise ValueError(_STALE)
        if not diary_guard.current(db,uid,data) or stamp and "requestId" not in data:
            raise ValueError(_STALE)
        new={"items":data.get("items"),"status":"planned"}
        validate(key,new)
        if version_field in data and (not isinstance(data[version_field], str)
                or not re.fullmatch(r"[a-f0-9]{64}", data[version_field])):
            raise ValueError(_STALE)
        if "requestId" in data:
            request=data["requestId"]
            if not isinstance(request,str) or not _REQUEST.fullmatch(request):
                raise ValueError("请重新打开用餐计划。")
            request_hash=digest([uid,request.lower()])
            signature = [selected,key,new,stamp] if stamp else [selected,key,new]
            if version_field in data:
                signature.extend([action, data[version_field]])
            operation_hash=digest(signature)
            old=db.execute("""SELECT operation_hash,identity FROM meal_plan_requests
                              WHERE user_id=? AND request_hash=?""",(uid,request_hash)).fetchone()
            if old:
                if old[0]!=operation_hash or not previous or previous[1]!=old[1]:
                    raise ValueError(_STALE)
                if plan["status"]!="planned" or previous[2] is not None:
                    return {"ok":True,"replayed":True,"changed":True}
                return {"ok":True,"replayed":True,
                        **({"planToken":_token(db,uid,selected,key,old[1])} if version_field in data else {})}
        if version_field in data:
            if (data[version_field] != meal_budget.version(db,uid,selected,key,replace=replacing)
                    or db.execute("SELECT 1 FROM meal_days WHERE user_id=? AND date=?", (uid,selected)).fetchone()):
                raise ValueError("用餐记录、目标或计划已变化，请刷新后重新核对。")
        if replacing:
            if not plan or plan["status"]!="planned" or previous[2] is not None:
                raise ValueError(_STALE)
            # A meal swap changes food only. Keep any agreed time window and reminders.
            new.update({k:plan[k] for k in ("start","end") if k in plan})
        elif plan and plan["status"]=="planned":
            raise ValueError("这餐已有计划。可在饮食页核对或取消后再安排。")
        elif version_field in data and plan and plan["status"]=="done":
            raise ValueError("这餐计划已完成。若还要安排，请选择其他餐次。")
        set_plan(db,uid,selected,key,new)
        if "requestId" in data:
            db.execute("""INSERT INTO meal_plan_requests SELECT user_id,?,?,identity FROM meal_plan_links
                          WHERE user_id=? AND date=? AND slot=?""", (request_hash,operation_hash,uid,selected,key))
        if version_field in data:
            # Same food and grams may refer to a different plan after a skip
            # and re-add. Reuse the open card's revision for the UI read-back.
            row = _open_plan(db, uid, selected, key)
            return {"ok":True,"planToken":_token(db,uid,selected,key,row[0])}
        return {"ok":True}
    token=data.get("token")
    allowed={"skip":{"items"},"eat":{"items","extra","previewId"},"link":{"mealId"}}
    if (not isinstance(action,str) or action not in allowed or
            data.keys()-base-{"token"}-allowed[action] or not isinstance(token,str)
            or not re.fullmatch(r"[a-f0-9]{64}",token)):
        raise ValueError(_STALE)
    # A changed menu might have different items. Report the version conflict
    # before comparing the old portions. Completed plans still need replay checks.
    if not plan or plan["status"]=="skipped":
        raise StaleMeal(_REFRESH)
    if plan["status"]=="done":
        if previous[2] is None or not previous[3]:
            raise StaleMeal(_REFRESH)
    elif token!=_token(db,uid,selected,key,previous[1]):
        raise StaleMeal(_REFRESH)
    if "extra" in data and type(data["extra"]) is not bool:
        raise ValueError("请确认是否额外吃了一份。")
    if action=="link" and (type(data.get("mealId")) is not int or data["mealId"]<=0):
        raise ValueError("请选择已记入的餐食。")
    items=_portions(key,plan,data) if action=="eat" else None
    if items and "previewId" not in data and any("amountSource" in item for item in items):
        raise ValueError("请先核对估算份量。")
    receipt_data=[uid,selected,key,action,token,items,data.get("mealId"),data.get("extra",False)]
    if "previewId" in data:
        if not isinstance(data["previewId"],str) or not re.fullmatch(r"[a-f0-9]{64}",data["previewId"]):
            raise ValueError(_STALE)
        receipt_data.append(data["previewId"])
    # A completed plan no longer has the revision from before confirmation.
    # Replays must also match the authority present at the original write.
    if stamp:
        receipt_data.append(stamp)
    receipt=digest(receipt_data)
    recorded,_,revision=(previous[3] or "").partition(":")
    if recorded==receipt and previous[2] is not None and plan["status"]=="done":
        # Older receipts carry no meal version. Never imply the original
        # portion is still current once an edit may have taken place.
        if not revision or revision!=_meal_revision(db,uid,previous[2]):
            return {"ok":True,"replayed":True,"changed":True}
        result={"ok":True,"id":previous[2],"revision":revision,"linked":action=="link","replayed":True}
        if action=="eat" and "previewId" in data:
            from . import meal_changes
            meal_changes.serving_receipt(db,uid,result)
        return result
    if plan["status"]!="planned":
        raise StaleMeal(_REFRESH)
    if action=="skip":
        set_plan(db,uid,selected,key,{**plan,"status":"skipped"})
        return {"ok":True}
    if selected>date.today().isoformat():
        raise ValueError("只有已吃过的餐食可以记入摄入。")
    matches,blocked=_matching(store.records(db,uid,"meals",selected,selected),key,plan)
    if action=="link":
        mid=data["mealId"]
        if mid in blocked:
            raise ValueError("照片分析记录暂不关联用餐计划。")
        if mid not in matches or undo_anchor(db,uid,mid):
            raise ValueError(_STALE)
        revision=_complete(db,uid,selected,key,mid,receipt)
        return {"ok":True,"id":mid,"revision":revision,"linked":True}
    extra=data.get("extra",False)
    meal=_serving(selected,key,items,extra,matches)
    if "previewId" in data and data["previewId"]!=_preview_id(db,uid,selected,key,token,meal,extra):
        raise StaleMeal("份量、目标或偏好有变化，请重新核对。")
    return save_serving(store, db, uid, selected, key, meal, receipt, with_undo="previewId" in data)


def save_serving(store, db, uid, selected, key, meal, receipt, *, with_undo):
    """Insert one verified serving and finish the selected plan in the same transaction."""
    if not db.in_transaction:
        raise ValueError(_STALE)
    if with_undo:
        from . import meal_changes, reminders
        complete = db.execute("SELECT 1 FROM meal_days WHERE user_id=? AND date=?",(uid,selected)).fetchone()
        marks = reminders.meal_undo_markers(db,uid,selected,key)
    result=store.write(db,uid,"meals","POST",None,meal)
    if receipt=="photo":
        result["revision"]=bind_photo(db,uid,selected,{"key":key},result["id"])
    else:
        result["revision"]=_complete(db,uid,selected,key,result["id"],receipt)
    if with_undo:
        meal_changes.serving_receipt(db,uid,result,was_complete=bool(complete),marks=marks)
    return result
