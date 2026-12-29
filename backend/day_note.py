"""Extract editable fields from a short local note. No storage, model or write access."""
import math
import re
from unicodedata import normalize

from . import day_choices, next_training

_HOUR = re.compile(
    r"(?P<period>早上|上午|中午|下午|今早|今晚|傍晚|晚上)?(?<![\d.])"
    r"(?P<hour>\d{1,2}|[一二两三四五六七八九十]{1,3})"
    r"(?::(?P<minutes>\d{2})(?!\d)|[点时](?P<suffix>半|一刻|三刻|[一二两三四五六七八九十0-9]{1,3}分?)?)")
_END = re.compile(r"开到|(?:会|加班|忙).*?(?:到|至)|散会|结束|会后")
_BUSY = re.compile(r"开会|会议|散会|会开到|有会|加班|忙到")
_NO_MEETING = re.compile(r"不(?:再|用|必)?开会|无需开会|没(?:有)?会|会议?(?:取消|不开)|取消会议?")
_NO_SLEEP_LOG = re.compile(r"(?:(?:别|不|不必|不用|不要)记(?:录|下)?(?:昨晚的?)?睡|睡眠.*(?:别|不|不必|不用|不要)记)")
_UNCERTAIN = re.compile(r"不确定|不确认|不清楚|记不清|没定|待定|不知道")
_EXERCISE = re.compile(r"(?:优先保留|保留|主项是?|优先练)(.+)$|^(.+?)(?:先别动|留着|保留|优先)$")
_TRAIN = re.compile(r"训练|开练|健身|练|改成|改到|推迟到|开始|只剩|只有|还有|还剩|剩下|可用|最多|能用")
_DENY = re.compile(r"别练|取消|不要|不用|不留|不练|不改|不想|不打算|不是|没睡|无须|不必|如果|假设|要是|可能|预计|大概|差不多|打算睡|想睡|计划睡|准备睡|能睡|打算补")
_RANGE = re.compile(r"\d[.~\-]+\d+[-~]|(?:到|至|或|还是|左右|~|—|–|[-+])")
_OFF_DAY = re.compile(r"后天|明天|明早|明晚|下周|下个星期|上周|前天|前晚|昨天(?:早|下午|训练)|\d+月\d+日|\d+[-/]\d+[-/]\d+")
_LABEL = {"sleep":"睡眠","minutes":"训练时长","clock":"开始时间","keep":"保留动作","commute":"通勤时长",
          "meeting":"会议时间","lockDinner":"晚餐时间"}


def _clock(match):
    hour=next_training._text_number(match["hour"])
    word=match["suffix"] or ""
    if word in ("半","一刻","三刻"):
        minute={"半":30,"一刻":15,"三刻":45}[word]
    else:
        minute=next_training._text_number(match["minutes"] or word.rstrip("分") or "0")
    if not (0<=hour<=23 and 0<=minute<=59):
        raise ValueError
    period=match["period"]
    if period in ("中午","下午","傍晚","晚上","今晚") and 1<=hour<12:
        hour+=12
    if period in ("早上","上午","今早") and hour>=12:
        raise ValueError
    if not period and not match["minutes"] and 1<=hour<=11:
        raise ValueError
    return f"{int(hour):02}:{int(minute):02}"


def _duration(clause):
    # Use the same hour and minute grammar as the next-session editor.
    if next_training.TIME_RANGE.search(clause) or _RANGE.search(clause):
        raise ValueError
    times=[]
    def hours(match):
        amount=next_training._text_number(match["amount"])
        extra=next_training._text_number(match["extra"] or "0")
        if extra>=60 or (match["half"] and match["suffix"]):
            raise ValueError
        times.append(amount*60+extra+(30 if match["half"] or match["suffix"] else 0))
        return ""
    remaining=next_training.HOURS.sub(hours,clause)
    times.extend(next_training._text_number(m["amount"]) for m in next_training.MINUTES.finditer(remaining))
    if len(times)!=1 or not math.isfinite(times[0]) or not float(times[0]).is_integer():
        raise ValueError
    return int(times[0])


