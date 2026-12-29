"""Build up to two real alternatives. Inputs are explicit, normalized constraints."""
from . import daily_tasks, day_fit, metric_changes, reminders, schedule
from .daily_tasks import minutes
from .diary_sync import digest

_OPTIONS={"clock","minutes","commute","keep","equipment","meeting","lockDinner",
          "dinnerMinutes","sleep","remaining","restRemaining"}


def constraints(value):
    if not isinstance(value,dict) or set(value)-_OPTIONS:
        raise ValueError("请只填写本次训练、睡眠或晚餐条件。")
    result=dict(value)
    for key,lo,hi in (("keep",1,1000000),("minutes",1,360),("commute",0,240),
                      ("restRemaining",0,3600),("dinnerMinutes",1,180)):
        if key in result and (type(result[key]) is not int or not lo<=result[key]<=hi):
            raise ValueError("请核对保留动作、可用时长和休息时间。")
    for key in ("remaining","lockDinner"):
        if key in result and type(result[key]) is not bool:
            raise ValueError("请核对锁定选项。")
    if "restRemaining" in result and not result.get("remaining"):
        raise ValueError("开始训练后才能填写剩余休息。")
    if "clock" in result:
        minutes(result["clock"])
    if "equipment" in result:
        items=result["equipment"]
        if not isinstance(items,list) or len(items)>32 or any(
                not isinstance(x,str) or not x or len(x)>32 for x in items):
            raise ValueError("请从本次训练的器械中选择。")
        result["equipment"]=sorted(set(items))
    if "sleep" in result:
        if result["sleep"] is None:
            raise ValueError("请填写实际睡眠时长。")
        result["sleep"]=metric_changes._value("sleep",result["sleep"])
    if "meeting" in result:
        meet=result["meeting"]
        if not isinstance(meet,dict) or set(meet)-{"start","end"}:
            raise ValueError("请核对忙碌时间。")
        for v in meet.values():
            minutes(v)
        if "start" in meet and "end" in meet and meet["start"]>=meet["end"]:
            raise ValueError("请核对会议起止时间。")
    return result


def _overlaps(spans,start,end):
    return next(((a,b) for a,b in spans if end>a and start<b),None)


def _dinner(spans,length,old,earliest,bed,lock):
    def fits(t):
        return earliest<=t<=bed-length and not _overlaps(spans,t,t+length)
    if fits(old):
        return old
    if lock:
        return None
    # Consider both sides. Don't silently place a meal in the morning or after bedtime.
    candidates=[earliest,bed-length]
    for a,b in spans:
        candidates.extend([a-length,b])
    return min((t for t in candidates if fits(t)),key=lambda t:(abs(t-old),t<old),default=None)


def _alert(ctx,key,before,after):
    lead=reminders.TYPES[key][1]
    def at(t):
        return schedule.clock((minutes(t)-lead)%1440)
    return dict(task=key,before=at(before),after=at(after),enabled=ctx["alerts"][key],muted=ctx["muted"])


