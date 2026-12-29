"""Review a private-diary draft without writing a second local copy.

A local preview issues a content-bound token. Only the user's explicit decision
enters the durable queue. The private diary is the single writer of the original
record IDs. Its standard three-way merge returns the confirmed rows to SQLite.
"""
from datetime import date
import json
from collections import Counter

from . import diary_records as records, diary_auto as auto, diary_reviews as reviews, diary_sync as sync, diary_guard, meal_plans
from .diary_records import fields, numeric, require, title, MEALS, checked_work
from .formulas import divided_recipe, meal_totals, training_stats

UID = auto.UID
STALE = "分析或当天的记录已变化，请刷新后再核对。"
MEAL = "餐食照片"
WORK = "训练内容"
ACCEPT = "确认记入"
RELEASE = "同步已记餐食"
KEEP = "仅留分析"


def status(db, day):
    cfg = auto.grant(db)
    policy = auto.pending_policy(db)
    first = cfg and cfg["first"]
    scopes = cfg["scopes"] if cfg else []
    if first and policy:
        first = max(first, policy["first"])
        scopes = [key for key in scopes if key in policy["scopes"]]
    if not first or day < first:
        scopes = []
    enabled = "reviews" in scopes
    pending = None
    if enabled and not policy:
        pending = db.execute("SELECT review_id,state FROM diary_decision WHERE user_id=? AND day=?", (UID,day)).fetchone()
    flags = auto.features(db) if enabled and not policy else {}
    return {"canConfirm":bool(flags.get("review")), "canRelease":bool(flags.get("perMeal") and "meals" in scopes),
            "auto": enabled, "scopes": scopes, "first": first,
            "changing": bool(policy), "decision": dict(pending) if pending else None}


def snapshot(db, day, rid):
    allowed = reviews._access(db, UID, day)
    require(allowed is None or rid in allowed, STALE)
    result = db.execute("""SELECT r.data,h.version,h.scope FROM diary_reviews r
        LEFT JOIN diary_head h USING(user_id,day)
        WHERE r.user_id=? AND day=? AND review_id=? AND source='diary'""", (UID,day,rid)).fetchone()
    require(result and result["version"], STALE)
    row = json.loads(result["data"])
    reviews.validate([row])
    require(row["id"]==rid and row["kind"] in (MEAL, WORK), "视频复盘不直接增加训练量。")
    return row,result["version"],result["scope"]


def precise(n, lo, hi):
    require(numeric(n,lo,hi)==n, "请保留最多两位小数。")
    return n


def meal_preview(row, changes):
    from .store import FOOD_MAP, DISH_REFERENCES
    fields(changes,("kind","slot","description","grams","portionGrams","nutrients"),("kind","slot"))
    require(changes["slot"] in MEALS)
    if "description" in changes:
        reviews._text(changes["description"],60)
    require(bool(row["items"])==("grams" in changes) and
            ("cookedGrams" in row)==("portionGrams" in changes), "请逐项核对食材和分餐重量。")
    if row["items"]:
        require("nutrients" not in changes, "食材和营养合计只能选一种，避免算两次。")
        grams=changes["grams"]
        require(isinstance(grams,list) and len(grams)==len(row["items"]), "食材数量不一致。")
        weights=[]
        for ingredient,g in zip(row["items"],grams):
            fid=ingredient["foodId"]
            require(fid in FOOD_MAP and (fid not in DISH_REFERENCES or "cookedGrams" not in row),
                    "该食材在本机无法准确换算，请先到私有日记核对。")
            weights.append((fid,precise(g,.1,10000)))
        if "cookedGrams" in row:
            portion=precise(changes["portionGrams"],.1,min(10000,row["cookedGrams"]))
            weights=divided_recipe(weights,portion,row["cookedGrams"])
        totals=meal_totals([dict(foodId=i,grams=g) for i,g in weights],FOOD_MAP)
    else:
        totals=changes.get("nutrients")
        require(totals and (changes.get("description") or row.get("description")), "请填写菜品和热量，未知的营养素留空。")
    limits={"kcal":30000,"protein":2000,"carbs":5000,"fat":2000,"fiber":1000}
    for key,n in fields(totals,limits,("kcal",)).items():
        precise(n,0,limits[key])
    return {"totals":totals}