def describe(raw, rows):
    if not isinstance(raw,str) or not raw.strip() or len(raw)>300:
        raise ValueError("请用三百字以内描述今天的变化。")
    note=re.sub(r"[ \t\u3000]+","",normalize("NFKC",raw))
    parts=re.split(r"[,、。;!?\n]+",note)
    if _OFF_DAY.search(note) or any("昨天" in p and ("睡" not in p or _BUSY.search(p)) for p in parts):
        return dict(fields={},unresolved=["日期"])
    available={w["exerciseId"]:w["name"] for w in rows if w.get("phase") not in ("warmup","mobility")
               and not w.get("done") and not w.get("failed") and w["completedSets"]<w["sets"]}
    result,missed,removed={},set(),set()

    def put(key,value):
        if key in missed or key in removed:
            return
        if key=="meeting" and key in result and not (
                set(result[key])&set(value) and any(v!=result[key].get(k,v) for k,v in value.items())):
            value={**result[key],**value}
        elif key in result and result[key]!=value:
            unclear(key)
            return
        try:
            result[key]=day_choices.constraints({key:value})[key]
        except ValueError:
            unclear(key)

    def unclear(key):
        result.pop(key,None)
        if key not in removed:
            missed.add(key)

    def retract(key):
        result.pop(key,None)
        missed.discard(key)
        removed.add(key)

    previous=None
    for part in parts:
        if not part:
            continue
        # Explicit retractions dominate earlier values. Never turn an
        # uncertain second clause into an unrelated training duration.
        if _NO_SLEEP_LOG.search(part):
            retract("sleep")
        if _NO_MEETING.search(part):
            retract("meeting")
        sleeping=bool(re.search("睡|昨夜",part))
        busy=bool(_BUSY.search(part))
        meal=bool(re.search("晚餐|晚饭",part))
        moving=bool(re.search("通勤|路上|路程|车程|单程",part))
        times=list(_HOUR.finditer(part))
        duration=bool(re.search("小时|分钟|钟头",part))
        if previous=="sleep" and duration and re.match(r"或|还是|也许|可能",part) and not _TRAIN.search(part):
            sleeping=True
        if previous=="meeting" and _END.search(part) and not _TRAIN.search(part):
            busy=True
        previous="sleep" if sleeping else "meeting" if busy else None
        if meal:
            if re.search("别动|不动|不变|保持|固定|别改|不要改",part) and not times:
                put("lockDinner",True)
            elif times or duration:
                unclear("lockDinner")
            continue
        if sleeping:
            if _UNCERTAIN.search(part):
                unclear("sleep")
                continue
            if duration:
                try:
                    if _DENY.search(part) or times or not re.search("昨晚|昨夜|昨儿|睡了|睡眠|只睡|睡够",part):
                        raise ValueError
                    put("sleep",_duration(part)/60)
                except ValueError:
                    unclear("sleep")
            continue
        if busy:
            try:
                if duration or _DENY.search(part) or _UNCERTAIN.search(part) or len(times)>2 or re.search("或|还是|大约",part):
                    raise ValueError
                if len(times)==2:
                    put("meeting",dict(start=_clock(times[0]),end=_clock(times[1])))
                elif len(times)==1:
                    put("meeting",{"end" if _END.search(part) else "start":_clock(times[0])})
                else:
                    put("meeting",{})
            except ValueError:
                unclear("meeting")
            continue
        if times:
            try:
                if len(times)!=1 or _DENY.search(part) or moving or not _TRAIN.search(part):
                    raise ValueError
                put("clock",_clock(times[0]))
            except ValueError:
                unclear("clock")
        if duration:
            key="commute" if moving else "minutes"
            try:
                if _DENY.search(part) or (not moving and not _TRAIN.search(part)) or "往返" in part:
                    raise ValueError
                put(key,_duration(_HOUR.sub("",part)))
            except ValueError:
                unclear(key)
        if exercise:=_EXERCISE.search(part):
            name=exercise[1] or exercise[2]
            options=[i for i,n in available.items() if n==name] or [
                i for i,n in available.items() if len(name)>=2 and name in n]
            if len(options)==1 and not _DENY.search(part):
                put("keep",options[0])
            else:
                unclear("keep")
    if not result and not missed:
        return dict(fields={},unresolved=["训练条件"])
    return dict(fields=result,unresolved=[v for k,v in _LABEL.items() if k in missed])
