"""Training chat façade. A message and its diary writes share one immediate transaction."""
from copy import deepcopy
from datetime import date, timedelta
import re
from time import time
from uuid import uuid4

from . import (next_training, training_chat_sync as bridge, training_dialogue as language,
               training_outline as outline, training_sheet as sheet)
from .diary_sync import digest
from .training_chat_store import SCHEMA, Session, STALE
from .workout_sets import StaleWorkout


def _view(ctx):
    state, day = ctx.state, ctx.day
    rows = sheet.fold(ctx.items, ctx.catalog)
    original = sheet.fold(ctx.original, ctx.catalog)
    pending = [w for w in ctx.items if not w["done"]]
    visible = ctx.draft and not ctx.stale
    changed = state.get("changed", []) if state.get("changeBase") == ctx.base else []
    for r in rows:
        r["changed"] = any(key in changed for key in r["keys"])
        r["suggested"] = r.get("source") in ("推算", "模型建议", "建议")
    completed = sum(r["done"] for r in ctx.original)
    status = "已结束" if ctx.ended else "训练中" if ctx.started else "已采用" if original else "草稿"
    active = next((w for w in rows if not w["done"]), None)
    current = ""
    if active and not ctx.ended:
        group = [w for w in ctx.items if w["block"] == active["block"] and
                 w.get("setRole",w["phase"]) == active.get("setRole",active["phase"])]
        index = next(i for i, w in enumerate(group, 1) if w["key"] == active["key"])
        current = f'{active["name"]} · {active["stage"]} 第 {index}/{len(group)} 组'
    main = next((w for w in rows if w["phase"] == "work"), rows[0] if rows else None)
    undo = state.get("undo", {})
    return dict(date=day, today=ctx.today, session=ctx.session, sessions=ctx.choices, version=ctx.version,
                title=ctx.subject, rows=rows, status="草稿" if visible else status, savedStatus=status,
                main=main["name"] if main else "", current=current, total=len(ctx.items), completed=completed,
                failed=sum(1 for w in ctx.records if w.get("failed")), draft=bool(visible), stale=ctx.stale,
                text=sheet.plain(ctx.subject, rows), savedText=sheet.plain(ctx.title, original),
                remainingText=sheet.plain(ctx.subject, sheet.fold(pending, ctx.catalog)),
                btText=sheet.plain(ctx.subject, rows, bt=True, day=day),
                restUntil=(ctx.clock or {}).get("restUntil"), feedback=ctx.feedback, rating=ctx.rating,
                askFirst=ctx.ask_first, asked=bool(state.get("asked")), sync=ctx.sync_message(),
                trainingSync=bridge.can_sync(ctx), dayStats=bridge.stats(ctx.daily),
                outline=outline.visible(ctx), agenda=ctx.outline, retryCheck=bridge.legacy(ctx),
                messages=state.get("messages", []), reply=state.get("reply", ""), recent=state.get("recent", ""),
                versions=[dict(index=v["index"], text=sheet.plain(v["title"], sheet.fold(v["items"], ctx.catalog)),
                               adopted=v.get("adopted", False)) for v in state.get("versions", [])],
                edition=state.get("edition", 0), minutes=state.get("minutes"),
                canUndo=bool(visible or undo.get("until", 0) >= time()),
                canStart=bool(day == ctx.today and original and not ctx.ended and not visible),
                locked=ctx.calendar["locked"], held=ctx.pending or bool(ctx.calendar.get("timeHeld")),
                mode="personal" if ctx.uid == 2 else "demo")


def read(store, db, uid, selected, session=None, current=None):
    return _view(Session(store, db, uid, selected, session, current))


