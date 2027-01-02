"""Draft construction from the active profile, recent actuals and local Next Training candidates."""
from collections import defaultdict
from datetime import date, timedelta
from math import ceil
import re

from . import next_training, planning, training_planner, training_sheet as sheet
from .training_dialogue import Clarify, edit, exercise_mentions, find_rows, new_rows, REMOVE, NUM


def history(ctx, wanted=None):
    """Most recent matching formal work, separated by load, side and set role."""
    grouped = {}
    latest = {}
    for w in reversed(ctx.recent()):
        eid = w["exerciseId"]
        if (wanted is not None and eid not in wanted or not w["completedSets"] or w.get("failed")
                or w.get("phase", "work") != "work"):
            continue
        if latest.setdefault(eid, w["date"]) != w["date"]:
            continue
        key = (eid, w["weight"], bool(w.get("weightUnknown")), w["reps"], w.get("setRole"),
               w.get("side"), w.get("perSide"), w.get("measure"), w.get("durationSeconds"),
               w.get("historySession"), w.get("setGroup"), w.get("technique", {}).get("variant"))
        if key not in grouped:
            grouped[key] = dict(exerciseId=eid, name=sheet.display(w, ctx.catalog), date=w["date"], sets=0,
                                reps=w["reps"], weight=None if w.get("weightUnknown") else w["weight"],
                                measure=w.get("measure", "reps"), role=w.get("setRole"), effort=[],
                                side=w.get("side") or ("both" if w.get("perSide") else None),
                                variant=w.get("technique", {}).get("variant"),
                                durationSeconds=w.get("durationSeconds"), failedReps=0)
        entry = grouped[key]
        entry["sets"] += w["completedSets"]
        entry["failedReps"] += w.get("failedReps", 0)
        if w.get("effort") is not None:
            entry["effort"].append(w["effort"])
    return list(grouped.values())


def historical_text(entry):
    load = "负重未填" if entry["weight"] is None else f'{entry["weight"]:g}kg'
    ratings = entry["effort"]
    effort = "，RPE " + sheet.span(sorted(set((min(ratings), max(ratings))))) if ratings else ""
    role = sheet.PHASES.get(entry["role"], "")
    side = {"left": "左侧", "right": "右侧", "both": "每侧"}.get(entry["side"], "")
    amount = f'{entry["durationSeconds"]:g}秒' if entry["durationSeconds"] else f'{entry["reps"]}次'
    return f'{entry["date"]} {entry["name"]}{role}{side} {load} {entry["sets"]}组×{amount}{effort}'


def history_answer(ctx, text):
    matches = exercise_mentions(text, ctx.catalog)
    target = {i for i, _, _ in matches} or {w["exerciseId"] for w in ctx.items}
    values = history(ctx, target or None)
    if not values:
        return "最近九十天没有对应的正式组实绩，不能推算上次重量。"
    return "上次实做 " + "。".join(historical_text(w) for w in values[:4]) + "。"


def profile_context(ctx):
    config = training_planner.settings(ctx.profile)
    goal = training_planner.GOAL_BY_ID.get(config.get("goal")) or {}
    places = planning.available_equipment(ctx.profile.get("equipment", ""), ctx.catalog.values())
    upcoming = ctx.store.records(ctx.db, ctx.uid, "workouts",
        (date.fromisoformat(ctx.day)+timedelta(days=1)).isoformat(),
        (date.fromisoformat(ctx.day)+timedelta(days=14)).isoformat())
    next_date = next((w["date"] for w in upcoming if not w.get("failed") and not w["done"]), None)
    next_items = [w for w in upcoming if w["date"] == next_date and not w["done"] and not w.get("failed")
                  and w.get("phase", "work") == "work" and not ctx.catalog[w["exerciseId"]].get("custom")]
    following = dict(date=next_date, exercises=list(dict.fromkeys(x["name"] for x in next_items))[:4]) if next_items else None
    minutes = ctx.calendar["minutes"] if ctx.calendar["explicitDuration"] else ctx.profile.get("sessionMinutes")
    return dict(goal=goal.get("name") or "、".join(ctx.profile.get("goals", [])[:3]), split=config["split"],
                specialty=config.get("specialtyExerciseId"), equipment=sorted(places) if ctx.profile["equipment"] else [],
                minutes=minutes, next=following)


def estimate(items):
    """Charge preparation, setup and only rests that actually separate pending sets."""
    remaining = [r for r in items if not r["done"]]
    elapsed = 300 if len(remaining) == len(items) else 0
    previous = None
    for item in remaining:
        if previous is None or previous["exerciseId"] != item["exerciseId"]:
            elapsed += 60
        if previous:
            elapsed += previous.get("rest", 90)
        elapsed += next_training._estimated_seconds(dict(item, sets=1))
        previous = item
    return ceil(elapsed / 60)


