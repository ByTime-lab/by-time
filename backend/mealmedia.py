"""Local photo storage and day-organized downloads for a single profile."""
from collections import defaultdict
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


def album_schema(table):
    """Upgrade both kinds of legacy rowid tables without copying any blobs.

    The old tables did not necessarily keep a sequence after deleting the
    highest row. Reserve a fresh high range, still exact in JS and within the
    15-digit route limit. Each album has its own number, never a user, date,
    digest, deleted-row list or path. Keep the maximum through bulk deletes.
    """
    if table not in ("meal_photos", "fitness_photos"):
        raise ValueError("相册类型无效。")
    return f"""
    CREATE TABLE IF NOT EXISTS album_sequences (
        album TEXT PRIMARY KEY, high_id INTEGER NOT NULL
    );
    INSERT OR IGNORE INTO album_sequences(album,high_id)
        VALUES ('{table}', (1 << 48) | (random() & ((1 << 48) - 1)));
    CREATE TRIGGER IF NOT EXISTS remember_deleted_{table} BEFORE DELETE ON {table}
    BEGIN
        UPDATE album_sequences SET high_id=max(high_id,OLD.id) WHERE album='{table}';
    END;
    """


def photo_id(db, table, uid, day, digest):
    """Return an existing ID for a retry, otherwise allocate under the write lock."""
    if table not in ("meal_photos", "fitness_photos"):
        raise ValueError("相册类型无效。")
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    same=db.execute(f"SELECT id FROM {table} WHERE user_id=? AND date=? AND digest=?",
                    (uid,day,digest)).fetchone()
    if same:
        return same[0],False
    # Newer album tables may have native AUTOINCREMENT history from before
    # this migration. Legacy databases consisting of rowid tables may not.
    seq=0
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone():
        seq=db.execute("SELECT coalesce(max(seq),0) FROM sqlite_sequence WHERE name=?",(table,)).fetchone()[0]
    high=db.execute(f"""SELECT max(high_id,?,coalesce((SELECT max(id) FROM {table}),0))
                        FROM album_sequences WHERE album=?""",(seq,table)).fetchone()
    if not high or not 0 < high[0] < 999_999_999_999_999:
        raise ValueError("相册编号不可用，请先检查本机相册。")
    key=high[0]+1
    db.execute("UPDATE album_sequences SET high_id=? WHERE album=?",(key,table))
    return key,True


SCHEMA = """
CREATE TABLE IF NOT EXISTS meal_photo_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    allowed INTEGER NOT NULL CHECK(allowed IN(0,1))
);
CREATE TABLE IF NOT EXISTS meal_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL,
    digest TEXT NOT NULL,
    mime TEXT NOT NULL,
    content BLOB NOT NULL,
    UNIQUE(user_id,date,digest)
);
CREATE INDEX IF NOT EXISTS ix_meal_photos_day ON meal_photos(user_id,date);
""" + album_schema("meal_photos")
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
    key,created=photo_id(db,"meal_photos",uid,day,digest)
    if created:
        db.execute("INSERT INTO meal_photos(id,user_id,date,digest,mime,content) VALUES (?,?,?,?,?,?)",
                   (key,uid,day,digest,mime,body))
    return key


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
