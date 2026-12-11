"""Tests du partage global d'un cours personnel."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from models.database import (
    complete_user_onboarding,
    create_or_get_google_user,
    get_course_by_id,
    get_latest_quiz,
    get_user_by_id,
    init_db,
    save_course,
    save_quiz,
    set_user_approved_status,
)
from services.course_sharing import promote_course_to_global


class CourseSharingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(Path(self.temp.name) / "sharing.db")
        init_db()
        self.admin = create_or_get_google_user("share_admin@ecole.test", "Admin Share")
        self.student = create_or_get_google_user("share_student@ecole.test", "Élève Share")
        complete_user_onboarding(self.student["id"], "Élève Share", 13, "3AC")
        set_user_approved_status(self.student["id"], True, requesting_admin_id=self.admin["id"])
        self.other = create_or_get_google_user("share_other@ecole.test", "Autre Élève")
        complete_user_onboarding(self.other["id"], "Autre Élève", 14, "3AC")
        set_user_approved_status(self.other["id"], True, requesting_admin_id=self.admin["id"])
        self.pdf = Path(self.temp.name) / "hash123_cours.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 contenu")
        self.course_id = save_course(
            title="Cours à partager",
            subject="SVT",
            language="fr",
            file_path=str(self.pdf),
            file_hash="sharing_hash_1",
            file_name="cours.pdf",
            raw_text="Contenu partagé",
            user_id=self.student["id"],
        )
        save_quiz(self.course_id, [{"question": "Q ?", "options": ["A", "B"], "answer_index": 0}], user_id=self.student["id"])

    def tearDown(self):
        if self.old_db is not None:
            os.environ["DATABASE_PATH"] = self.old_db
        else:
            os.environ.pop("DATABASE_PATH", None)
        self.temp.cleanup()

    def test_admin_promotes_course_and_quiz_is_shared(self):
        global_dir = Path(self.temp.name) / "global_courses"
        global_dir.mkdir()
        with patch("services.course_sharing.get_user_storage_dir", return_value=global_dir):
            ok, message, owner_id = promote_course_to_global(self.course_id, self.admin["id"])
        self.assertTrue(ok, message)
        self.assertEqual(owner_id, self.student["id"])
        course = get_course_by_id(self.course_id)
        self.assertIsNone(course["user_id"])
        self.assertTrue(Path(course["file_path"]).exists())
        self.assertTrue(Path(course["file_path"]).is_relative_to(global_dir))
        # Le quiz personnel est devenu global et visible pour un autre élève.
        self.assertIsNotNone(get_latest_quiz(self.course_id, user_id=self.other["id"]))
        self.assertIsNotNone(get_latest_quiz(self.course_id, user_id=None))

    def test_non_admin_cannot_promote(self):
        ok, message, _ = promote_course_to_global(self.course_id, self.student["id"])
        self.assertFalse(ok)
        self.assertIn("administrateur", message)
        self.assertEqual(get_course_by_id(self.course_id)["user_id"], self.student["id"])


if __name__ == "__main__":
    unittest.main()
