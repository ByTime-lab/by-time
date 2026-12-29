"""A retargeted portion must not silently cross an unresolved local edit."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend import diary_auto as auto, diary_records as records
from backend.store import Store
from test_diary_auto import Journal, ORIGIN, EARLIER, TODAY, BEFORE


def rice(g):
    return dict(slot="午餐", dishes=[dict(name="米饭", items=[dict(foodId=1, grams=g)])])


class Pair(TestCase):
    def setUp(self):
        self.store = Store(Path(self.enterContext(TemporaryDirectory()))/"test.sqlite3")
        self.db = self.enterContext(closing(self.store.connect()))
        cfg = auto.new_grant(ORIGIN, EARLIER, ["meals"])
        self.site = Journal(cfg)
        self.site.features["mealPairs"] = "paired/1"
        with self.db:
            self.cfg = auto.bind(self.db, cfg, self.site.policy)
        self.days = [TODAY, EARLIER]
        self.tags = {}
        self.paired = []
        for day, grams in zip(self.days, [150,100]):
            self.site.change("meal", "rice", rice(grams), day)
        self.assertEqual(self.cycle()["incoming"], 2)
        for (day,other),grams in zip([self.days,self.days[::-1]],[200,150]):
            self.site.change("meal", "rice", rice(grams), day)
            self.tags[day]=dict(day=other,version=2,id="rice",peer="rice",key="e"*32,foodId=1)
            self.paired.append(dict(day=day,peer=other))
        self.site.calls.clear()

    def exchange(self,q):
        r = self.site(q)
        if q["action"]=="index":
            r["paired"]=self.paired
        if q["action"]=="download":
            r["mealPairs"]="paired/1"
            day = q["args"]["first"]
            if self.tags.get(day):
                r["mealPair"]=self.tags[day]
        return r

    def cycle(self, choices=None):
        return auto.Cycle(self.store,self.cfg,self.exchange,choices=choices).run()

    def current(self):
        return [self.store.records(self.db,2,"meals",day,day)[0] for day in self.days]

    def grams(self):
        return [records.meal_wire(r)["dishes"][0]["items"][0]["grams"] for r in self.current()]

    def edit(self, index, grams):
        with self.db:
            self.store.write(self.db,2,"meals","PUT",self.current()[index]["id"],
                             dict(name="午餐",date=self.days[index],dishes=rice(grams)["dishes"]))

    def test_conflict_on_either_side_holds_both_until_decided(self):
        self.edit(1,125)
        r = self.cycle()
        self.assertEqual(self.grams(), [150,125])
        self.assertEqual(set(r["waitPairs"]),set(self.days))
        self.assertEqual(r["incoming"],0)
        issue, = r["conflicts"]
        self.assertEqual(issue["date"],EARLIER)
        self.assertFalse(any(q["action"]=="upload" for q in self.site.calls))
        r = self.cycle({issue["token"]:"cloud"})
        self.assertFalse(r["conflicts"])
        self.assertEqual(self.grams(),[200,150])
        self.assertEqual(self.cycle()["incoming"],0)

    def test_explicit_local_choice_preserves_the_local_change(self):
        self.edit(0,175)
        issue,=self.cycle()["conflicts"]
        r=self.cycle({issue["token"]:"local"})
        self.assertEqual(r["outgoing"],1)
        self.assertEqual(self.grams(),[175,150])
        self.assertEqual(self.site.records(TODAY)["records"]["meal","rice"],rice(175))

    def test_peer_revision_alone_invalidates_an_earlier_choice(self):
        self.edit(1,125)
        old,=self.cycle()["conflicts"]
        # The linked meal still matches but another edit advanced the peer day.
        self.site.change("meal", "rice", rice(200), TODAY)
        self.tags[EARLIER]["version"]=3
        report=self.cycle({old["token"]:"cloud"})
        self.assertEqual(self.grams(),[150,125])
        self.assertEqual(report["incoming"],0)
        new,=report["conflicts"]
        self.assertNotEqual(new["token"],old["token"])
        self.cycle({new["token"]:"cloud"})
        self.assertEqual(self.grams(),[200,150])

    def test_no_partial_confirmation_when_another_local_conflict_appears(self):
        self.edit(0,175)
        first,=self.cycle()["conflicts"]
        self.edit(1,125)
        r=self.cycle({first["token"]:"cloud"})
        self.assertEqual(self.grams(),[175,125])
        self.assertEqual(len(r["conflicts"]),2)
        tokens={p["date"]:p["token"] for p in r["conflicts"]}
        self.assertEqual({p["date"]:p["pairedWith"] for p in r["conflicts"]},
                         {TODAY:EARLIER,EARLIER:TODAY})
        self.assertNotEqual(tokens[TODAY],first["token"])
        r=self.cycle({tokens[TODAY]:"local"})
        self.assertEqual(self.grams(),[175,125])
        self.assertEqual({p["date"]:p["token"] for p in r["conflicts"]},tokens)
        self.assertFalse(any(q["action"]=="upload" for q in self.site.calls))
        report=self.cycle({tokens[TODAY]:"local",tokens[EARLIER]:"cloud"})
        self.assertEqual(self.grams(),[175,150])
        self.assertFalse(report["conflicts"])
        self.assertEqual(self.site.records(TODAY)["records"]["meal","rice"],rice(175))

    def test_choice_for_linked_meals_does_not_carry_over_to_a_single_day(self):
        self.edit(1,125)
        first,=self.cycle()["conflicts"]
        self.paired.clear()
        self.tags.clear()
        result=self.cycle({first["token"]:"local"})
        self.assertEqual(self.grams(),[200,125])
        self.assertFalse(result["outgoing"])
        self.assertEqual(len(result["conflicts"]),1)
        self.assertNotEqual(result["conflicts"][0]["token"],first["token"])

    def test_peer_must_be_reciprocal_in_scope_and_same_revision(self):
        for key,value in [("key","d"*32),("version",3),("peer","other"),("day",BEFORE)]:
            with self.subTest(key=key):
                old=self.tags[EARLIER][key]
                self.tags[EARLIER][key]=value
                r=self.cycle()
                self.assertTrue(r["invalid"] or r["holds"] or r["checkMeals"])
                self.assertEqual(self.grams(),[150,100])
                self.assertTrue(all(q.get("args",{}).get("first",TODAY)>=EARLIER for q in self.site.calls))
                self.tags[EARLIER][key]=old

    def test_peer_lost_receipt_can_drain_when_today_always_runs_first(self):
        self.tags.clear()
        self.paired.clear()
        self.site.days={TODAY:{"version":1,"records":{("meal","rice"):rice(150)}},
                        EARLIER:{"version":1,"records":{("meal","rice"):rice(100)}}}
        self.edit(1,120)
        def offline(q):
            result=self.exchange(q)
            if q["action"]=="upload":
                raise auto.LinkError("offline")
            return result
        with self.assertRaises(auto.LinkError):
            auto.Cycle(self.store,self.cfg,offline).run()
        self.assertEqual(self.db.execute("SELECT day FROM diary_outbox").fetchone()[0],EARLIER)
        for day,other,grams in [(TODAY,EARLIER,200),(EARLIER,TODAY,150)]:
            self.site.change("meal","rice",rice(grams),day)
            self.tags[day]=dict(day=other,version=3 if day==TODAY else 2,
                                id="rice",peer="rice",key="e"*32,foodId=1)
            self.paired.append(dict(day=day,peer=other))
        self.site.calls.clear()
        self.store=Store(self.store.path)
        report=self.cycle()
        self.assertEqual(self.grams(),[150,120])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        self.assertTrue(report["again"])
        conflict,=self.cycle()["conflicts"]
        self.assertEqual(self.grams(),[150,120])
        self.assertFalse(any(q["action"]=="upload" for q in self.site.calls))
        self.cycle({conflict["token"]:"cloud"})
        self.assertEqual(self.grams(),[200,150])

    def test_interrupted_application_rolls_back_both_then_retries_once(self):
        old=records.apply_day
        def apply(store,db,uid,day,ops,analysis):
            if day==EARLIER and any(op["kind"]=="meal" for op in ops):
                raise ValueError("synthetic")
            return old(store,db,uid,day,ops,analysis)
        ids=[m["id"] for m in self.current()]
        with patch.object(records,"apply_day",apply):
            self.cycle()
        self.assertEqual(self.grams(),[150,100])
        self.assertFalse(self.db.execute("SELECT 1 FROM diary_outbox").fetchone())
        r=self.cycle()
        self.assertFalse(r["invalid"])
        self.assertEqual(self.grams(),[200,150])
        self.assertEqual(ids,[m["id"] for m in self.current()])
        self.assertEqual(r["incoming"],2)
        self.assertEqual(self.cycle()["incoming"],0)

    def test_missing_first_hint_must_not_apply_even_when_today_downloads_first(self):
        del self.tags[TODAY]
        result=self.cycle()
        self.assertEqual(self.grams(),[150,100])
        self.assertEqual(set(result["waitPairs"]),set(self.days))
        self.assertEqual(result["incoming"],0)

    def test_reject_wrong_slot_and_mismatched_food_without_one_sided_pulls(self):
        for invalid in [dict(rice(150),slot="晚餐"),
                        dict(slot="午餐",dishes=[dict(name="鸡蛋",items=[dict(foodId=3,grams=75)])])]:
            with self.subTest(slot=invalid["slot"]):
                self.site.records(EARLIER)["records"]["meal","rice"]=invalid
                report=self.cycle()
                self.assertTrue(report["invalid"] or report["holds"])
                self.assertEqual(self.grams(),[150,100])
                self.assertEqual(report["incoming"],0)
                self.assertNotIn("upload",[q["action"] for q in self.site.calls])