def fit(items, main, minutes, *, shorten=False):
    rows = list(items)
    if not minutes:
        return rows
    if shorten:
        # Allocate the shorter window across accessories only, leaving the principal lift intact.
        accessories = [r for r in rows if not r["done"] and r["exerciseId"] != main]
        budget = ceil(len(accessories) * shorten)
        while len(accessories) > budget:
            last = accessories.pop()
            rows.remove(last)
    while rows and estimate(rows) > minutes:
        last = next((w for w in reversed(rows) if not w["done"] and w["exerciseId"] != main), None)
        if last is None:
            raise Clarify(f"保留主项约需 {estimate(rows)} 分钟。要延长时间，还是由你指定减少哪一组？")
        rows.remove(last)
    return rows


def constraints(ctx, text):
    pref = next_training.parse_preferences(text[:300])["preferences"]
    excluded, requested = set(ctx.state.get("excluded", [])), []
    for eid, pos, word in exercise_mentions(text, ctx.catalog):
        clause = re.split(r"[,;。!]", text[:pos])[-1]
        if REMOVE.search(clause) or re.search(r"不要|排除|不想|避免|别做|没有", clause):
            excluded.update({i for i, e in ctx.catalog.items() if word in e["name"]} or {eid})
            continue
        requested.append(eid)
        if re.search(r"加回|还是做|改为|想做|要做", clause):
            excluded.discard(eid)
    if (pref.get("minutes") and any(r["measure"]=="seconds" and r["exerciseId"] in requested for r in ctx.items)
            and not re.search(r"全程|总共|一共|整场|总时长|可用|只有|最多能练",text)):
        # A timed movement's duration is not the session's time budget.
        pref.pop("minutes",None)
    return pref, excluded, list(dict.fromkeys(requested))


def _reference(rows, exercise, variant=None):
    choices = [r for r in rows if r["exerciseId"] == exercise and r["measure"] == "reps" and not r["side"]
               and r["role"] != "top" and not r["failedReps"] and r["variant"] == variant]
    return max(choices, key=lambda w: (w["sets"], w["reps"]), default=None)

def _suggested(ctx, requested, parts, excluded, history_rows, profile):
    """Use the existing local candidate engine. Never transfer a top single to repeat sets."""
    available = set(profile["equipment"])
    last = {r["exerciseId"] for r in history_rows}
    def allowed(i):
        item = ctx.catalog.get(i)
        return item and i not in excluded and (i in requested or item["equipment"] == "徒手"
            or item["equipment"] in available or not available and i in last)
    selected = [i for i in requested if allowed(i)]
    if not selected and not parts and profile["specialty"] and allowed(profile["specialty"]):
        selected.append(profile["specialty"])
    candidates = {}
    try:
        draft = next_training.preview_for_db(ctx.db, ctx.uid, ctx.store, ctx.day,
                                             {"parts": parts} if parts else None)
        for r in draft["items"]:
            if not r.get("recordId") and allowed(r["exerciseId"]):
                candidates[r["exerciseId"]] = r["proposal"]
    except ValueError:
        # An incomplete profile can still explicitly request a lift.
        pass
    if not selected and not parts and history_rows:
        recent = history_rows[0]["date"]
        selected = [w["exerciseId"] for w in history_rows if w["date"] == recent and allowed(w["exerciseId"])]
    for part in parts:
        choices = {"back": [44, 8, 9, 6, 42, 41], "chest": [4, 16], "quadriceps": [1, 13],
                   "hamstrings": [5, 2], "shoulders": [7, 30], "core": [18, 20]}.get(part, [])
        each = [i for i in [*choices, *candidates] if allowed(i) and
                part in training_planner._parts_for(ctx.catalog[i]) and i not in selected]
        selected.extend(list(dict.fromkeys(each))[:2])
    if not selected:
        selected = list(candidates)[:4]
    return list(dict.fromkeys(selected))[:6], candidates


def _build(ctx, text, exercises, candidates, history_rows, minutes):
    items, comparisons = [], []
    for idx, eid in enumerate(exercises):
        info = ctx.catalog[eid]
        variant = next((v for name, (i, v) in sheet.VARIANT_NAMES.items() if name in text and i == eid), None)
        last = _reference(history_rows, eid, variant)
        proposal = candidates.get(eid, {})
        if info["kind"] != "力量" and proposal.get("measure") == "seconds":
            items.extend(new_rows(ctx.catalog, eid, proposal["sets"], measure="seconds",
                                  durationSeconds=proposal["durationSeconds"]))
            continue
        if last:
            comparisons.append(historical_text(last))
        amount = min(5 if idx == 0 else 4, last["sets"] if last else proposal.get("sets", 3))
        reps = last["reps"] if last else proposal.get("reps", 5 if idx == 0 else 8)
        rest = 180 if idx == 0 else 90
        tech = {"variant": variant} if variant else {}
        basis = dict(technique=tech, rest=rest, targets={"effort": [6, 7]})
        if last and last["weight"] is not None:
            basis["weight"] = last["weight"]
        if idx == 0 and info["kind"] == "力量" and info["equipment"] != "徒手":
            for ratio, n in ((.5, 5), (.75, 3)):
                lead = dict(phase="warmup", rest=90, reps=n, technique=tech)
                if basis.get("weight"):
                    lead["weight"] = round(basis["weight"] * ratio, 2)
                items.extend(new_rows(ctx.catalog, eid, 1, **lead))
        items.extend(new_rows(ctx.catalog, eid, amount, reps=reps, **basis))
    rows = fit(items, exercises[0], minutes)
    grounding = "上次实做 " + "。".join(comparisons[:2]) + "。" if comparisons else "近期没有可比实绩，未填重量请自行核对。"
    return rows, grounding


