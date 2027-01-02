"""Route chat to a real diary check. Only local journal rows can attest to a workout."""
from datetime import date, timedelta
import json
import re

from . import training_dialogue as language, training_outline as outline, training_sheet as sheet

_CHAT = r"(?:chat(?:gpt)?|gpt|另一个(?:对话|聊天)|其他(?:对话|聊天)|那边|私有日记|步时日记)"
_SYNC = re.compile(r"同步|(?:拉取|刷新|取回|导入|更新|查收|核对).{0,12}(?:训练记录|训练进度|实绩|已练|完成情况|日记)|"
                   + _CHAT + r".{0,25}(?:更新|查下|查一下|记过|记录了|已经记|做完|练完|完成了|做了)|"
                   r"(?:更新|刷新|拉取|导入|核对).{0,8}"+_CHAT)
_CANCEL = re.compile(r"不|别|无需|取消|禁止|停止|没说|没有说|假如|如果|要是|"
                     r"只(?:说|讨论|问|解释|给建议)|等(?:待|到|原|那边|对话|chat|gpt)|如何同步|怎么同步|同步(?:功能)?是(?:什么|怎么)|为什么|同步失败")
_SAVE = re.compile(r"^(?:请|帮我|直接|就|确认){0,4}(?:采用|应用|保存|按(?=这))(?:这(?:一)?版|这份|当前)?(?:训练)?(?:计划|修改|草稿)?"
                   r"(?:[,。]?(?:然后|并且|并|再|顺便|同时|后)?)(?:直接)?同步(?:到(?:步时|私有日记|日记|bt))?[。!]*$")
_ASK = re.compile(r"(?:的)?(?:训练)?(?:计划|安排|训练单)(?:是?什么|是?啥|是什么样|怎么样|呢|有吗|有哪些)|"
                  r"(?:练什么|练啥|怎么练|如何练|做什么训练|练哪|怎么安排)|(?:看看|查看|查一下|给我|告诉我|发我|帮我排|来一份|来个|调出|拉取|安排一下).{0,15}(?:训练|计划|安排)|"
                  r"有(?:什么|哪些)(?:训练|计划|安排)|^(?:的)?(?:训练)?(?:计划|安排|训练单)[?。!]*$")
_RECOVERY = re.compile(r"(?:恢复日|主动恢复|恢复训练|轻松恢复|恢复性训练)")
_NOT_PLAN = re.compile(r"不要|暂不|不用|取消|先别|不想|不做|不练|不安排|不是|如果|假如|假设|为什么|为何|是否|只讨论|只问|"
                       r"要不要|会不会|是不是|不确定|做完|练完|已经完成|改到|改成|改为|复制|文字版|过往|上一次|历史")
_AMBIGUOUS_QUERY = re.compile(r"[?？]|什么|怎么|为何|为什么|是否|吗")
_WEEK = re.compile(r"这周|本周|未来几周|这几周|之前几周|接下来几周|周安排|周计划|多天|几周的安排")


def can_sync(ctx, day=None):
    if ctx.uid!=2:
        return False
    row = ctx.db.execute("SELECT first,scopes FROM diary_auto WHERE user_id=?", (ctx.uid,)).fetchone()
    return bool(row and row[0] <= (day or ctx.day) and "training" in json.loads(row[1]))


