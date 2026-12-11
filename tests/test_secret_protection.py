"""
Tests de protection des clés API et des sauvegardes.

Vérifie le chiffrement au repos, la migration des secrets legacy, l'absence de
clés dans les exports globaux et l'absence de clé dans le HTML du micro.
"""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import services.backup_manager as backup_manager
import services.config_manager as config_manager
import services.secret_store as secret_store
from models.database import (
    create_or_get_google_user,
    get_setting,
    get_user_setting,
    init_db,
    set_setting,
    set_user_setting,
)
from services.config_manager import (
    get_gemini_api_key,
    get_openrouter_api_key,
    get_user_gemini_api_key,
    migrate_plaintext_secrets,
    save_user_gemini_api_key,
)


class TestApiKeyProtection(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_secret.db"
        self.env_path = Path(self.temp_dir.name) / ".env"
        os.environ["DATABASE_PATH"] = str(self.db_path)
        os.environ["EA_SECRET_KEY"] = "unit-test-master-key"
        secret_store._master_cache = None
        secret_store._fernet_cache = None
        self._old_env = {k: os.environ.get(k) for k in ("GEMINI_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY")}
        for key in self._old_env:
            os.environ.pop(key, None)
        init_db(self.db_path)
        self.user = create_or_get_google_user("secret_test@ecole.test", "Élève Secret", role="student")

    def tearDown(self):
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        os.environ.pop("DATABASE_PATH", None)
        os.environ.pop("EA_SECRET_KEY", None)
        secret_store._master_cache = None
        secret_store._fernet_cache = None
        self.temp_dir.cleanup()

    def test_user_key_is_encrypted_at_rest_and_readable(self):
        plain_key = "AIzaSySecretUserKey0123456789"
        save_user_gemini_api_key(self.user["id"], plain_key)

        raw = get_user_setting(self.user["id"], "GEMINI_API_KEY")
        self.assertTrue(raw.startswith(secret_store.ENCRYPTED_PREFIX))
        self.assertNotIn(plain_key, raw)
        self.assertEqual(get_user_gemini_api_key(self.user["id"]), plain_key)

    def test_openrouter_key_is_server_environment_only(self):
        plain_key = "sk-or-v1-secret-openrouter-key-0123456789"
        os.environ["OPENROUTER_API_KEY"] = plain_key
        try:
            self.assertEqual(get_openrouter_api_key(), plain_key)
            self.assertIsNone(get_setting("OPENROUTER_API_KEY"))
        finally:
            os.environ.pop("OPENROUTER_API_KEY", None)

    def test_migration_encrypts_legacy_plaintext_secrets(self):
        legacy_global = "AIzaLegacyGlobalPlainKey0123456789"
        legacy_user = "AIzaLegacyUserPlainKey0123456789"
        set_setting("GEMINI_API_KEY", legacy_global)
        set_user_setting(self.user["id"], "GEMINI_API_KEY", legacy_user)
        os.environ.pop("GEMINI_API_KEY", None)

        with patch.object(config_manager, "ENV_FILE_PATH", self.env_path):
            stats = migrate_plaintext_secrets()

        self.assertGreaterEqual(stats["encrypted"], 2)
        self.assertTrue(get_setting("GEMINI_API_KEY").startswith(secret_store.ENCRYPTED_PREFIX))
        self.assertTrue(get_user_setting(self.user["id"], "GEMINI_API_KEY").startswith(secret_store.ENCRYPTED_PREFIX))
        with patch.object(config_manager, "ENV_FILE_PATH", self.env_path):
            # Les clés globales ne sont plus lues depuis SQLite (mode serveur uniquement).
            self.assertIsNone(get_gemini_api_key())
        self.assertEqual(get_user_gemini_api_key(self.user["id"]), legacy_user)

    def test_global_backup_strips_secrets_and_sensitive_files(self):
        plain_key = "sk-or-v1-backup-leak-key-0123456789"
        user_key = "AIzaSyBackupLeakUserKey0123456789"
        save_user_gemini_api_key(self.user["id"], user_key)
        # Simule un ancien secret resté en base avant le passage au mode serveur.
        set_setting("OPENROUTER_API_KEY", plain_key)

        sanitized = backup_manager._sanitized_database_bytes()
        self.assertNotIn(plain_key.encode(), sanitized)
        self.assertNotIn(user_key.encode(), sanitized)

        copied_db = Path(self.temp_dir.name) / "sanitized.db"
        copied_db.write_bytes(sanitized)
        conn = sqlite3.connect(str(copied_db))
        try:
            self.assertIsNone(conn.execute("SELECT value FROM settings WHERE key = 'OPENROUTER_API_KEY'").fetchone())
            self.assertIsNone(conn.execute("SELECT value FROM user_settings WHERE key = 'GEMINI_API_KEY'").fetchone())
        finally:
            conn.close()

        self.assertTrue(backup_manager._is_sensitive_backup_file(Path("users/1/credentials.json")))
        self.assertTrue(backup_manager._is_sensitive_backup_file(Path("users/1/token.json")))
        self.assertTrue(backup_manager._is_sensitive_backup_file(Path(".env")))
        self.assertFalse(backup_manager._is_sensitive_backup_file(Path("cours/maths.pdf")))

    def test_mic_html_never_contains_api_key(self):
        from services.voice_manager import generate_chat_mic_injector_html

        html_code = generate_chat_mic_injector_html(
            language="fr",
            widget_id="security_test",
            gemini_api_key="AIzaSyShouldNeverLeak0123456789",
        )
        self.assertNotIn("AIzaSyShouldNeverLeak0123456789", html_code)
        self.assertNotIn("generativelanguage.googleapis.com", html_code)

    def test_log_redaction_masks_known_key_prefixes(self):
        message = "Authorization: Bearer sk-or-v1-abcdef0123456789 and key=AIzaSyABCDEFGHIJKLMNOPQRSTUV"
        redacted = secret_store.redact_secrets(message)
        self.assertNotIn("sk-or-v1-abcdef0123456789", redacted)
        self.assertNotIn("AIzaSyABCDEFGHIJKLMNOPQRSTUV", redacted)
        self.assertIn("[REDACTED]", redacted)


if __name__ == "__main__":
    unittest.main()
