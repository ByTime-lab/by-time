"""Dated training intentions. Only canonical labels survive import, never a pasted conversation."""
from datetime import date, timedelta
import re

from . import training_dialogue as language
from .diary_sync import digest
from .workout_sets import StaleWorkout

_DAY = re.compile(
    r"(?<![\d./-])(?:(?P<year>\d{4})[年./-])?(?P<month>\d{1,2})[月./-](?P<day>\d{1,2})"
    r"(?!\d)(?:日|号|(?![./\d×x*]|公斤|kg|千克|分钟|秒|次|组|分|级|%))|"
    r"(?P<relative>大后天|明天|明日|后天|今天|今日|昨天|昨日|前天)|"
    r"(?P<week>本|这|下下|下|上)?(?:周|星期)(?P<weekday>[一二三四五六日天])")
_OFFSETS = {"前天": -2, "昨天": -1, "昨日": -1, "今天": 0, "今日": 0, "明天": 1,
            "明日": 1, "后天": 2, "大后天": 3}
_LABELS = (
    ("休息日", r"完全休息|休息日|不训练|全天休息|^休息$"),
    ("恢复日", r"主动恢复|轻松恢复|恢复日|恢复性训练|恢复训练|轻活动|^恢复$"),
    ("深蹲", r"深蹲|蹲日"), ("卧推", r"卧推|推胸"), ("硬拉", r"硬拉"),
    ("背部", r"背部|练背|拉日"), ("胸部", r"胸部|练胸"), ("肩部", r"肩部|练肩"),
    ("腿部", r"腿部|练腿|下肢"), ("核心", r"核心"), ("步行", r"步行|散步|慢走"),
    ("活动度", r"活动度|灵活性"))
_AMBIGUOUS = re.compile(r"[?？]|如果|是否|还是|可能|或者|考虑|假如|不确定|取消|不要|别做|疼|痛|不适|已练|已完成|练完|做完|不做|不练|不是")
INVALID = "请每行写一个明确日期和安排，例如「1月3日 恢复日 25分钟」。不确定的安排请先删去。"


def matches(text):
    return [m for m in _DAY.finditer(text)
            if not (m["month"] and re.search(r"(?:rpe|rir|强度|重量|体重)(?:是|为|到)?$",text[:m.start()]))]


def resolve(match, selected, today):
    """Unqualified month/day follows the nearest year of the displayed date."""
    anchor, now = date.fromisoformat(selected), date.fromisoformat(today)
    if match["relative"]:
        value = now + timedelta(days=_OFFSETS[match["relative"]])
    elif match["weekday"]:
        start = now - timedelta(days=now.weekday())
        shift = {"上": -1, "下": 1, "下下": 2}.get(match["week"], 0)
        value = start + timedelta(weeks=shift, days=min(6,"一二三四五六日天".index(match["weekday"])))
    else:
        year, month, day = match["year"], int(match["month"]), int(match["day"])
        if not year:
            year = anchor.year + (month-anchor.month < -6) - (month-anchor.month > 6)
        value = date(int(year), month, day)
    if not 1900 <= value.year <= 9998:
        raise ValueError(INVALID)
    return value.isoformat()


def entries(db, uid, first, last):
    return [dict(date=r[0], goal=r[1], minutes=r[2]) for r in db.execute(
        "SELECT day,goal,minutes FROM training_chat_outline WHERE user_id=? AND day BETWEEN ? AND ? ORDER BY day",
        (uid,first,last))]


def window(ctx, before=7, after=28):
    day = date.fromisoformat(ctx.day)
    return entries(ctx.db, ctx.uid, (day-timedelta(days=before)).isoformat(),
                   (day+timedelta(days=after)).isoformat())


def title(row):
    return row["goal"] + (f' · {row["minutes"]} 分钟' if row["minutes"] else "")


def parse(ctx, raw):
    if not isinstance(raw,str) or not 1 <= len(raw) <= 3200:
        raise ValueError("请一次接入一到五十六天的安排，最多三千二百字。")
    rows, seen = [], set()
    for line in re.split(r"[\r\n;；]+|[，,](?=\s*(?:\d{1,4}[月年./-]|明天|后天|今天|(?:下|本)?周[一二三四五六日天]))",raw.strip()):
        if not line.strip():
            continue
        text = language.clean(line).strip("-*•")
        text = re.sub(r"(?<=[\d日号])\((?:星期|周)[一二三四五六日天]\)", "", text)
        days = matches(text)
        if len(days)!=1 or _AMBIGUOUS.search(text):
            raise ValueError(INVALID)
        try:
            target = resolve(days[0],ctx.day,ctx.today)
        except (ValueError, OverflowError):
            raise ValueError(INVALID) from None
        if target in seen:
            raise ValueError("同一天有多条安排，请合成一行再核对。")
        seen.add(target)
        if target<ctx.today or abs((date.fromisoformat(target)-date.fromisoformat(ctx.day)).days)>90:
            raise ValueError("只接入今天及未来的安排，日期请选在当前训练日期前后九十天内。")
        detail = text[days[0].end():].strip("，,:|。-")
        durations = re.findall(r"(?<![.\d])(\d{1,3})(?:分钟|min)",detail)
        minutes = int(durations[0]) if durations else None
        if (len(durations)>1 or minutes is not None and not 5<=minutes<=240
                or re.search(r"公斤|kg|千克|[×*]|[0-9](?:组|次|秒|小时)|rpe|rir",detail)):
            raise ValueError("周安排只记训练方向和可选的 5 至 240 分钟。具体动作组次请在当天训练单核对。")
        detail = re.sub(r"\d+(?:分钟|min)", "", detail).strip("，,:|。-")
        labels = [label for label, pattern in _LABELS if re.search(pattern,detail)]
        if (not labels or len(labels)>4 or "休息日" in labels and (len(labels)>1 or minutes)
                or "恢复日" in labels and set(labels)-{"恢复日","活动度","步行"}):
            raise ValueError(INVALID)
        rows.append(dict(date=target,goal="＋".join(labels),minutes=minutes))
    if not 1 <= len(rows) <= 56:
        raise ValueError("每次可接入一到五十六天。")
    return sorted(rows,key=lambda x:x["date"])


def manage(ctx, data):
    """Bind confirmations to the parsed preview and the exact days being replaced."""
    action = data["action"]
    if action=="outline-remove":
        day = data.get("day")
        if not isinstance(day,str) or not any(r["date"]==day for r in window(ctx,7,90)):
            raise ValueError("请重新核对要移除的日期。")
        rows = [dict(date=day)]
    else:
        rows = parse(ctx,data.get("text"))
    changes = []
    for row in rows:
        old = entries(ctx.db,ctx.uid,row["date"],row["date"])
        changes.append(dict(row, previous=old[0] if old else None))
    token = digest(["training-outline/1",ctx.uid,ctx.day,changes])
    if action=="outline-preview":
        return dict(outlinePreview=changes,token=token)
    if data.get("confirm") is not True or data.get("token")!=token:
        raise StaleWorkout("周安排已变化，请重新核对。")
    for row in rows:
        if action=="outline-remove":
            ctx.db.execute("DELETE FROM training_chat_outline WHERE user_id=? AND day=?",(ctx.uid,row["date"]))
        else:
            ctx.db.execute("INSERT OR REPLACE INTO training_chat_outline VALUES(?,?,?,?)",
                           (ctx.uid,row["date"],row["goal"],row["minutes"]))
    return len(rows)


def visible(ctx):
    return [dict(row,token=digest(["training-outline/1",ctx.uid,ctx.day,
                 [dict(date=row["date"],previous=row)]])) for row in window(ctx,7,90)]