def training_preview(row, changes, day):
    from .store import prepare_workout, EX_MAP
    fields(changes,("kind","moves"),("kind","moves"))
    moves=changes["moves"]
    require(isinstance(moves,list) and len(moves)==len(row["moves"]), "请逐个核对训练动作。")
    reviews._training({"moves":moves,"status":"已训练"})
    total=completed=warm=unweighted=0
    for move in moves:
        require("description" not in move and "phase" in move and "completedSets" in move)
        name=title(move["name"])
        n=move["completedSets"]
        require((n==0)==bool(move.get("failed")), "未完成的尝试请单列，并将完成组数设为零。")
        require(move.get("reps") or move.get("seconds") or move.get("distanceM") or
                move.get("failed") or move["phase"]=="活动度","请填写实际次数、时间或距离。")
        require(not move.get("perSide") or move.get("reps"), "按侧统计需要填写次数。")
        for key,lo,hi in (("kg",0,1200),("rpe",1,10),("rpeMax",1,10),("seconds",.01,86400),("distanceM",.01,200000)):
            if key in move:
                precise(move[key],lo,hi)
        measure="reps" if move.get("reps") else "seconds" if move.get("seconds") else "activity"
        values=checked_work({**move,"measure":measure},day,False)
        eid=next((i for i,e in EX_MAP.items() if e["name"]==name),4)
        prepare_workout({**values,"exerciseId":eid})
        working=move["phase"]=="正式" and bool(n) and measure=="reps"
        completed+=n
        if move["phase"]!="正式":
            warm+=n
        if working and "kg" not in move:
            unweighted+=n
        volume,_=training_stats(move.get("kg",0),n,move.get("reps",1),working)
        total+=volume*(2 if move.get("perSide") else 1)
    return {"completed":completed,"warm":warm,"volume":round(total,2),"unknownLoad":unweighted}


def _serving_identity(entry, review):
    # Only weighed portions may vary. Keep the ordered dish and ingredient
    # boundaries, their names and any original recipe yield in the comparison.
    def recipe(dish):
        return [dish["name"],dish.get("referenceDishId"),dish.get("yieldGrams"),
                [part["foodId"] for part in dish.get("items",[])]]
    return sync.digest([entry["id"],entry["reviewId"],review["slot"],entry.get("menu"),
                        [recipe(d) for d in entry["value"]["dishes"]],
                        [[v["foodId"],v["name"]] for v in review["items"]]])


def checked_releases(cloud, approvals, day, *, menu_links=False, correction_grant=None):
    """An analysis is never input to the ledger. Validate the separate approved ledger row."""
    require(isinstance(approvals,list) and 0<len(approvals)<=30)
    require(cloud["date"]==day and cloud["version"]>0 and not cloud.get("warnings"))
    hidden={(v["kind"],v["id"]) for v in cloud["hidden"]}
    require(("complete","all") in hidden)
    reviews_by_id={r["id"]:r for r in reviews.validate(cloud["reviews"])}
    seen=set()
    bound=set()
    result=[]
    permitted=("id","reviewId","value","menu")+(("revision",) if menu_links and correction_grant else ())
    for entry in approvals:
        fields(entry,permitted,("id","reviewId","value"))
        revised="revision" in entry
        require(not revised or entry["revision"]=="confirmed")
        mid,v=entry["id"],entry["value"]
        require(isinstance(mid,str) and ("meal",mid) in hidden and mid not in seen)
        seen.add(mid)
        r=reviews_by_id.get(entry["reviewId"])
        require(r and r["kind"]==MEAL and r["state"]=="已记入" and r["recordIds"]==[mid] and r.get("totals"))
        supported=bool(correction_grant and menu_links and r["items"] and
                       {"kcal","carbs","fat","protein"}<=r["totals"].keys() and
                       sum(mid in item["recordIds"] for item in reviews_by_id.values() if item["kind"]==MEAL)==1 and
                       sum(h["kind"]=="meal" and h["id"]==mid for h in cloud["hidden"])==1)
        require(not revised or supported)
        approved=dict(entry)
        records.ensure_safe_text(v)
        records.check_value("meal",mid,v,day,True)
        require(v["slot"]==r["slot"] and "mealName" not in v and v["dishes"])
        if "menu" in entry:
            slot=entry["menu"]
            require(menu_links and isinstance(slot,str) and slot not in bound and
                    meal_plans.SLOTS.get(slot)==v["slot"] and ("menu",slot) not in hidden)
            bound.add(slot)
            menus=[p["value"] for p in cloud["records"] if p["kind"]=="menu" and p["id"]==slot]
            require(len(menus)==1 and menus[0].get("status")=="done")
            records.check_value("menu",slot,menus[0],day,False)
            approved["menuDigest"]=sync.digest(menus[0])
        require(all(d.get("amountSource")=="photo" and "ingredients" not in d for d in v["dishes"]))
        if r["items"]:
            require("nutrients" not in v)
            parts=[]
            for dish in v["dishes"]:
                if "referenceDishId" in dish:
                    parts.append((dish["referenceDishId"],dish["portionGrams"]))
                else:
                    require(dish.get("items") and dish.get("yieldGrams")==r.get("cookedGrams")
                            and dish.get("portionGrams")==r.get("portionGrams"))
                    parts.extend((item["foodId"],item["grams"]) for item in dish["items"])
            require(parts==[(item["foodId"],item["grams"]) for item in r["items"]])
            changes={"kind":MEAL,"slot":r["slot"],"grams":[g for _,g in parts]}
            if "portionGrams" in r:
                changes["portionGrams"]=r["portionGrams"]
            estimated=meal_preview(r,changes)["totals"]
            require(all(k in estimated and abs(estimated[k]-amount)<.011 for k,amount in r["totals"].items()),
                    "两端食材库计算结果不一致，请在同步日记中核对。")
        else:
            require(v.get("source")=="照片估算" and v.get("nutrients")==r["totals"])
        # These fields exist only on the authenticated read path. Never
        # deserialize them from a release or write them into an upload.
        if supported:
            approved.update(grant=correction_grant, version=cloud["version"],
                            serving=_serving_identity(entry,r))
        result.append(approved)
    return result