def route(ctx, raw):
    """Classify before both GPT dispatch and the old empty-day/read-only path."""
    text = language.clean(raw)
    if _SAVE.fullmatch(text):
        return dict(kind="adopt" if ctx.draft else "sync",date=ctx.day)
    check = _SYNC.search(text) and not re.search(r"同步(?:改|调|换|提升|加|减|降低)|同时同步修改",text)
    found = outline.matches(text)
    rest = text
    for match in reversed(found):
        rest = rest[:match.start()] + rest[match.end():]
    recovery = bool(_RECOVERY.search(rest))
    read = bool(re.search(r"只(?:看|查|读)|不要生成|别生成|不生成|不要新建|原计划|已有计划",text))
    ask = bool(_ASK.search(rest) or recovery and re.search(r"给我|来(?:一份|个)|安排|计划|是恢复日|^恢复日[。!]*$",rest))
    if check and (_CANCEL.search(text.replace("能不能","能").replace("可不可以","可以"))
                  or re.search(r"只(?:传|上传|下载)|仅(?:传|上传|下载)|不上传", text)):
        return dict(kind="skip",date=ctx.day)
    if check and re.search(r"饮食|餐食|菜单|睡眠|体重|相册|照片|视频|密钥",text):
        return dict(kind="skip",date=ctx.day)
    if (found and not _AMBIGUOUS_QUERY.search(text) and not re.search(r"不要|不想|不是|不用|取消|如果|假如|仅讨论",text)
            and (len(found)>1 and re.search(r"[\n；;，,]",raw)
                 or re.search(r"记住|记到周安排|设成|设为|存入周安排|休息日|完全休息",text))
            and re.search(r"恢复日|休息日|完全休息|练胸|练背|深蹲|卧推|硬拉|周安排|胸部|背部|腿部|活动度|步行",text)):
        return dict(kind="outline",date=ctx.day)
    if not found and (_WEEK.search(text) or "下周" in text) and (
            check or re.search(r"^(?:查看|看看|查一下|打开|显示|列出)|(?:是什么|有哪些|呢)[?。!]*$",text)):
        return dict(kind="week" if check else "agenda",date=ctx.day)
    if not check and (language.UPDATE.search(text) or language.RECORD.search(text)) and any(
            m["month"] and (m["year"] or re.search(r"号|日|月",m[0])) for m in found):
        try:
            if any(outline.resolve(m,ctx.day,ctx.today)!=ctx.day for m in found):
                return dict(kind="switch",date=ctx.day)
        except (ValueError,OverflowError):
            return dict(kind="date",date=ctx.day)
    if not check:
        if (not ask or not found and not recovery and not ctx.outline and ctx.day==ctx.today and not re.search(r"本日|这天|当天|这一天|所选日期",text)
                or language.RECORD.search(text) or language.STOP.search(text) or language.UPDATE.search(text)
                or not read and _NOT_PLAN.search(text) or re.search(r"细化|精调|优化|分析|解释|建议|比较|为什么",text)):
            return None
        if not recovery and not read and re.search(r"(?:生成|排个|安排|给我).*(?:分钟|小时|练胸|硬拉|卧推|深蹲|练背|练腿)",rest):
            return None
    try:
        days = {outline.resolve(m,ctx.day,ctx.today) for m in found}
    except (ValueError,OverflowError):
        return dict(kind="date",date=ctx.day)
    if len(days)>1 or re.search(r"上次|上周|下周|这周|下个月|这几周|之后几周|上个月|\d+月|\d{4}[-./]",rest):
        if check and not days and re.search(r"这周|几周|下周|周安排|多天",rest):
            return dict(kind="week",date=ctx.day)
        return dict(kind="date",date=ctx.day)
    day = next(iter(days),ctx.day)
    if (check and not ask or read or day<ctx.today or _NOT_PLAN.search(text) or
            recovery and re.search(r"是恢复日吗|是不是恢复日|恢复日对吗",text) or
            re.search(r"只(?:同步|刷新|拉取)|做完|练完|实绩|完成情况|练过|训练记录",text)):
        return dict(kind="sync" if check else "read",date=day)
    # The generic quick view remains a read when the user hasn't requested
    # a specific date/plan and has no programme to continue.
    if not ctx.outline and not recovery and text in ("今天练什么","今天练啥") and not can_sync(ctx,day):
        return None
    return dict(kind="plan",date=day,recovery=recovery)


def preflight(ctx, action):
    return dict(kind=action["kind"],date=action["date"],enabled=can_sync(ctx,action["date"]))


def legacy(ctx):
    last = (ctx.state.get("messages") or [{}])[-1]
    if not last.get("user") or last.get("check"):
        return ""
    routed = route(ctx,last["user"])
    if routed and routed["kind"] in ("sync","plan","week","read"):
        return routed["kind"]
    return ""


def stats(records):
    done = [w for w in records if w["completedSets"] and not w.get("failed")]
    formal = [w for w in done if w.get("phase","work")=="work"]
    return dict(completed=sum(w["completedSets"] for w in done),
                work=sum(w["completedSets"] for w in formal),
                volume=round(sum(w["volume"] for w in formal if not w.get("weightUnknown")),2),
                total=sum(w["sets"] for w in records if not w.get("failed")),
                failed=sum(bool(w.get("failed")) for w in records))


def summary(ctx):
    values = stats(ctx.daily)
    if not values["total"] and not values["failed"]:
        return f'{ctx.day} 本机还没有已保存的训练。'
    result = f'{ctx.day} 全日完成 {values["completed"]}/{values["total"]} 组，其中正式组 {values["work"]} 组'
    if values["volume"]:
        result += f'，已知训练量 {values["volume"]:g} 公斤'
    if values["failed"]:
        result += f'。另有 {values["failed"]} 次未完成尝试'
    return result + "。"