def preview(ctx,limits,now):
    task=ctx["training"]
    if limits.get("remaining") and "restDue" in task:
        limits=dict(limits,restRemaining=max(limits.get("restRemaining",0),task["restDue"]))
    dinner=ctx["dinner"]
    answer=dict(context=ctx,constraints=limits,options=[])
    def stop(message,**extra):
        return dict(answer,reason=message,**extra)
    if not task["total"]:
        return stop("先安排今天的训练。")
    if task["status"] in ("done","skipped"):
        return stop("本次训练已结束，保留现有记录。")
    if task["locked"] or task["held"] or ctx["syncPending"]:
        return stop("本次训练已锁定，请先解锁。" if task["locked"] else "请先核对日记同步中的变更。")
    remaining=limits.get("remaining",False)
    if remaining!=(task["status"]=="active"):
        return stop("已经开练，只能调整余组。" if not remaining else "请先核对已完成的组。")
    if "meeting" in limits and "end" not in limits["meeting"]:
        return stop("需要确认会后能否赶到。",question=dict(field="meeting.end",text="会议几点结束？"))

    current=now.hour*60+now.minute
    start=minutes(limits.get("clock",schedule.clock(current) if remaining else task["clock"]))
    if start<current or remaining and start!=current:
        return stop("训练时间已变化，请用当前时间重排。")
    if remaining and task.get("elapsed") is not None:
        elapsed=task["elapsed"]
    elif remaining and minutes(task["clock"])>current:
        # Starting early is allowed. The original reminder is already inactive.
        elapsed=0
    else:
        elapsed=current-minutes(task["clock"]) if remaining else 0
    if remaining and limits.get("commute"):
        return stop("已经开始训练，不再安排出发通勤。")
    travel=limits.get("commute",0)
    departure=start-travel
    spans=sorted((b["start"],b["end"]) for b in ctx["busy"])
    assumptions=[]
    if "meeting" in limits:
        meet=limits["meeting"]
        # A missing start does not prove a free gap for dinner before the meeting.
        a=minutes(meet["start"]) if "start" in meet else current
        b=minutes(meet["end"])
        if b>a:
            spans=sorted(spans+[(a,b)])
        if "start" not in meet:
            assumptions.append("未给出开会时间，暂不在会议结束前安排新项目。")
    bed=minutes(ctx["bed"])
    bed=bed if bed>=12*60 else 1440
    limit=min(minutes(ctx["end"]),bed)
    length=limits.get("minutes",max(1,task["minutes"]-elapsed))
    end=min([start+length,limit]+[a for a,_ in spans if a>start])
    old=minutes(dinner["clock"])
    locked=limits.get("lockDinner",False)
    meal_length=limits.get("dinnerMinutes",dinner["minutes"])
    # An adopted dinner with an explicit duration can only move intact.
    if dinner["accepted"]:
        meal_length=dinner["minutes"]
    gear=limits.get("equipment",ctx["equipment"])
    if "equipment" in limits and not set(gear)<=set(ctx["equipmentChoices"])|{"徒手"}:
        raise ValueError("本次器械列表已变化，请重新选择。")
    if departure<current or _overlaps(spans,departure,start+1):
        # Another meeting may start during the new commute. Keep the locked
        # dinner intact, and distinguish being able to arrive from being
        # able to complete even the shortest training session.
        obstacles=spans
        if dinner["movable"] and locked:
            obstacles=sorted(spans+[(old,old+meal_length)])
        next_departure=max(current,departure)
        for a,b in obstacles:
            if a>next_departure+travel:
                break
            next_departure=max(next_departure,b)
        arrival=next_departure+travel
        if arrival>=limit:
            return stop("今天没有足够的出发时间。")
        until=min([arrival+length,limit]+[a for a,_ in obstacles if a>arrival])
        check=day_fit.fit(task["rows"],until-next_departure,keep=limits.get("keep"),
                          equipment=gear,commute=travel,rest_remaining=limits.get("restRemaining"))
        reason=f"按忙闲和通勤，最早可在 {schedule.clock(arrival)} 到达。"
        if not check["feasible"] and check["required"]:
            reason+="该时段不足以完成主项和热身。"
        return stop(reason)
    if dinner["movable"] and locked:
        if _overlaps(spans+[(departure,start+1)],old,old+meal_length) or old<current or old+meal_length>bed:
            return stop("固定晚餐和已知安排冲突，请调整开练时间或解除晚餐锁定。")
        if old>start:
            end=min(end,old)
    if end<=start:
        return stop("这个时间已超过今天的训练窗口。")
    available=end-start
    if remaining and elapsed+available>360:
        return stop("这次训练已持续较久，请先核对实际开练时间，或结束后另记训练。")
    if available<length:
        assumptions.append(f"考虑后续安排，本次最多 {available} 分钟。")
    if travel:
        assumptions.append(f"另计单程通勤 {travel} 分钟，{schedule.clock(departure)} 出发。")
    if gear is None and ctx["equipmentChoices"]:
        assumptions.append("未提供器械，暂按现有动作所需器械可用。")
    if "sleep" in limits:
        assumptions.append(f"本次口述睡眠 {limits['sleep']} 小时，尚未记入。")
    if dinner["movable"] and "dinnerMinutes" not in limits:
        assumptions.append(f"为晚餐留出 {meal_length} 分钟。")
    seen=set()
    for style,title in (("focus","主项优先"),("balance","兼顾辅助")):
        fit=day_fit.fit(task["rows"],available+travel,keep=limits.get("keep"),equipment=gear,
                        commute=travel,strategy=style,rest_remaining=limits.get("restRemaining"))
        if not fit["feasible"]:
            return stop(fit["reason"],required=fit["required"])
        meal=old
        if dinner["movable"]:
            # Preserve the entire selected window, even when the estimated work finishes sooner.
            meal=_dinner(spans+[(departure,end)],meal_length,old,max(current,min(old,17*60)),bed,locked)
            if meal is None:
                return stop("晚餐没有完整时段，请缩短训练、提前开始或调整晚餐用时。")
        selected=tuple((w["id"],w["sets"]) for w in fit["kept"])
        if selected in seen:
            continue
        seen.add(selected)
        before=dict(clock=task["clock"],minutes=task["minutes"],dinner=dinner["clock"])
        after=dict(clock=task["clock"] if remaining else schedule.clock(start),
                   minutes=elapsed+available,dinner=schedule.clock(meal))
        if after==before and not fit["removed"]:
            continue
        changed=["training"]+(["dinner"] if meal!=old else [])
        alarms=[]
        if not remaining and after["clock"]!=before["clock"]:
            alarms.append(_alert(ctx,"training",before["clock"],after["clock"]))
        if meal!=old:
            alarms.append(_alert(ctx,"dinner",before["dinner"],after["dinner"]))
        option=dict(title=title,before=before,after=after,window=available,start=schedule.clock(start),
                    end=schedule.clock(end),departure=schedule.clock(departure),changed=changed,reminders=alarms,
                    unchanged=[t["key"] for t in ctx["tasks"] if t["key"] not in changed],
                    **{k:fit[k] for k in ("seconds","segments","mainExercise","required","kept","removed",
                                          "keptSets","removedSets")})
        option["assumptions"]=assumptions+fit["assumptions"]
        option["id"]=digest([ctx["version"],option])
        answer["options"].append(option)
    if not answer["options"]:
        return stop("当前计划已符合这些条件，无需修改。")
    answer["token"]=digest([ctx["version"],limits,[o["id"] for o in answer["options"]]])
    return answer