def _receipt(db,day,row,rid,revision,version):
    """Specify this installation and the exact unchanged local meal and plan."""
    if (not row.get("grant") or diary_guard.stamp(db,UID)!=row["grant"] or auto.pending_policy(db)
            or not auto.features(db).get("revisedPhotoMeal")):
        return None
    menu=db.execute("""SELECT l.slot,l.identity,l.receipt,p.data,b.protected,b.fingerprint,b.server_hash
        FROM meal_plan_links l JOIN planned_meals p USING(user_id,date,slot)
        LEFT JOIN diary_base b ON b.user_id=l.user_id AND b.day=l.date AND b.kind='menu'
            AND b.local_id=l.slot AND b.remote_id=l.slot
        WHERE l.user_id=? AND l.date=? AND l.meal_id=?""",(UID,day,rid)).fetchone()
    task=None
    if menu:
        if (menu["slot"]!=row.get("menu") or menu["receipt"]!="photo:"+revision
                or menu["protected"]!=1 or menu["fingerprint"]!=row["menuDigest"]
                or menu["server_hash"]!=row["menuDigest"] or sync.digest(json.loads(menu["data"]))!=row["menuDigest"]):
            return None
        task=[menu["identity"],row["menuDigest"]]
    elif "menu" in row:
        return None
    return sync.digest([UID,row["grant"],day,rid,revision,row["serving"],task,version])


def _remember(db,day,row,rid,revision):
    if "grant" not in row:
        return
    proof=_receipt(db,day,row,rid,revision,row["version"])
    if proof:
        db.execute("INSERT OR REPLACE INTO diary_meal_receipts VALUES(?,?,?,?)",(UID,rid,row["version"],proof))