def upcoming(ctx, *, for_model=False):
    target = date.fromisoformat(ctx.day)
    first = (target+timedelta(days=1)).isoformat() if for_model else ctx.day
    end = (target+timedelta(days=27)).isoformat()
    planned = {}
    for row in ctx.store.records(ctx.db,ctx.uid,"workouts",first,end):
        if not row.get("failed") and row["sets"]>row["completedSets"]:
            entry = ctx.catalog[row["exerciseId"]]
            if for_model and (entry.get("custom") or row.get("phase")=="warmup"):
                continue
            names = planned.setdefault(row["date"],[])
            name = entry["name"] if for_model else sheet.display(row,ctx.catalog)
            if name not in names:
                names.append(name)
    return [dict(date=day,label="、".join(names[:5])+("等" if len(names)>5 else ""))
            for day,names in sorted(planned.items())]


def _agenda(ctx):
    local = {r["date"]:outline.title(r) for r in outline.window(ctx,0,27)}
    local.update({r["date"]:r["label"]+"（已保存）" for r in upcoming(ctx)})
    if not local:
        return "接下来四周没有查到训练计划。可点「周安排」接入在 ChatGPT 里商量好的安排。"
    return "从所选日期起四周的训练安排\n"+"\n".join(f"{d}  {local[d]}" for d in sorted(local))


def _recovery(ctx, minutes, goal):
    from . import training_chat_planner as planner
    if minutes and minutes<8:
        raise language.Clarify("预留准备时间后不到两分钟，可以直接休息，或告诉我能留出多少时间。")
    walk = min(15,max(2,(minutes or 25)-10))
    excluded = set(ctx.state.get("excluded",[]))
    values = []
    if goal!="活动度":
        values.append((12,walk*60))
    if goal!="步行":
        values.extend([(61,60),(62,60)])
    rows = []
    for eid,seconds in values:
        if eid in excluded or eid not in ctx.catalog or ctx.catalog[eid].get("custom"):
            continue
        part = language.new_rows(ctx.catalog,eid,1,phase="mobility",measure="seconds",
                                 durationSeconds=seconds,weight=0,rest=0)
        if not minutes or planner.estimate(rows+part)<=minutes:
            rows.extend(part)
    if not rows:
        raise language.Clarify("当前时长或排除项不适合这版恢复安排。请告诉我方便做什么。")
    ctx.state["minutes"] = minutes
    return rows


def timed_edit(ctx, text):
    if re.search(r"休息|组间|间歇|全程|总共|一共|整场",text):
        return None
    times = list(re.finditer(r"(?<![\d.])(\d{1,4})(分钟|秒)",text))
    if not times:
        return None
    mentions = {i for i,_,_ in language.exercise_mentions(text,ctx.catalog)}
    affected = [r for r in ctx.items if not r["done"] and r["measure"]=="seconds" and r["exerciseId"] in mentions]
    if not affected:
        return None
    if (len(times)!=1 or len(mentions)!=1 or len({r["block"] for r in affected})!=1
            or language.ORDINAL.search(text) or not re.fullmatch(
                r"(?:请|帮我|把|将|这次)*[^,。;]+?(?:改到|改为|改成|缩短到|延长到|调整到|调到|设为|做|走)\d+(分钟|秒)[。!]*",text)):
        raise language.Clarify("请写明一个动作的每组时长，例如「步行改成 12 分钟」。")
    seconds = int(times[0][1])*(60 if times[0][2]=="分钟" else 1)
    if not 1<=seconds<=7200:
        raise language.Clarify("请核对每组时长。")
    return [language.edit(r,{"durationSeconds":seconds},ctx.catalog) if r in affected else r for r in ctx.items]


def plan_text(title,items,catalog):
    rows = sheet.fold(items,catalog)
    if not rows or not all(r["measure"]=="seconds" and not r["weight"] for r in rows):
        return sheet.plain(title,rows)
    lines = [title]
    for row in rows:
        seconds = row["durationSeconds"]
        duration = f"{seconds/60:g} 分钟" if seconds%60==0 else f"{seconds:g} 秒"
        lines.append(f'· {row["name"]}　'+(f'{row["sets"]} 组 × ' if row["sets"]>1 else "")+duration)
    return "\n".join(lines)


