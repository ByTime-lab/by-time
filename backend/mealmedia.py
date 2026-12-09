"""Local photo storage and day-organized downloads for a single profile."""
from collections import defaultdict
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

SCHEMA = """
CREATE TABLE IF NOT EXISTS meal_photo_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    allowed INTEGER NOT NULL CHECK(allowed IN(0,1))
);
CREATE TABLE IF NOT EXISTS meal_photos (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL,
    digest TEXT NOT NULL,
    mime TEXT NOT NULL,
    content BLOB NOT NULL,
    UNIQUE(user_id,date,digest)
);
CREATE INDEX IF NOT EXISTS ix_meal_photos_day ON meal_photos(user_id,date);
"""
MAX_FILE = 5 * 1024 * 1024
EXTENSIONS = {"image/jpeg":"jpg","image/png":"png","image/webp":"webp"}


def consent(db,uid):
    row=db.execute("SELECT allowed FROM meal_photo_settings WHERE user_id=?",(uid,)).fetchone()
    return bool(row[0]) if row else None


def set_consent(db,uid,allowed):
    db.execute(
        "INSERT INTO meal_photo_settings VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET allowed=excluded.allowed",
        (uid,int(allowed)),
    )


def list_images(db,uid):
    return [dict(id=row["id"],date=row["date"]) for row in db.execute(
        "SELECT id,date FROM meal_photos WHERE user_id=? ORDER BY date,id",(uid,)
    )]


def validate_image(mime,body):
    if not 16<=len(body)<=MAX_FILE:
        raise ValueError("照片大小无效，请选择五兆字节以内的图片。")
    if mime=="image/jpeg" and body[:3]==b"\xff\xd8\xff" and body.endswith(b"\xff\xd9"):
        return
    if mime=="image/png" and body.startswith(b"\x89PNG\r\n\x1a\n") and body[12:16]==b"IHDR":
        return
    if mime=="image/webp" and body[:4]==b"RIFF" and body[8:12]==b"WEBP":
        return
    raise ValueError("图片格式不受支持，请选择常见的照片文件。")


def save(db,uid,day,mime,body):
    validate_image(mime,body)
    digest=sha256(body).hexdigest()
    existing=db.execute("SELECT id FROM meal_photos WHERE user_id=? AND date=? AND digest=?",(uid,day,digest)).fetchone()
    if existing:
        return existing[0]
    result=db.execute("INSERT INTO meal_photos(user_id,date,digest,mime,content) VALUES (?,?,?,?,?)",(uid,day,digest,mime,body))
    return result.lastrowid


def archive(db,uid,meals,sink,first=None,last=None):
    meals_by_date=defaultdict(list)
    for meal in meals:
        meals_by_date[meal["date"]].append(meal)
    query="SELECT id,date,mime,content FROM meal_photos WHERE user_id=?"
    args=[uid]
    if first:
        query+=" AND date>=?"
        args.append(first)
    if last:
        query+=" AND date<=?"
        args.append(last)
    photo_days=set()
    with ZipFile(sink,"w",compression=ZIP_DEFLATED) as output:
        for photo in db.execute(query+" ORDER BY date,id",args):
            day=photo["date"]
            photo_days.add(day)
            name=f"{day}/照片-{photo['id']}.{EXTENSIONS[photo['mime']]}"
            output.writestr(name,photo["content"],compress_type=ZIP_STORED)
        for day in sorted(photo_days|meals_by_date.keys()):
            lines=[day+" 饮食日记",""]
            for meal in meals_by_date[day]:
                lines.append(meal["name"])
                if meal.get("dishes"):
                    for dish in meal["dishes"]:
                        grams=dish.get("portionGrams")
                        lines.append(dish["name"]+(f"  {grams:g} 克" if grams is not None else ""))
                else:
                    lines.extend(meal["dishNames"] or ["待补菜名"])
                if meal["items"]:
                    qualifier="合计约 " if meal["totalsKnown"] else "已估算部分约 "
                    lines.append(f"{qualifier}{meal['totals']['kcal']:g} 千卡")
                else:
                    lines.append("能量未估算")
                lines.append("")
            if not meals_by_date[day]:
                lines.append("当天保存了照片。")
            output.writestr(f"{day}/饮食记录.txt","\ufeff"+"\r\n".join(lines)+"\r\n")
        output.writestr("说明.txt","\ufeff步时饮食日记\r\n每个日期包含菜品文字记录及该日已授权保存的照片。\r\n")
