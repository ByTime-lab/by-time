"""Read only busy spans from a local iCalendar file. Never retain event text or URLs."""
from datetime import datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _instant(field):
    params, value = field
    if re.fullmatch(r'[0-9]{8}',value):
        return datetime.strptime(value,'%Y%m%d'), True
    if not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z?',value):
        raise ValueError('日历时间格式不受支持。')
    stamp = datetime.strptime(value.rstrip('Z'),'%Y%m%dT%H%M%S')
    zone = next((p[5:].strip('"') for p in params if p.upper().startswith('TZID=')),None)
    if zone and value.endswith('Z'):
        raise ValueError('日历时区冲突。')
    if zone or value.endswith('Z'):
        if zone in ('Asia/Shanghai','China Standard Time') and stamp.year>=1992:
            tz = timezone(timedelta(hours=8))
        elif zone in (None,'UTC','Etc/UTC'):
            tz = timezone.utc
        else:
            try:
                tz = ZoneInfo(zone)
            except (ValueError, ZoneInfoNotFoundError, OSError):
                raise ValueError('本机不支持该日历时区，请导出世界协调时版本。') from None
            if stamp.replace(tzinfo=tz,fold=0).utcoffset()!=stamp.replace(tzinfo=tz,fold=1).utcoffset():
                raise ValueError('日历时间处于夏令时切换区间，请导出世界协调时版本。')
        stamp = stamp.replace(tzinfo=tz).astimezone().replace(tzinfo=None)
    return stamp,False


def parse(text):
    if not isinstance(text,str) or len(text)>1024*1024:
        raise ValueError('请使用一兆字节以内的日历文件。')
    lines = re.sub(r'\r?\n[ \t]','',text.lstrip('\ufeff').strip()).splitlines()
    if not lines or lines[0].upper()!='BEGIN:VCALENDAR' or lines[-1].upper()!='END:VCALENDAR':
        raise ValueError('请使用标准日历文件。')
    spans, skipped, event, nested = set(),0,None,0
    for line in lines[1:-1]:
        name,sep,value = line.partition(':')
        key,*params = name.split(';')
        key = key.upper()
        if key=='BEGIN' and value.upper()=='VFREEBUSY':
            raise ValueError('请导入包含单次日程事件的日历，暂不支持独立忙闲报告。')
        if key=='BEGIN' and value.upper()=='VEVENT':
            if event is not None:
                raise ValueError('日历事件结构异常。')
            event = {}
        elif event is None:
            continue
        elif key=='BEGIN':
            nested+=1
        elif key=='END' and nested:
            nested-=1
        elif nested:
            continue
        elif key=='END' and value.upper()=='VEVENT':
            item,event=event,None
            if (item.get('TRANSP',([],''))[1].upper()=='TRANSPARENT' or
                item.get('STATUS',([],''))[1].upper()=='CANCELLED' or
                item.get('X-MICROSOFT-CDO-BUSYSTATUS',([],''))[1].upper()=='FREE'):
                skipped+=1
                continue
            if set(item) & {'RRULE','RDATE','EXDATE','RECURRENCE-ID','DURATION'}:
                raise ValueError('暂不支持重复事件或仅标时长的事件，请展开为有起止时间的单次事件。')
            if 'DTSTART' not in item:
                raise ValueError('日历缺少开始时间。')
            try:
                start,all_day = _instant(item['DTSTART'])
                if 'DTEND' in item:
                    end,whole = _instant(item['DTEND'])
                    if whole!=all_day:
                        raise ValueError('日历起止类型不一致。')
                elif all_day:
                    end = start+timedelta(days=1)
                else:
                    skipped+=1
                    continue
            except (OverflowError,OSError,ValueError) as exc:
                if isinstance(exc,ValueError) and str(exc).endswith('。'):
                    raise
                raise ValueError('请核对日历日期或时间。') from None
            if start>=end or (end-start).days>366 or start.year<1900 or end.year>9998:
                raise ValueError('请核对日程的起止日期。')
            spans.add((start.isoformat(),end.isoformat()))
            if len(spans)>2000:
                raise ValueError('一次最多导入两千个忙碌时段。')
        elif sep and key in {'DTSTART','DTEND','TRANSP','STATUS','RRULE','RDATE','EXDATE','RECURRENCE-ID','DURATION','X-MICROSOFT-CDO-BUSYSTATUS'}:
            event[key]=(params,value)
    if event is not None or nested:
        raise ValueError('日历事件未结束。')
    return sorted(spans), skipped
