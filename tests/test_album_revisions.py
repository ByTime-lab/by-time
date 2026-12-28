"""Synthetic local albums. No HTTP connections, device files or model calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from backend import fitnessmedia, mealmedia
from backend.store import Store


FIRST, SECOND = "2024-04-10", "2024-04-11"
ALBUMS = ("meal_photos", "fitness_photos")


def sample(value):
    # The parser needs dimensions and a scan marker. No photograph is used.
    return bytes.fromhex("ffd8 ffc0 0008 08 0001 0001 01 ffda 0002") + bytes([value]) + bytes.fromhex("ffd9")


def add(db, name, value, day=FIRST, user=2):
    if name == "meal_photos":
        return mealmedia.save(db, user, day, "image/jpeg", sample(value))
    return fitnessmedia.save(db, user, day, sample(value))["id"]


class AlbumNumbers(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "synthetic.sqlite3"

    def test_legacy_ids_and_blobs_survive_migration_and_deleted_numbers_stay_retired(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            # Previous schemas had no sequence on meal photos. Exercise both
            # legacy albums, including a removed highest ID and no sqlite_sequence.
            db.executescript("""
                CREATE TABLE meal_photos(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,
                    digest TEXT,mime TEXT,content BLOB,UNIQUE(user_id,date,digest));
                CREATE TABLE fitness_photos(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,
                    digest TEXT,content BLOB,UNIQUE(user_id,date,digest));
            """)
            for name in ALBUMS:
                for key in (1,2):
                    values = (key,2,FIRST,sha256(sample(key)).hexdigest())
                    if name == "meal_photos":
                        values += ("image/jpeg",)
                    values += (sample(key),)
                    marks = ",".join("?" for _ in values)
                    db.execute(f"INSERT INTO {name} VALUES({marks})", values)
                db.execute(f"DELETE FROM {name} WHERE id=2")
            db.executescript(mealmedia.SCHEMA + fitnessmedia.SCHEMA)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone())
            for name in ALBUMS:
                self.assertEqual(add(db,name,1),1)
                fresh = add(db,name,2)
                self.assertGreater(fresh,2)
                self.assertEqual(db.execute(f"DELETE FROM {name} WHERE id=2 AND user_id=2").rowcount,0)
                self.assertEqual(db.execute(f"SELECT id,content FROM {name} ORDER BY id").fetchall(),
                                 [(1,sample(1)),(fresh,sample(2))])
        store = Store(self.path)
        with closing(store.connect()) as db, db:
            for name in ALBUMS:
                old = add(db,name,2)
                db.execute(f"DELETE FROM {name} WHERE id=?", (old,))
                new = add(db,name,2,SECOND)
                self.assertGreater(new,old)
                self.assertEqual(db.execute(f"SELECT content FROM {name} WHERE id=1").fetchone()[0],sample(1))

    def test_two_windows_cannot_read_or_delete_replacement_even_after_empty_restart(self):
        store = Store(self.path)
        with closing(store.connect()) as a, closing(store.connect()) as b:
            for name in ALBUMS:
                with a:
                    old = add(a,name,3)
                with b:
                    b.execute(f"DELETE FROM {name} WHERE id=? AND user_id=2", (old,))
                with closing(Store(self.path).connect()) as current, current:
                    replacement = add(current,name,3,SECOND)
                    self.assertLess(old,replacement)
                    self.assertLess(replacement,10**15)
                    self.assertEqual(add(current,name,3,SECOND),replacement)
                with a:
                    if name == "fitness_photos":
                        self.assertIsNone(fitnessmedia.get_photo(a,2,old))
                        self.assertFalse(fitnessmedia.delete_photo(a,2,old))
                        self.assertFalse(fitnessmedia.delete_photo(a,1,replacement))
                    else:
                        self.assertIsNone(a.execute("SELECT content FROM meal_photos WHERE user_id=2 AND id=?",
                                                    (old,)).fetchone())
                        self.assertFalse(a.execute("DELETE FROM meal_photos WHERE user_id=2 AND id=?",(old,)).rowcount)
                        self.assertNotEqual(add(a,name,3,SECOND,user=1),replacement)
                self.assertEqual(b.execute(f"SELECT content FROM {name} WHERE user_id=2 AND id=?",
                                           (replacement,)).fetchone()[0],sample(3))

    def test_native_sequences_highest_deleted_id_and_route_limit(self):
        store = Store(self.path)
        with closing(store.connect()) as db, db:
            for name in ALBUMS:
                last = 10**15 - 2
                # A native sequence may survive past all visible rows.
                add(db,name,1)
                db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (last,name))
                key = add(db,name,2)
                self.assertEqual(key,last+1)
                self.assertEqual(add(db,name,2),key)
                with self.assertRaises(ValueError):
                    add(db,name,3)
                self.assertEqual(db.execute(f"SELECT count(*) FROM {name}").fetchone()[0],2)

    def test_concurrent_retries_share_only_the_same_day_and_album(self):
        store = Store(self.path)
        for name in ALBUMS:
            barrier = Barrier(3)
            def save(day):
                with closing(store.connect()) as db, db:
                    barrier.wait(timeout=5)
                    return add(db,name,9,day)
            with ThreadPoolExecutor(max_workers=3) as pool:
                first,retry,other = pool.map(save,(FIRST,FIRST,SECOND))
            self.assertEqual(first,retry)
            self.assertNotEqual(first,other)
            with closing(store.connect()) as db:
                self.assertEqual(db.execute(f"SELECT count(*) FROM {name}").fetchone()[0],2)
