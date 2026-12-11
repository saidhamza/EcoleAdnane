"""Tests du plan d'apprentissage adapté à l'âge."""

import unittest

from webapp.learning_plan import build_learning_plan


class LearningPlanTests(unittest.TestCase):
    def _course(self):
        return {"summary_markdown": "Fiche", "mindmap": "# Carte"}

    def test_plan_changes_with_age(self):
        counts = {"facile": 3, "moyen": 3, "difficile": 3}
        primary = build_learning_plan(self._course(), 10, "CM2", counts, [], 0, False, "/courses/1")
        middle = build_learning_plan(self._course(), 14, "3AC", counts, [], 0, False, "/courses/1")
        high = build_learning_plan(self._course(), 17, "1BAC", counts, [], 0, False, "/courses/1")
        self.assertEqual(primary["stage"], "primary")
        self.assertEqual(middle["stage"], "middle")
        self.assertEqual(high["stage"], "high")
        self.assertFalse(any("quiz_difficile" == s["key"] for s in primary["steps"]))
        self.assertTrue(any("quiz_difficile" == s["key"] for s in middle["steps"]))
        self.assertFalse(any("quiz_facile" == s["key"] for s in high["steps"]))
        self.assertTrue(any("creative" == s["key"] for s in high["steps"]))

    def test_progress_and_next_step(self):
        counts = {"facile": 3, "moyen": 3, "difficile": 0}
        plan = build_learning_plan(
            self._course(), 14, "3AC", counts,
            attempted_levels=["facile"], chat_count=1, has_creative=False,
            course_base="/courses/1",
        )
        self.assertGreater(plan["done"], 0)
        self.assertLess(plan["done"], plan["total"])
        self.assertEqual(plan["next_step"]["key"], "quiz_moyen")
        self.assertEqual(plan["progress"], round(plan["done"] / plan["total"] * 100))


if __name__ == "__main__":
    unittest.main()
