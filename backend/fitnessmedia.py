"""Local-only fitness photo storage, separate from food and model inputs."""
from hashlib import sha256
from zipfile import ZIP_STORED, ZipFile

from .mealmedia import validate_image


MIME = "image/jpeg"
SCHEMA = """
CREATE TABLE IF NOT EXISTS fitness_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    date TEXT NOT NULL,
    digest TEXT NOT NULL,
    content BLOB NOT NULL,
    UNIQUE(user_id,date,digest)
);
CREATE INDEX IF NOT EXISTS ix_fitness_photos_day ON fitness_photos(user_id,date,id);
"""


def validate_jpeg(content):
    validate_image(MIME, content)
    position = 2
    dimensions = None
    while position + 4 <= len(content) and content[position] == 0xff:
        position += 1
        while position < len(content) and content[position] == 0xff:
            position += 1
        if position + 3 > len(content):
            break
        marker = content[position]
        start = position + 1
        size = int.from_bytes(content[start:start + 2], "big")
        end = start + size
        if size < 2 or end > len(content) - 2:
            break
        if marker in (0xc0, 0xc2) and size >= 8:
            height = int.from_bytes(content[start + 3:start + 5], "big")
            width = int.from_bytes(content[start + 5:start + 7], "big")
            dimensions = (width, height)
        if marker == 0xda and dimensions and all(1 <= value <= 1920 for value in dimensions):
            return
        position = end
    raise ValueError("无法读取照片尺寸，请在步时重新选择或先转换照片。")


def save(db, uid, day, content):
    validate_jpeg(content)
    digest = sha256(content).hexdigest()
    db.execute(
        "INSERT INTO fitness_photos(user_id,date,digest,content) VALUES (?,?,?,?) "
        "ON CONFLICT(user_id,date,digest) DO NOTHING", (uid, day, digest, content),
    )
    row = db.execute(
        "SELECT id FROM fitness_photos WHERE user_id=? AND date=? AND digest=?", (uid, day, digest),
    ).fetchone()
    return {"id": row["id"], "date": day, "mime": MIME}


def _selected(db, uid, first, last, *, include_content=False):
    columns = "id,date,content" if include_content else "id,date"
    sql = f"SELECT {columns} FROM fitness_photos WHERE user_id=?"
    args = [uid]
    for condition, bound in ((" AND date>=?", first), (" AND date<=?", last)):
        if bound is not None:
            sql += condition
            args.append(bound)
    return db.execute(sql + " ORDER BY date,id", args)


def list_images(db, uid, first, last):
    return {
        "items": [dict(row, mime=MIME) for row in _selected(db, uid, first, last)],
        "dates": [dict(row) for row in db.execute(
            "SELECT date,count(*) AS count FROM fitness_photos WHERE user_id=? GROUP BY date ORDER BY date", (uid,),
        )],
    }


def get_photo(db, uid, photo_id):
    return db.execute("SELECT content FROM fitness_photos WHERE user_id=? AND id=?", (uid, photo_id)).fetchone()


def delete_photo(db, uid, photo_id):
    return db.execute("DELETE FROM fitness_photos WHERE user_id=? AND id=?", (uid, photo_id)).rowcount


def archive(db, uid, first, last, sink):
    with ZipFile(sink, "w", compression=ZIP_STORED) as zipped:
        for row in _selected(db, uid, first, last, include_content=True):
            zipped.writestr(f"{row['date']}/健身照片-{row['id']}.jpg", row["content"])
        zipped.writestr("说明.txt", "\ufeff步时健身相册\r\n每个日期包含当天保存的健身照片。\r\n")
