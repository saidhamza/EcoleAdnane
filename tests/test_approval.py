"""Tests du circuit d'approbation des nouvelles inscriptions."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from models.database import (
    complete_user_onboarding,
    create_or_get_google_user,
    get_user_by_id,
    init_db,
    save_course,
    set_user_approved_status,
)
from services.auth_manager import check_active_user_session


class UserApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "approval.db"
        self.old_db_path = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(self.db_path)
        init_db(self.db_path)

    def tearDown(self):
        if self.old_db_path is not None:
            os.environ["DATABASE_PATH"] = self.old_db_path
        else:
            os.environ.pop("DATABASE_PATH", None)
        self.temp_dir.cleanup()

    def test_first_admin_approved_and_new_student_pending(self):
        admin = create_or_get_google_user("admin_approval@ecole.test", "Admin")
        student = create_or_get_google_user("adnane_approval@ecole.test", "Adnane")

        self.assertEqual(admin["role"], "admin")
        self.assertEqual(admin["is_approved"], 1)
        self.assertEqual(student["role"], "student")
        self.assertEqual(student["is_approved"], 0)

        valid, reason, _ = check_active_user_session(student["id"])
        self.assertFalse(valid)
        self.assertEqual(reason, "pending")

        ok, _ = set_user_approved_status(student["id"], True)
        self.assertTrue(ok)
        self.assertEqual(get_user_by_id(student["id"])["is_approved"], 1)
        valid, reason, _ = check_active_user_session(student["id"])
        self.assertTrue(valid)
        self.assertIsNone(reason)

    def test_revoking_approval_removes_pending_session(self):
        admin = create_or_get_google_user("admin_revoke@ecole.test", "Admin")
        student = create_or_get_google_user("student_revoke@ecole.test", "Élève")
        set_user_approved_status(student["id"], True)

        ok, _ = set_user_approved_status(student["id"], False, requesting_admin_id=admin["id"])
        self.assertTrue(ok)
        self.assertEqual(get_user_by_id(student["id"])["is_approved"], 0)
        valid, reason, _ = check_active_user_session(student["id"])
        self.assertFalse(valid)
        self.assertEqual(reason, "pending")

    def test_reconnect_does_not_auto_approve_or_delete_content(self):
        create_or_get_google_user("admin_reconnect@ecole.test", "Admin")
        student = create_or_get_google_user("adnane_reconnect@ecole.test", "Adnane")
        course_id = save_course(
            title="Cours d'Adnane",
            subject="Mathématiques",
            language="fr",
            file_path="/tmp/adnane.pdf",
            file_hash="hash_adnane_approval",
            file_name="adnane.pdf",
            raw_text="Contenu protégé d'Adnane",
            user_id=student["id"],
        )
        set_user_approved_status(student["id"], True)

        reconnected = create_or_get_google_user("adnane_reconnect@ecole.test", "Adnane Google")
        self.assertEqual(reconnected["id"], student["id"])
        self.assertEqual(reconnected["is_approved"], 1)

        # Le cours et l'utilisateur existent toujours.
        self.assertIsNotNone(get_user_by_id(student["id"]))
        self.assertIsNotNone(course_id)

    def test_existing_users_are_approved_by_migration(self):
        legacy_db = Path(self.temp_dir.name) / "legacy_users.db"
        conn = sqlite3.connect(str(legacy_db))
        try:
            conn.execute(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    avatar_url TEXT,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'student')),
                    is_blocked INTEGER NOT NULL DEFAULT 0,
                    has_custom_name INTEGER NOT NULL DEFAULT 0,
                    age INTEGER DEFAULT 14,
                    level TEXT DEFAULT '3AC',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO users (email, name, role, created_at) VALUES (?, ?, 'student', ?)",
                ("adnane_legacy@ecole.test", "Adnane", "2025-01-01T00:00:00"),
            )
            conn.commit()
        finally:
            conn.close()

        init_db(legacy_db)
        conn = sqlite3.connect(str(legacy_db))
        try:
            approved = conn.execute("SELECT is_approved FROM users WHERE email = 'adnane_legacy@ecole.test'").fetchone()[0]
            self.assertEqual(approved, 1)
        finally:
            conn.close()

    def test_admin_cannot_change_own_approval(self):
        admin = create_or_get_google_user("admin_self@ecole.test", "Admin")
        ok, msg = set_user_approved_status(admin["id"], False, requesting_admin_id=admin["id"])
        self.assertFalse(ok)
        self.assertIn("propre", msg)

    def test_new_student_completes_onboarding_profile(self):
        admin = create_or_get_google_user("admin_onboard@ecole.test", "Admin")
        student = create_or_get_google_user("student_onboard@ecole.test", "Nouvel Élève")
        self.assertEqual(admin["onboarding_completed"], 1)
        self.assertEqual(student["onboarding_completed"], 0)

        ok, msg, updated = complete_user_onboarding(
            user_id=student["id"],
            name="Adnane",
            age=13,
            level="2AC",
        )
        self.assertTrue(ok, msg)
        self.assertEqual(updated["name"], "Adnane")
        self.assertEqual(updated["age"], 13)
        self.assertEqual(updated["level"], "2AC")
        self.assertEqual(updated["onboarding_completed"], 1)

        refreshed = get_user_by_id(student["id"])
        self.assertEqual(refreshed["age"], 13)
        self.assertEqual(refreshed["level"], "2AC")
        self.assertEqual(refreshed["onboarding_completed"], 1)


if __name__ == "__main__":
    unittest.main()
