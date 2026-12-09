"""只读目标草案，用户明确接受后才写入。数值仅供一般成年人的运动日记参考。"""
from datetime import date, timedelta
import re

GOALS = ["减脂", "增肌", "提升力量", "维持体重", "提升爆发力", "提升耐力", "改善运动技术"]


def available_equipment(equipment, exercises):
    available = {"徒手"}
    for item in {exercise["equipment"] for exercise in exercises}:
        if item in equipment and not re.search(r"(没有|无|不用|不使用)\s*"+re.escape(item),equipment):
            available.add(item)
    if "健身房" in equipment and "无健身房" not in equipment:
        available.update(("哑铃","杠铃","固定器械","拉力器","固定自行车"))
    return available


def has_experience(experience):
    return bool(re.search(r"(进阶|中级|高级|有经验|熟练|多年|两年|三年|[2-9]年|[1-9]\d+年)",experience))


def suggest(p, exercises, workouts, start):
    goal=next((g for g in p.get("goals",[]) if g in GOALS),None)
    labels={"age":"年龄","sex":"性别","height":"身高","weight":"体重","trainingDays":"每周训练天数"}
    missing=[name for key,name in labels.items() if p.get(key) in (None,"","未填写")]
    if not goal:
        missing.append("主要目标")
    target=None
    reason="补全档案后可估算每日能量目标。"
    if not missing:
        age,h,w,freq=p["age"],p["height"],p["weight"],p["trainingDays"]
        rest=10*w+6.25*h-5*age+(5 if p["sex"]=="男" else -161)
        factor=1.2 if freq==0 else 1.35 if freq<=2 else 1.45 if freq<=4 else 1.55
        # Activity and goal adjustments are intentionally mild product heuristics.
        delta={"减脂":-.05,"增肌":.05}.get(goal,0)
        if delta<0 and (w/(h/100)**2<18.5 or (p.get("targetWeight") or w)/(h/100)**2<18.5):
            reason="当前或目标体重偏低，不提供减量目标。可保留现有设置，与合格专业人员讨论。"
        elif not (19<=age<=78 and 120<=h<=230 and rest>0):
            reason="档案超出本版估算使用范围，未生成能量数值。"
        else:
            estimate=round(rest*factor*(1+delta)/10)*10
            if 1400<=estimate<=5000:
                target=estimate
                adjustment="维持估算值" if not delta else ("下调约百分之五" if delta<0 else "上调约百分之五")
                reason=f"按档案估算静息消耗约 {rest:.0f} 千卡，结合每周 {freq} 天训练采用活动系数 {factor:g}，依据首要目标「{goal}」{adjustment}。"
            else:
                reason="初估值超出本版的常规建议范围，未生成可采用的数值。"
    experience=(p.get("experience") or "").strip()
    seasoned=has_experience(experience)
    equipment=p.get("equipment","")
    available=available_equipment(equipment,exercises)
    notes=["能量是起始估算，活动系数是按频率作的粗略假设；实际日常活动、体重趋势和恢复情况可能不同。",
           "这些是可编辑的草案。未勾选的建议不会覆盖现有设置。"]
    if len(p.get("goals",[]))>1:
        notes.append("已按所选顺序优先考虑首要目标，其余目标作为动作筛选的补充。")
    if not equipment:
        notes.append("尚未填写器材，动作仅从徒手项目中选择。")
    if not experience:
        notes.append("尚未填写训练经验，采用入门动作量。")
    frequency=p.get("trainingDays")
    if frequency is None:
        notes.append("尚未填写每周训练天数，暂不生成训练安排。")
    if frequency==0:
        notes.append("每周训练天数为零，不添加训练安排。")
    drafts=[]
    if goal and frequency:
        index={e["id"]:e for e in exercises}
        # Curated groups separate movement patterns and available equipment.
        if goal in ("减脂","维持体重","提升耐力"):
            groups=[[52,53,54,25,26,10,12],[27,45,13,14],[18,19,59]]
        elif goal=="提升爆发力":
            groups=[[57,24] if seasoned else [59,17],[27,13,14],[18,19]]
        elif goal=="改善运动技术":
            groups=[[27,13,17],[45,29,15],[18,19,60]]
        else:
            groups=[[1,27,55,13] if seasoned else [27,55,13],
                    [4,28,16,15] if seasoned else [28,15,16],
                    [9,29,45,19],[2,35,14]]
        planned_days=min(frequency,4) # retain recovery time in this starter draft
        if frequency>4:
            notes.append("起步草案最多安排四个训练日，其余天可自行安排轻松活动。")
        for j in range(planned_days):
            d=(date.fromisoformat(start)+timedelta(days=(j*7)//planned_days)).isoformat()
            chosen=[]
            for k,group in enumerate(groups):
                available_ids=[i for i in group if index[i]["equipment"] in available]
                if not available_ids:
                    continue
                secondary=[g for g in p.get("goals",[]) if g!=goal and g in GOALS]
                available_ids.sort(key=lambda i:tuple(g not in index[i]["goals"] for g in secondary))
                eid=available_ids[0] if j%2==0 or len(available_ids)==1 else available_ids[min(1,len(available_ids)-1)]
                e=index[eid]
                prior=next((w for w in reversed(workouts) if w["exerciseId"]==eid and w["date"]<=start and w.get("completedSets",0)>0),None)
                cardio=e["kind"] in ("有氧","恢复")
                sets=1 if cardio else (3 if seasoned else 2)
                reps=1 if cardio else 5 if goal in ("提升力量","提升爆发力") else 8
                mins=(20 if seasoned else 12) if cardio else None
                why=f"适合「{goal}」，使用{e['equipment']}，主要练习{e['bodyPart']}。"
                if cardio:
                    why+="按时长记录，组数与次数各置一。"
                elif prior and prior["weight"]>0:
                    why+="负重沿用上次记录，可自行下调。"
                elif e["equipment"]!="徒手":
                    why+="尚无可参考负重，采用前请按自身能力填写重量。"
                chosen.append(dict(exerciseId=eid,name=e["name"],date=d,sets=sets,reps=reps,
                                   weight=prior["weight"] if prior else 0,minutes=mins,reason=why))
            drafts.extend(chosen)
    return {"energyTarget":target,"reason":reason,"missing":missing,"notes":notes,"workouts":drafts}
