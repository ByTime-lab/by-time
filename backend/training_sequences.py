"""Parse explicit, named prescriptions as one local draft. No writes or model calls."""
from dataclasses import dataclass
import re
from unicodedata import normalize

from . import training_dialogue as d, training_sheet as sheet

# Whitespace between two doses is significant. In particular "1×1\n120kg"
# cannot be lexed after stripping newlines from a chat message.
_DOSE = re.compile(
    rf"(?P<load>{d.NUM})"
    r"(?:(?:\s*(?:kg|千克|公斤)\s*|[ \t]+)(?P<count>\d{1,3})\s*组?"
    r"|(?:\s*(?:kg|千克|公斤))?(?:\s*×\s*(?P<triple>\d{1,3})\s*组?(?=\s*×))?)"
    r"\s*×\s*(?P<reps>\d{1,3})(?:\s*次)?(?![\d.])")
_INTRO = re.compile(
    r"(?:请|帮我|麻烦|根据|按照?|照着?|这个|这组|这份|下面|以下|如下|这样|来|对应|重新|把|今天|今日|的|我想|我要|"
    r"调整|修改|更新|换成|改为|改成|改到|改下|改一下|改|为|成|和|及|计划|重量|训练单?|批量|同时|一起|所有|"
    r"多[个项]|几个|这些|动作|安排|进行|部分|内容|同步|做|一下|所示|[,:。!;、])")
_LABELS = {"热身": "warmup", "顶单": "top", "顶组": "top", "重单": "top",
           "回退": "backoff", "回落": "backoff", "工作": "work", "正式": "work"}
_LABEL = re.compile(r"(热身|顶单|顶组|重单|回退|回落|工作|正式)组?")
_ORDER = ("warmup", "top", "work", "backoff")


@dataclass(frozen=True)
class Dose:
    weight: float
    sets: int
    reps: int
    explicit: bool
    role: str
    arrow: bool


def _intro(text):
    pos = 0
    while pos < len(text):
        match = _INTRO.match(text, pos)
        if not match:
            return False
        pos = match.end()
    return True


def _read(name, body):
    doses = []
    at = 0
    for match in _DOSE.finditer(body):
        gap = d.clean(body[at:match.start()])
        if at and at == match.start():
            raise d.Clarify(f"{name}有两档连在一起了，请换行隔开。整批未修改。")
        arrows = d._ARROW.findall(gap)
        labels = _LABEL.findall(gap)
        rest = _LABEL.sub("", d._ARROW.sub("", gap))
        if (len(arrows)>1 or (not at and arrows) or len(labels)>1 or
                not (_intro(rest) if not at else re.fullmatch(r"[,;、:。]*", rest))):
            raise d.Clarify(f"{name}第 {len(doses)+1} 档没读清。请用「60×5」或「80kg 4×5」。整批未修改。")
        count = match["count"] or match["triple"]
        step = Dose(float(match["load"]), int(count or 1), int(match["reps"]), bool(count),
                    _LABELS[labels[0]] if labels else "", bool(arrows))
        if not 0 < step.weight <= 1200 or not 1 <= step.sets <= 100 or not 1 <= step.reps <= 500:
            raise d.Clarify(f"{name}第 {len(doses)+1} 档的重量或组次超出范围。整批未修改。")
        doses.append(step)
        at = match.end()
    if not doses or not re.fullmatch(r"[,;、:。!]*", d.clean(body[at:])):
        raise d.Clarify(f"{name}后还有没读清的内容。每个动作后请写完整重量和组次。整批未修改。")
    if sum(step.sets for step in doses) > 100:
        raise d.Clarify(f"{name}一次最多一百组。整批未修改。")
    return doses


def _role(item):
    return item.get("setRole", item["phase"])