def _diff(ctx, items, before=None):
    before = ctx.original if before is None else before
    previous = {w["key"]: w for w in before}
    next_keys = {w["key"] for w in items}
    changed = [w for w in items if w["key"] not in previous or sheet.fields(w) != sheet.fields(previous[w["key"]])]
    removed = [w for w in before if w["key"] not in next_keys]
    summary = []
    for row in sheet.fold(changed, ctx.catalog):
        old = previous.get(row["key"])
        name = row["name"] + row["stage"]
        detail = []
        if old:
            prior = sheet.describe(dict(old,sets=row["sets"]))
            if prior["load"] != row["load"]:
                detail.append(prior["load"] + " → " + row["load"])
            if old.get("durationSeconds") and old.get("durationSeconds")!=row.get("durationSeconds"):
                detail.append(prior["dose"] + " →")
            if prior["breakText"] != row["breakText"]:
                detail.append(row["breakText"] or "休息待填")
            if prior["intensity"] != row["intensity"]:
                detail.append(row["intensity"] or "不设目标强度")
            if prior["cue"] != row["cue"] and row["cue"]:
                detail.append(row["cue"])
        if not detail:
            detail.append(row["load"])
        summary.append(" ".join([name,*detail,row["dose"]]) + ("（推算）" if row.get("source") == "推算" else ""))
    for row in sheet.fold(removed, ctx.catalog):
        summary.append(f'移除{row["name"]} {row["sets"]} 组')
    return [w["key"] for w in changed], "，".join(summary[:5]) + (f"等 {len(summary)} 处" if len(summary)>5 else "")


def _version(ctx, items, title, adopted):
    state = ctx.state
    state["index"] = index = state.get("index", 0) + 1
    versions = state.setdefault("versions", [])
    versions.append(dict(items=items, base=ctx.base, title=title, index=index, adopted=adopted,
                         parent=state.get("edition") if ctx.draft else None, excluded=state.get("excluded", []),
                         minutes=state.get("minutes"), focus=list(state.get("focus", []))))
    state["edition"] = index
    del versions[:-8]


def _draft(ctx, items, *, title=None, note="", direct=False):
    if len(items) > 500 or len(sheet.fold(items, ctx.catalog)) > 100:
        raise ValueError("一次最多五百组、一百行，请先分开安排。")
    if not items and not ctx.items:
        raise language.Clarify("还没有可用动作，请告诉我主项和能用的器械。")
    if ctx.stale:
        raise StaleWorkout(STALE)
    state = ctx.state
    title = title or ctx.subject
    changed, summary = _diff(ctx, items, ctx.items)
    if not summary and not note and not ctx.draft:
        return "和已保存的计划一致，没有改动。"
    state.update(changed=changed if ctx.items else [], changeBase=ctx.base, recent=summary if ctx.items else note)
    _version(ctx, items, title, direct)
    if direct:
        ctx.apply(items, title)
        state.pop("draft", None)
        state["justSaved"] = True
        return "本机已更新。" + summary + "。" + note
    state["draft"] = dict(index=state["edition"], base=ctx.base)
    if not ctx.original:
        changes = summary + "。" if ctx.items and summary else ""
        return "已排好第 " + str(state["index"]) + " 版草稿。" + changes + note
    amended = sheet.fold([w for w in items if w["key"] in changed],ctx.catalog)
    work = [w for w in amended if w.get("setRole") == "backoff"]
    warms = [w for w in amended if w["phase"]=="warmup" and w.get("source")=="推算"]
    if len(work)==1 and warms and len(amended)==1+len(warms):
        top = next((w for w in items if w.get("setRole") == "top" and
                    w["exerciseId"] == work[0]["exerciseId"] and not w.get("weightUnknown")), None)
        kept = f'保留 {top["weight"]:g}kg 顶单，' if top else ""
        ids = {w["key"] for w in items}
        removed = list(dict.fromkeys(sheet.display(w,ctx.catalog) for w in ctx.items if w["key"] not in ids))
        omission = "，今天去掉" + "、".join(removed) if removed else ""
        who = "模型" if "模型建议" in note else "本机"
        return (f'{kept}回退用 {work[0]["load"]} 做 {work[0]["dose"]}{omission}。' +
                who + "建议把重档热身调到 " + "、".join(r["load"] for r in warms) +
                "。可直接复制，点「应用修改」再一起保存。")
    return (summary + "。" if summary else "") + (note or "这是草稿，核对后可以一起应用。")


def _adopt(ctx, index=None):
    state = ctx.state
    if index is not None:
        selected = next((v for v in state.get("versions", []) if v["index"] == index), None)
        if not selected or selected["base"] != ctx.base or selected.get("adopted"):
            raise language.Clarify("这版依据已经变化或已采用，请先核对当前训练单。")
    elif ctx.draft:
        selected = ctx.draft
    else:
        return "已经是这份计划，没有重复新增。" if ctx.original else "还没有草稿。想练哪个动作？"
    if selected["base"] != ctx.base or ctx.stale:
        raise StaleWorkout(STALE)
    items = selected["items"]
    changed, summary = _diff(ctx, items)
    state.update(recent=summary, changed=changed, focus=list(selected["focus"]), minutes=selected["minutes"],
                 edition=selected["index"], excluded=selected.get("excluded", []))
    ctx.apply(items, selected["title"])
    selected["adopted"] = True
    state.pop("draft", None)
    state["justSaved"] = True
    return f'已采用第 {selected["index"]} 版。本机已保存，共 {len(items)} 组。'


