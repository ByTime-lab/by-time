from datetime import date, timedelta
import json
import unittest

from backend.body_heatmap import report
from backend.muscle_atlas import BY_KEY, MUSCLES, PATTERNS
from backend.store import EX_MAP


def sample(eid, n=1, age=0, **extra):
    return dict(exerciseId=eid, name=EX_MAP.get(eid, {}).get("name", "自设"), sets=n, completedSets=n,
                date=(date(2026, 4, 10) - timedelta(days=age)).isoformat(), **extra)


def get(result, key, field="anatomy"):
    return next(m for m in result[field] if m["id"] == key)


class MuscleAtlasTest(unittest.TestCase):
    def chart(self, *rows, exercise=None, days=7):
        return report(rows, "2026-04-10", days, exercise)

    def test_every_exercise_has_one_explanation_and_nonoverlapping_roles(self):
        self.assertEqual(set(PATTERNS), set(EX_MAP))
        self.assertEqual(len(BY_KEY), len(MUSCLES))
        used = set()
        for eid, p in PATTERNS.items():
            with self.subTest(movement=eid):
                roles = sum(p.roles().values(), [])
                used.update(roles)
                self.assertTrue(p.action and roles)
                self.assertEqual(len(roles), len(set(roles)))
                if p.count:
                    self.assertTrue(p.primary)
                for k in roles:
                    self.assertIn(BY_KEY[k].layer, ("surface", "deep"))
        self.assertEqual(set(BY_KEY), used)

    def test_rollups_deduplicate_heads_and_stabilizers(self):
        result = self.chart(sample(4, 2, effort=9), sample(40, 3))
        self.assertEqual(result["muscleMappedSets"], 5)
        self.assertEqual(get(result, "pectoralis-major", "muscles")["equivalentSets"], 3.5)
        self.assertEqual(get(result, "triceps-brachii", "muscles")["equivalentSets"], 4)
        for key in ("triceps-lateral", "triceps-medial", "triceps-long"):
            head = get(result, key)
            self.assertEqual((head["primarySets"], head["secondarySets"], head["recentSets"]), (3, 2, 5))
        cuff = get(result, "infraspinatus")
        self.assertEqual((cuff["stabilizingSets"], cuff["equivalentSets"], cuff["loadScore"]), (5, 0, 0))
        self.assertEqual((cuff["recentRatedSets"], cuff["days"], cuff["latest"]), (0, 0, None))

    def test_external_rotation_warmup_is_explained_but_not_scored(self):
        warm = sample(83, 2, phase="warmup", effort=9)
        chart = self.chart(warm, sample(4, 6), exercise=83)
        self.assertEqual(chart["actions"][83]["warmup"], 2)
        self.assertEqual(chart["actions"][4]["work"], 6)
        self.assertEqual(chart["muscleMappedSets"], 0)
        for k in ("infraspinatus", "teres-minor"):
            self.assertIn(k, chart["actions"][83]["primary"])
            self.assertIsNone(get(chart, k)["loadScore"])
        done = self.chart(warm, sample(83, 2, effort=8), sample(4, 6), exercise=83)
        self.assertEqual(done["muscleMappedSets"], 2)
        self.assertEqual(get(done, "teres-minor")["loadScore"], 2.5)
        self.assertEqual(get(done, "posterior-deltoid")["equivalentSets"], 1)
        self.assertEqual(get(done, "pec-sternal")["equivalentSets"], 0)

    def test_knee_hip_and_elbow_movement_differences(self):
        hinge = self.chart(sample(2, 4))
        self.assertEqual(get(hinge, "femoris-short")["primarySets"], 0)
        self.assertEqual(get(hinge, "femoris-long")["primarySets"], 4)
        self.assertEqual(get(self.chart(sample(65, 4)), "femoris-short")["primarySets"], 4)
        self.assertEqual(get(self.chart(sample(1, 4)), "rectus-femoris")["secondarySets"], 4)
        self.assertEqual(get(self.chart(sample(50, 4)), "rectus-femoris")["primarySets"], 4)
        self.assertEqual(get(self.chart(sample(33, 4)), "brachioradialis")["primarySets"], 4)
        self.assertEqual(get(self.chart(sample(32, 4)), "brachioradialis")["secondarySets"], 4)

    def test_calf_raises_keep_direct_soleus_work_in_both_knee_positions(self):
        standing = self.chart(sample(22, 3))
        seated = self.chart(sample(66, 3))
        for item in (standing, seated):
            self.assertEqual(get(item, "soleus")["primarySets"], 3)
        for key in ("gastroc-medial", "gastroc-lateral"):
            self.assertEqual(get(standing, key)["primarySets"], 3)
            self.assertEqual(get(seated, key)["secondarySets"], 3)
        self.assertEqual(get(seated, "gastrocnemius", "muscles")["equivalentSets"], 1.5)

    def test_endurance_and_unknown_exercises_are_not_strength_sets(self):
        result = self.chart(sample(54, 1), sample(61, 5, phase="mobility"),
                            sample(100010, 4, notes="私人信息"), sample(4, failed=True))
        self.assertFalse(result["actions"][54]["included"])
        self.assertEqual(result["actions"][61]["mobility"], 5)
        self.assertEqual(result["actions"][4]["work"], 0)
        self.assertEqual(result["unassigned"], {100010: 4})
        self.assertEqual(result["muscleMappedSets"], 0)
        self.assertTrue(all(m["loadScore"] is None for m in result["anatomy"]))
        self.assertNotIn("私人信息", json.dumps(result, ensure_ascii=False))

    def test_load_and_intensity_window_independent_of_volume_window(self):
        rows = [sample(9, 4, 14), sample(9, 2, 1, effort=9), sample(9, 2, 3),
                sample(9, 4, 1, phase="warmup"), sample(9, 10, -1)]
        old, new = [self.chart(*rows, days=days) for days in (7, 28)]
        for k in ("trap-middle", "rhomboid-major", "latissimus-dorsi"):
            self.assertEqual(get(old, k)["equivalentSets"], 4)
            self.assertEqual(get(new, k)["equivalentSets"], 8)
            for chart in (old, new):
                m = get(chart, k)
                self.assertEqual((m["loadScore"], m["loadStatus"], m["recentRatedSets"]), (3.5, "partial", 2))