def _ladder(ctx, name, doses, old):
    """A stand-alone ladder edits only the matching warm-ups and optional single."""
    rows = sheet.fold(old, ctx.catalog)
    warmups = sum(r["phase"] == "warmup" for r in rows)
    single = rows[warmups] if warmups < len(rows) else None
    include = len(doses) == warmups + 1
    if (not warmups or len(doses) not in (warmups, warmups + 1)
            or any(r["phase"] != "warmup" for r in rows[:warmups])
            or include and (not single or single["phase"] != "work" or _role(single) == "backoff"
                            or single["sets"] != 1 or single.get("reps") != 1
                            or doses[0].role == "warmup" and doses[-1].role != "top")):
        raise d.Clarify(f"{name}档数与当前训练单不符。请列全热身，或另起一行写明正式组。整批未修改。")
    result = {}
    for i, (row, dose) in enumerate(zip(rows, doses)):
        if (dose.sets != row["sets"] or i == warmups and dose.reps != 1 or
                dose.role and dose.role != ("warmup" if i < warmups else "top")):
            raise d.Clarify(f"{name}第 {i+1} 档组次不匹配。整批未修改。")
        result.setdefault(_role(row), []).extend([dose]*dose.sets)
    return result


def _prescription(ctx, name, doses, old):
    """Infer stages only when a separate, explicit working dose disambiguates a ladder."""
    roles = {_role(r) for r in old}
    if len(doses) > 1 and all(s.arrow for s in doses[1:]) and not any(
            s.role in ("work", "backoff") for s in doses) and not (
                doses[-1].sets > 1 and doses[-1].reps > 1):
        return _ladder(ctx, name, doses, old), True
    plan = {}
    for index, step in enumerate(doses):
        after = doses[index+1] if index+1 < len(doses) else None
        role = step.role
        if not role and after:
            if (step.sets == step.reps == 1 and after.weight < step.weight
                    and (not after.arrow or after.explicit)
                    and (step.explicit or step.arrow or after.role == "backoff")):
                role = "top"
            elif step.sets == 1 and (after.arrow or step.arrow or not step.explicit):
                role = "warmup"
        if not role and not after and step.explicit:
            if "top" in plan:
                role = "backoff"
            elif step.sets == step.reps == 1 and "top" in roles:
                role = "top"
            elif roles.issuperset({"work", "backoff"}):
                raise d.Clarify(f"{name}有正式和回退两段，请在重量前指明是哪一段。整批未修改。")
            else:
                role = "backoff" if "backoff" in roles else "work"
        if (not role or role == "top" and (step.sets != 1 or step.reps != 1)
                or role != "warmup" and role in plan
                or plan and _ORDER.index(role) < _ORDER.index(next(reversed(plan)))):
            raise d.Clarify(f"{name}的阶段不明确。请标出热身、顶单或回退，正式组写成「80kg 4×5」。整批未修改。")
        plan.setdefault(role, []).extend([step]*step.sets)
    return plan, False


def _align_work(old, plan, name):
    """Older plans can lack top/backoff labels. Reuse their pending work slots."""
    work = [r for r in old if _role(r)=="work"]
    if not work or "work" in plan or not {"top","backoff"} <= plan.keys():
        return old
    if any(r["done"] for r in work):
        raise d.Clarify(f"{name}未分段的正式组已有实绩，不能重新划分顶单和回退。整批未修改。")
    if any(_role(r)=="backoff" for r in old):
        raise d.Clarify(f"{name}已有正式组和回退，请分别标明。整批未修改。")
    top = work[0] if work[0]["reps"] == 1 and not any(_role(r)=="top" for r in old) else None
    return [dict(r,setRole="top" if r is top else "backoff") if _role(r)=="work" else r for r in old]


def _build(ctx, name, eid, old, plan, ladder_only):
    old = _align_work(old, plan, name)
    variant = sheet.VARIANT_NAMES.get(name, (None, None))[1]
    if name == "大剪刀":
        variant = "hammer"
    if name != d.clean(ctx.catalog[eid]["name"]) and not variant and old:
        variant = old[0].get("technique", {}).get("variant")
    result = []
    for role in _ORDER:
        current = [r for r in old if _role(r) == role]
        if role not in plan:
            result.extend(current)
            continue
        wanted = plan[role]
        if not ladder_only and any(r["done"] for r in current[len(wanted):]):
            raise d.Clarify(f"{name}要移除的组已有实绩。请保留已做组，整批未修改。")
        for index, dose in enumerate(wanted):
            change = dict(weight=dose.weight, reps=dose.reps, variant=variant)
            if index < len(current):
                previous = current[index]
                candidate = d.edit(dict(previous, done=False), change, ctx.catalog)
                if previous["done"]:
                    if sheet.fields(previous) != sheet.fields(candidate):
                        raise d.Clarify(f"{name}{sheet.PHASES[role]}第 {index+1} 组已有实绩。请保留原值，整批未修改。")
                    result.append(previous)
                    continue
                result.append(candidate)
                continue
            # Carry dose-specific cues and rest only to another set of the same stage.
            if current:
                values = sheet.fields(d.edit(dict(current[-1], done=False), change, ctx.catalog))
                values.pop("exerciseId")
            else:
                values = dict(weight=dose.weight, reps=dose.reps, phase="warmup" if role=="warmup" else "work")
                if role in ("top", "backoff"):
                    values["setRole"] = role
                if variant:
                    values["technique"] = {"variant":variant}
            row, = d.new_rows(ctx.catalog, eid, 1, source="指定", **values)
            anchor = current[-1] if current else result[-1] if result else old[0] if old else None
            if anchor:
                row["block"] = anchor["block"]
            result.append(row)
        if ladder_only:
            result.extend(current[len(wanted):])
    if len(result)>100:
        raise d.Clarify(f"{name}合计超过一百组。整批未修改。")
    return result