def available_minutes(ctx, pref, profile):
    minutes = pref.get("minutes") or ctx.state.get("minutes") or (ctx.outline or {}).get("minutes") or profile["minutes"]
    if profile["minutes"] and ctx.calendar["explicitDuration"] and minutes:
        minutes = min(minutes, profile["minutes"])
    return minutes


def plan(ctx, text, model):
    pref, excluded, requested = constraints(ctx, text)
    old_minutes = ctx.state.get("minutes")
    profile = profile_context(ctx)
    minutes = available_minutes(ctx, pref, profile)
    if re.search(r"(分钟|小时)", text) and not pref.get("minutes"):
        raise Clarify("这次总共能练几分钟？请给一个明确的时长。")
    if ctx.items:
        main = ctx.state.get("keepMain") or next((r["exerciseId"] for r in ctx.items if r["phase"]=="work"),
                                                  ctx.items[0]["exerciseId"])
        rows = list(ctx.items)
        if requested and re.search(r"换成|换为|改用|用大剪刀", text):
            eid = requested[-1]
            previous = requested[0] if len(requested) > 1 else eid
            if eid in excluded:
                raise Clarify("这个动作之前排除了。要把它加回来吗？")
            affected = [r for r in rows if not r["done"] and r["exerciseId"] == previous]
            variant = next((v for name, (i,v) in sheet.VARIANT_NAMES.items() if i == eid and name in text), None)
            patch = {"exerciseId": eid}
            if variant:
                patch["variant"] = variant
            explicit = re.findall(rf"(?<![.\d])({NUM})(?:kg|千克|公斤)",text)
            if len(explicit)>1:
                raise Clarify("请写明换成哪个动作、新动作用多少公斤？")
            if explicit:
                patch["weight"] = float(explicit[0])
            if not affected:
                if len(requested) > 1:
                    raise Clarify("原动作不在这版的未做组中，要换掉哪一项？")
                rows.extend(new_rows(ctx.catalog, eid, 2, reps=8, rest=90, technique={"variant":variant} if variant else {},
                                     **({"weight":patch["weight"]} if explicit else {})))
            else:
                if previous == main and eid != main and ctx.state.get("keepMain"):
                    raise Clarify("之前说主项不动。现在也要更换主项吗？")
                if not re.search(r"全部|所有|全都|都换|全部余组", text):
                    # The replacement is not evidence that *every* stage of
                    # the source movement should be rewritten.
                    source = re.split(r"换成|换为|改用", text, maxsplit=1)[0]
                    affected = find_rows(ctx, rows, source, eid=previous)
                rows = [edit(r, patch, ctx.catalog) if r in affected else r for r in rows]
            ctx.state["focus"] = [r["key"] for r in rows if r["exerciseId"]==eid and
                                  (not affected or any(r["key"]==old["key"] for old in affected))]
        elif not pref.get("minutes") and not excluded - set(ctx.state.get("excluded", [])):
            return None
        rows = [r for r in rows if r["done"] or r["exerciseId"] not in excluded]
        reduced = minutes/old_minutes if minutes and old_minutes and minutes < old_minutes else False
        if pref.get("minutes"):
            rows = fit(rows, main, minutes, shorten=reduced)
        title, reason = ctx.subject, "只调整还没做的安排。"
    else:
        if re.search(r"只看|复述|查一下|回到|原计划|今天的计划是什么", text):
            return None
        previous = history(ctx)
        exercises, candidates = _suggested(ctx, requested, pref["parts"], excluded, previous, profile)
        if not exercises:
            raise Clarify("还没有可比训练。今天想练哪个动作，可以用什么器械？")
        main = exercises[0]
        if not requested and not pref["parts"] and "上次" in text and not previous:
            raise Clarify("最近九十天没有实做记录。今天想练什么？")
        rows, reason = _build(ctx, text, exercises, candidates, previous, minutes)
        title = ctx.catalog[main]["name"] + ("＋背部" if "back" in pref["parts"] else "训练")
    ctx.state.update(minutes=minutes, excluded=sorted(excluded))
    note = (f'可用 {minutes} 分钟，' if minutes else "") + f'预计约 {estimate(rows)} 分钟。' + reason
    if profile["next"]:
        note += "下一练有" + "、".join(profile["next"]["exercises"][:2]) + "，未改动。"
    return rows, title, note
