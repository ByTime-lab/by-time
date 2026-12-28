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


# Persist no medical, nutrition or profile values in the version index.
# Even an edit followed by a restore must invalidate a stale open form.
SCHEMA += """
CREATE TABLE IF NOT EXISTS personal_revisions(
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    profile TEXT NOT NULL, recovery TEXT NOT NULL
);
INSERT INTO personal_revisions SELECT id,lower(hex(randomblob(16))),lower(hex(randomblob(16))) FROM users
 WHERE NOT EXISTS (SELECT 1 FROM personal_revisions WHERE user_id=users.id);
"""
for _table in ("user_profiles", "diary_personal_fields", "energy_targets",
               "meal_macro_targets", "meal_macro_confirmations", "diary_macro_changes",
               "diary_target_coverage", "diary_target_modes", "body_metrics"):
    _field = "recovery" if _table == "body_metrics" else "profile"
    for _event in ("INSERT", "UPDATE", "DELETE"):
        _ref = "OLD" if _event == "DELETE" else "NEW"
        _when = "WHEN OLD.data IS NOT NEW.data" if _event == "UPDATE" and _table in ("body_metrics","user_profiles") else ""
        SCHEMA += f"""
CREATE TRIGGER IF NOT EXISTS personal_rev_{_table}_{_event} AFTER {_event} ON {_table}
{_when}
BEGIN
    INSERT INTO personal_revisions VALUES({_ref}.user_id,lower(hex(randomblob(16))),lower(hex(randomblob(16))))
    ON CONFLICT(user_id) DO UPDATE SET {_field}=excluded.{_field};
END;
"""


def profile_revision(db, uid, *, planning=False):
    """Bind the form to this local day and grant. No personal fields leave the database."""
    from datetime import date
    from .diary_sync import digest
    row = db.execute("SELECT profile,recovery FROM personal_revisions WHERE user_id=?", (uid,)).fetchone()
    if not row:
        raise ValueError("个人档案缺少版本信息，请重新打开。")
    return digest([uid, date.today().isoformat(), journal_version(db, uid),
                   row[0], row[1] if planning else None])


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