def _replace(store,db,day,row,key,old):
    """Return (changed, needs review). A repeat or an old grant cannot edit."""
    rid=records.local_id(db,UID,"meal",key)
    if rid is None or old["local_id"]!=key or not old["protected"]:
        return 0,True
    proof=db.execute("SELECT version,proof FROM diary_meal_receipts WHERE user_id=? AND meal_id=?",
                     (UID,rid)).fetchone()
    if not proof or row["version"]<proof["version"]:
        return 0,True
    meals=store.records(db,UID,"meals",day,day)
    slot=row["value"]["slot"]
    candidates=[m for m in meals if meal_plans.canonical_slot(m["name"],None) in (None,slot)]
    if len(candidates)!=1 or candidates[0]["id"]!=rid or candidates[0]["name"]!=slot:
        return 0,True
    meal=candidates[0]
    if (sync.digest(records.meal_wire(meal))!=old["fingerprint"] or
            _receipt(db,day,row,rid,meal["revision"],proof["version"])!=proof["proof"]):
        return 0,True
    value=row["value"]
    if old["server_hash"]==sync.digest(value):
        # Even an unchanged serving consumes this explicit grant. Otherwise
        # a second, different correction at that version could change the meal.
        if row["version"]>proof["version"]:
            _remember(db,day,row,rid,meal["revision"])
        return 0,False
    if row["version"]==proof["version"]:
        return 0,True
    records.apply_day(store,db,UID,day,[dict(kind="meal",id=key,value=value)],True)
    updated=next(m for m in store.records(db,UID,"meals",day,day) if m["id"]==rid)
    wire=records.meal_wire(updated)
    require(records.has_analysis("meal",wire),STALE)
    if "menu" in row:
        require(db.execute("""UPDATE meal_plan_links SET receipt=?
            WHERE user_id=? AND date=? AND meal_id=? AND slot=? AND receipt=?""",
            ("photo:"+updated["revision"],UID,day,rid,row["menu"],"photo:"+meal["revision"])).rowcount==1,STALE)
    require(db.execute("""UPDATE diary_base SET fingerprint=?,server_hash=?
        WHERE user_id=? AND day=? AND kind='meal' AND local_id=? AND remote_id=? AND protected=1""",
        (sync.digest(wire),sync.digest(value),UID,day,key,row["id"])).rowcount==1,STALE)
    _remember(db,day,row,rid,updated["revision"])
    return 1,False


def receive_releases(store,db,day,releases):
    """Pull once after the authenticated receipt. Never replace edits, re-create deletions,
    publish a protected value, or combine two same-slot meals without a choice.
    Caller holds the write lock for both this step and the ordinary acknowledgement.
    """
    count,held=0,False
    slots={meal_plans.canonical_slot(name,None) for name, in
           db.execute("SELECT name FROM meals WHERE user_id=? AND date=?",(UID,day))}
    # Examine the entire approval set first. Otherwise order could let the
    # first correction replace a meal before another serving is seen.
    released=Counter(r["value"]["slot"] for r in releases)
    ambiguous={r["value"]["slot"] for r in releases if r.get("revision")=="confirmed"
               and released[r["value"]["slot"]]>1}
    for row in releases:
        mid,v=row["id"],row["value"]
        if v["slot"] in ambiguous:
            held=True
            continue
        key=sync.digest([day,"meal",mid])
        old=db.execute("""SELECT local_id,remote_id,protected,server_hash,fingerprint FROM diary_base
            WHERE user_id=? AND day=? AND kind='meal' AND (local_id=? OR remote_id=?)""",
            (UID,day,key,mid)).fetchall()
        if old:
            if len(old)!=1 or old[0]["remote_id"]!=mid or not old[0]["protected"]:
                held=True
            elif row.get("revision")=="confirmed":
                changed,waiting=_replace(store,db,day,row,key,old[0])
                count+=changed
                held=held or waiting
            elif old[0]["server_hash"]!=sync.digest(v):
                held=True
            continue
        if "grant" in row and diary_guard.stamp(db,UID)!=row["grant"]:
            held=True
            continue
        if (None in slots or v["slot"] in slots or records.local_id(db,UID,"meal",key) is not None
                or records.local_id(db,UID,"meal",mid) is not None):
            held=True
            continue
        if "menu" in row:
            slot=row["menu"]
            matched=db.execute("""SELECT data FROM planned_meals JOIN meal_plan_links
                USING(user_id,date,slot) WHERE user_id=? AND date=? AND slot=? AND meal_id IS NULL""",
                (UID,day,slot)).fetchone()
            if not matched or sync.digest(json.loads(matched[0]))!=row["menuDigest"]:
                held=True
                continue
        records.apply_day(store,db,UID,day,[dict(kind="meal",id=key,value=v)],True)
        rid=int(records.local_id(db,UID,"meal",key))
        local=next(x for x in store.records(db,UID,"meals",day,day) if x["id"]==rid)
        saved=records.meal_wire(local)
        require(records.has_analysis("meal",saved))
        db.execute("INSERT INTO diary_base VALUES(?,?,?,?,?,?,?,1)",
                   (UID,day,"meal",key,mid,sync.digest(saved),sync.digest(v)))
        if "menu" in row:
            require(db.execute("""UPDATE diary_base SET protected=1 WHERE user_id=? AND day=?
                AND kind='menu' AND local_id=? AND remote_id=? AND fingerprint=? AND server_hash=?""",
                (UID,day,slot,slot,row["menuDigest"],row["menuDigest"])).rowcount==1,STALE)
            meal_plans._complete(db,UID,day,slot,rid,"photo")
        _remember(db,day,row,rid,local["revision"])
        slots.add(v["slot"])
        count+=1
    return count,held