def answer(ctx, action, raw, draft):
    """A question may prepare a draft. Neither a question nor sync adopts it."""
    kind = action["kind"]
    if kind=="skip":
        return "这次没有发起同步。训练同步使用已授权的双向日记，需要时可直接说「同步训练」。"
    if kind=="date":
        return "请指定一个有效日期，例如「1月3日的计划是什么」。多天的安排可点「周安排」一起接入。"
    if kind=="switch":
        return "要改的日期和当前训练单不同。请先切换日期，再核对要调整的组。当前训练和实绩没变。"
    if kind=="outline":
        return "请在「周安排」核对每一天的训练方向和时长，确认后才保存。"
    if kind in ("week","agenda"):
        return _agenda(ctx)
    if kind=="sync":
        tail = ("旧草稿依据已变化，已显示最新记录。" if ctx.stale else
                "未采用的草稿仍单独保留。" if ctx.draft else "")
        if not stats(ctx.daily)["completed"]:
            tail += "尚未读到完成组，不会按计划补记。请让原对话把实绩写入步时日记后再同步。"
        return summary(ctx)+tail
    if ctx.items:
        source = "未采用草稿" if ctx.draft and not ctx.stale else "已保存的训练单"
        note = "旧草稿依据已变化。" if ctx.stale else ""
        if ctx.outline:
            note += "周安排为"+outline.title(ctx.outline)+"，保留现有训练单。"
        return f"{ctx.day} · {source}。{note}\n"+plan_text(ctx.subject,ctx.items,ctx.catalog)
    if ctx.outline and ctx.outline["goal"]=="休息日":
        return f"{ctx.day} 在周安排中是休息日，不排训练，不计完成组。"
    if kind=="read" or ctx.day<ctx.today:
        return summary(ctx)+("本机周安排为"+outline.title(ctx.outline)+"。" if ctx.outline else "")
    if ctx.stale or ctx.pending or ctx.calendar.get("timeHeld") or ctx.calendar["locked"] or ctx.ended:
        return summary(ctx)+"当前有旧草稿、同步待核对或日历限制，请先核对，未生成新计划。"
    from . import training_chat_planner as planner
    text = language.clean(raw)
    if language.needs_feedback(ctx,text):
        return language.question(ctx,[]) or "请先告诉我当日感受。"
    previous = (date.fromisoformat(ctx.day)-timedelta(days=1)).isoformat()
    prior = ctx.store.records(ctx.db,ctx.uid,"workouts",previous,previous)
    last = stats(prior)
    goal = ctx.outline["goal"] if ctx.outline else ""
    explicit = action.get("recovery")
    if goal and explicit and "恢复日" not in goal:
        return f"{ctx.day} 的周安排是{goal}。要改成恢复日，请先在「周安排」核对。"
    reason = "按本机周安排「"+goal+"」。" if goal else ""
    if explicit and not goal:
        reason = "按你这次提出的恢复日安排。"
    # Only use evidence of a previous strength session to offer a conservative
    # option. Do not claim that it was agreed elsewhere or infer today's fatigue.
    worked = any(w.get("phase","work")=="work" and w["completedSets"] and not w.get("failed")
                 and ctx.catalog[w["exerciseId"]]["kind"]=="力量" for w in prior)
    if explicit or "恢复日" in goal or goal in ("步行","活动度","步行＋活动度") or not goal and worked:
        if not reason:
            reason = f'还没收到这天的周安排。前一天已做 {last["work"]} 个正式组，先给你一份可调整的恢复日建议。'
        profile = planner.profile_context(ctx)
        pref = planner.constraints(ctx,text)[0]
        minutes = planner.available_minutes(ctx,pref,profile)
        rows = _recovery(ctx,minutes,goal)
        title = "恢复日"
        note = "轻松完成即可，不加负重。" + ("当日体感还没确认。" if not ctx.feedback and ctx.rating is None else "")
    else:
        prompt = "安排"+goal+"训练" if goal else "安排这次训练"
        result = planner.plan(ctx,prompt,None)
        if not result:
            return "这天还没有可用安排。可在「周安排」接入之前和 GPT 讨论的计划。"
        rows,title,note = result
        if not reason:
            reason = "尚未收到已确认的周安排，先按本机记录建议。"
    reply = draft(ctx,rows,title=title,note=reason+note)
    return f"{ctx.day} · "+reply+"\n"+plan_text(title,rows,ctx.catalog)
