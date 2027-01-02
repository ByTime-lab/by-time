"""Time accounting for a proposed session. No calendar, storage or network calls.

Rows are native prescriptions. Every retained/omitted count is a count of
*unattempted* sets, never a replacement for the completed part of a row.
"""
from dataclasses import dataclass
from math import ceil, isfinite

PREP_SECONDS = 300
CHANGE_SECONDS = 60


def _whole(value, lo, hi, name):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"请核对{name}。")
    return value


def _seconds(value, name):
    if type(value) not in (float,int) or not isfinite(value) or not 0 <= value <= 86400:
        raise ValueError(f"请核对{name}。")
    return ceil(value)


def ordered(rows):
    """Do not let a later edit to a numbered set change its place."""
    rows=list(rows)
    first={}
    starts={r.get("id"):i for i,r in enumerate(rows) if r.get("id") is not None}
    indexed=[]
    for i, r in enumerate(rows):
        group=r.get("setGroup")
        date=r.get("date")
        if r.get("flowAnchor") is not None:
            position=first.setdefault((date,"session",r["flowAnchor"]),i)
        else:
            position=first.setdefault((date,group),i) if group is not None else starts.get(r.get("flowStart"),i)
        indexed.append((position,r.get("flowMove",0),r.get("setIndex") or r.get("flowPosition") or 0,i,r))
    return [r for *_,r in sorted(indexed)]


@dataclass(frozen=True)
class _Set:
    index: int
    entry: dict
    seconds: int
    rest: int
    count: int
    guessed: bool
    default_rest: bool

    @property
    def exercise(self):
        return self.entry["exerciseId"]

    @property
    def warmup(self):
        return self.entry.get("phase") in ("warmup","mobility")


def _describe(index,row,count):
    clock=row.get("durationSeconds")
    measure=row.get("measure","reps")
    guessed=False
    if clock:
        duration=_seconds(clock*(2 if row.get("perSide") else 1),"组时长")
    elif row.get("minutes"):
        # Legacy activity minutes describe the entire entry.
        duration=ceil(_seconds(row["minutes"]*60,"动作时长")/row["sets"])
    elif measure=="reps":
        duration=max(30,5*_whole(row.get("reps",1),1,500,"次数"))*(2 if row.get("perSide") else 1)
        guessed=True
    else:
        duration=0
    value=row.get("rest")
    if value is None and (row.get("completedSets") or row.get("failed")) and "planRestSeconds" in row:
        value=_whole(row["planRestSeconds"],0,3600,"计划休息")
    default=value is None
    rest=(60 if row.get("phase")=="mobility" else 90) if default else _seconds(value,"组间休息")
    return _Set(index,row,duration,rest,count,guessed,default)


def _recent(attempts, current, rest_remaining):
    """Save order is evidence of a submitted set, not of when it happened.

    If positions and submission order disagree, budget the more costly of
    the two plausible transitions, including the first equipment change.
    Never borrow a preceding slot from another identified session.
    """
    anchor = current.entry.get("flowAnchor")
    if anchor is None:
        return (attempts[-1] if attempts else None), False
    same = [r for r in attempts if r.entry.get("flowAnchor") == anchor]
    if not same:
        return None, False
    last = same[-1]
    recorded = max(same, key=lambda r:r.entry.get("historyOrder") or 0)
    if not recorded.entry.get("historyOrder") or last is recorded:
        return last, False
    def duration(item):
        pause = item.rest if rest_remaining is None else rest_remaining
        return pause + (CHANGE_SECONDS if item.exercise != current.exercise else 0)
    return max((recorded,last),key=duration), True


