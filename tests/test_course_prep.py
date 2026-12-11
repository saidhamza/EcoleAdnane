"""Tests de la préparation automatique d'un cours après import."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from models.database import (
    create_or_get_google_user,
    get_course_by_id,
    get_course_mindmap,
    get_latest_quiz,
    init_db,
    save_course,
)
from services.course_prep import prepare_course_core


class CoursePreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "prep.db"
        self.old_db = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(self.db_path)
        init_db(self.db_path)
        create_or_get_google_user("admin_prep@ecole.test", "Admin Prep")
        self.student = create_or_get_google_user("student_prep@ecole.test", "Élève Prep")
        self.course_file = Path(self.temp_dir.name) / "pythagore.pdf"
        self.course_file.write_bytes(b"%PDF-1.4 test")
        self.course_id = save_course(
            title="Pythagore",
            subject="Mathématiques",
            language="fr",
            file_path=str(self.course_file),
            file_hash="prep_hash_1",
            file_name="pythagore.pdf",
            raw_text="Le théorème de Pythagore...",
            user_id=self.student["id"],
        )

    def tearDown(self):
        if self.old_db is not None:
            os.environ["DATABASE_PATH"] = self.old_db
        else:
            os.environ.pop("DATABASE_PATH", None)
        self.temp_dir.cleanup()

    def test_prepares_missing_content_once(self):
        fake_quiz = [
            {"question": "Q facile", "options": ["A", "B"], "answer_index": 0, "difficulty": "facile"},
            {"question": "Q moyen", "options": ["A", "B"], "answer_index": 0, "difficulty": "moyen"},
            {"question": "Q difficile", "options": ["A", "B"], "answer_index": 0, "difficulty": "difficile"},
        ]
        with patch("services.course_prep.generate_revision_sheet", return_value="## Fiche générée"), \
             patch("services.course_prep.generate_course_mindmap", return_value="# Carte générée"), \
             patch("services.course_prep.generate_quiz_bank", return_value=fake_quiz):
            result = prepare_course_core(self.course_id, self.student["id"])
            self.assertEqual(result["errors"], [])
            self.assertTrue(result["summary"])
            self.assertTrue(result["mindmap"])
            self.assertTrue(result["quiz"])

            course = get_course_by_id(self.course_id, user_id=self.student["id"])
            self.assertIn("Fiche générée", course["summary_markdown"])
            self.assertIn("Carte générée", get_course_mindmap(self.course_id) or "")
            self.assertIsNotNone(get_latest_quiz(self.course_id, user_id=self.student["id"]))

            second = prepare_course_core(self.course_id, self.student["id"])
            self.assertTrue(second["skipped"])

    def test_prepares_global_course_without_owner(self):
        global_course = save_course(
            title="Cours global",
            subject="Physique-Chimie",
            language="fr",
            file_path=str(Path(self.temp_dir.name) / "global.pdf"),
            file_hash="prep_global_hash",
            file_name="global.pdf",
            raw_text="Contenu global du cours.",
            user_id=None,
        )
        with patch("services.course_prep.generate_revision_sheet", return_value="## Fiche globale"), \
             patch("services.course_prep.generate_course_mindmap", return_value="# Carte globale"), \
             patch("services.course_prep.generate_quiz_bank", return_value=[{"question": "Q"}]):
            result = prepare_course_core(global_course, None)
        self.assertTrue(result["summary"])
        course = get_course_by_id(global_course)
        self.assertIn("Fiche globale", course["summary_markdown"])

    def test_prep_does_not_fail_whole_course_when_one_step_fails(self):
        with patch("services.course_prep.generate_revision_sheet", return_value="## Fiche"), \
             patch("services.course_prep.generate_course_mindmap", side_effect=RuntimeError("boom")), \
             patch("services.course_prep.generate_quiz_bank", return_value=[{"question": "Q1"}]):
            result = prepare_course_core(self.course_id, self.student["id"])
            self.assertTrue(result["summary"])
            self.assertFalse(result["mindmap"])
            self.assertTrue(result["quiz"])
            self.assertTrue(result["errors"])


if __name__ == "__main__":
    unittest.main()