def _summary(ctx, updated, plan):
    parts = []
    if "warmup" in plan:
        parts.append(f'热身 {len(plan["warmup"])} 组')
    for role in ("top","work","backoff"):
        if role in plan:
            dose = plan[role][0]
            prefix = "" if role=="work" else sheet.PHASES[role] + " "
            parts.append(f"{prefix}{dose.weight:g}kg {len(plan[role])}×{dose.reps}")
    return sheet.display(updated[0],ctx.catalog) + "　" + "，".join(parts)


def change_sequence(ctx, raw):
    """Build everything in memory, keeping the previous draft intact on any ambiguity."""
    text = normalize("NFKC", raw).lower().replace("✕","×")
    text = re.sub(r"(?<=\d)\s*[x*]\s*(?=\d)", "×", text)
    text = re.sub(r"(?m)^[ \t]*(?:[-•·*]|\d{1,2}[.、)])\s*(?=[^\d\s])", "", text)
    text = re.sub(r"(?:kg|千克|公斤)\s*[x*]\s*(?=\d)", "kg×", text)
    text = re.sub(r"组\s*[x*]\s*(?=\d)", "组×", text)
    text = re.sub(r"[,。\s]*(?:再)?(?:给我|要|顺便)?(?:可复制的?|复制版|文字版|纯文字|导出文字)[。!]*$", "", text)
    hits = d.exercise_mentions(text, ctx.catalog)
    if not hits or not _intro(d.clean(text[:hits[0][1]])):
        raise d.Clarify("请在每段前写动作名，例如「硬拉」换行列出热身，再换行写「120kg 4×5」。整批未修改。")
    items = list(ctx.items)
    seen, focus, summary = set(), [], []
    for i, (eid, pos, name) in enumerate(hits):
        end = hits[i+1][1] if i+1 < len(hits) else len(text)
        if eid in seen or eid not in ctx.catalog:
            raise d.Clarify(f"请将{name}的各档合写在同一动作名下，整批未修改。")
        seen.add(eid)
        doses = _read(name, text[pos+len(name):end])
        indices = [j for j,r in enumerate(items) if r["exerciseId"] == eid]
        old = [items[j] for j in indices]
        if (indices and indices[-1]-indices[0]+1 != len(indices)
                or len({r.get("technique",{}).get("variant") for r in old})>1
                or any(r["measure"]!="reps" or r.get("side") or _role(r) not in _ORDER for r in old)
                or [_ORDER.index(_role(r)) for r in old] != sorted(_ORDER.index(_role(r)) for r in old)):
            raise d.Clarify(f"{name}有不同段落、侧别或计量方式，请在训练单里选行核对。整批未修改。")
        plan, ladder_only = _prescription(ctx, name, doses, old)
        updated = _build(ctx, name, eid, old, plan, ladder_only)
        if list(map(sheet.fields, old)) == list(map(sheet.fields, updated)):
            continue
        start = indices[0] if old else len(items)
        items[start:start+len(old)] = updated
        focus.extend(r["key"] for r in updated if not r["done"] and _role(r) in plan)
        summary.append(_summary(ctx, updated, plan))
    if not summary:
        raise d.Clarify("这份清单和当前训练单一致，没有重复增加组数。")
    ctx.state["focus"] = focus
    return items, "\n".join(summary)