def check_overlap(store, db, day, args):
    if args["action"]==KEEP:
        return
    targets=reviews._targets(store,db,UID,day)
    edits=args.get("edits",{})
    if args["scope"]=="meals":
        slot=edits.get("slot")
        if not slot:
            slot=snapshot(db,day,args["id"])[0]["slot"]
        require(not any(meal_plans.canonical_slot(m["name"])==slot for m in targets["meal"]),
                "这天已记录同一餐次。请先核对原记录，或只保留分析。")
    else:
        names={reviews.exercise_key(m["name"]) for m in edits["moves"]}
        require(not any(reviews.exercise_key(w["name"]) in names for w in targets["work"]),
                "这天已有同一动作。请先核对原记录，或只保留分析。")


def with_day(store, db, day, preview):
    """Project the local total without counting other drafts or unknowns."""
    if "totals" in preview:
        meals=store.records(db,UID,"meals",day,day)
        values=preview["totals"]
        after={}
        for key in ("kcal","protein","carbs","fat"):
            parts=[m.get("labelValues",m["totals"]).get(key)
                   if m["totalsKnown"] or "labelValues" in m else None for m in meals]
            after[key]=round(sum(parts)+values[key],2) if key in values and None not in parts else None
        return {**preview,"dayTotals":after}
    if "volume" in preview:
        volume=sum(w["volume"] for w in store.records(db,UID,"workouts",day,day))
        return {**preview,"dayVolume":round(volume+preview["volume"],2)}
    return preview


def prepare(store, db, action, payload, *, recheck=False):
    from .store import day as valid_day
    fields(payload, ("date","id","decision","edits","token","confirm","completeMenu"), ("date","id","decision"))
    day=valid_day(payload["date"])
    require(day<=date.today().isoformat(), "不能把未来计划记为实绩。")
    rid=reviews._key(payload["id"])
    row,version,scope=snapshot(db,day,rid)
    choice=payload["decision"]
    topic="meals" if row["kind"]==MEAL else "training"
    cfg=auto.grant(db)
    require(cfg and day>=cfg["first"] and {"reviews",topic}<=set(cfg["scopes"]) and not auto.pending_policy(db),
            "请先在自动同步中选择分析及相应类别，起始日须包含这一天。")
    flags=auto.features(db)
    require(scope==sync.sync_scope(auto.one(cfg,day),assistant=flags.get("assistant")),
            "这天尚未按当前范围同步，请刷新后再核对。")
    args=dict(operation="review",confirm=True,scope=topic,id=rid,date=day,version=version,action=choice)
    preview={}
    if choice==RELEASE:
        require(row["kind"]==MEAL and row["state"]=="已记入" and row.get("totals") and len(row["recordIds"])==1, STALE)
        require(not db.execute("SELECT 1 FROM diary_base WHERE user_id=? AND day=? AND kind='meal' AND remote_id=?",
                               (UID,day,row["recordIds"][0])).fetchone(), "这餐已经同步，请直接核对原记录。")
        preview={"totals":row["totals"]}
    else:
        require(row["state"]=="待确认" and choice in (KEEP,ACCEPT), STALE)
    if choice==ACCEPT:
        edits=payload.get("edits")
        require(isinstance(edits,dict) and edits.get("kind")==row["kind"])
        preview=meal_preview(row,edits) if topic=="meals" else training_preview(row,edits,day)
        args["edits"]=edits
        if topic=="meals":
            from . import diary_photo_dispatch
            plan=meal_plans.photo_candidate(db,UID,day,edits["slot"])
            if plan:
                issue=diary_photo_dispatch.menu_issue(db,UID,day,plan["key"],review=True)
                require(not issue, "这餐已有计划，请先同步计划，或在对话中按实吃完成。")
                preview["plan"]=plan
                args["completeMenu"]=True
    else:
        require("edits" not in payload)
    if topic=="meals" and choice!=KEEP:
        args["syncMeal"]=True
    check_overlap(store,db,day,args)
    preview=with_day(store,db,day,preview)
    token=sync.digest([cfg, row, args, preview])
    if action=="review-preview":
        require("confirm" not in payload and "token" not in payload and "completeMenu" not in payload)
        return {**preview,"token":token}
    require(("completeMenu" in payload)==("completeMenu" in args)
            and payload.get("completeMenu") is args.get("completeMenu"),STALE)
    require(flags.get("review") and (not args.get("syncMeal") or flags.get("perMeal")),
            "当前站点仅允许查看分析，请在对话中核对后确认记入。")
    require(payload.get("confirm") is True and token==payload.get("token"), STALE)
    # Retain the original local authorization digest, never send it.
    args={**args,"localToken":token}
    prior=db.execute("SELECT payload,state FROM diary_decision WHERE user_id=?",(UID,)).fetchone()
    if prior and prior["state"]=="queued":
        require(sync.encode(json.loads(prior["payload"]))==sync.encode(args), "上一条分析还在等待同步，请稍后再确认。")
        return {"queued":True}
    require(not recheck,STALE)
    db.execute("INSERT OR REPLACE INTO diary_decision VALUES(?,?,?,?,?)",
               (UID,day,rid,sync.encode(args),"queued"))
    db.execute("UPDATE diary_auto SET revision=revision+1 WHERE user_id=?",(UID,))
    return {"queued":True}