def _undo(ctx):
    state = ctx.state
    if ctx.draft:
        state.pop("draft")
        if not ctx.stale:
            versions = state["versions"]
            previous = next((v for v in versions if v["index"] == ctx.draft.get("parent") and
                             v["base"] == ctx.base and not v["adopted"]), None)
            if previous:
                changed, summary = _diff(ctx, previous["items"], ctx.items)
                state.update(edition=previous["index"], focus=list(previous["focus"]), minutes=previous["minutes"],
                             excluded=previous.get("excluded",[]), recent=summary, changed=changed,
                             draft={"index":previous["index"], "base":ctx.base})
                return f'已回到第 {previous["index"]} 版草稿，已保存计划不变。'
        state.update(edition=0, focus=[], changed=[], recent="已放弃草稿")
        return "已放弃草稿，保留日历中的原计划。"
    skipped = ctx.undo()
    state.update(edition=0, focus=[], changed=[], recent="已撤销计划修改")
    return "已撤销可恢复的计划修改，实绩保留。" + (f"跳过 {skipped} 条已练或另有变化的记录。" if skipped else "")

def _say(ctx, raw, request, model=None):
    text = language.clean(raw)
    state = ctx.state
    items = ctx.items
    text = language.follow_up(ctx, text)
    if language.CONFIRM.fullmatch(text):
        return _adopt(ctx)
    version = re.fullmatch(rf"(?:按|采用|就按|用)第?({language.INDEX})版(?:来|执行|改)?[。!]*", text)
    if version:
        return _adopt(ctx, language.ordinal(version[1]))
    if re.fullmatch(r"(?:撤回|撤销|回退|取消)(?:刚才|最后|上)?(?:一)?(?:步|版|次)?(?:修改|改动)?[。!]*", text):
        return _undo(ctx)
    if (re.search(r"我说的是昨天|指的是昨天|^昨天|明天|后天|下周", text)
            or ctx.day != ctx.today and re.search(r"今天|今日",text)):
        return "当前日期没有变化。请切换到对应日期，我再按那天的记录核对。"
    viewing = language.viewing(text)
    if viewing and not items and not language.planning_request(text):
        return "这天还没有训练单。说说想练什么、能练多久，也可以点「按上次安排」。"
    if language.history_lookup(text):
        from .training_chat_planner import history_answer
        return history_answer(ctx, text)
    if ("上一组" in text or "上组" in text or "上一行" in text) and not language.RECORD.search(text):
        return _previous_plan(ctx) if "计划" in text or "上一行" in text or "训练单" in text else _last_set(ctx)
    if language.DISCUSS.search(text) and (not viewing or language.UPDATE.search(text)):
        if "怎么" in text or "为什么" in text:
            recent = state.get("recent")
            if recent and ("改" in text or "调" in text or "刚才" in text):
                if "热身" in recent and "回退" in recent:
                    return recent + "。原来的热身单次与正式回退是两档，顶单不变。"
                return recent + "。" + (model["answer"] if model else "没有再修改。")
        if model and model.get("answer"):
            return model["answer"]
        if "rpe" in text or "累" in text:
            return "如果主观强度高于目标，先休息，再决定是否降低未做组的重量或停止。没有记录这组，也没有改计划。"
        return "可以先讨论，当前计划和实绩都没有变。" + (state.get("recent") or "")
    if language.STOP.search(text) and not re.search(r"没有不适|没(?:有)?疼痛|不痛", text):
        return "先停下来，按你的感受决定是否继续。要结束本次可以在专注训练点「结束训练」，未做组不会算成实绩。"
    feeling = language.feedback(text)
    if feeling:
        ctx.feedback_update(feeling)
    pref = language.ASK_FIRST.search(text)
    if pref:
        ctx.preference(True)
    if "主项不动" in text or "不要更改" in text or "保留主项" in text:
        state["keepMain"] = items[0]["exerciseId"] if items else None
    if re.search(r"以后都|每次都|长期", text) and not pref:
        return "这涉及长期偏好。想从以后所有计划排除，还是只改这次？当前训练没变。"
    if language.NEGATE.search(text) or "刚才那个不动" in text:
        return "保留当前主项和计划。" + (feeling + "。" if feeling else "") + ("以后调整前先确认当日疲劳。" if pref else "")
    if feeling and not language.planning_request(text) or pref and not feeling:
        return (feeling + "。" if feeling else "") + "保留当前计划。" + ("以后调整前先确认当日疲劳。" if pref else "")
    if ctx.stale and (language.UPDATE.search(text) or language.RECORD.search(text)):
        raise StaleWorkout(STALE)
    if language.RECORD.search(text):
        return language.record(ctx, text, request)
    if language.needs_feedback(ctx, text):
        return language.question(ctx, items) or "还没有今天的反馈，先保留原安排。"
    if language.sequence_request(raw):
        from .training_sequences import change_sequence
        proposed, summary = change_sequence(ctx, raw)
        _draft(ctx, proposed, title=ctx.subject if items else sheet.display(proposed[0], ctx.catalog) + "训练")
        return (f"已生成草稿，共 {len(proposed)} 组。\n{summary}\n未列出的动作保持原样。"
                + ("核对后点「应用修改」一起保存。" if ctx.original else "核对后点「采用计划」保存。"))
    batch = language.weight_list(raw, ctx.catalog)
    if batch:
        adjusted = language.change_weight(ctx, batch, items)
        if adjusted:
            return _draft(ctx, adjusted[0], note="请核对各项重量，点「应用修改」一起保存。")
    if language.COPY.search(text) and not language.UPDATE.search(text) and not language.WEIGHT.search(text):
        return "可以直接复制这版草稿。" if ctx.draft else "可以直接复制当前训练单。" if items else "还没有训练单可复制。"
    if model and model["intent"] == "clarify":
        return model["answer"]
    if model and model["choices"] and not items:
        from .training_chat_model import compose
        proposed, title, note = compose(ctx, text, model)
        return _draft(ctx, proposed, title=title, note=note)
    if model and not items and model["intent"] == "answer":
        return model["answer"]
    if model and any(op["field"]=="durationSeconds" for op in model["edits"]):
        from .training_chat_model import respond
        updated = respond(ctx,text,model)
        return _draft(ctx,updated,note=model["answer"]) if updated else "时长未改变，保留当前训练单。"
    if not model and language.can_modify(text) and any(w["measure"]=="seconds" for w in items):
        timed = bridge.timed_edit(ctx,text)
        if timed:
            return _draft(ctx,timed,note="仅调整未做动作的时长。")
    if (not items or re.search(r"分钟|小时|换成|改用|用大剪刀|按上次安排|缩短|换为", text)
            and not re.search(r"休息|间歇|组间|歇一|歇久",text)):
        from .training_chat_planner import plan
        result = plan(ctx, text, model)
        if result:
            items, title, note = result
            return _draft(ctx, items, title=title, note=note)
    if language.can_modify(text):
        if (items and language.ORDINAL.search(text) and "改" in text
                and not language.WEIGHT.search(text) and not language.REMOVE.search(text)
                and not re.search(r"加|减|升|降|休息|间歇|组间|歇|rpe|次|秒", text)):
            return language.ask_dose(ctx,text)
        proposed = {}
        if model:
            groups = sheet.fold(items, ctx.catalog)
            for op in model["edits"]:
                if op["field"] == "weight" and not op["slot"]:
                    proposed.update({k:op["value"] for k in groups[op["row"]-1]["keys"]})
        adjusted = language.change_weight(ctx, text, items, suggestion=proposed)
        if adjusted:
            proposed, suggest, reason = adjusted
            if model and suggest:
                reason = reason + model["answer"]
            return _draft(ctx, proposed, direct=not (ctx.draft or suggest), note=reason)
    if model:
        from .training_chat_model import respond
        outcome = respond(ctx, text, model)
        if outcome:
            return _draft(ctx, outcome, note=model["answer"])
        return model["answer"] if model["intent"]=="answer" else "没有明确指定要改的动作，保留当前计划。"
    if language.UPDATE.search(text) and not "只改剩余组" in text:
        return "要改哪个动作、哪一组？可以直接点右边的训练行，或写明动作和新重量。"
    if not items:
        return "当天没有训练安排。想练什么、能练多久？"
    done = sum(w["done"] for w in ctx.original)
    saved = f"{ctx.title}，已记 {done}/{len(ctx.original)} 组。" if ctx.original else "当天还没有采用计划。"
    if ctx.draft:
        saved += "另有一版未采用草稿，可以展开已保存训练单对照。"
    if "只改剩余" in text or "只改余组" in text:
        return f"还有 {sum(not r['done'] for r in items)} 组。想改哪个动作、重量或时间？已做组会保留。"
    yesterday = (date.fromisoformat(ctx.day)-timedelta(days=1)).isoformat()
    worked = [w for w in ctx.recent() if w["date"] == yesterday and w["completedSets"]]
    if ctx.day == ctx.today and worked:
        question = language.question(ctx, items)
        if question:
            saved += "昨天做过" + "、".join(list(dict.fromkeys(w["name"] for w in worked))[:3]) + "。" + question
    return saved