def _schedule(rows, counts, prior, rest_remaining, *, details=False):
    elapsed=0
    segments=[]
    previous=prior
    def add(kind,secs,item=None):
        nonlocal elapsed
        if not secs:
            return
        if details:
            source={} if item is None else dict(exerciseId=item.exercise,
                    rowId=item.entry.get("id"),name=item.entry.get("name"),index=item.index)
            segments.append(dict(type=kind,seconds=secs,offset=elapsed,**source))
        elapsed+=secs
    if previous:
        add("rest",previous.rest if rest_remaining is None else rest_remaining,previous)
    else:
        add("prepare",PREP_SECONDS)
    first=True
    for item,n in zip(rows,counts):
        if not n:
            continue
        if not first:
            add("rest",previous.rest,previous)
        if previous is None or item.exercise!=previous.exercise:
            add("setup" if previous is None else "change",CHANGE_SECONDS,item)
        if details:
            for i in range(n):
                if i:
                    add("rest",item.rest,item)
                add("set",item.seconds,item)
        else:
            elapsed+=n*item.seconds+(n-1)*item.rest
        first=False
        previous=item
    return elapsed,segments


def _slice(rows,counts):
    kept,removed=[],[]
    for item,n in zip(rows,counts):
        for group,count in ((kept,n),(removed,item.count-n)):
            if count:
                group.append(dict(item.entry,sets=count,completedSets=0,done=False))
    return kept,removed