def approved_decision(store,db,cfg,pending):
    """Reconstruct only the consented fields, including the current local totals."""
    day=pending["day"]
    args=json.loads(pending["payload"])
    require(day==args["date"] and day>=cfg["first"] and args["scope"] in cfg["scopes"])
    saved=args.pop("localToken",None)
    data={"id":pending["review_id"],"date":day,"decision":args["action"]}
    if "edits" in args:
        data["edits"]=args["edits"]
    result=prepare(store,db,"review-preview",data)
    require(args["version"]==snapshot(db,day,data["id"])[1] and result["token"]==saved)
    menu={"completeMenu":True} if "plan" in result else {}
    # The queued row must exist. Rechecking its confirmation cannot queue
    # a second decision or silently authorize a different analysis.
    prepare(store,db,"review-confirm",{**data,**menu,"confirm":True,"token":saved},recheck=True)
    return args


def deliver(cycle):
    """Use the same authenticated worker. A lost reply replays the exact same operation."""
    with cycle.locked() as db:
        pending=db.execute("SELECT * FROM diary_decision WHERE user_id=? AND state='queued'",(UID,)).fetchone()
        if not pending:
            return
        day=pending["day"]
        try:
            args=approved_decision(cycle.store,db,cycle.cfg,pending)
            require(cycle.latest.get(day)==args.get("version"), STALE)
        except (ValueError,KeyError,TypeError):
            db.execute("UPDATE diary_decision SET state='stale', payload='{}' WHERE user_id=?",(UID,))
            db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?",(UID,))
            return
    reply=cycle.request("upload",args=args)
    require(reply.get("operation")=="review" and reply.get("date")==day and reply.get("id")==args["id"]
            and reply.get("status") in ("ok","stale"))
    success=reply["status"]=="ok"
    if success:
        require(type(reply.get("version")) is int and reply["version"]==args["version"]+1
                and reply.get("menuCompleted") is args.get("completeMenu"))
        cycle.latest[day]=reply["version"]
    with cycle.locked() as db:
        if success:
            db.execute("DELETE FROM diary_decision WHERE user_id=? AND payload=?",(UID,pending["payload"]))
        else:
            db.execute("UPDATE diary_decision SET state='stale', payload='{}' WHERE user_id=? AND payload=?",(UID,pending["payload"]))
        db.execute("INSERT OR IGNORE INTO diary_dirty VALUES(?,?)",(UID,day))
        db.execute("UPDATE diary_auto SET generation=generation+1 WHERE user_id=?",(UID,))