def _previous_plan(ctx):
    rows = sheet.fold(ctx.items, ctx.catalog)
    focus = set(ctx.state.get("focus", []))
    index = next((i for i,w in enumerate(rows) if focus.intersection(w["keys"])), None)
    if index is None:
        index = next((i for i,w in enumerate(rows) if not w["done"]), None)
    if not index:
        return "当前还没有可定位的上一行。想看哪个动作前一行？"
    row = rows[index-1]
    return f'训练单上一行是{row["name"]}{row["stage"]} {row["load"]} {row["dose"]}。这是计划值。'


def _last_set(ctx):
    last = (ctx.clock or {}).get("lastId") or ctx.state.get("lastActual")
    actual = next((r for r in ctx.records if r["id"] == last and (r["completedSets"] or r.get("failed"))), None)
    if not actual:
        return "目前不能确认最近一次实做的顺序。你指的是刚练的那组，还是训练单上一行？"
    if actual.get("failed"):
        return "上一条是未完成尝试，没有计入成功组。"
    load = "负重未填" if actual.get("weightUnknown") else f'{actual["weight"]:g}kg'
    return f'最近实做是{sheet.display(actual, ctx.catalog)} {load} × {actual["reps"]} 次。没有修改计划。'


def request_key(ctx, data):
    return next_training._request_key("训练对话", data), digest([ctx.uid, ctx.day, data])