def fit(workouts, minutes, *, keep=None, equipment=None, commute=0, strategy="focus", rest_remaining=None):
    """Find a conservative, ordered subset. No shortened rests or invented sets.

    minutes is the total window inclusive of any explicit commute. The
    returned minutes and seconds describe the session only. required and
    totalMinutes include travel. 'balance' reserves room for another lift.
    """
    minutes=_whole(minutes,1,1440,"可用分钟数")
    commute=_whole(commute,0,1440,"通勤分钟数")
    if rest_remaining is not None:
        rest_remaining=_whole(rest_remaining,0,86400,"剩余休息时间")
    if strategy not in ("focus","balance"):
        raise ValueError("请选择主项优先或兼顾辅助。")
    if keep is not None:
        _whole(keep,1,1000000,"保留动作")
    if equipment is not None and not isinstance(equipment,(set,list,tuple,frozenset)):
        raise ValueError("请核对本次可用器械。")
    remaining=[]
    attempts=[]
    for i,row in enumerate(ordered(workouts)):
        count=_whole(row["sets"],1,100,"计划组数")
        done=_whole(row.get("completedSets",count if row.get("done") else 0),0,count,"已完成组数")
        info=_describe(i,row,count-done)
        if done or row.get("failed"):
            attempts.append(info)
        if not row.get("failed") and count>done:
            remaining.append(info)
    rows=remaining
    available=minutes*60-commute*60
    def allowed(item):
        return equipment is None or not item.entry.get("equipment") or item.entry["equipment"]=="徒手" or item.entry["equipment"] in equipment
    def rejected(reason,required=None):
        return dict(feasible=False,minutes=0,totalMinutes=0,fullMinutes=None,seconds=0,
                    required=required,reason=reason,segments=[],kept=[],removed=[],assumptions=[])

    if not rows:
        return rejected("没有尚未完成的组。")
    if keep is None:
        keep=next((row.exercise for row in rows if not row.warmup and allowed(row)),None)
    main=next((i for i,row in enumerate(rows) if row.exercise==keep and not row.warmup),None)
    if main is None:
        return rejected("找不到可保留的未完成主项，请核对动作。")
    required=[r.count if r.warmup and i<main else int(i==main) for i,r in enumerate(rows)]
    protected=False
    for i,r in enumerate(rows):
        floor=r.entry.get("minimumOpenSets",0)
        if floor:
            if type(floor) is not int or not 1<=floor<=r.count:
                return rejected("剩余组号已变化，请核对原记录。")
            required[i]=max(required[i],floor)
            protected=True
    for item,n in zip(rows,required):
        if n and not allowed(item):
            return rejected("主项或热身所需器械不可用，请改选动作或更换场地。")
        if n and not item.seconds:
            return rejected("主项或热身缺少时长，请补充后试排。")
    def basis(counts):
        first=next(r for r,n in zip(rows,counts) if n)
        return _recent(attempts,first,rest_remaining)

    def cost(counts):
        return _schedule(rows,counts,basis(counts)[0],rest_remaining)[0]

    shortest=cost(required)
    minimum=ceil(shortest/60)+commute
    if shortest>available:
        if protected:
            return rejected(f"保留已练组号和主项至少需要 {minimum} 分钟。请核对缺组或延长时间。",minimum)
        return rejected(f"保留主项和热身至少需要 {minimum} 分钟，还差 {minimum-minutes} 分钟。",minimum)

    selection=required[:]
    def expand(index,goal):
        row=rows[index]
        if row.warmup or not allowed(row) or not row.seconds or selection[index]>=goal:
            return
        # An auxiliary lift can have its own ramp, including separate mobility
        # work immediately preceding it. Admit that block atomically with at
        # least one working set. Never jump over an unfinished earlier dose.
        lead=[]
        contiguous=True
        for i in range(index-1,-1,-1):
            prior_row=rows[i]
            if not prior_row.warmup:
                contiguous=False
                if prior_row.exercise==row.exercise and selection[i]<prior_row.count:
                    return
            elif (contiguous or prior_row.exercise==row.exercise) and not selection[i]:
                if not allowed(prior_row) or not prior_row.seconds:
                    return
                lead.append(i)
        for i in lead:
            selection[i]=rows[i].count
        lo=selection[index]
        hi=goal
        while lo<hi:
            test=(lo+hi+1)//2
            selection[index]=test
            if cost(selection)<=available:
                lo=test
            else:
                hi=test-1
        selection[index]=lo
        if not lo:
            for i in lead:
                selection[i]=0

    if strategy=="balance":
        for i,r in enumerate(rows):
            if not r.warmup and r.exercise!=keep:
                expand(i,1)
    for group in (True,False):
        for i,r in enumerate(rows):
            if (r.exercise==keep)==group:
                expand(i,r.count)
    kept,removed=_slice(rows,selection)
    prior,ambiguous=basis(selection)
    seconds,segments=_schedule(rows,selection,prior,rest_remaining,details=True)
    assumptions=[]
    if protected:
        assumptions.append("已练组保留原组号，只能减去后面还没做的组。")
    if not prior:
        assumptions.append("预留 5 分钟做准备和活动，已列热身组另计。")
    if any(r.guessed and n for r,n in zip(rows,selection)):
        assumptions.append("未填节奏时按每次 5 秒、每组至少 30 秒估算。")
    if ambiguous:
        assumptions.append("记录顺序与组次不同，实际先后未确认。按两种情况中较长的休息和换械时间估算。")
    if not ambiguous and prior and rest_remaining is None and prior.entry.get("rest") is None and not prior.default_rest:
        assumptions.append(f"上组未计时，按当时的计划休息 {prior.rest} 秒预留。")
    if prior and rest_remaining is None and prior.default_rest or any(r.default_rest and n for r,n in zip(rows,selection)):
        assumptions.append("未填休息时按 90 秒估算，活动度练习按 60 秒。")
    if any(s["type"] in ("setup","change") for s in segments):
        assumptions.append("准备或切换器械各按 1 分钟估算。")
    if any(not r.seconds for r in rows):
        assumptions.append("未填时长的计时活动未纳入安排。")
    if any(not allowed(r) for r in rows):
        assumptions.append("已排除本次器械不支持的动作。")
    full=ceil(cost([r.count for r in rows])/60)+commute if all(r.seconds for r in rows) else None
    return dict(feasible=True,minutes=ceil(seconds/60),seconds=seconds,
                keptSets=sum(selection),removedSets=sum(r.count for r in rows)-sum(selection),
                totalMinutes=ceil(seconds/60)+commute,fullMinutes=full,required=minimum,
                kept=kept,removed=removed,segments=segments,assumptions=assumptions,
                mainExercise=keep,commute=commute)
