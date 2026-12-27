"""Local consent revision shared by previews. Contains no account or device values."""

STAMP_TABLE = """
CREATE TABLE IF NOT EXISTS diary_grant_stamps(
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    version TEXT NOT NULL
);
"""
SCHEMA = STAMP_TABLE + """
INSERT INTO diary_grant_stamps SELECT user_id,lower(hex(randomblob(16))) FROM diary_consent
 WHERE NOT EXISTS (SELECT 1 FROM diary_grant_stamps WHERE user_id=diary_consent.user_id);
"""

# A device exchange may update checked/revision/generation many times an hour.
# Only a change to authority, including a pending scope edit, invalidates drafts.
for _table, _fields in (("diary_consent", ("account", "origin", "granted")),
                        ("diary_auto", ("device", "first", "scopes")),
                        ("diary_policy", ("first", "scopes"))):
    for _event in ("INSERT", "UPDATE", "DELETE"):
        _ref = "OLD" if _event == "DELETE" else "NEW"
        _change = " OR ".join(f"OLD.{field} IS NOT NEW.{field}" for field in _fields)
        SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS grant_stamp_{_table}_{_event} AFTER {_event} ON {_table}
{"WHEN " + _change if _event == "UPDATE" else ""}
BEGIN
    INSERT INTO diary_grant_stamps VALUES({_ref}.user_id,lower(hex(randomblob(16))))
    ON CONFLICT(user_id) DO UPDATE SET version=excluded.version;
END;
"""


def stamp(db, uid):
    row = db.execute("SELECT version FROM diary_grant_stamps WHERE user_id=?", (uid,)).fetchone()
    return row[0] if row else None


def changing(db, uid):
    return db.execute("SELECT 1 FROM diary_policy WHERE user_id=?", (uid,)).fetchone() is not None


def journal_version(db, uid):
    """Local form precondition only. Never a proof of identity or a sync credential."""
    from .diary_sync import digest
    return stamp(db, uid) or digest([uid, "local"])[:32]


def current(db, uid, data):
    # Only profiles with no grant history can accept pre-versioned local forms.
    if "journalVersion" not in data:
        return stamp(db, uid) is None
    return data["journalVersion"] == journal_version(db, uid)
