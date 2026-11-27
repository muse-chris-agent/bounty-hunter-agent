"""Tests for the EV scoring model (loop.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bounty_hunter import loop


class TestWinProbability(unittest.TestCase):
    def test_fresh_bounty_no_submissions(self):
        self.assertEqual(loop.win_probability(10, 0), 1.0)

    def test_crowded_bounty(self):
        # 10 paid places, 36,343 submissions (real token-radar-01 numbers)
        self.assertAlmostEqual(loop.win_probability(10, 36343), 10 / 36343)

    def test_no_paid_places(self):
        self.assertEqual(loop.win_probability(0, 100), 0.0)

    def test_capped_at_one(self):
        self.assertEqual(loop.win_probability(10, 5), 1.0)


class TestScoreBounty(unittest.TestCase):
    def test_ev_formula(self):
        bounty = {"slug": "x", "title": "t", "pot_usd": 50.0,
                  "paid_places": 10, "submission_count": 120,
                  "category": "Web"}
        scored = loop.score_bounty(bounty)
        # EV = 50 * (10/120) / 2h = 2.0833 $/h
        self.assertAlmostEqual(scored["ev_per_hour_usd"], 2.0833, places=3)
        self.assertEqual(scored["estimated_hours"], 2.0)

    def test_crowded_bounty_scores_worse_than_small_one(self):
        crowded = {"slug": "c", "title": "c", "pot_usd": 500.0,
                   "paid_places": 3, "submission_count": 9800,
                   "category": "Design"}
        small = {"slug": "s", "title": "s", "pot_usd": 50.0,
                 "paid_places": 10, "submission_count": 120,
                 "category": "Web"}
        self.assertGreater(loop.score_bounty(small)["ev_per_hour_usd"],
                           loop.score_bounty(crowded)["ev_per_hour_usd"])

    def test_score_all_sorts_best_first(self):
        bounties = [
            {"slug": "a", "title": "a", "pot_usd": 10.0, "paid_places": 1,
             "submission_count": 1000, "category": "Web"},
            {"slug": "b", "title": "b", "pot_usd": 50.0, "paid_places": 10,
             "submission_count": 120, "category": "Web"},
        ]
        ranked = loop.score_all(bounties)
        self.assertEqual(ranked[0]["slug"], "b")
        self.assertEqual(ranked[1]["slug"], "a")

    def test_unknown_category_uses_default_hours(self):
        bounty = {"slug": "x", "title": "t", "pot_usd": 100.0,
                  "paid_places": 5, "submission_count": 10,
                  "category": "SomethingNew"}
        self.assertEqual(loop.score_bounty(bounty)["estimated_hours"], 2.0)


class TestBuildPlan(unittest.TestCase):
    def test_plan_has_guardrails(self):
        picked = {"slug": "s", "title": "t", "pot_usd": 50.0,
                  "paid_places": 10, "deadline": "2026-12-05T08:00:00Z",
                  "ev_per_hour_usd": 2.08}
        plan = loop.build_plan(picked, "mock")
        self.assertEqual(plan["bounty_slug"], "s")
        self.assertTrue(plan["steps"])
        self.assertIn("max 1 submission per run", plan["guardrails"])


if __name__ == "__main__":
    unittest.main()