def _change(ctx, data, model=None):
    db, uid = ctx.db, ctx.uid
    if not ctx.session:
        raise ValueError("当天有多场训练，请先选一场。")
    key, signature = request_key(ctx, data)
    prior = db.execute("SELECT signature,state FROM training_chat_receipts WHERE user_id=? AND request_key=?",
                       (uid, key)).fetchone()
    if prior:
        if prior[0] != signature:
            raise StaleWorkout(STALE)
        if prior[1] == "done":
            return dict(_view(ctx), replayed=True)
        if model is None or prior[1] != "pending":
            raise StaleWorkout("这次请求已发出，请重新读取结果，不要重复发送。")
    if data.get("version") != ctx.version:
        raise StaleWorkout(STALE)
    action, raw = data.get("action"), data.get("text", "")
    if action=="outline-agenda":
        return dict(planned=bridge.upcoming(ctx))
    if action=="outline-preview":
        return outline.manage(ctx,data)
    if not isinstance(raw, str) or len(raw) > (3200 if action=="outline-save" else 1200):
        raise ValueError("每次最多输入一千二百字。")
    check = bridge.route(ctx,raw) if action=="say" and model is None else None
    if check and check["kind"] in ("sync","plan","week","read","outline") and (
            data.get("prepare") is True or check["date"]!=ctx.day):
        # The desktop can refresh only outside the SQLite transaction. The
        # second request must carry the resulting day's new version and session.
        return dict(checkTraining=bridge.preflight(ctx,check))
    state = ctx.state
    if action != "say":
        state.pop("pendingEdit", None)
    if state.get("undo", {}).get("until", time()+1) < time():
        state.pop("undo", None)
    clarified = False
    try:
        if action == "clear":
            state.clear()
            db.execute("DELETE FROM training_chat_feedback WHERE user_id=? AND day=?", (uid, ctx.day))
            reply = ""
        elif action == "preference":
            ctx.preference(data.get("askFirst"))
            reply = "已在当前档案保存训练偏好。"
        elif action in ("outline-save","outline-remove"):
            count = outline.manage(ctx,data)
            raw = ""
            reply = (f"已在本机保存 {count} 天周安排。按日期提问即可接着排训练。" if action=="outline-save"
                     else "已移除这天的周安排。训练单和实绩保留。")
        elif action == "undo":
            reply = _undo(ctx)
        elif action == "discard":
            state.pop("draft", None)
            state.update(edition=0, focus=[], changed=[], recent="已放弃草稿")
            reply = "已放弃草稿，日历和实绩保留。"
        elif action == "apply" or check and check["kind"]=="adopt":
            reply = _adopt(ctx)
        elif check:
            reply = bridge.answer(ctx,check,raw,_draft)
        elif action in ("edit", "remove", "add"):
            edited = language.manual(ctx, data)
            state["focus"] = _diff(ctx, edited, ctx.items)[0]
            reply = _draft(ctx, edited)
        elif action == "say" and raw.strip():
            reply = _say(ctx, raw.strip(), data["requestId"], model)
        else:
            raise ValueError("请先输入训练问题或选择操作。")
    except language.Clarify as exc:
        reply = str(exc)
        clarified = True
    state.pop("options", None)
    latest = ctx
    saved = state.pop("justSaved", False)
    if saved:
        latest = Session(ctx.store, db, uid, ctx.day, ctx.session)
        state["changeBase"] = latest.base
    if reply:
        state["reply"] = reply
        message = dict(user=raw.strip(), reply=reply, engine="模型" if model else "本机")
        if check:
            message["check"] = check["kind"]
        if clarified and ctx.draft:
            message["preservedDraft"] = ctx.draft["index"]
        if raw and action=="say":
            clean = language.clean(raw)
            mentioned = language.exercise_mentions(clean, ctx.catalog)
            names = [ctx.catalog[i]["name"] for i,_,_ in mentioned if not ctx.catalog[i].get("custom")]
            topics = [name for name,pattern in (
                ("组间歇",r"赶|休息|间歇|歇"),("负重",r"公斤|kg|重量|加重|减重|升到"),
                ("次数",r"次|重复"),("当日状态",r"累|疲惫|疲劳|不适"),("强度",r"rpe|强度"),
                ("历史表现",r"上次|之前|历史"),("动作节奏",r"节奏|停顿|落地"),("时间安排",r"分钟|小时"),
                ("热身",r"热身"),("顶单",r"顶单|重单"),("回退",r"回退")) if re.search(pattern,clean)]
            message["context"] = dict(动作=names[:4], 有草稿=bool(state.get("draft")),
                                      主题=topics, 时长=state.get("minutes"), 讨论=bool(language.DISCUSS.search(clean)))
            if model and model["answer"] in reply:
                message["modelNote"] = model["answer"][:140]
        if language.COPY.search(raw):
            edition = state.get("edition", 0)
            version = next((v for v in state.get("versions", []) if v["index"] == edition), None)
            drafting = bool(state.get("draft") and not ctx.stale and version)
            # Never render an old request using whatever happens to be saved now.
            # A draft already owns the structured snapshot. Only saved readbacks
            # without an identical edition need a separate, bounded text snapshot.
            message.update(showText=True, edition=edition, wasDraft=drafting)
            if not drafting:
                saved = sheet.plain(latest.title, sheet.fold(latest.original, ctx.catalog))
                if not version or sheet.plain(version["title"],sheet.fold(version["items"],ctx.catalog)) != saved:
                    message.update(snapshot=saved,edition=0)
        state.setdefault("messages", []).append(message)
        del state["messages"][:-24]
        for old in [m for m in state["messages"] if "snapshot" in m][:-6]:
            old.pop("snapshot")
            old["showText"] = False
    ctx.save(uuid4().hex)
    db.execute("INSERT OR REPLACE INTO training_chat_receipts VALUES(?,?,?,'done')", (uid, key, signature))
    result = read(ctx.store, db, uid, ctx.day, ctx.session)
    if saved and (action=="apply" or check and check["kind"]=="adopt"
                  or action=="say" and language.CONFIRM.fullmatch(language.clean(raw))):
        result["checkSaved"] = True
        if check and check["kind"]=="adopt":
            result["syncRequested"] = True
    return result


def change(store, db, uid, selected, data, *, model=None):
    if not isinstance(data, dict):
        raise ValueError("请重新打开训练单。")
    with next_training._atomic(db):
        ctx = Session(store, db, uid, selected, data.get("session"))
        return _change(ctx, data, model)
