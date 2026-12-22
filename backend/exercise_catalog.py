"""Profile-local extensions to the shared, versioned exercise catalog."""
import re
from unicodedata import normalize, category

ID_OFFSET = 100_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS custom_exercises (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id),
    name TEXT NOT NULL, name_key TEXT NOT NULL, kind TEXT NOT NULL,
    body_part TEXT NOT NULL, equipment TEXT NOT NULL,
    UNIQUE(user_id, name_key)
);
"""


def key(name):
    return re.sub(r"\s+", "", normalize("NFKC", name)).casefold()


def entries(db, uid):
    return [dict(id=row["id"] + ID_OFFSET, name=row["name"], kind=row["kind"],
                 bodyPart=row["body_part"], equipment=row["equipment"], goals=[], custom=True)
            for row in db.execute("SELECT * FROM custom_exercises WHERE user_id=? ORDER BY id", (uid,))]


def register(db, uid, draft, catalog, aliases):
    """Only called as part of the confirmed import transaction."""
    if not isinstance(draft, dict) or set(draft) - {"name", "kind", "bodyPart", "equipment", "confirm"}:
        raise ValueError("请检查新动作的信息。")
    if draft.get("confirm") is not True:
        raise ValueError("请先确认添加新动作。")
    name = draft.get("name")
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 60
            or any(category(c).startswith("C") or c in "<>" for c in name)
            or not any(c.isalpha() for c in name)):
        raise ValueError("动作名应包含文字，不超过六十字，不含控制符或尖括号。")
    name = name.strip()
    normalized = key(name)
    metadata = {}
    for field, default in (("kind", "力量"), ("bodyPart", "未指定"), ("equipment", "未指定")):
        value = draft.get(field, default)
        if not isinstance(value, str) or value not in ({item[field] for item in catalog} | {default}):
            raise ValueError("请从已有类别、部位和器材中选择。")
        metadata[field] = value
    if normalized in aliases or any(key(e["name"]) == normalized for e in catalog):
        raise ValueError("动作已在基础库中，请直接选择已有动作。")
    previous = db.execute("SELECT * FROM custom_exercises WHERE user_id=? AND name_key=?", (uid, normalized)).fetchone()
    if previous:
        if (previous["kind"], previous["body_part"], previous["equipment"]) != (
                metadata["kind"], metadata["bodyPart"], metadata["equipment"]):
            raise ValueError("当前档案中有同名动作，分类不同。请重新匹配或更改名称。")
        return ID_OFFSET + previous["id"]
    ident = db.execute("INSERT INTO custom_exercises(user_id,name,name_key,kind,body_part,equipment) "
                       "VALUES(?,?,?,?,?,?)", (uid, name, normalized, metadata["kind"], metadata["bodyPart"],
                                               metadata["equipment"])).lastrowid
    return ID_OFFSET + ident
