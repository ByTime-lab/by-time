"""The program must never leave a partially installed journal after an interrupted upgrade."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import focus_clock
from backend.store import Store


class StoreUpgrade(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "isolated.sqlite3"

    def objects(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'")}

    def test_first_open_interrupted_during_schema_creation_leaves_no_partial_tables(self):
        with patch.object(focus_clock, "SCHEMA", focus_clock.SCHEMA + "\nCREATE TABLE broken (;"):
            with self.assertRaises(sqlite3.OperationalError):
                Store(self.path)
        self.assertEqual(len(self.objects()), 0)
        self.assertIn("meals", self.reopen())

    def test_failed_initialization_rolls_back_old_schema_and_keeps_local_rows(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE users (id INTEGER PRIMARY KEY, mode TEXT UNIQUE NOT NULL);
                CREATE TABLE user_profiles (user_id INTEGER PRIMARY KEY REFERENCES users(id), data TEXT NOT NULL);
                INSERT INTO users VALUES (2, 'personal');
                INSERT INTO user_profiles VALUES (2, '{"energyTarget":2175,"name":"样例"}');
            """)
        original = self.objects()
        with patch("backend.store.name_demo_dishes", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                Store(self.path)
        self.assertEqual(len(self.objects()), len(original))
        self.assertSetEqual(self.objects(), original)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT * FROM users").fetchall(), [(2,"personal")])
            self.assertEqual(db.execute("SELECT * FROM user_profiles").fetchall(),
                             [(2,'{"energyTarget":2175,"name":"样例"}')])
        self.reopen()
        with closing(Store(self.path).connect()) as db:
            profile = Store.read_profile(db, 2)
            self.assertEqual((profile["name"],profile["energyTarget"]), ("样例",2175))

    def reopen(self):
        for _ in range(2):
            with closing(Store(self.path).connect()) as db:
                self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(db.execute("SELECT count(*) FROM meals WHERE user_id=1").fetchone()[0], 21)
                self.assertEqual(db.execute("SELECT count(*) FROM meals WHERE user_id=2").fetchone()[0], 0)
        return self.objects()
