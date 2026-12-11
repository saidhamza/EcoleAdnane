"""
Module de persistance SQLite pour Ecole Adnane.
Gère les utilisateurs, rôles (Admin/Student), paramètres individuels,
cours cloisonnés, fiches de révision, quiz, tentatives et tuteur socratique.
"""

import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

__all__ = [
    "get_db_path",
    "get_connection",
    "init_db",
    "get_user_count",
    "get_user_by_id",
    "get_user_by_email",
    "create_or_get_google_user",
    "list_users",
    "set_user_blocked_status",
    "set_user_approved_status",
    "update_user_role",
    "delete_user_account",
    "update_user_name",
    "MOROCCAN_SCHOOL_LEVELS",
    "get_pedagogical_cycle",
    "update_user_age",
    "update_user_level",
    "complete_user_onboarding",
    "create_user_session",
    "get_user_from_session_token",
    "delete_user_session",
    "cleanup_expired_sessions",
    "get_global_admin_kpis",
    "save_course",
    "list_courses",
    "get_course_by_id",
    "get_course_by_hash",
    "update_course_metadata",
    "update_course_summary",
    "delete_course",
    "save_flashcard",
    "save_quiz",
    "get_latest_quiz",
    "has_user_completed_quiz",
    "save_quiz_attempt",
    "get_quiz_stats",
    "get_attempted_quiz_levels",
    "create_background_job",
    "update_background_job",
    "get_unnotified_jobs",
    "get_active_jobs",
    "acknowledge_jobs",
    "recover_interrupted_jobs",
    "add_chat_message",
    "get_chat_history",
    "clear_chat_history",
    "get_course_mindmap",
    "save_course_mindmap",
    "get_mindmap_disk_paths",
    "get_student_concept_mastery",
    "save_concept_mastery",
    "mark_concept_mastered_by_sanad",
    "evaluate_and_sync_concept_mastery",
    "is_generic_concept",
    "extract_real_course_concepts",
    "get_setting",
    "set_setting",
    "delete_setting",
    "get_user_setting",
    "set_user_setting",
    "delete_user_setting",
    "BADGE_CATALOG",
    "COURSE_BADGE_CATALOG",
    "COURSE_BADGE_CATALOG_MAP",
    "get_badge_catalog",
    "get_user_badges",
    "award_badge",
    "evaluate_and_award_badges",
    "evaluate_and_award_course_badges",
    "get_student_trophies_overview",
    "get_course_trophies_overview",
    "get_student_trophies_by_course",
    "resolve_course_file_path",
    "get_course_animation",
    "save_course_animation",
    "set_user_openrouter_access",
    "is_user_openrouter_allowed",
    "get_openrouter_authorized_user_ids",
    "get_course_story_scenario",
    "save_course_story_scenario",
    "get_course_story_pdf",
    "save_course_story_pdf",
    "get_course_explanatory_guide",
    "save_course_explanatory_guide",
    "get_course_explanatory_guide_pdf",
    "save_course_explanatory_guide_pdf",
]

DEFAULT_DB_DIR = Path(__file__).parent.parent / "storage"
DEFAULT_DB_PATH = DEFAULT_DB_DIR / "ecole_adnane.db"


def get_db_path() -> Path:
    """Retourne le chemin de la base de données et crée le dossier parent si besoin."""
    db_path_env = os.getenv("DATABASE_PATH")
    path = Path(db_path_env) if db_path_env else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Établit une connexion SQLite avec support pour les dictionnaires de lignes."""
    path = db_path or get_db_path()
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    """
    Initialise le schéma de base de données SQLite et applique les migrations
    pour supporter l'architecture multi-utilisateurs et le cloisonnement strict.
    """
    conn = get_connection(db_path)
    try:
        with conn:
            # 1. Tables fondamentales
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    avatar_url TEXT,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'student')),
                    is_blocked INTEGER NOT NULL DEFAULT 0,
                    is_approved INTEGER NOT NULL DEFAULT 0,
                    has_custom_name INTEGER NOT NULL DEFAULT 0,
                    onboarding_completed INTEGER NOT NULL DEFAULT 1,
                    age INTEGER DEFAULT 14,
                    level TEXT DEFAULT '3AC',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id INTEGER NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    PRIMARY KEY (user_id, key),
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS courses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    title TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    language TEXT NOT NULL, -- 'fr' ou 'ar'
                    file_path TEXT NOT NULL,
                    file_hash TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    raw_text TEXT,
                    summary_markdown TEXT,
                    key_concepts_json TEXT,
                    mindmap_code TEXT,
                    animation_simulation_html TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS quizzes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    course_id INTEGER NOT NULL,
                    quiz_data_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS quiz_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    course_id INTEGER NOT NULL,
                    quiz_id INTEGER NOT NULL,
                    score INTEGER NOT NULL,
                    total_questions INTEGER NOT NULL,
                    answers_json TEXT,
                    completed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE,
                    FOREIGN KEY (quiz_id) REFERENCES quizzes (id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    course_id INTEGER NOT NULL,
                    role TEXT NOT NULL, -- 'user' ou 'assistant'
                    content TEXT NOT NULL,
                    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS flashcards (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    course_id INTEGER NOT NULL,
                    front TEXT NOT NULL,
                    back TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    expires_at TIMESTAMP NOT NULL
                );

                CREATE TABLE IF NOT EXISTS concept_mastery (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    course_id INTEGER NOT NULL,
                    concept_title TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('mastered', 'in_progress', 'to_review', 'untested')),
                    success_rate REAL DEFAULT 0.0,
                    attempts_count INTEGER DEFAULT 0,
                    last_context TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE,
                    UNIQUE(user_id, course_id, concept_title)
                );

                CREATE TABLE IF NOT EXISTS background_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    course_id INTEGER,
                    kind TEXT NOT NULL,
                    label TEXT NOT NULL,
                    url TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    message TEXT,
                    notified INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_background_jobs_user_status ON background_jobs(user_id, status, notified);

                CREATE TABLE IF NOT EXISTS user_badges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    course_id INTEGER,
                    badge_key TEXT NOT NULL,
                    unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    metadata_json TEXT,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);
                CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
                CREATE INDEX IF NOT EXISTS idx_courses_hash ON courses(file_hash);
                CREATE INDEX IF NOT EXISTS idx_courses_subject ON courses(subject);
                CREATE INDEX IF NOT EXISTS idx_courses_lang ON courses(language);
                CREATE INDEX IF NOT EXISTS idx_quizzes_course ON quizzes(course_id);
                CREATE INDEX IF NOT EXISTS idx_chat_course ON chat_messages(course_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_user ON user_sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_concept_mastery_user_course ON concept_mastery(user_id, course_id);
                CREATE INDEX IF NOT EXISTS idx_user_badges_user ON user_badges(user_id);
            """)

            # 2. Migrations dynamiques pour bases existantes
            cur = conn.cursor()
            cur.execute("PRAGMA table_info(users)")
            user_cols = [row["name"] for row in cur.fetchall()]
            if "is_blocked" not in user_cols:
                cur.execute("ALTER TABLE users ADD COLUMN is_blocked INTEGER NOT NULL DEFAULT 0")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_users_blocked ON users(is_blocked)")
            if "is_approved" not in user_cols:
                # Les comptes déjà existants (dont Adnane) restent approuvés.
                cur.execute("ALTER TABLE users ADD COLUMN is_approved INTEGER NOT NULL DEFAULT 1")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_users_approved ON users(is_approved)")
            if "has_custom_name" not in user_cols:
                cur.execute("ALTER TABLE users ADD COLUMN has_custom_name INTEGER NOT NULL DEFAULT 0")
            if "onboarding_completed" not in user_cols:
                # Les comptes déjà existants (dont Adnane) ne sont pas interrompus par l'onboarding.
                cur.execute("ALTER TABLE users ADD COLUMN onboarding_completed INTEGER NOT NULL DEFAULT 1")
            if "age" not in user_cols:
                cur.execute("ALTER TABLE users ADD COLUMN age INTEGER DEFAULT 14")
            if "level" not in user_cols:
                cur.execute("ALTER TABLE users ADD COLUMN level TEXT DEFAULT '3AC'")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_badges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    course_id INTEGER,
                    badge_key TEXT NOT NULL,
                    unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    metadata_json TEXT,
                    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
                )
            """)

            # Migration user_badges : suppression de l'ancienne contrainte UNIQUE(user_id, badge_key)
            cur.execute("PRAGMA index_list(user_badges)")
            badge_indexes = cur.fetchall()
            has_bad_badge_unique = False
            for idx in badge_indexes:
                idx_name = idx["name"] if isinstance(idx, dict) or hasattr(idx, "keys") else idx[1]
                is_unique = idx["unique"] if isinstance(idx, dict) or hasattr(idx, "keys") else idx[2]
                is_partial = idx["partial"] if (isinstance(idx, dict) or hasattr(idx, "keys")) and "partial" in idx.keys() else (idx[4] if len(idx) > 4 else 0)
                if is_partial:
                    # Les index uniques partiels (par cours / globaux) sont valides : on les ignore.
                    continue
                if is_unique == 1:
                    cur.execute(f"PRAGMA index_info({idx_name})")
                    idx_cols = [c["name"] if isinstance(c, dict) or hasattr(c, "keys") else c[2] for c in cur.fetchall()]
                    if idx_cols in (["user_id", "badge_key"], ["badge_key", "user_id"]):
                        has_bad_badge_unique = True
                        break

            if has_bad_badge_unique:
                logger.info("Migration user_badges : suppression de la contrainte UNIQUE(user_id, badge_key) pour supporter les trophées par cours...")
                conn.execute("PRAGMA foreign_keys = OFF")
                conn.execute("DROP TABLE IF EXISTS user_badges_migration_temp")
                conn.execute("""
                    CREATE TABLE user_badges_migration_temp (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        course_id INTEGER,
                        badge_key TEXT NOT NULL,
                        unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        metadata_json TEXT,
                        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
                        FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
                    )
                """)
                cur.execute("PRAGMA table_info(user_badges)")
                existing_cols = [c["name"] if isinstance(c, dict) or hasattr(c, "keys") else c[1] for c in cur.fetchall()]
                if "course_id" in existing_cols:
                    conn.execute("""
                        INSERT INTO user_badges_migration_temp (id, user_id, course_id, badge_key, unlocked_at, metadata_json)
                        SELECT id, user_id, course_id, badge_key, unlocked_at, metadata_json FROM user_badges
                    """)
                else:
                    conn.execute("""
                        INSERT INTO user_badges_migration_temp (id, user_id, badge_key, unlocked_at, metadata_json)
                        SELECT id, user_id, badge_key, unlocked_at, metadata_json FROM user_badges
                    """)
                conn.execute("DROP TABLE user_badges")
                conn.execute("ALTER TABLE user_badges_migration_temp RENAME TO user_badges")
                conn.execute("PRAGMA foreign_keys = ON")

            cur.execute("PRAGMA table_info(user_badges)")
            badge_cols = [row["name"] for row in cur.fetchall()]
            if "course_id" not in badge_cols:
                try:
                    cur.execute("ALTER TABLE user_badges ADD COLUMN course_id INTEGER REFERENCES courses(id) ON DELETE CASCADE")
                except Exception:
                    try:
                        cur.execute("ALTER TABLE user_badges ADD COLUMN course_id INTEGER")
                    except Exception:
                        pass
            cur.execute("CREATE INDEX IF NOT EXISTS idx_user_badges_user ON user_badges(user_id)")
            cur.execute("PRAGMA table_info(user_badges)")
            refreshed_badge_cols = [row["name"] for row in cur.fetchall()]
            if "course_id" in refreshed_badge_cols:
                cur.execute("CREATE INDEX IF NOT EXISTS idx_user_badges_course ON user_badges(user_id, course_id)")
                cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_user_badges_course_unique ON user_badges(user_id, course_id, badge_key) WHERE course_id IS NOT NULL")
                cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_user_badges_global_unique ON user_badges(user_id, badge_key) WHERE course_id IS NULL")

            cur.execute("PRAGMA table_info(courses)")
            course_cols = [row["name"] for row in cur.fetchall()]
            if "mindmap_code" not in course_cols:
                cur.execute("ALTER TABLE courses ADD COLUMN mindmap_code TEXT")
            if "animation_simulation_html" not in course_cols:
                cur.execute("ALTER TABLE courses ADD COLUMN animation_simulation_html TEXT")

            for tbl in ["courses", "quizzes", "quiz_attempts", "chat_messages"]:
                cur.execute(f"PRAGMA table_info({tbl})")
                cols = [row["name"] for row in cur.fetchall()]
                if "user_id" not in cols:
                    cur.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE")

            # 2b. Migration courses : suppression de la contrainte UNIQUE globale sur file_hash
            cur.execute("PRAGMA index_list(courses)")
            indexes = cur.fetchall()
            has_unique_hash = False
            for idx in indexes:
                if (
                    idx["unique"] == 1
                    and not idx["partial"]
                    and idx["name"] not in ("idx_courses_null_user_hash", "idx_courses_user_hash")
                ):
                    idx_name = idx["name"]
                    cur.execute(f"PRAGMA index_info({idx_name})")
                    cols = [c["name"] for c in cur.fetchall()]
                    if cols == ["file_hash"]:
                        has_unique_hash = True
                        break

            if has_unique_hash:
                logger.info("Migration courses : suppression de la contrainte UNIQUE globale sur file_hash...")
                conn.execute("PRAGMA foreign_keys = OFF")
                conn.execute("DROP TABLE IF EXISTS courses_temp_migration")
                conn.execute("""
                    CREATE TABLE courses_temp_migration (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER,
                        title TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        language TEXT NOT NULL,
                        file_path TEXT NOT NULL,
                        file_hash TEXT NOT NULL,
                        file_name TEXT NOT NULL,
                        raw_text TEXT,
                        summary_markdown TEXT,
                        key_concepts_json TEXT,
                        mindmap_code TEXT,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
                    )
                """)
                cur.execute("PRAGMA table_info(courses)")
                source_cols = [c["name"] for c in cur.fetchall()]
                if "mindmap_code" in source_cols:
                    conn.execute("""
                        INSERT INTO courses_temp_migration (id, user_id, title, subject, language, file_path, file_hash, file_name, raw_text, summary_markdown, key_concepts_json, mindmap_code, created_at, updated_at)
                        SELECT id, user_id, title, subject, language, file_path, file_hash, file_name, raw_text, summary_markdown, key_concepts_json, mindmap_code, created_at, updated_at FROM courses
                    """)
                else:
                    conn.execute("""
                        INSERT INTO courses_temp_migration (id, user_id, title, subject, language, file_path, file_hash, file_name, raw_text, summary_markdown, key_concepts_json, created_at, updated_at)
                        SELECT id, user_id, title, subject, language, file_path, file_hash, file_name, raw_text, summary_markdown, key_concepts_json, created_at, updated_at FROM courses
                    """)
                conn.execute("DROP TABLE courses")
                conn.execute("ALTER TABLE courses_temp_migration RENAME TO courses")
                conn.execute("PRAGMA foreign_keys = ON")

            # Vérification finale post-migration : garantir la présence de mindmap_code et animation_simulation_html
            cur.execute("PRAGMA table_info(courses)")
            final_course_cols = [row["name"] for row in cur.fetchall()]
            if "mindmap_code" not in final_course_cols:
                cur.execute("ALTER TABLE courses ADD COLUMN mindmap_code TEXT")
            if "animation_simulation_html" not in final_course_cols:
                cur.execute("ALTER TABLE courses ADD COLUMN animation_simulation_html TEXT")

            # 3. Index et vues dépendant de user_id
            conn.executescript("""
                CREATE INDEX IF NOT EXISTS idx_courses_hash ON courses(file_hash);
                CREATE INDEX IF NOT EXISTS idx_courses_subject ON courses(subject);
                CREATE INDEX IF NOT EXISTS idx_courses_lang ON courses(language);
                CREATE INDEX IF NOT EXISTS idx_courses_user ON courses(user_id);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_courses_user_hash ON courses(user_id, file_hash) WHERE user_id IS NOT NULL;
                CREATE UNIQUE INDEX IF NOT EXISTS idx_courses_null_user_hash ON courses(file_hash) WHERE user_id IS NULL;
                CREATE INDEX IF NOT EXISTS idx_quizzes_user ON quizzes(user_id);
                CREATE INDEX IF NOT EXISTS idx_attempts_user ON quiz_attempts(user_id);
                CREATE INDEX IF NOT EXISTS idx_chat_user ON chat_messages(user_id);

                CREATE VIEW IF NOT EXISTS quiz_results AS SELECT * FROM quiz_attempts;
                CREATE VIEW IF NOT EXISTS chat_history AS SELECT * FROM chat_messages;
            """)

            # 4. Rétablir les cours indûment rattachés à des administrateurs comme cours partagés de l'établissement
            cur.execute("""
                UPDATE courses 
                SET user_id = NULL 
                WHERE user_id IN (SELECT id FROM users WHERE role = 'admin')
            """)

            # 5. Normalisation des chemins de fichiers de cours obsolètes ou migrés
            cur.execute("SELECT id, user_id, file_path, file_name, file_hash FROM courses WHERE file_path IS NOT NULL")
            course_rows = cur.fetchall()
            for c_row in course_rows:
                old_fp = c_row["file_path"]
                if old_fp and not os.path.exists(old_fp):
                    new_fp = resolve_course_file_path(
                        old_fp,
                        file_name=c_row["file_name"],
                        file_hash=c_row["file_hash"],
                        user_id=c_row["user_id"],
                        db_path=db_path,
                    )
                    if new_fp and new_fp != old_fp and os.path.exists(new_fp):
                        cur.execute("UPDATE courses SET file_path = ? WHERE id = ?", (new_fp, c_row["id"]))
                        logger.info(f"Normalisation chemin cours ID {c_row['id']}: {old_fp} -> {new_fp}")
    finally:
        conn.close()


# ===========================================================================
# GESTION DES UTILISATEURS & RÔLES (PREMIER CONNECTÉ = ADMIN)
# ===========================================================================

def get_user_count() -> int:
    """Retourne le nombre total d'utilisateurs enregistrés."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM users")
        return cur.fetchone()[0]
    finally:
        conn.close()


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    """Récupère un utilisateur par son ID."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    """Récupère un utilisateur par son adresse email."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_or_get_google_user(
    email: str,
    name: str,
    avatar_url: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Connecte ou enregistre un utilisateur Google OAuth selon la règle stricte :
    - Si aucun utilisateur n'existe en base : le tout premier reçoit le rôle 'admin'.
    - Tous les utilisateurs suivants reçoivent automatiquement le rôle 'student'.
    - Si l'utilisateur existe déjà : conserve son rôle existant et met à jour nom/avatar.
    """
    clean_email = email.strip().lower()
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE email = ?", (clean_email,))
            existing = cur.fetchone()

            if existing:
                user_dict = dict(existing)
                user_dict.setdefault("is_approved", 1)
                user_dict.setdefault("onboarding_completed", 1)
                # Vérification de suspension de compte
                if user_dict.get("is_blocked", 0) == 1:
                    raise PermissionError("⛔ Ce compte a été suspendu par l'administrateur. Veuillez contacter votre établissement.")

                # Mise à jour des informations si elles ont changé
                # Si l'utilisateur a personnalisé son nom (has_custom_name == 1), on ne l'écrase pas avec le nom Google
                custom_name_flag = user_dict.get("has_custom_name", 0)
                update_name = user_dict["name"] if custom_name_flag == 1 else (name or user_dict["name"])
                if (update_name != user_dict["name"]) or avatar_url:
                    cur.execute(
                        """
                        UPDATE users 
                        SET name = ?, avatar_url = COALESCE(?, avatar_url)
                        WHERE id = ?
                        """,
                        (update_name, avatar_url, user_dict["id"]),
                    )
                    user_dict["name"] = update_name
                    user_dict["avatar_url"] = avatar_url or user_dict.get("avatar_url")
                return user_dict

            # Détermination automatique du rôle si non spécifié
            if not role:
                cur.execute("SELECT COUNT(*) FROM users")
                total_users = cur.fetchone()[0]
                role = "admin" if total_users == 0 else "student"

            default_age = 14
            default_level = "3AC"
            # Le premier compte (admin) est approuvé d'office. Les nouveaux élèves
            # restent en attente jusqu'à validation explicite par l'administrateur.
            is_approved = 1 if role == "admin" else 0
            onboarding_completed = 1 if role == "admin" else 0
            cur.execute(
                """
                INSERT INTO users (email, name, avatar_url, role, is_blocked, is_approved, has_custom_name, onboarding_completed, age, level)
                VALUES (?, ?, ?, ?, 0, ?, 0, ?, ?, ?)
                """,
                (clean_email, name, avatar_url, role, is_approved, onboarding_completed, default_age, default_level),
            )
            new_id = cur.lastrowid

            return {
                "id": new_id,
                "email": clean_email,
                "name": name,
                "avatar_url": avatar_url,
                "role": role,
                "is_blocked": 0,
                "is_approved": is_approved,
                "has_custom_name": 0,
                "onboarding_completed": onboarding_completed,
                "age": default_age,
                "level": default_level,
                "created_at": datetime.now().isoformat(),
            }
    finally:
        conn.close()


def list_users(
    role: Optional[str] = None,
    is_blocked: Optional[bool] = None,
    is_approved: Optional[bool] = None,
) -> List[Dict[str, Any]]:
    """Liste les utilisateurs de la plateforme (filtrable par rôle et statut)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        query = "SELECT * FROM users WHERE 1=1"
        params: List[Any] = []
        if role:
            query += " AND role = ?"
            params.append(role)
        if is_blocked is not None:
            query += " AND is_blocked = ?"
            params.append(1 if is_blocked else 0)
        if is_approved is not None:
            query += " AND is_approved = ?"
            params.append(1 if is_approved else 0)
        query += " ORDER BY id ASC"
        cur.execute(query, params)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def set_user_approved_status(
    target_user_id: int,
    is_approved: bool,
    requesting_admin_id: Optional[int] = None,
) -> Tuple[bool, str]:
    """
    Approuve ou remet en attente un compte élève.
    - Un administrateur ne peut pas modifier son propre statut d'approbation.
    - Le statut d'un administrateur ne peut pas être retiré.
    - La révocation supprime immédiatement les sessions actives de l'élève.
    """
    if requesting_admin_id is not None and target_user_id == requesting_admin_id:
        return False, "Vous ne pouvez pas modifier votre propre statut d'approbation."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE id = ?", (target_user_id,))
            target = cur.fetchone()
            if not target:
                return False, "Utilisateur introuvable."

            target_dict = dict(target)
            if target_dict.get("role") == "admin":
                return False, "Un compte administrateur est toujours approuvé."

            new_val = 1 if is_approved else 0
            cur.execute("UPDATE users SET is_approved = ? WHERE id = ?", (new_val, target_user_id))
            if not is_approved:
                cur.execute("DELETE FROM user_sessions WHERE user_id = ?", (target_user_id,))
            status_text = "approuvé" if is_approved else "remis en attente de validation"
            return True, f"Le compte de {target_dict['name']} a été {status_text}."
    finally:
        conn.close()


def set_user_blocked_status(
    target_user_id: int,
    is_blocked: bool,
    requesting_admin_id: Optional[int] = None,
) -> Tuple[bool, str]:
    """
    Suspend ou réactive un compte utilisateur.
    Sécurités :
    - Un administrateur ne peut pas modifier le statut de blocage de son propre compte.
    - Impossible de suspendre le dernier administrateur actif.
    """
    if requesting_admin_id is not None and target_user_id == requesting_admin_id:
        return False, "Vous ne pouvez pas modifier le statut de blocage de votre propre compte."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE id = ?", (target_user_id,))
            target = cur.fetchone()
            if not target:
                return False, "Utilisateur introuvable."

            target_dict = dict(target)
            # Si on veut bloquer un administrateur, vérifier qu'il reste au moins un autre admin actif
            if is_blocked and target_dict["role"] == "admin":
                cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND (is_blocked = 0 OR is_blocked IS NULL) AND id != ?", (target_user_id,))
                active_admins_left = cur.fetchone()[0]
                if active_admins_left < 1:
                    return False, "Impossible de suspendre le dernier administrateur actif de la plateforme."

            new_val = 1 if is_blocked else 0
            cur.execute("UPDATE users SET is_blocked = ? WHERE id = ?", (new_val, target_user_id))
            if is_blocked:
                cur.execute("DELETE FROM user_sessions WHERE user_id = ?", (target_user_id,))
            status_text = "suspendu" if is_blocked else "réactivé"
            return True, f"Le compte de {target_dict['name']} a été {status_text} avec succès."
    finally:
        conn.close()


def update_user_role(
    target_user_id: int,
    new_role: str,
    requesting_admin_id: Optional[int] = None,
) -> Tuple[bool, str]:
    """
    Modifie le rôle d'un utilisateur ('admin' ou 'student').
    Sécurités :
    - Interdiction de rétrograder le dernier administrateur de la plateforme.
    """
    if new_role not in ("admin", "student"):
        return False, f"Rôle invalide : {new_role}. Rôles autorisés : 'admin', 'student'."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE id = ?", (target_user_id,))
            target = cur.fetchone()
            if not target:
                return False, "Utilisateur introuvable."

            target_dict = dict(target)
            if target_dict["role"] == new_role:
                return True, f"L'utilisateur a déjà le rôle '{new_role}'."

            # Si on rétrograde un admin en student, vérifier qu'il reste au moins un autre admin
            if target_dict["role"] == "admin" and new_role == "student":
                cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND id != ?", (target_user_id,))
                other_admins = cur.fetchone()[0]
                if other_admins < 1:
                    return False, "Impossible de rétrograder le dernier administrateur de la plateforme."

            cur.execute(
                "UPDATE users SET role = ?, is_approved = CASE WHEN ? = 'admin' THEN 1 ELSE is_approved END WHERE id = ?",
                (new_role, new_role, target_user_id),
            )
            role_label = "Administrateur" if new_role == "admin" else "Élève"
            return True, f"Le rôle de {target_dict['name']} a été mis à jour vers '{role_label}' avec succès."
    finally:
        conn.close()


def delete_user_account(
    target_user_id: int,
    requesting_admin_id: Optional[int] = None,
) -> Tuple[bool, str]:
    """
    Supprime définitivement un compte utilisateur, toutes ses données SQLite associées
    (cours, quiz, fiches, chats, paramètres) et son dossier physique sur disque.
    Sécurités :
    - Un administrateur ne peut pas supprimer son propre compte connecté.
    - Impossible de supprimer le dernier administrateur.
    """
    if requesting_admin_id is not None and target_user_id == requesting_admin_id:
        return False, "Vous ne pouvez pas supprimer votre propre compte administrateur actif."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM users WHERE id = ?", (target_user_id,))
            target = cur.fetchone()
            if not target:
                return False, "Utilisateur introuvable."

            target_dict = dict(target)
            if target_dict["role"] == "admin":
                cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin' AND id != ?", (target_user_id,))
                other_admins = cur.fetchone()[0]
                if other_admins < 1:
                    return False, "Impossible de supprimer le dernier administrateur de la plateforme."

            # 1. Nettoyage explicite des tables liées
            cur.execute("DELETE FROM chat_messages WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM quiz_attempts WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM quizzes WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM courses WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM flashcards WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM user_settings WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM user_sessions WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM concept_mastery WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM user_badges WHERE user_id = ?", (target_user_id,))
            cur.execute("DELETE FROM users WHERE id = ?", (target_user_id,))

        # 2. Nettoyage physique du dossier de l'utilisateur
        storage_base = Path(__file__).parent.parent / "storage" / "users" / str(target_user_id)
        if storage_base.exists() and storage_base.is_dir():
            shutil.rmtree(storage_base, ignore_errors=True)

        return True, f"Le compte de {target_dict['name']} ({target_dict['email']}) et l'ensemble de ses données ont été supprimés définitivement."
    finally:
        conn.close()


def update_user_name(user_id: int, new_name: str) -> Tuple[bool, str]:
    """Met à jour le nom d'affichage d'un utilisateur et verrouille sa personnalisation face à OAuth."""
    clean_name = new_name.strip()
    if not clean_name:
        return False, "Le nom ne peut pas être vide."
    if len(clean_name) < 2 or len(clean_name) > 60:
        return False, "Le nom doit comporter entre 2 et 60 caractères."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("UPDATE users SET name = ?, has_custom_name = 1 WHERE id = ?", (clean_name, user_id))
            if cur.rowcount == 0:
                return False, "Utilisateur introuvable."
            return True, "Nom d'affichage mis à jour avec succès !"
    finally:
        conn.close()


MOROCCAN_SCHOOL_LEVELS: List[str] = [
    # Primaire
    "1AEP",
    "2AEP",
    "3AEP",
    "4AEP",
    "5AEP",
    "6AEP",
    # Collège
    "1AC",
    "2AC",
    "3AC",
    # Lycée
    "Tronc Commun",
    "1BAC",
    "2BAC",
    # Supérieur
    "Supérieur",
]


def get_pedagogical_cycle(age: Optional[int] = None, level: Optional[str] = None) -> Dict[str, Any]:
    """
    Détermine le cycle scolaire et le profil pédagogique.
    Prend en compte le niveau scolaire explicite (s'il est spécifié) ou l'infère de l'âge.
    - Primaire : 1AEP à 6AEP (5 à 10 ans)
    - Collège : 1AC, 2AC, 3AC (11 à 14 ans) [Défaut 14 ans / 3AC]
    - Lycée : Tronc Commun, 1BAC, 2BAC (15 à 18 ans)
    - Supérieur : Enseignement Supérieur / Formation Adulte (19 ans et +)
    """
    safe_age = 14
    if age is not None:
        try:
            safe_age = int(age)
        except (ValueError, TypeError):
            safe_age = 14

    if safe_age < 5:
        safe_age = 5
    elif safe_age > 100:
        safe_age = 100

    clean_level = (level.strip() if isinstance(level, str) else "") or None

    # Si un niveau explicite est fourni, il prime sur l'inférence d'âge
    if clean_level:
        lvl_upper = clean_level.upper()
        if any(lvl_upper.startswith(p) for p in ["1AEP", "2AEP", "3AEP", "4AEP", "5AEP", "6AEP"]) or "PRIMAIRE" in lvl_upper:
            return {
                "age": safe_age,
                "level": clean_level,
                "stage": "primary",
                "stage_label": f"Primaire ({clean_level})" if "AEP" in clean_level else "Primaire",
                "cycle_name": f"Cycle Primaire ({clean_level})",
                "badge_text": f"🎒 {clean_level} ({safe_age} ans)",
                "tone": "simple, ludique, visuel, très encourageant",
            }
        elif "1AC" in lvl_upper:
            return {
                "age": safe_age,
                "level": "1AC",
                "stage": "middle",
                "stage_label": "Collège (1AC)",
                "cycle_name": "Cycle Collégial (1AC)",
                "badge_text": f"🎒 1AC ({safe_age} ans)",
                "tone": "structuré, clair, motivant, orienté découverte et méthodologie du collège",
            }
        elif "2AC" in lvl_upper:
            return {
                "age": safe_age,
                "level": "2AC",
                "stage": "middle",
                "stage_label": "Collège (2AC)",
                "cycle_name": "Cycle Collégial (2AC)",
                "badge_text": f"🎒 2AC ({safe_age} ans)",
                "tone": "structuré, clair, motivant, consolidation des acquis du collège",
            }
        elif "3AC" in lvl_upper:
            return {
                "age": safe_age,
                "level": "3AC",
                "stage": "middle",
                "stage_label": "Collège (3AC)",
                "cycle_name": "Cycle Collégial (1AC - 3AC)",
                "badge_text": f"🎒 3AC ({safe_age} ans)",
                "tone": "structuré, clair, motivant, orienté réussite aux examens du collège",
            }
        elif "TRONC" in lvl_upper or "TC" in lvl_upper:
            return {
                "age": safe_age,
                "level": "Tronc Commun",
                "stage": "high",
                "stage_label": "Lycée (Tronc Commun)",
                "cycle_name": "Cycle Secondaire Qualifiant (Lycée - Tronc Commun)",
                "badge_text": f"🏛️ Tronc Commun ({safe_age} ans)",
                "tone": "académique, rigoureux, méthodologique, orientation",
            }
        elif "1BAC" in lvl_upper:
            return {
                "age": safe_age,
                "level": "1BAC",
                "stage": "high",
                "stage_label": "Lycée (1BAC)",
                "cycle_name": "Cycle Secondaire Qualifiant (1BAC - Examen Régional)",
                "badge_text": f"🏛️ 1BAC ({safe_age} ans)",
                "tone": "académique, rigoureux, analytique, préparation à l'examen régional",
            }
        elif "2BAC" in lvl_upper or "BAC" in lvl_upper:
            return {
                "age": safe_age,
                "level": "2BAC",
                "stage": "high",
                "stage_label": "Lycée (2BAC - Baccalauréat)",
                "cycle_name": "Cycle Secondaire Qualifiant (2BAC - Baccalauréat)",
                "badge_text": f"🏛️ 2BAC ({safe_age} ans)",
                "tone": "académique, rigoureux, analytique, préparation aux épreuves du Baccalauréat",
            }
        elif "SUP" in lvl_upper:
            return {
                "age": safe_age,
                "level": "Supérieur",
                "stage": "higher",
                "stage_label": "Supérieur / Adulte",
                "cycle_name": "Enseignement Supérieur & Formation Continue",
                "badge_text": f"🎓 Supérieur ({safe_age} ans)",
                "tone": "universitaire, professionnel, critique, approfondissement conceptuel",
            }

    # Inférence automatique selon l'âge lorsque le niveau n'est pas précisé
    if safe_age <= 10:
        level_inferred = "1AEP" if safe_age <= 6 else f"{safe_age - 5}AEP"
        return {
            "age": safe_age,
            "level": level_inferred,
            "stage": "primary",
            "stage_label": "Primaire",
            "cycle_name": "Cycle Primaire (CP - CM2)",
            "badge_text": f"🎒 Primaire ({safe_age} ans)",
            "tone": "simple, ludique, visuel, très encourageant",
        }
    elif safe_age <= 14:
        if safe_age in (11, 12):
            inferred_lvl = "1AC"
            stage_lbl = "Collège (1AC)"
        elif safe_age == 13:
            inferred_lvl = "2AC"
            stage_lbl = "Collège (2AC)"
        else:
            inferred_lvl = "3AC"
            stage_lbl = "Collège (3AC)"
        return {
            "age": safe_age,
            "level": inferred_lvl,
            "stage": "middle",
            "stage_label": stage_lbl,
            "cycle_name": "Cycle Collégial (1AC - 3AC)",
            "badge_text": f"🎒 Collège ({safe_age} ans)",
            "tone": "structuré, clair, motivant, orienté réussite aux examens du collège",
        }
    elif safe_age <= 18:
        if safe_age == 15:
            inferred_lvl = "Tronc Commun"
        elif safe_age == 16:
            inferred_lvl = "1BAC"
        else:
            inferred_lvl = "2BAC"
        return {
            "age": safe_age,
            "level": inferred_lvl,
            "stage": "high",
            "stage_label": "Lycée (Baccalauréat)",
            "cycle_name": "Cycle Secondaire Qualifiant (Lycée)",
            "badge_text": f"🏛️ Lycée ({safe_age} ans)",
            "tone": "académique, rigoureux, analytique, préparation aux épreuves du Baccalauréat",
        }
    else:
        return {
            "age": safe_age,
            "level": "Supérieur",
            "stage": "higher",
            "stage_label": "Supérieur / Adulte",
            "cycle_name": "Enseignement Supérieur & Formation Continue",
            "badge_text": f"🎓 Supérieur ({safe_age} ans)",
            "tone": "universitaire, professionnel, critique, approfondissement conceptuel",
        }


def update_user_age(user_id: int, age: int) -> Tuple[bool, str]:
    """Met à jour l'âge de l'élève pour adapter les contenus générés par l'IA."""
    try:
        val = int(age)
    except (ValueError, TypeError):
        return False, "L'âge doit être un nombre entier valide."

    if val < 5 or val > 100:
        return False, "L'âge doit être compris entre 5 et 100 ans."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("UPDATE users SET age = ? WHERE id = ?", (val, user_id))
            if cur.rowcount == 0:
                return False, "Utilisateur introuvable."
            cycle = get_pedagogical_cycle(val)
            return True, f"Âge enregistré ({val} ans — {cycle['cycle_name']}) !"
    finally:
        conn.close()


def update_user_level(user_id: int, level: str) -> Tuple[bool, str]:
    """Met à jour le niveau scolaire de l'élève (ex: 1AC, 2AC, 3AC, Tronc Commun, 1BAC, 2BAC...)."""
    clean_lvl = (level or "").strip()
    if not clean_lvl:
        return False, "Le niveau scolaire ne peut pas être vide."

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("UPDATE users SET level = ? WHERE id = ?", (clean_lvl, user_id))
            if cur.rowcount == 0:
                return False, "Utilisateur introuvable."
            return True, f"Niveau scolaire mis à jour ({clean_lvl}) !"
    finally:
        conn.close()


def complete_user_onboarding(user_id: int, name: str, age: int, level: str) -> Tuple[bool, str, Dict[str, Any]]:
    """Enregistre le profil d'inscription (nom, âge, niveau) et marque l'onboarding terminé."""
    clean_name = (name or "").strip()
    clean_level = (level or "").strip()
    if len(clean_name) < 2:
        return False, "Le prénom ou nom d'affichage doit contenir au moins 2 caractères.", {}
    try:
        clean_age = int(age)
    except (TypeError, ValueError):
        return False, "L'âge doit être un nombre entier valide.", {}
    if clean_age < 5 or clean_age > 100:
        return False, "L'âge doit être compris entre 5 et 100 ans.", {}
    if not clean_level:
        return False, "Le niveau scolaire est obligatoire.", {}

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                """
                UPDATE users
                SET name = ?, has_custom_name = 1, age = ?, level = ?, onboarding_completed = 1
                WHERE id = ?
                """,
                (clean_name, clean_age, clean_level, user_id),
            )
            if cur.rowcount == 0:
                return False, "Utilisateur introuvable.", {}
            cur.execute("SELECT * FROM users WHERE id = ?", (user_id,))
            updated = dict(cur.fetchone())
            return True, "Profil d'inscription enregistré !", updated
    finally:
        conn.close()


# ===========================================================================
# SESSIONS UTILISATEURS PERSISTANTES (RÉSISTANCE AU RAFRAÎCHISSEMENT F5)
# ===========================================================================

def create_user_session(user_id: int, days_valid: int = 30) -> str:
    """Génère un jeton de session sécurisé pour l'utilisateur, persistant à travers les rechargements de page."""
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now() + timedelta(days=days_valid)).isoformat()
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO user_sessions (token, user_id, expires_at)
                VALUES (?, ?, ?)
                """,
                (token, user_id, expires_at),
            )
            return token
    finally:
        conn.close()


def get_user_from_session_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Vérifie la validité d'un jeton de session :
    - Token existant et non expiré
    - Utilisateur existant et non suspendu
    Retourne le dictionnaire de l'utilisateur ou None.
    """
    if not token or not isinstance(token, str):
        return None

    clean_token = token.strip()
    if not clean_token:
        return None

    now_iso = datetime.now().isoformat()
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT s.token, s.user_id, s.expires_at, u.*
                FROM user_sessions s
                JOIN users u ON s.user_id = u.id
                WHERE s.token = ?
                """,
                (clean_token,),
            )
            row = cur.fetchone()
            if not row:
                return None

            row_dict = dict(row)
            expires_at = row_dict.get("expires_at")
            if expires_at and expires_at < now_iso:
                cur.execute("DELETE FROM user_sessions WHERE token = ?", (clean_token,))
                return None

            if row_dict.get("is_blocked", 0) == 1:
                cur.execute("DELETE FROM user_sessions WHERE token = ?", (clean_token,))
                return None

            return {
                "id": row_dict["id"],
                "email": row_dict["email"],
                "name": row_dict["name"],
                "avatar_url": row_dict.get("avatar_url"),
                "role": row_dict["role"],
                "is_blocked": row_dict.get("is_blocked", 0),
                "is_approved": row_dict.get("is_approved", 1),
                "has_custom_name": row_dict.get("has_custom_name", 0),
                "onboarding_completed": row_dict.get("onboarding_completed", 1),
                "age": row_dict.get("age", 14),
                "level": row_dict.get("level"),
                "created_at": row_dict.get("created_at"),
            }
    finally:
        conn.close()


def delete_user_session(token: Optional[str]) -> None:
    """Supprime un jeton de session lors de la déconnexion explicite."""
    if not token or not isinstance(token, str):
        return
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM user_sessions WHERE token = ?", (token.strip(),))
    finally:
        conn.close()


def cleanup_expired_sessions() -> int:
    """Nettoie les sessions expirées en base."""
    now_iso = datetime.now().isoformat()
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM user_sessions WHERE expires_at < ?", (now_iso,))
            return cur.rowcount
    finally:
        conn.close()


def get_global_admin_kpis() -> Dict[str, Any]:
    """Calcule les indicateurs globaux de supervision pour le tableau de bord administrateur."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM users WHERE role = 'student'")
        total_students = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM users WHERE role = 'student' AND is_approved = 0")
        pending_students = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM users WHERE role = 'student' AND (is_blocked = 0 OR is_blocked IS NULL) AND is_approved = 1")
        active_students = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM users WHERE role = 'student' AND is_blocked = 1")
        blocked_students = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'")
        total_admins = cur.fetchone()[0]

        cur.execute("SELECT COUNT(DISTINCT file_hash) FROM courses")
        total_courses = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM quizzes")
        total_quizzes = cur.fetchone()[0]

        cur.execute("""
            SELECT 
                COUNT(*) as total_attempts,
                COALESCE(SUM(score), 0) as total_score,
                COALESCE(SUM(total_questions), 0) as total_questions
            FROM quiz_attempts
        """)
        row = cur.fetchone()
        attempts = row["total_attempts"]
        t_score = row["total_score"]
        t_q = row["total_questions"]
        avg_success = round((t_score / t_q * 100), 1) if t_q > 0 else 0.0

        # Résumé par élève (requêtes indépendantes sans produit cartésien)
        cur.execute("""
            SELECT 
                u.id as user_id,
                u.name,
                u.email,
                u.role,
                COALESCE(u.is_blocked, 0) as is_blocked,
                COALESCE(u.is_approved, 0) as is_approved,
                u.created_at,
                COALESCE(u.age, 14) as age,
                u.level,
                (
                    SELECT COUNT(DISTINCT file_hash) 
                    FROM courses 
                    WHERE user_id = u.id OR user_id IS NULL
                ) as course_count,
                COALESCE(q_agg.attempt_count, 0) as attempt_count,
                COALESCE(q_agg.student_score, 0) as student_score,
                COALESCE(q_agg.student_questions, 0) as student_questions
            FROM users u
            LEFT JOIN (
                SELECT 
                    user_id,
                    COUNT(id) as attempt_count,
                    SUM(score) as student_score,
                    SUM(total_questions) as student_questions
                FROM quiz_attempts
                GROUP BY user_id
            ) q_agg ON u.id = q_agg.user_id
            WHERE u.role = 'student'
            ORDER BY u.created_at DESC
        """)
        students_summary = []
        for r in cur.fetchall():
            d = dict(r)
            sq = d.get("student_questions", 0)
            ss = d.get("student_score", 0)
            d["average_rate"] = round((ss / sq * 100), 1) if sq > 0 else 0.0
            cycle = get_pedagogical_cycle(d.get("age", 14), level=d.get("level"))
            d["cycle"] = cycle
            d["level"] = d.get("level") or cycle.get("level", "3AC")
            students_summary.append(d)

        return {
            "total_students": total_students,
            "active_students": active_students,
            "pending_students": pending_students,
            "blocked_students": blocked_students,
            "total_admins": total_admins,
            "total_courses": total_courses,
            "total_quizzes": total_quizzes,
            "total_attempts": attempts,
            "average_success_rate": avg_success,
            "students_summary": students_summary,
        }
    finally:
        conn.close()


# ===========================================================================
# PARAMÈTRES INDIVIDUELS PAR UTILISATEUR (CLÉS API, ETC.)
# ===========================================================================

def get_user_setting(user_id: int, key: str, default: Optional[str] = None) -> Optional[str]:
    """Récupère un paramètre isolé propre à un utilisateur."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT value FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key))
        row = cur.fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_user_setting(user_id: int, key: str, value: str) -> None:
    """Enregistre un paramètre isolé propre à un utilisateur."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO user_settings (user_id, key, value)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value
                """,
                (user_id, key, value),
            )
    finally:
        conn.close()


def delete_user_setting(user_id: int, key: str) -> None:
    """Supprime un paramètre isolé propre à un utilisateur (clé API compromise, etc.)."""
    conn = get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key))
    finally:
        conn.close()


def set_user_openrouter_access(user_id: int, allowed: bool) -> None:
    """Accorde ou révoque l'accès à la clé OpenRouter globale de l'école pour un utilisateur spécifique."""
    set_user_setting(user_id, "ALLOW_OPENROUTER", "true" if allowed else "false")


def is_user_openrouter_allowed(user_id: Optional[int]) -> bool:
    """
    Vérifie si un utilisateur est expressément autorisé par l'administrateur
    à bénéficier de la clé OpenRouter globale de l'école.
    Les administrateurs ont toujours accès par défaut.
    """
    if not user_id:
        return False
    user = get_user_by_id(user_id)
    if user and user.get("role") == "admin":
        return True
    val = get_user_setting(user_id, "ALLOW_OPENROUTER")
    return val == "true"


def get_openrouter_authorized_user_ids() -> List[int]:
    """Retourne la liste des IDs utilisateurs autorisés à utiliser la clé OpenRouter globale."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT user_id FROM user_settings WHERE key = 'ALLOW_OPENROUTER' AND value = 'true'")
        return [row["user_id"] for row in cur.fetchall()]
    finally:
        conn.close()


# ===========================================================================
# EXTRACTION ET VALIDATION DES NOTIONS DU COURS (ANTI-GÉNÉRIQUE)
# ===========================================================================

def normalize_text_for_concept_check(text: str) -> str:
    """
    Normalise le texte pour la détection fiable de notions génériques :
    retire les diacritiques arabes (tashkeel/harakat), unifie les lettres arabes (alif, taa marbuta, yaa),
    retire les accents latins et la ponctuation superflue.
    """
    if not text:
        return ""
    t = text.strip().lower()
    t = re.sub(r"^[0-9\W_]+|[0-9\W_]+$", "", t).strip()
    t = re.sub(r"[*#_`]+", "", t).strip()

    # 1. Normalisation Arabe : retirer le tashkeel (fatha, damma, kasra, sukun, shadda, tanween, dagger alif, tatweel)
    t = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", t)
    # Normaliser alef
    t = re.sub(r"[إأآٱ]", "ا", t)
    # Normaliser taa marbuta
    t = re.sub(r"ة", "ه", t)
    # Normaliser yaa / alef maqsura
    t = re.sub(r"[ىي]", "ي", t)

    # 2. Normalisation Latin (Français / Anglais) : retirer les accents
    t = "".join(
        c for c in unicodedata.normalize("NFD", t)
        if unicodedata.category(c) != "Mn"
    )
    return t


GENERIC_KEYWORDS_NORMALIZED = [
    # Arabe - Pièges, erreurs, examens
    "فخ", "فخاخ", "مزلق", "مزالق", "خطا", "اخطاء", "يقع فيها", "انتبه يا بطل",
    "الامتحان الموحد", "الامتحان الجهوي", "الامتحان الوطني", "الامتحانات الاشهاديه",
    "تتكرر في الامتحان", "يجب ان اعرفها", "لضمان النقطه الكامله", "لضمان الامتياز",
    # Arabe - Méta-catégories de sections de fiches express
    "المفاهيم والتعاريف", "المفاهيم والمصطلحات", "المفاهيم المحوريه",
    "الكلمات والمفاهيم", "المفاهيم الاساسيه", "المفاهيم المركزيه",
    "القواعد الذهبيه", "القواعد والبرهنات", "النماذج والقواعد", "القواعد والصيغ",
    "طريقه التطبيق", "منهجيه التطبيق", "منهجيه الحل", "خطوات التطبيق",
    "نصيحه التحرير", "توجيهات منهجيه", "رويه نقديه", "سر التفوق", "سر النجاح",
    "العناصر المفتاحيه", "التواريخ والعناصر المفتاحيه", "التواريخ والعناصر",
    # Arabe - Anciennes formules génériques fabriquées
    "مفهوم وتعريف", "الخاصيات والقواعد", "الخاصيات والقواعد الاساسيه",
    "تطبيقات وتمارين", "تطبيقات وتمارين نموذجيه", "حالات خاصه وملاحظات", "حالات خاصه وملاحظات هامه",
    # Français - Pièges, erreurs
    "piege", "erreur frequente", "erreurs frequentes", "erreur classique", "erreurs classiques",
    "ecueil", "ecueils", "attention au petit piege",
    # Français - Méta-catégories de sections de fiches express
    "methode d'application", "methode d application", "demarche de resolution", "methodologie",
    "definitions & principes", "definition & principe", "definitions fondamentales",
    "proprietes, theoremes et formules", "proprietes & formules",
    "notions fondamentales", "notion fondamentale", "notions cles", "notion cle",
    "formules, regles & proprietes", "vocabulaire & les idees", "super words & key ideas",
    "l'idee cle", "idee cle en 1 minute",
    "astuce redaction", "astuce de champion", "conseil methodologique", "astuces pour les points",
    "gagner des points", "note maximale",
    "examen normalise", "examen blanc", "baccalaureat",
    # Français - Anciennes formules génériques fabriquées
    "definition et principes", "proprietes et formules", "applications et demarches types",
    "cas particuliers et verifications",
    # Anglais - Traps, pitfalls, templates
    "trap", "pitfall", "frequent error", "common mistake",
    "application method", "core concept", "rules and formulas", "golden rules",
    "star tip", "top marks", "writing strategy", "maximum marks",
    "definition and core principles", "essential formulas and properties",
    "practical worked examples", "special cases and applications",
]

LONE_GENERIC_WORDS_NORMALIZED = {
    "propriete", "proprietes", "formule", "formules", "definition", "definitions",
    "generalite", "generalites", "introduction", "conclusion", "fiche", "resume",
    "cours", "lecon", "notion", "notions", "methode", "methodes",
    "الخاصيات", "التعاريف", "القواعد", "الدرس", "ملخص", "مقدمه", "مفاهيم", "مصطلحات",
    "properties", "rules", "definitions", "summary", "lesson", "notes",
}


def is_generic_concept(text: str) -> bool:
    """
    Vérifie si un intitulé est une méta-catégorie générique (ex: Pièges d'examen,
    Méthode d'application, Définitions fondamentales, Formules, فخاخ الامتحان)
    plutôt qu'une notion réelle du cours.
    Gère la normalisation totale du texte (y compris le Tashkeel arabe et les accents français).
    """
    if not text or not text.strip():
        return True

    norm = normalize_text_for_concept_check(text)
    if not norm:
        return True

    if norm in LONE_GENERIC_WORDS_NORMALIZED:
        return True

    for kw in GENERIC_KEYWORDS_NORMALIZED:
        if kw in norm:
            return True

    return False


def extract_real_course_concepts(course: Dict[str, Any]) -> List[str]:
    """
    Extrait les notions pédagogiques réelles et concrètes d'un cours à partir de sa fiche/résumé
    ou de son texte brut, en éliminant strictement les méta-catégories génériques.
    Ne fabrique JAMAIS de fausses notions passe-partout.
    """
    # 1. Vérifier si des notions non génériques existent déjà dans key_concepts
    raw_concepts = course.get("key_concepts") or []
    valid_concepts = [c.strip() for c in raw_concepts if c and not is_generic_concept(c)]
    if len(valid_concepts) >= 2:
        return valid_concepts

    # 2. Extraire depuis le résumé markdown ou le texte brut
    summary = course.get("summary_markdown") or ""
    raw_text = course.get("raw_text") or ""
    extracted: List[str] = []

    # 2.A Extraction depuis le résumé markdown (Fiche Express)
    if summary:
        # a) Puces en gras : "- **Notion réelle :** explication..." ou "- **Notion réelle** : explication..."
        # Accepte le deux-points à l'intérieur ou à l'extérieur des astérisques
        bold_bullets = re.findall(r"^[\s\-*•\d\.]*\*\*([^*]{3,70})\*\*", summary, flags=re.MULTILINE)
        for b in bold_bullets:
            b_clean = re.sub(r"[:\s]+$", "", b.strip())
            b_clean = re.sub(r"^[0-9\.\)\-\s:]+", "", b_clean).strip()
            b_clean = re.sub(r"[()\[\]{}]+", "", b_clean).strip()
            if len(b_clean) >= 3 and not is_generic_concept(b_clean) and b_clean not in extracted:
                extracted.append(b_clean)

        # b) Sous-titres markdown non génériques (## ou ###)
        if len(extracted) < 2:
            headings = re.findall(r"^#{2,3}\s+(?:[0-9]+[.\-)]\s*)?([^\n#]{3,70})", summary, flags=re.MULTILINE)
            for h in headings:
                h_clean = re.sub(r"^[^\w\s]+", "", h.strip())  # retire emojis
                h_clean = re.sub(r"^[0-9\.\)\-\s:]+", "", h_clean).strip()
                h_clean = re.sub(r"[:\s]+$", "", h_clean).strip()
                if len(h_clean) >= 3 and not is_generic_concept(h_clean) and h_clean not in extracted:
                    extracted.append(h_clean)

    # 2.B Si le résumé n'a pas suffi (< 2 notions), extraire depuis le texte brut du cours (raw_text)
    if len(extracted) < 2 and raw_text:
        for line in raw_text.splitlines():
            line_str = line.strip()
            if not line_str:
                continue
            # Pattern A: Axes / Sections (ex: المحور الأول: مفهوم العبادة / I - Définition / 1- Notion)
            m = re.match(
                r"^(?:المحور|المطلب|الفقرة|النشاط|المفهوم|أولا|ثانيا|ثالثا|رابعا|خامسا|axe|partie|chapitre|[IVX]+|\d+)[\s\.\-:\)]+([^\n:]{3,65})",
                line_str,
                flags=re.IGNORECASE,
            )
            if m:
                c_clean = m.group(1).strip()
                c_clean = re.sub(r"^[0-9\.\)\-\s:]+", "", c_clean).strip()
                c_clean = re.sub(r"[()\[\]{}]+", "", c_clean).strip()
                if len(c_clean) >= 3 and not is_generic_concept(c_clean) and c_clean not in extracted:
                    extracted.append(c_clean)
            # Pattern B: Lignes courtes se terminant par un deux-points ":" (ex: "مفهوم العبادة:", "غايات العبادة:")
            elif line_str.endswith(":") and 4 <= len(line_str[:-1].strip()) <= 60:
                c_clean = line_str[:-1].strip()
                c_clean = re.sub(r"^[0-9\.\)\-\sIIVVXXa-zA-Z]+", "", c_clean).strip()
                c_clean = re.sub(r"[()\[\]{}]+", "", c_clean).strip()
                if len(c_clean) >= 3 and not is_generic_concept(c_clean) and c_clean not in extracted:
                    extracted.append(c_clean)

            if len(extracted) >= 6:
                break

    # 2.C Décomposition propre du titre si le cours a un titre composé (ex: "العبادة صفة إيمان ودليل خضوع")
    if len(extracted) < 2:
        title = (course.get("title") or "").strip()
        if title:
            # Séparateurs de notions dans un titre : ':', ' - ', ' / ', et en arabe ' و ' ou ' و'
            parts = re.split(r"[:\-/|]|(?:\s+و(?=\w))", title)
            for p in parts:
                p_clean = p.strip()
                p_clean = re.sub(r"^[0-9\.\)\-\s:]+", "", p_clean).strip()
                p_clean = re.sub(r"[()\[\]{}]+", "", p_clean).strip()
                if len(p_clean) >= 4 and not is_generic_concept(p_clean) and p_clean not in extracted:
                    extracted.append(p_clean)

    # Note : Si aucune notion réelle n'est trouvée, on retourne la liste telle quelle (qui peut être vide).
    # Il est STRICTEMENT INTERDIT d'inventer des fausses notions passe-partout.
    return extracted[:6]


# ===========================================================================
# OPÉRATIONS CRUD SUR LES COURS (CLOISONNÉES PAR USER_ID)
# ===========================================================================

def resolve_course_file_path(
    file_path: Optional[str],
    file_name: Optional[str] = None,
    file_hash: Optional[str] = None,
    user_id: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> Optional[str]:
    """
    Résout et ré-ancre dynamiquement le chemin d'un fichier de cours vers le système de fichiers actuel.
    Garantit la portabilité complète des cours lors des restaurations ou déménagements de plateforme
    (ex: migration de Streamlit Cloud vers un serveur dédié).
    """
    if not file_path:
        return None

    # 1. Si le chemin direct existe déjà sur le disque, le retourner immédiatement
    if os.path.exists(file_path):
        return file_path

    try:
        storage_root = (db_path or get_db_path()).parent.resolve()
    except Exception:
        storage_root = Path(DEFAULT_DB_DIR).resolve()

    norm_path = file_path.replace("\\", "/")

    # 2. Si le chemin contient 'storage/'
    if "storage/" in norm_path:
        rel_subpath = norm_path.split("storage/", 1)[1].lstrip("/")
        candidate = storage_root / rel_subpath
        if candidate.exists():
            return str(candidate)

    base_name = Path(norm_path).name

    # 3. Vérification dans le dossier de l'élève
    if user_id is not None:
        user_cand = storage_root / "users" / str(user_id) / "cours" / base_name
        if user_cand.exists():
            return str(user_cand)

    # 4. Vérification dans le dossier cours partagé
    legacy_cand = storage_root / "cours" / base_name
    if legacy_cand.exists():
        return str(legacy_cand)

    # 5. Recherche dans n'importe quel dossier utilisateur
    user_matches = list(storage_root.glob(f"users/*/cours/{base_name}"))
    if user_matches:
        return str(user_matches[0])

    # 6. Recherche par hash de fichier (strictement .pdf)
    if file_hash and len(file_hash) >= 8:
        hash_prefix = file_hash[:8]
        if user_id is not None:
            user_hash_matches = [p for p in (storage_root / "users" / str(user_id) / "cours").glob(f"*{hash_prefix}*") if p.suffix.lower() == ".pdf"]
            if user_hash_matches:
                return str(user_hash_matches[0])

        legacy_hash_matches = [p for p in (storage_root / "cours").glob(f"*{hash_prefix}*") if p.suffix.lower() == ".pdf"]
        if legacy_hash_matches:
            return str(legacy_hash_matches[0])

        all_hash_matches = [p for p in storage_root.glob(f"users/*/cours/*{hash_prefix}*") if p.suffix.lower() == ".pdf"]
        if all_hash_matches:
            return str(all_hash_matches[0])

    # 7. Recherche par nom d'origine (file_name)
    if file_name and file_name != base_name:
        if user_id is not None:
            user_fn_cand = storage_root / "users" / str(user_id) / "cours" / file_name
            if user_fn_cand.exists():
                return str(user_fn_cand)

        legacy_fn_cand = storage_root / "cours" / file_name
        if legacy_fn_cand.exists():
            return str(legacy_fn_cand)

        fn_matches = list(storage_root.glob(f"users/*/cours/{file_name}"))
        if fn_matches:
            return str(fn_matches[0])

    # Repli : chemin original
    return file_path


def ensure_course_pdf_on_disk(course: Dict[str, Any]) -> Optional[str]:
    """
    Garantit la présence physique d'un fichier PDF valide pour le cours.
    Si le fichier original d'import n'est plus sur le disque, génère automatiquement
    un document PDF propre, structuré et mis en page à partir du texte extrait et du résumé.
    """
    if not course:
        return None

    cid = course.get("id")
    raw_fp = course.get("file_path")
    fn = course.get("file_name") or f"cours_{cid}.pdf"
    if not fn.lower().endswith(".pdf"):
        fn = f"{fn}.pdf"
    fh = course.get("file_hash") or f"hash_{cid}"
    uid = course.get("user_id")

    resolved = resolve_course_file_path(raw_fp, file_name=fn, file_hash=fh, user_id=uid)
    if resolved and os.path.exists(resolved):
        return resolved

    try:
        storage_root = get_db_path().parent.resolve()
    except Exception:
        storage_root = Path(DEFAULT_DB_DIR).resolve()

    if uid:
        target_dir = storage_root / "users" / str(uid) / "cours"
    else:
        target_dir = storage_root / "cours"
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_name = "".join(ch for ch in fn if ch.isalnum() or ch in ("-", "_", ".", " ")).strip()
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"
    target_path = target_dir / f"{fh[:10]}_{safe_name}"

    if target_path.exists():
        return str(target_path)

    lang = course.get("language") or "ar"
    is_ar = lang == "ar"
    import html as pyhtml
    title = pyhtml.escape(course.get("title") or "Cours")
    subject = pyhtml.escape(course.get("subject") or "Général")
    raw_text = pyhtml.escape(course.get("raw_text") or course.get("summary_markdown") or "Contenu du cours.")

    # 1. Tentative Chromium headless
    try:
        static_docs = storage_root.parent / "static" / "docs"
        static_docs.mkdir(parents=True, exist_ok=True)
        html_file = static_docs / f"course_{cid}.html"
        html_content = f"""<!DOCTYPE html>
<html lang="{lang}" dir="{"rtl" if is_ar else "ltr"}">
<head>
<meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&display=swap" rel="stylesheet">
<style>
@page {{ size: A4; margin: 25mm 20mm 20mm 20mm; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: "Cairo", system-ui, sans-serif; color: #1e293b; line-height: 1.8; padding: 10px; }}
.header {{ border-bottom: 2px solid #2563eb; padding-bottom: 14px; margin-bottom: 24px; display: flex; justify-content: space-between; align-items: center; }}
.title {{ font-size: 20px; font-weight: 800; color: #1e3a8a; }}
.badge {{ background: #eff6ff; border: 1px solid #bfdbfe; color: #1e40af; padding: 4px 14px; border-radius: 12px; font-weight: 700; font-size: 13px; }}
.content {{ font-size: 14.5px; white-space: pre-wrap; text-align: justify; color: #334155; line-height: 1.8; }}
</style>
</head>
<body>
<div class="header">
  <h1 class="title">{title}</h1>
  <span class="badge">📖 {subject} • #3AC</span>
</div>
<div class="content">{raw_text}</div>
</body>
</html>"""
        html_file.write_text(html_content, encoding="utf-8")
        out_root = f"/root/doc_{cid}.pdf"
        cmd = [
            "chromium-browser",
            "--headless",
            "--disable-gpu",
            "--no-sandbox",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={out_root}",
            f"https://ecole.code-xpert.net/static/docs/course_{cid}.html"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        if os.path.exists(out_root):
            os.system(f"cp {out_root} \"{target_path}\" && rm -f {out_root}")
            update_course_metadata(cid, file_path=str(target_path))
            return str(target_path)
    except Exception as e_chrom:
        logger.debug(f"Chromium PDF fallback: {e_chrom}")

    # 2. Secours ReportLab
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet
        import arabic_reshaper
        from bidi.algorithm import get_display

        doc = SimpleDocTemplate(str(target_path), pagesize=A4)
        styles = getSampleStyleSheet()
        story = []
        clean_tit = get_display(arabic_reshaper.reshape(course.get("title") or "Cours"))
        story.append(Paragraph(f"<b>{clean_tit}</b>", styles["Heading1"]))
        story.append(Spacer(1, 12))
        clean_body = get_display(arabic_reshaper.reshape(course.get("raw_text", "")[:3000]))
        story.append(Paragraph(clean_body, styles["Normal"]))
        doc.build(story)
        update_course_metadata(cid, file_path=str(target_path))
        return str(target_path)
    except Exception as e_rl:
        logger.debug(f"ReportLab fallback: {e_rl}")

    return None


def get_mindmap_disk_paths(
    course_id: Optional[int] = None,
    file_path: Optional[str] = None,
    user_id: Optional[int] = None,
) -> List[Path]:
    """Retourne la liste ordonnée des chemins potentiels de fichier disque pour la carte mentale d'un cours."""
    paths: List[Path] = []
    effective_fp = resolve_course_file_path(file_path, user_id=user_id) if file_path else None
    target_fp = effective_fp or file_path
    if target_fp:
        fp = Path(target_fp)
        if fp.parent.exists():
            # 1. <file_path>.mindmap.md (ex: .../cours/doc.pdf.mindmap.md)
            paths.append(fp.with_name(f"{fp.name}.mindmap.md"))
            # 2. <file_stem>.mindmap.md (ex: .../cours/doc.mindmap.md)
            paths.append(fp.with_suffix(".mindmap.md"))
            # 3. <parent>/<course_id>_mindmap.md
            if course_id is not None:
                paths.append(fp.parent / f"{course_id}_mindmap.md")

    try:
        storage_root = get_db_path().parent
    except Exception:
        storage_root = Path(DEFAULT_DB_DIR)

    if course_id is not None:
        if user_id is not None:
            user_cours_dir = storage_root / "users" / str(user_id) / "cours"
            paths.append(user_cours_dir / f"{course_id}_mindmap.md")
        legacy_dir = storage_root / "cours"
        paths.append(legacy_dir / f"{course_id}_mindmap.md")

    # Éliminer les doublons tout en préservant l'ordre
    seen = set()
    unique_paths: List[Path] = []
    for p in paths:
        p_str = str(p)
        if p_str not in seen:
            seen.add(p_str)
            unique_paths.append(p)
    return unique_paths


def save_course(
    title: str,
    subject: str,
    language: str,
    file_path: str,
    file_hash: str,
    file_name: str,
    raw_text: str = "",
    summary_markdown: Optional[str] = None,
    key_concepts: Optional[List[str]] = None,
    user_id: Optional[int] = None,
    mindmap_code: Optional[str] = None,
) -> int:
    """Enregistre ou met à jour un cours cloisonné par son hash et son user_id avec double persistance de la carte mentale."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            clean_kc = [c.strip() for c in (key_concepts or []) if c and isinstance(c, str) and not is_generic_concept(c)]
            concepts_json = json.dumps(clean_kc, ensure_ascii=False)

            # Si mindmap_code n'est pas fourni, chercher un fichier existant sur disque
            if not mindmap_code:
                disk_paths = get_mindmap_disk_paths(None, file_path, user_id)
                for dp in disk_paths:
                    if dp.exists() and dp.is_file():
                        try:
                            content = dp.read_text(encoding="utf-8").strip()
                            if content:
                                mindmap_code = content
                                break
                        except Exception:
                            pass

            if user_id is not None:
                cur.execute("SELECT id FROM courses WHERE file_hash = ? AND user_id = ?", (file_hash, user_id))
            else:
                cur.execute("SELECT id FROM courses WHERE file_hash = ? AND user_id IS NULL", (file_hash,))
            existing = cur.fetchone()

            if existing:
                course_id = existing["id"]
                cur.execute(
                    """
                    UPDATE courses
                    SET title = ?, subject = ?, language = ?, file_path = ?,
                        file_name = ?, raw_text = ?, summary_markdown = COALESCE(?, summary_markdown),
                        key_concepts_json = ?, mindmap_code = COALESCE(?, mindmap_code), updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        title,
                        subject,
                        language,
                        file_path,
                        file_name,
                        raw_text,
                        summary_markdown,
                        concepts_json,
                        mindmap_code,
                        course_id,
                    ),
                )
                if mindmap_code:
                    for dp in get_mindmap_disk_paths(course_id, file_path, user_id):
                        try:
                            dp.parent.mkdir(parents=True, exist_ok=True)
                            dp.write_text(mindmap_code, encoding="utf-8")
                        except Exception:
                            pass
                return course_id
            else:
                try:
                    cur.execute(
                        """
                        INSERT INTO courses (user_id, title, subject, language, file_path, file_hash, file_name, raw_text, summary_markdown, key_concepts_json, mindmap_code)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            user_id,
                            title,
                            subject,
                            language,
                            file_path,
                            file_hash,
                            file_name,
                            raw_text,
                            summary_markdown,
                            concepts_json,
                            mindmap_code,
                        ),
                    )
                    course_id = cur.lastrowid
                    if mindmap_code:
                        for dp in get_mindmap_disk_paths(course_id, file_path, user_id):
                            try:
                                dp.parent.mkdir(parents=True, exist_ok=True)
                                dp.write_text(mindmap_code, encoding="utf-8")
                            except Exception:
                                pass
                    return course_id
                except sqlite3.IntegrityError:
                    if user_id is not None:
                        cur.execute("SELECT id FROM courses WHERE file_hash = ? AND user_id = ?", (file_hash, user_id))
                    else:
                        cur.execute("SELECT id FROM courses WHERE file_hash = ? AND user_id IS NULL", (file_hash,))
                    row = cur.fetchone()
                    if not row:
                        cur.execute("SELECT id FROM courses WHERE file_hash = ?", (file_hash,))
                        row = cur.fetchone()
                    if row:
                        cid = row["id"]
                        cur.execute(
                            """
                            UPDATE courses
                            SET title = ?, subject = ?, language = ?, file_path = ?,
                                file_name = ?, raw_text = ?, summary_markdown = COALESCE(?, summary_markdown),
                                key_concepts_json = ?, mindmap_code = COALESCE(?, mindmap_code), updated_at = CURRENT_TIMESTAMP
                            WHERE id = ?
                            """,
                            (
                                title,
                                subject,
                                language,
                                file_path,
                                file_name,
                                raw_text,
                                summary_markdown,
                                concepts_json,
                                mindmap_code,
                                cid,
                            ),
                        )
                        if mindmap_code:
                            for dp in get_mindmap_disk_paths(cid, file_path, user_id):
                                try:
                                    dp.parent.mkdir(parents=True, exist_ok=True)
                                    dp.write_text(mindmap_code, encoding="utf-8")
                                except Exception:
                                    pass
                        return cid
                    raise
    finally:
        conn.close()


def get_course_by_id(course_id: int, user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Récupère un cours par son ID, vérifiant l'isolation si user_id est fourni."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if user_id is not None:
            cur.execute("SELECT * FROM courses WHERE id = ? AND (user_id = ? OR user_id IS NULL)", (course_id, user_id))
        else:
            cur.execute("SELECT * FROM courses WHERE id = ?", (course_id,))
        row = cur.fetchone()
        if not row:
            return None
        res = dict(row)
        try:
            raw_kc = json.loads(res.get("key_concepts_json") or "[]")
            if not isinstance(raw_kc, list):
                raw_kc = []
        except Exception:
            raw_kc = []

        clean_kc = [c.strip() for c in raw_kc if c and isinstance(c, str) and not is_generic_concept(c)]

        # Auto-réparation si les notions sont absentes, polluées ou insuffisantes (< 2)
        if len(clean_kc) < 2 and (res.get("summary_markdown") or res.get("raw_text") or res.get("title")):
            real_kc = extract_real_course_concepts(res)
            if real_kc != raw_kc:
                try:
                    cur.execute(
                        "UPDATE courses SET key_concepts_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (json.dumps(real_kc, ensure_ascii=False), course_id),
                    )
                    conn.commit()
                except Exception:
                    pass
                clean_kc = real_kc
        elif len(clean_kc) != len(raw_kc):
            try:
                cur.execute(
                    "UPDATE courses SET key_concepts_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (json.dumps(clean_kc, ensure_ascii=False), course_id),
                )
                conn.commit()
            except Exception:
                pass

        res["key_concepts"] = clean_kc
        if not res.get("mindmap_code"):
            m = get_course_mindmap(course_id)
            if m:
                res["mindmap_code"] = m
        return res
    finally:
        conn.close()


def get_course_by_hash(file_hash: str, user_id: Optional[int] = None, include_global: bool = True) -> Optional[Dict[str, Any]]:
    """Récupère un cours par son hash SHA-256 (cloisonné par utilisateur)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if user_id is not None:
            if include_global:
                cur.execute("SELECT * FROM courses WHERE file_hash = ? AND (user_id = ? OR user_id IS NULL)", (file_hash, user_id))
            else:
                cur.execute("SELECT * FROM courses WHERE file_hash = ? AND user_id = ?", (file_hash, user_id))
        else:
            cur.execute("SELECT * FROM courses WHERE file_hash = ?", (file_hash,))
        row = cur.fetchone()
        if not row:
            return None
        res = dict(row)
        try:
            raw_kc = json.loads(res.get("key_concepts_json") or "[]")
            if not isinstance(raw_kc, list):
                raw_kc = []
        except Exception:
            raw_kc = []

        clean_kc = [c.strip() for c in raw_kc if c and isinstance(c, str) and not is_generic_concept(c)]
        if len(clean_kc) < 2 and (res.get("summary_markdown") or res.get("raw_text") or res.get("title")):
            real_kc = extract_real_course_concepts(res)
            if real_kc != raw_kc:
                try:
                    cur.execute(
                        "UPDATE courses SET key_concepts_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                        (json.dumps(real_kc, ensure_ascii=False), res["id"]),
                    )
                    conn.commit()
                except Exception:
                    pass
                clean_kc = real_kc
        elif len(clean_kc) != len(raw_kc):
            try:
                cur.execute(
                    "UPDATE courses SET key_concepts_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (json.dumps(clean_kc, ensure_ascii=False), res["id"]),
                )
                conn.commit()
            except Exception:
                pass

        res["key_concepts"] = clean_kc
        if not res.get("mindmap_code"):
            m = get_course_mindmap(res["id"])
            if m:
                res["mindmap_code"] = m
        return res
    finally:
        conn.close()


def list_courses(
    user_id: Optional[int] = None,
    subject: Optional[str] = None,
    language: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Liste les cours cloisonnés par utilisateur avec filtres optionnels et déduplication par hash."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        params: List[Any] = []

        if user_id is not None:
            # Priorise le cours personnel de l'élève, et complète avec les cours partagés non encore dupliqués
            query = """
                SELECT c.* FROM (
                    SELECT * FROM courses WHERE user_id = ?
                    UNION ALL
                    SELECT * FROM courses WHERE user_id IS NULL AND file_hash NOT IN (
                        SELECT file_hash FROM courses WHERE user_id = ?
                    )
                ) c WHERE 1=1
            """
            params.extend([user_id, user_id])
        else:
            query = "SELECT c.* FROM courses c WHERE 1=1"

        if subject and subject != "Toutes":
            query += " AND c.subject = ?"
            params.append(subject)

        if language and language != "Toutes":
            query += " AND c.language = ?"
            params.append(language)

        query += " ORDER BY c.created_at DESC, c.id DESC"
        cur.execute(query, params)
        rows = cur.fetchall()

        result = []
        for row in rows:
            d = dict(row)
            try:
                raw_kc = json.loads(d.get("key_concepts_json") or "[]")
                if not isinstance(raw_kc, list):
                    raw_kc = []
            except Exception:
                raw_kc = []
            d["key_concepts"] = [c.strip() for c in raw_kc if c and isinstance(c, str) and not is_generic_concept(c)]
            result.append(d)
        return result
    finally:
        conn.close()


def update_course_summary(
    course_id: int,
    summary_markdown: str,
    key_concepts: Optional[List[str]] = None,
    user_id: Optional[int] = None,
) -> None:
    """Met à jour la fiche express d'un cours."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            where_clause = "WHERE id = ?"
            params: List[Any] = []

            if key_concepts is not None:
                clean_kc = [c.strip() for c in key_concepts if c and isinstance(c, str) and not is_generic_concept(c)]
            else:
                clean_kc = extract_real_course_concepts({"summary_markdown": summary_markdown})

            set_clause = "SET summary_markdown = ?, key_concepts_json = ?, updated_at = CURRENT_TIMESTAMP"
            params.extend([summary_markdown, json.dumps(clean_kc, ensure_ascii=False), course_id])

            if user_id is not None:
                where_clause += " AND user_id = ?"
                params.append(user_id)

            cur.execute(f"UPDATE courses {set_clause} {where_clause}", params)

            # Nettoyage éventuel de l'ancien podcast MP3 associé
            try:
                storage_root = get_db_path().parent
                for mp3_p in [
                    storage_root / "cours" / f"fiche_{course_id}.mp3",
                    storage_root / "users" / str(user_id) / "cours" / f"fiche_{course_id}.mp3" if user_id else None,
                ]:
                    if mp3_p and mp3_p.exists():
                        mp3_p.unlink(missing_ok=True)
            except Exception:
                pass
    finally:
        conn.close()


def update_course_metadata(
    course_id: int,
    title: str,
    subject: str,
    language: str,
    user_id: Optional[int] = None,
) -> None:
    """Met à jour les métadonnées d'un cours."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            query = "UPDATE courses SET title = ?, subject = ?, language = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?"
            params: List[Any] = [title, subject, language, course_id]
            if user_id is not None:
                query += " AND user_id = ?"
                params.append(user_id)
            cur.execute(query, params)
    finally:
        conn.close()


def delete_course(course_id: int, user_id: Optional[int] = None) -> bool:
    """Supprime un cours et son fichier local de manière sécurisée."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            query_sel = "SELECT file_path, user_id FROM courses WHERE id = ?"
            params_sel: List[Any] = [course_id]
            if user_id is not None:
                query_sel += " AND user_id = ?"
                params_sel.append(user_id)

            cur.execute(query_sel, params_sel)
            row = cur.fetchone()
            if not row:
                return False

            target_fp = resolve_course_file_path(row["file_path"], user_id=row["user_id"]) or row["file_path"]
            if target_fp and os.path.exists(target_fp):
                try:
                    os.remove(target_fp)
                except Exception as e:
                    logger.warning(f"Impossible de supprimer le fichier {target_fp} : {e}")

            # Nettoyage des fichiers disque de la carte mentale
            for dp in get_mindmap_disk_paths(course_id, row["file_path"], row["user_id"]):
                if dp.exists() and dp.is_file():
                    try:
                        dp.unlink()
                    except Exception as e:
                        logger.warning(f"Impossible de supprimer la carte mentale {dp} : {e}")

            # Nettoyage éventuel du fichier podcast MP3 de la fiche
            try:
                storage_root = get_db_path().parent
                for mp3_p in [
                    storage_root / "cours" / f"fiche_{course_id}.mp3",
                    storage_root / "users" / str(row["user_id"]) / "cours" / f"fiche_{course_id}.mp3" if row.get("user_id") else None,
                ]:
                    if mp3_p and mp3_p.exists():
                        mp3_p.unlink(missing_ok=True)
            except Exception:
                pass

            query_del = "DELETE FROM courses WHERE id = ?"
            params_del: List[Any] = [course_id]
            if user_id is not None:
                query_del += " AND user_id = ?"
                params_del.append(user_id)

            cur.execute(query_del, params_del)
            return cur.rowcount > 0
    finally:
        conn.close()


# ===========================================================================
# QUIZ, TENTATIVES ET STATISTIQUES (CLOISONNÉES)
# ===========================================================================

def save_quiz(course_id: int, quiz_data: List[Dict[str, Any]], user_id: Optional[int] = None) -> int:
    """Enregistre un quiz associé à un cours et à l'utilisateur."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            data_json = json.dumps(quiz_data, ensure_ascii=False)
            if user_id is not None:
                cur.execute(
                    "SELECT id FROM quizzes WHERE course_id = ? AND user_id = ? AND quiz_data_json = ?",
                    (course_id, user_id, data_json),
                )
            else:
                cur.execute(
                    "SELECT id FROM quizzes WHERE course_id = ? AND user_id IS NULL AND quiz_data_json = ?",
                    (course_id, data_json),
                )
            existing = cur.fetchone()
            if existing:
                return existing["id"]

            cur.execute(
                "INSERT INTO quizzes (user_id, course_id, quiz_data_json) VALUES (?, ?, ?)",
                (user_id, course_id, data_json),
            )
            return cur.lastrowid
    finally:
        conn.close()


def get_latest_quiz(course_id: int, user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Récupère le dernier quiz généré pour un cours."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        query = "SELECT * FROM quizzes WHERE course_id = ?"
        params: List[Any] = [course_id]
        if user_id is not None:
            query += " AND (user_id = ? OR user_id IS NULL)"
            params.append(user_id)
        query += " ORDER BY id DESC LIMIT 1"
        cur.execute(query, params)
        row = cur.fetchone()
        if not row:
            return None
        res = dict(row)
        try:
            res["questions"] = json.loads(res.get("quiz_data_json") or "[]")
        except Exception:
            res["questions"] = []
        return res
    finally:
        conn.close()


def has_user_completed_quiz(quiz_id: int, user_id: Optional[int] = None) -> bool:
    """Vérifie si l'utilisateur a déjà complété ce quiz spécifique."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if user_id is not None:
            cur.execute(
                "SELECT 1 FROM quiz_attempts WHERE quiz_id = ? AND user_id = ? LIMIT 1",
                (quiz_id, user_id),
            )
        else:
            cur.execute(
                "SELECT 1 FROM quiz_attempts WHERE quiz_id = ? AND user_id IS NULL LIMIT 1",
                (quiz_id,),
            )
        return bool(cur.fetchone())
    finally:
        conn.close()


def save_quiz_attempt(
    course_id: int,
    quiz_id: int,
    score: int,
    total_questions: int,
    answers: Dict[str, Any],
    user_id: Optional[int] = None,
    allow_duplicate: bool = False,
) -> int:
    """
    Enregistre le résultat d'une tentative de quiz.
    Règle anti-triche : un quiz ne peut être passé et validé qu'une seule fois par élève.
    Si le quiz a déjà été complété et allow_duplicate=False, retourne l'id de la tentative existante sans créer de doublon.
    """
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            # Vérification anti-triche : si déjà complété par cet élève, ne pas recréer
            if not allow_duplicate:
                if user_id is not None:
                    cur.execute(
                        "SELECT id FROM quiz_attempts WHERE quiz_id = ? AND user_id = ? ORDER BY id ASC LIMIT 1",
                        (quiz_id, user_id),
                    )
                else:
                    cur.execute(
                        "SELECT id FROM quiz_attempts WHERE quiz_id = ? AND user_id IS NULL ORDER BY id ASC LIMIT 1",
                        (quiz_id,),
                    )
                existing = cur.fetchone()
                if existing:
                    return existing["id"]

            cur.execute(
                """
                INSERT INTO quiz_attempts (user_id, course_id, quiz_id, score, total_questions, answers_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (user_id, course_id, quiz_id, score, total_questions, json.dumps(answers, ensure_ascii=False)),
            )
            return cur.lastrowid
    finally:
        conn.close()


def create_background_job(user_id: int, course_id: Optional[int], kind: str, label: str, url: Optional[str] = None) -> int:
    """Crée un suivi de génération en arrière-plan pour prévenir l'élève à la fin."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO background_jobs (user_id, course_id, kind, label, url, status) VALUES (?, ?, ?, ?, ?, 'pending')",
                (user_id, course_id, kind, label, url),
            )
            return int(cur.lastrowid)
    finally:
        conn.close()


def update_background_job(job_id: int, status: str, message: str = "") -> None:
    """Met à jour l'état d'une génération en arrière-plan."""
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                "UPDATE background_jobs SET status = ?, message = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, message[:1000], job_id),
            )
    finally:
        conn.close()


def get_active_jobs(user_id: int, course_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Retourne les générations en cours pour un utilisateur (et éventuellement un cours)."""
    conn = get_connection()
    try:
        query = "SELECT id, course_id, kind, label, status FROM background_jobs WHERE user_id = ? AND status IN ('pending', 'running')"
        params: List[Any] = [user_id]
        if course_id is not None:
            query += " AND course_id = ?"
            params.append(course_id)
        query += " ORDER BY id ASC"
        return [dict(r) for r in conn.execute(query, params).fetchall()]
    finally:
        conn.close()


def get_unnotified_jobs(user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    """Retourne les générations terminées qui n'ont pas encore été annoncées."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, user_id, course_id, kind, label, url, status, message, created_at
            FROM background_jobs
            WHERE user_id = ? AND status IN ('done', 'error') AND notified = 0
            ORDER BY id ASC LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def acknowledge_jobs(user_id: int, job_ids: List[int]) -> None:
    """Marque des notifications comme affichées."""
    if not job_ids:
        return
    placeholders = ",".join("?" for _ in job_ids)
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                f"UPDATE background_jobs SET notified = 1 WHERE user_id = ? AND id IN ({placeholders})",
                (user_id, *job_ids),
            )
    finally:
        conn.close()


def recover_interrupted_jobs() -> None:
    """Marque comme interrompus les jobs laissés en cours par un redémarrage."""
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                "UPDATE background_jobs SET status = 'error', message = 'Génération interrompue par un redémarrage.', updated_at = CURRENT_TIMESTAMP WHERE status IN ('pending', 'running')"
            )
    finally:
        conn.close()


def get_attempted_quiz_levels(user_id: int, course_id: int) -> List[str]:
    """Retourne les niveaux de quiz déjà tentés par l'élève pour un cours."""
    conn = get_connection()
    levels: List[str] = []
    try:
        rows = conn.execute(
            "SELECT answers_json FROM quiz_attempts WHERE user_id = ? AND course_id = ?",
            (user_id, course_id),
        ).fetchall()
        for row in rows:
            try:
                answers = json.loads(row["answers_json"] or "{}")
            except Exception:
                continue
            level = str(answers.get("_difficulty") or "").strip().lower()
            if level in ("facile", "moyen", "difficile") and level not in levels:
                levels.append(level)
    finally:
        conn.close()
    return levels


def get_quiz_stats(user_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Calcule les statistiques de révision et progrès par matière.
    Si user_id est fourni, calcule pour cet élève exclusivement.
    Si user_id est None, calcule pour la plateforme entière (supervision admin).
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        where_user = "WHERE user_id = ?" if user_id is not None else ""
        params_user = [user_id] if user_id is not None else []

        # 1. Stats globales
        cur.execute(
            f"""
            SELECT 
                COUNT(*) as total_attempts,
                COALESCE(SUM(score), 0) as total_score,
                COALESCE(SUM(total_questions), 0) as total_questions
            FROM quiz_attempts
            {where_user}
            """,
            params_user,
        )
        global_row = dict(cur.fetchone() or {})
        total_questions = global_row.get("total_questions", 0)
        total_score = global_row.get("total_score", 0)
        total_errors = max(0, total_questions - total_score)
        avg_rate = (total_score / total_questions * 100) if total_questions > 0 else 0.0
        failure_rate = round(100.0 - avg_rate, 1) if total_questions > 0 else 0.0

        # 2. Stats par matière
        subj_query = """
            SELECT 
                c.subject,
                c.language,
                COUNT(qa.id) as attempts,
                COALESCE(SUM(qa.score), 0) as subject_score,
                COALESCE(SUM(qa.total_questions), 0) as subject_questions
            FROM courses c
            JOIN quiz_attempts qa ON c.id = qa.course_id
        """
        if user_id is not None:
            subj_query += " WHERE qa.user_id = ?"
        subj_query += " GROUP BY c.subject, c.language ORDER BY attempts DESC"

        cur.execute(subj_query, params_user)
        by_subject = []
        for r in cur.fetchall():
            d = dict(r)
            sq = d.get("subject_questions", 0)
            ss = d.get("subject_score", 0)
            d["success_rate"] = round((ss / sq * 100), 1) if sq > 0 else 0.0
            d["errors_count"] = max(0, sq - ss)
            d["failure_rate"] = round(100.0 - d["success_rate"], 1) if sq > 0 else 0.0
            by_subject.append(d)

        # 3. Dernières tentatives
        recent_query = """
            SELECT 
                qa.id,
                qa.score,
                qa.total_questions,
                qa.completed_at,
                c.title as course_title,
                c.subject,
                c.language
            FROM quiz_attempts qa
            JOIN courses c ON qa.course_id = c.id
        """
        if user_id is not None:
            recent_query += " WHERE qa.user_id = ?"
        recent_query += " ORDER BY qa.completed_at DESC LIMIT 10"

        cur.execute(recent_query, params_user)
        recent_attempts = [dict(r) for r in cur.fetchall()]

        return {
            "total_attempts": global_row.get("total_attempts", 0),
            "total_score": total_score,
            "total_questions": total_questions,
            "total_errors": total_errors,
            "average_success_rate": round(avg_rate, 1),
            "failure_rate": failure_rate,
            "by_subject": by_subject,
            "recent_attempts": recent_attempts,
        }
    finally:
        conn.close()


# ===========================================================================
# CHAT ET HISTORIQUE DU TUTEUR SANAD (CLOISONNÉ)
# ===========================================================================

def get_chat_history(
    course_id: int,
    limit: int = 50,
    user_id: Optional[int] = None,
) -> List[Dict[str, str]]:
    """Récupère l'historique de discussion avec le tuteur pour un cours."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        query = "SELECT role, content, timestamp FROM chat_messages WHERE course_id = ?"
        params: List[Any] = [course_id]
        if user_id is not None:
            query += " AND (user_id = ? OR user_id IS NULL)"
            params.append(user_id)
        query += " ORDER BY id ASC LIMIT ?"
        params.append(limit)

        cur.execute(query, params)
        return [{"role": r["role"], "content": r["content"], "timestamp": r["timestamp"]} for r in cur.fetchall()]
    finally:
        conn.close()


def add_chat_message(
    course_id: int,
    role: str,
    content: str,
    user_id: Optional[int] = None,
) -> None:
    """Ajoute un message dans l'historique du tuteur."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO chat_messages (user_id, course_id, role, content) VALUES (?, ?, ?, ?)",
                (user_id, course_id, role, content),
            )
    finally:
        conn.close()


def clear_chat_history(course_id: int, user_id: Optional[int] = None) -> None:
    """Efface l'historique de discussion d'un cours."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            query = "DELETE FROM chat_messages WHERE course_id = ?"
            params: List[Any] = [course_id]
            if user_id is not None:
                query += " AND user_id = ?"
                params.append(user_id)
            cur.execute(query, params)
    finally:
        conn.close()


# ===========================================================================
# FLASHCARDS (FICHES DE RÉVISION INDIVIDUELLES)
# ===========================================================================

def save_flashcard(user_id: int, course_id: int, front: str, back: str) -> int:
    """Enregistre une flashcard pour un élève."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id FROM flashcards WHERE user_id = ? AND course_id = ? AND front = ?",
                (user_id, course_id, front),
            )
            existing = cur.fetchone()
            if existing:
                cur.execute("UPDATE flashcards SET back = ? WHERE id = ?", (back, existing["id"]))
                return existing["id"]

            cur.execute(
                "INSERT INTO flashcards (user_id, course_id, front, back) VALUES (?, ?, ?, ?)",
                (user_id, course_id, front, back),
            )
            return cur.lastrowid
    finally:
        conn.close()


def list_flashcards(user_id: int, course_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Liste les flashcards d'un élève."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        query = "SELECT * FROM flashcards WHERE user_id = ?"
        params: List[Any] = [user_id]
        if course_id is not None:
            query += " AND course_id = ?"
            params.append(course_id)
        query += " ORDER BY id DESC"
        cur.execute(query, params)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


# ===========================================================================
# PARAMÈTRES SYSTÈME GLOBAUX (RÉTRO-COMPATIBILITÉ)
# ===========================================================================

def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Lit un paramètre global stocké dans la base."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = cur.fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    """Enregistre ou met à jour un paramètre global."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )
    finally:
        conn.close()


def delete_setting(key: str) -> None:
    """Supprime un paramètre global (clé API compromise, etc.)."""
    conn = get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    finally:
        conn.close()


# ===========================================================================
# 8. CARTES MENTALES (MIND MAPS) & SUIVI DE L'ASSIMILATION DES NOTIONS
# ===========================================================================

def _ensure_concept_mastery_table(conn: sqlite3.Connection) -> None:
    """Crée la table concept_mastery si elle n'existe pas encore."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS concept_mastery (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            course_id INTEGER NOT NULL,
            concept_title TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('mastered', 'in_progress', 'to_review', 'untested')),
            success_rate REAL DEFAULT 0.0,
            attempts_count INTEGER DEFAULT 0,
            last_context TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
            FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE,
            UNIQUE(user_id, course_id, concept_title)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_concept_mastery_user_course ON concept_mastery(user_id, course_id)")


def get_course_mindmap(course_id: int) -> Optional[str]:
    """Récupère le schéma mindmap associé à un cours (avec double persistance SQLite + disque et auto-réparation)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT mindmap_code, file_path, user_id FROM courses WHERE id = ?", (course_id,))
        except sqlite3.OperationalError:
            # Auto-réparation si la colonne mindmap_code n'existe pas encore sur la base SQLite distante
            try:
                with conn:
                    conn.execute("ALTER TABLE courses ADD COLUMN mindmap_code TEXT")
                cur.execute("SELECT mindmap_code, file_path, user_id FROM courses WHERE id = ?", (course_id,))
            except Exception:
                return None
        row = cur.fetchone()
        if not row:
            return None

        # 1. Vérifier si mindmap_code est présent dans SQLite
        if row["mindmap_code"] and row["mindmap_code"].strip():
            return row["mindmap_code"]

        # 2. Secours / Auto-réparation : chercher sur le disque
        paths = get_mindmap_disk_paths(course_id, row["file_path"], row["user_id"])
        for p in paths:
            if p.exists() and p.is_file():
                try:
                    content = p.read_text(encoding="utf-8").strip()
                    if content:
                        try:
                            with conn:
                                cur.execute(
                                    "UPDATE courses SET mindmap_code = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                                    (content, course_id),
                                )
                        except Exception:
                            pass
                        return content
                except Exception as e:
                    logger.warning(f"Erreur lecture carte mentale disque {p}: {e}")

        return None
    finally:
        conn.close()


def save_course_mindmap(course_id: int, mindmap_code: str) -> None:
    """Enregistre ou met à jour le schéma mindmap d'un cours en base SQLite et sur disque (double persistance)."""
    conn = get_connection()
    try:
        row = None
        with conn:
            cur = conn.cursor()
            try:
                cur.execute(
                    "UPDATE courses SET mindmap_code = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (mindmap_code, course_id),
                )
            except sqlite3.OperationalError:
                conn.execute("ALTER TABLE courses ADD COLUMN mindmap_code TEXT")
                cur.execute(
                    "UPDATE courses SET mindmap_code = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (mindmap_code, course_id),
                )
            cur.execute("SELECT file_path, user_id FROM courses WHERE id = ?", (course_id,))
            row = cur.fetchone()

        # Écriture physique sur disque (dual storage)
        if row and mindmap_code:
            paths = get_mindmap_disk_paths(course_id, row["file_path"], row["user_id"])
            for p in paths:
                try:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(mindmap_code, encoding="utf-8")
                except Exception as e:
                    logger.warning(f"Impossible d'écrire la carte mentale sur disque à {p}: {e}")
    finally:
        conn.close()


def get_course_animation(course_id: int) -> Optional[str]:
    """Récupère le code HTML autonome de l'animation ou simulation interactive du cours."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT animation_simulation_html FROM courses WHERE id = ?", (course_id,))
        except sqlite3.OperationalError:
            with conn:
                conn.execute("ALTER TABLE courses ADD COLUMN animation_simulation_html TEXT")
            cur.execute("SELECT animation_simulation_html FROM courses WHERE id = ?", (course_id,))
        row = cur.fetchone()
        if row and row["animation_simulation_html"] and row["animation_simulation_html"].strip():
            return row["animation_simulation_html"]
        return None
    finally:
        conn.close()


def save_course_animation(course_id: int, animation_html: str) -> None:
    """Sauvegarde le code HTML de l'animation ou simulation interactive pour un cours."""
    conn = get_connection()
    try:
        with conn:
            try:
                conn.execute(
                    "UPDATE courses SET animation_simulation_html = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (animation_html, course_id),
                )
            except sqlite3.OperationalError:
                conn.execute("ALTER TABLE courses ADD COLUMN animation_simulation_html TEXT")
                conn.execute(
                    "UPDATE courses SET animation_simulation_html = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (animation_html, course_id),
                )
    finally:
        conn.close()

    # Garantir la présence du fichier statique sur le disque pour accès direct
    try:
        static_dir = Path(__file__).parent.parent / "static" / "simulations"
        static_dir.mkdir(parents=True, exist_ok=True)
        file_path = static_dir / f"course_{course_id}.html"
        file_path.write_text(animation_html, encoding="utf-8")
    except Exception as e_write:
        logger.debug(f"Erreur écriture fichier statique animation: {e_write}")


def get_course_story_scenario(course_id: int) -> Optional[Dict[str, Any]]:
    """Récupère le scénario d'histoire jeunesse pédagogique au format JSON."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT story_scenario_json FROM courses WHERE id = ?", (course_id,))
        except sqlite3.OperationalError:
            with conn:
                conn.execute("ALTER TABLE courses ADD COLUMN story_scenario_json TEXT")
            cur.execute("SELECT story_scenario_json FROM courses WHERE id = ?", (course_id,))
        row = cur.fetchone()
        if row and row["story_scenario_json"] and row["story_scenario_json"].strip():
            try:
                return json.loads(row["story_scenario_json"])
            except Exception:
                return None
        return None
    finally:
        conn.close()


def save_course_story_scenario(course_id: int, scenario: Any) -> None:
    """Sauvegarde le scénario d'histoire jeunesse pédagogique."""
    if isinstance(scenario, dict):
        scenario_str = json.dumps(scenario, ensure_ascii=False)
    else:
        scenario_str = str(scenario)

    conn = get_connection()
    try:
        with conn:
            try:
                conn.execute(
                    "UPDATE courses SET story_scenario_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (scenario_str, course_id),
                )
            except sqlite3.OperationalError:
                conn.execute("ALTER TABLE courses ADD COLUMN story_scenario_json TEXT")
                conn.execute(
                    "UPDATE courses SET story_scenario_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (scenario_str, course_id),
                )
    finally:
        conn.close()


def get_course_story_pdf(course_id: int) -> Optional[str]:
    """Récupère l'URL relative ou le chemin du PDF du livre d'histoire illustré."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT story_pdf_url FROM courses WHERE id = ?", (course_id,))
        except sqlite3.OperationalError:
            with conn:
                conn.execute("ALTER TABLE courses ADD COLUMN story_pdf_url TEXT")
            cur.execute("SELECT story_pdf_url FROM courses WHERE id = ?", (course_id,))
        row = cur.fetchone()
        if row and row["story_pdf_url"] and row["story_pdf_url"].strip():
            return row["story_pdf_url"]
        return None
    finally:
        conn.close()


def save_course_story_pdf(course_id: int, pdf_url: str) -> None:
    """Sauvegarde l'URL ou chemin du PDF du livre d'histoire illustré."""
    conn = get_connection()
    try:
        with conn:
            try:
                conn.execute(
                    "UPDATE courses SET story_pdf_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (pdf_url, course_id),
                )
            except sqlite3.OperationalError:
                conn.execute("ALTER TABLE courses ADD COLUMN story_pdf_url TEXT")
                conn.execute(
                    "UPDATE courses SET story_pdf_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (pdf_url, course_id),
                )
    finally:
        conn.close()


def get_course_explanatory_guide(course_id: int) -> Optional[Dict[str, Any]]:
    """Récupère le deck de présentation/guide visuel explicatif au format JSON."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT explanatory_guide_json FROM courses WHERE id = ?", (course_id,))
        except sqlite3.OperationalError:
            with conn:
                conn.execute("ALTER TABLE courses ADD COLUMN explanatory_guide_json TEXT")
            cur.execute("SELECT explanatory_guide_json FROM courses WHERE id = ?", (course_id,))
        row = cur.fetchone()
        if row and row["explanatory_guide_json"] and row["explanatory_guide_json"].strip():
            try:
                return json.loads(row["explanatory_guide_json"])
            except Exception:
                return None
        return None
    finally:
        conn.close()


def save_course_explanatory_guide(course_id: int, guide: Any) -> None:
    """Sauvegarde le deck de présentation/guide visuel explicatif (Maths, Sciences, Géographie...)."""
    if isinstance(guide, dict):
        guide_str = json.dumps(guide, ensure_ascii=False)
    else:
        guide_str = str(guide)

    conn = get_connection()
    try:
        with conn:
            try:
                conn.execute(
                    "UPDATE courses SET explanatory_guide_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (guide_str, course_id),
                )
            except sqlite3.OperationalError:
                conn.execute("ALTER TABLE courses ADD COLUMN explanatory_guide_json TEXT")
                conn.execute(
                    "UPDATE courses SET explanatory_guide_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (guide_str, course_id),
                )
    finally:
        conn.close()


def get_course_explanatory_guide_pdf(course_id: int) -> Optional[str]:
    """Récupère l'URL relative ou le chemin du PDF du guide visuel explicatif."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT explanatory_guide_pdf_url FROM courses WHERE id = ?", (course_id,))
        except sqlite3.OperationalError:
            with conn:
                conn.execute("ALTER TABLE courses ADD COLUMN explanatory_guide_pdf_url TEXT")
            cur.execute("SELECT explanatory_guide_pdf_url FROM courses WHERE id = ?", (course_id,))
        row = cur.fetchone()
        if row and row["explanatory_guide_pdf_url"] and row["explanatory_guide_pdf_url"].strip():
            return row["explanatory_guide_pdf_url"]
        return None
    finally:
        conn.close()


def save_course_explanatory_guide_pdf(course_id: int, pdf_url: str) -> None:
    """Sauvegarde l'URL ou chemin du PDF du guide visuel explicatif."""
    conn = get_connection()
    try:
        with conn:
            try:
                conn.execute(
                    "UPDATE courses SET explanatory_guide_pdf_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (pdf_url, course_id),
                )
            except sqlite3.OperationalError:
                conn.execute("ALTER TABLE courses ADD COLUMN explanatory_guide_pdf_url TEXT")
                conn.execute(
                    "UPDATE courses SET explanatory_guide_pdf_url = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (pdf_url, course_id),
                )
    finally:
        conn.close()


def get_student_concept_mastery(user_id: int, course_id: int) -> List[Dict[str, Any]]:
    """Récupère les notions et leur statut d'assimilation pour un élève sur un cours (avec auto-réparation et purge des labels génériques)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT id, user_id, course_id, concept_title, status, success_rate, attempts_count, last_context, updated_at
                FROM concept_mastery
                WHERE user_id = ? AND course_id = ?
                ORDER BY id ASC
                """,
                (user_id, course_id),
            )
            rows = [dict(r) for r in cur.fetchall()]
        except sqlite3.OperationalError:
            _ensure_concept_mastery_table(conn)
            cur.execute(
                """
                SELECT id, user_id, course_id, concept_title, status, success_rate, attempts_count, last_context, updated_at
                FROM concept_mastery
                WHERE user_id = ? AND course_id = ?
                ORDER BY id ASC
                """,
                (user_id, course_id),
            )
            rows = [dict(r) for r in cur.fetchall()]

        # Nettoyage et purge immédiate de toute méta-catégorie générique polluante résiduelle
        clean_rows: List[Dict[str, Any]] = []
        to_delete: List[int] = []
        for r in rows:
            if is_generic_concept(r["concept_title"]):
                to_delete.append(r["id"])
            else:
                clean_rows.append(r)

        if to_delete:
            try:
                with conn:
                    cur.execute(
                        f"DELETE FROM concept_mastery WHERE id IN ({','.join(['?'] * len(to_delete))})",
                        to_delete,
                    )
            except Exception:
                pass

        return clean_rows
    finally:
        conn.close()


def save_concept_mastery(
    user_id: int,
    course_id: int,
    concept_title: str,
    status: str,
    success_rate: float = 0.0,
    attempts_count: int = 0,
    last_context: Optional[str] = None,
) -> None:
    """Enregistre ou met à jour l'état d'assimilation d'une notion pour un élève (avec auto-réparation)."""
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            query = """
                INSERT INTO concept_mastery (user_id, course_id, concept_title, status, success_rate, attempts_count, last_context, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id, course_id, concept_title) DO UPDATE SET
                    status = excluded.status,
                    success_rate = excluded.success_rate,
                    attempts_count = excluded.attempts_count,
                    last_context = excluded.last_context,
                    updated_at = CURRENT_TIMESTAMP
            """
            try:
                cur.execute(
                    query,
                    (user_id, course_id, concept_title, status, success_rate, attempts_count, last_context),
                )
            except sqlite3.OperationalError:
                _ensure_concept_mastery_table(conn)
                cur.execute(
                    query,
                    (user_id, course_id, concept_title, status, success_rate, attempts_count, last_context),
                )
    finally:
        conn.close()




def mark_concept_mastered_by_sanad(
    user_id: int,
    course_id: int,
    concept_title: str,
    tutor_notes: Optional[str] = None,
) -> bool:
    """
    Valide officiellement qu'une notion clé a été assimilée par l'élève suite
    à un dialogue explicatif et socratique avec le tuteur intelligent Sanad.
    Attribue le statut 'mastered' (🟢 Assimilé) et 100% de réussite.
    """
    course = get_course_by_id(course_id)
    course_lang = (course.get("language") if course else None) or "fr"
    if tutor_notes and tutor_notes.strip():
        context = tutor_notes.strip()
    elif course_lang == "ar":
        context = "تم إثبات الاستيعاب بتفوق خلال الحوار مع الأستاذ سند 💬🎓"
    elif course_lang == "en":
        context = "Demonstrated and validated in dialogue with tutor Sanad 💬🎓"
    else:
        context = "Validé avec brio lors de l'échange avec le tuteur Sanad 💬🎓"

    save_concept_mastery(
        user_id=user_id,
        course_id=course_id,
        concept_title=concept_title,
        status="mastered",
        success_rate=100.0,
        attempts_count=1,
        last_context=context,
    )
    return True


def evaluate_and_sync_concept_mastery(user_id: int, course_id: int) -> List[Dict[str, Any]]:
    """
    Évalue localement (0 appel API IA, 100% gratuit) le niveau d'assimilation de chaque notion clé
    RÉELLE d'un cours pour un élève donné en analysant ses quiz et son historique de chat avec Sanad.
    Nettoie et purge automatiquement les anciennes méta-catégories génériques obsolètes.
    Priorité absolue : si Sanad a déjà validé une notion lors d'un échange, le statut 'mastered'
    est scrupuleusement conservé en faveur de l'élève.
    """
    course = get_course_by_id(course_id)
    if not course:
        return []

    # 1. Extraction et garantie de notions concrètes et réelles du cours
    concepts = extract_real_course_concepts(course)

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            _ensure_concept_mastery_table(conn)

            # Purger toute ancienne ligne contenant des notions génériques pour cet utilisateur et ce cours
            cur.execute("SELECT id, concept_title FROM concept_mastery WHERE user_id = ? AND course_id = ?", (user_id, course_id))
            for row in cur.fetchall():
                if is_generic_concept(row["concept_title"]):
                    cur.execute("DELETE FROM concept_mastery WHERE id = ?", (row["id"],))

            # Mettre à jour key_concepts_json du cours si nécessaire
            existing_kc = course.get("key_concepts") or []
            if not existing_kc or any(is_generic_concept(c) for c in existing_kc):
                cur.execute(
                    "UPDATE courses SET key_concepts_json = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (json.dumps(concepts, ensure_ascii=False), course_id),
                )

        # 2. Récupérer les états existants (notamment pour préserver les validations Sanad)
        cur = conn.cursor()
        cur.execute(
            "SELECT concept_title, status, success_rate, attempts_count, last_context FROM concept_mastery WHERE user_id = ? AND course_id = ?",
            (user_id, course_id),
        )
        existing_mastery_map = {r["concept_title"]: dict(r) for r in cur.fetchall()}

        # 3. Récupérer les quiz et tentatives de l'élève sur ce cours
        cur.execute(
            """
            SELECT score, total_questions, answers_json, completed_at
            FROM quiz_attempts
            WHERE course_id = ? AND user_id = ?
            ORDER BY completed_at DESC
            """,
            (course_id, user_id),
        )
        attempts = [dict(r) for r in cur.fetchall()]

        # 4. Récupérer l'historique du chat pour ce cours
        cur.execute(
            """
            SELECT role, content
            FROM chat_messages
            WHERE course_id = ? AND user_id = ?
            ORDER BY id DESC LIMIT 40
            """,
            (course_id, user_id),
        )
        chats = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    total_attempts = len(attempts)
    overall_rate = 0.0
    if total_attempts > 0:
        total_score = sum(a["score"] for a in attempts)
        total_q = sum(a["total_questions"] for a in attempts)
        overall_rate = round((total_score / total_q * 100), 1) if total_q > 0 else 0.0

    chat_text = " ".join([c["content"].lower() for c in chats])
    course_lang = course.get("language", "fr")
    results = []

    for concept in concepts:
        concept_words = [w.lower() for w in re.findall(r"\w+", concept) if len(w) > 3]

        # Si cette notion a déjà été validée par Sanad ou marquée comme 'mastered' avec mention Sanad :
        # - Si aucun quiz n'a encore été tenté (total_attempts == 0), on la préserve à 100% comme point acquis.
        # - Si des quiz ont été passés, la réalité des tests prévaut : les réussites ET les échecs sont pris en compte !
        existing_entry = existing_mastery_map.get(concept)
        if total_attempts == 0 and existing_entry and existing_entry.get("status") == "mastered":
            ctx_str = existing_entry.get("last_context") or ""
            if "sanad" in ctx_str.lower() or "سند" in ctx_str:
                results.append(existing_entry)
                continue

        concept_attempts = 0
        concept_scores = []
        total_errors = sum(a.get("total_questions", 0) - a.get("score", 0) for a in attempts)
        total_questions_course = sum(a.get("total_questions", 0) for a in attempts)

        if total_attempts > 0:
            for a in attempts:
                concept_attempts += 1
                if a.get("total_questions", 0) > 0:
                    concept_scores.append(a["score"] / a["total_questions"] * 100)

        in_chat = any(w in chat_text for w in concept_words) if concept_words else False

        if concept_attempts > 0:
            concept_rate = round(sum(concept_scores) / len(concept_scores), 1) if concept_scores else overall_rate
            if concept_rate >= 75.0:
                status = "mastered"
                if course_lang == "ar":
                    context = f"تم الاستيعاب بنجاح (المعدل: {concept_rate}% عبر {concept_attempts} اختبار)"
                elif course_lang == "en":
                    context = f"Mastered successfully ({concept_rate}% average across {concept_attempts} quiz attempt(s))"
                else:
                    context = f"Maîtrisé avec succès ({concept_rate}% de réussite sur {concept_attempts} entraînement(s))"
            elif concept_rate >= 50.0:
                status = "in_progress"
                if course_lang == "ar":
                    context = f"قيد التثبيت : تم تسجيل {total_errors} خطأ (نسبة النجاح: {concept_rate}%)"
                elif course_lang == "en":
                    context = f"In consolidation: {total_errors} error(s) logged (Success rate: {concept_rate}%)"
                else:
                    context = f"En consolidation : {total_errors} erreur(s) à combler (Taux de réussite : {concept_rate}%)"
            else:
                status = "to_review"
                if course_lang == "ar":
                    context = f"بحاجة لمراجعة دقيقة : تم تسجيل {total_errors} خطأ من أصل {total_questions_course} سؤال (نسبة النجاح: {concept_rate}%)"
                elif course_lang == "en":
                    context = f"Needs review: {total_errors} failure(s) out of {total_questions_course} questions (Success rate: {concept_rate}%)"
                else:
                    context = f"À réviser d'urgence : {total_errors} échec(s) sur {total_questions_course} questions (Taux de réussite : {concept_rate}%)"
        else:
            concept_rate = 0.0
            if in_chat:
                status = "in_progress"
                if course_lang == "ar":
                    context = "تمت مناقشتها وتوضيحها خلال المحادثة مع الأستاذ سند"
                elif course_lang == "en":
                    context = "Discussed and reviewed in tutor conversations with Sanad"
                else:
                    context = "Abordé et discuté lors des échanges avec le tuteur Sanad"
            else:
                status = "untested"
                if course_lang == "ar":
                    context = "لم يتم تقييمها بعد في اختبار أو مناقشة"
                elif course_lang == "en":
                    context = "Not yet evaluated in quizzes or tutor chat"
                else:
                    context = "Pas encore évalué dans un quiz ou une discussion"

        save_concept_mastery(
            user_id=user_id,
            course_id=course_id,
            concept_title=concept,
            status=status,
            success_rate=concept_rate,
            attempts_count=concept_attempts,
            last_context=context,
        )
        results.append({
            "concept_title": concept,
            "status": status,
            "success_rate": concept_rate,
            "attempts_count": concept_attempts,
            "last_context": context,
        })

    return results


# ===========================================================================
# SYSTÈME DE RÉCOMPENSES & TROPHÉES PAR COURS (GAMIFICATION PÉDAGOGIQUE)
# ===========================================================================

# 1. Catalogue des 8 Trophées Dédiés à Chaque Leçon / Cours
COURSE_BADGE_CATALOG: List[Dict[str, Any]] = [
    {
        "key": "course_explored",
        "title": "📖 Explorateur du Cours",
        "category": "Fiche & Découverte",
        "description": "Consulter et étudier la fiche synthétique express de ce cours.",
        "target_value": 1,
        "unit": "fiche consultée",
        "icon": "📖",
    },
    {
        "key": "course_mindmap",
        "title": "🗺️ Cartographe Visuel",
        "category": "Schématisation",
        "description": "Générer ou explorer la carte mentale schématisée de cette leçon.",
        "target_value": 1,
        "unit": "carte mentale explorée",
        "icon": "🗺️",
    },
    {
        "key": "course_first_quiz",
        "title": "🎯 Premier Pas Validé",
        "category": "Évaluation",
        "description": "Compléter un premier quiz d'entraînement sur ce cours.",
        "target_value": 1,
        "unit": "quiz complété",
        "icon": "🎯",
    },
    {
        "key": "course_perfect_score",
        "title": "💯 Sans-Faute Magistral",
        "category": "Excellence",
        "description": "Obtenir un score parfait de 100% sans aucune faute à un quiz de ce cours.",
        "target_value": 1,
        "unit": "score parfait (100%)",
        "icon": "💯",
    },
    {
        "key": "course_three_quizzes",
        "title": "⚡ Guerrier de l'Entraînement",
        "category": "Assiduité",
        "description": "Passer au moins 3 quiz d'entraînement sur cette leçon pour ancrer la mémoire.",
        "target_value": 3,
        "unit": "quiz passés sur ce cours",
        "icon": "⚡",
    },
    {
        "key": "course_sanad_dialogue",
        "title": "💬 Disciple de Sanad",
        "category": "Dialogue Socratique",
        "description": "Poser au moins 2 questions d'approfondissement au tuteur Sanad sur ce cours.",
        "target_value": 2,
        "unit": "questions posées sur ce cours",
        "icon": "💬",
    },
    {
        "key": "course_concept_master",
        "title": "🧠 Maître des Notions",
        "category": "Maîtrise",
        "description": "Assimiler complètement au moins 2 notions clés de ce cours (statut assimilé).",
        "target_value": 2,
        "unit": "notions clés assimilées",
        "icon": "🧠",
    },
    {
        "key": "course_grand_master",
        "title": "👑 Grand Chelem de la Leçon",
        "category": "Couronne Suprême",
        "description": "Débloquer les 7 autres trophées de ce cours pour conquérir la couronne suprême !",
        "target_value": 7,
        "unit": "trophées du cours remportés",
        "icon": "👑",
    },
]

COURSE_BADGE_CATALOG_MAP: Dict[str, Dict[str, Any]] = {b["key"]: b for b in COURSE_BADGE_CATALOG}

# 2. Catalogue Global (compatibilité ascendante)
GLOBAL_BADGE_CATALOG: List[Dict[str, Any]] = [
    {
        "key": "first_quiz",
        "title": "🌟 Premier Pas",
        "category": "Quiz & Découverte",
        "description": "Compléter ton premier quiz d'évaluation pour tester tes connaissances.",
        "target_value": 1,
        "unit": "quiz complété",
        "icon": "🌟",
    },
    {
        "key": "perfect_score",
        "title": "🎯 Tir Parfait",
        "category": "Excellence",
        "description": "Obtenir un score parfait de 100% sans aucune erreur à un quiz.",
        "target_value": 1,
        "unit": "score parfait (100%)",
        "icon": "🎯",
    },
    {
        "key": "quiz_five",
        "title": "⚡ Assiduité",
        "category": "Entraînement",
        "description": "S'entraîner régulièrement en complétant au moins 5 quiz.",
        "target_value": 5,
        "unit": "quiz complétés",
        "icon": "⚡",
    },
    {
        "key": "quiz_ten",
        "title": "🏆 Champion des Quiz",
        "category": "Excellence",
        "description": "Atteindre le palier de 10 quiz terminés avec succès.",
        "target_value": 10,
        "unit": "quiz complétés",
        "icon": "🏆",
    },
    {
        "key": "course_explorer",
        "title": "📚 Explorateur",
        "category": "Curiosité",
        "description": "Consulter ou importer au moins 3 cours différents dans son espace.",
        "target_value": 3,
        "unit": "cours révisés",
        "icon": "📚",
    },
    {
        "key": "sanad_scholar",
        "title": "💬 Curieux avec Sanad",
        "category": "Dialogue Socratique",
        "description": "Poser au moins 5 questions au tuteur intelligent Sanad pour approfondir.",
        "target_value": 5,
        "unit": "questions posées",
        "icon": "💬",
    },
    {
        "key": "concept_master",
        "title": "🧠 Maître des Notions",
        "category": "Maîtrise",
        "description": "Assimiler complètement au moins 3 notions clés de cours.",
        "target_value": 3,
        "unit": "notions maîtrisées",
        "icon": "🧠",
    },
    {
        "key": "mindmap_pioneer",
        "title": "🗺️ Cartographe du Savoir",
        "category": "Schématisation",
        "description": "Consulter ou générer la carte mentale schématisée d'une leçon.",
        "target_value": 1,
        "unit": "carte mentale explorée",
        "icon": "🗺️",
    },
]

# Fusion complète pour consultation uniforme
BADGE_CATALOG: List[Dict[str, Any]] = COURSE_BADGE_CATALOG + GLOBAL_BADGE_CATALOG
BADGE_CATALOG_MAP: Dict[str, Dict[str, Any]] = {b["key"]: b for b in BADGE_CATALOG}
ALL_BADGES_MAP = BADGE_CATALOG_MAP

# Paliers de médailles de progression (nombre de trophées débloqués et taux de réussite minimum requis).
RANK_TIERS: List[Dict[str, Any]] = [
    {"min_badges": 25, "min_rate": 80.0, "emoji": "💎", "label": "Diamant"},
    {"min_badges": 12, "min_rate": 70.0, "emoji": "🥇", "label": "Or"},
    {"min_badges": 5, "min_rate": 55.0, "emoji": "🥈", "label": "Argent"},
    {"min_badges": 1, "min_rate": 30.0, "emoji": "🥉", "label": "Bronze"},
    {"min_badges": 0, "min_rate": 0.0, "emoji": "🌱", "label": "Débutant"},
]


def get_student_study_overview(user_id: int) -> Dict[str, Any]:
    """
    Vue d'ensemble « Aujourd'hui » pour l'élève : XP, niveau, série de jours,
    objectif du jour et progression par cours (basés sur quiz_attempts).
    """
    from datetime import date, timedelta

    xp_per_correct, xp_per_attempt, xp_per_level = 10, 20, 200
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT course_id, score, total_questions, completed_at FROM quiz_attempts "
            "WHERE user_id = ? ORDER BY completed_at DESC, id DESC",
            (user_id,),
        )
        rows = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    xp = 0
    days = set()
    today = date.today()
    today_attempts = 0
    courses: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        score = int(r.get("score") or 0)
        total = int(r.get("total_questions") or 0)
        xp += score * xp_per_correct + xp_per_attempt
        d = None
        try:
            d = datetime.fromisoformat(str(r.get("completed_at"))[:19]).date()
        except Exception:
            pass
        if d:
            days.add(d)
            if d == today:
                today_attempts += 1
        pct = round(score / total * 100) if total > 0 else 0
        c = courses.setdefault(r["course_id"], {"attempts": 0, "best": 0, "last_pct": pct})
        c["attempts"] += 1
        c["best"] = max(c["best"], pct)

    streak = 0
    cursor_day = today if today in days else (today - timedelta(days=1))
    while cursor_day in days:
        streak += 1
        cursor_day -= timedelta(days=1)

    for c in courses.values():
        c["status"] = "mastered" if c["best"] >= 70 else "learning"

    level = xp // xp_per_level + 1
    return {
        "xp": xp,
        "level": level,
        "xp_in_level": xp % xp_per_level,
        "xp_per_level": xp_per_level,
        "streak": streak,
        "today_attempts": today_attempts,
        "daily_goal": 1,
        "courses": courses,
        "last_course_id": rows[0]["course_id"] if rows else None,
        "weak_course_id": next(
            (cid for cid, c in sorted(courses.items(), key=lambda kv: kv[1]["best"]) if c["best"] < 70),
            None,
        ),
    }


def rank_from_badge_count(count: int, success_rate: Optional[float] = None) -> Dict[str, Any]:
    """
    Retourne le palier de médaille correspondant à un nombre de trophées.
    Prend en compte équitablement les échecs de l'élève :
    Si un taux de réussite (success_rate) est fourni, l'élève ne peut débloquer
    une médaille supérieure que si son taux de réussite respecte le seuil minimal du palier
    (ex: au moins 55% de réussite pour l'Argent, 70% pour l'Or, 80% pour Diamant).
    Si le taux d'échec est trop élevé, la médaille est rétrogradée au palier mérité.
    """
    raw_tier = None
    for tier in RANK_TIERS:
        if count >= tier["min_badges"]:
            raw_tier = tier
            break
    if not raw_tier:
        raw_tier = RANK_TIERS[-1]

    # Si aucun success_rate n'est fourni, retourner le palier brut (rétro-compatibilité)
    if success_rate is None:
        return {
            "emoji": raw_tier["emoji"],
            "label": raw_tier["label"],
            "badge_count": count,
            "adjusted_for_failures": False,
        }

    # Prise en compte équitable des échecs : trouver le palier respectant à la fois le quota de badges ET le taux de réussite
    effective_tier = None
    for tier in RANK_TIERS:
        if count >= tier["min_badges"] and success_rate >= tier["min_rate"]:
            effective_tier = tier
            break
    if not effective_tier:
        effective_tier = RANK_TIERS[-1]

    is_adjusted = (effective_tier["label"] != raw_tier["label"])
    reason = None
    if is_adjusted:
        failure_rate = round(100.0 - success_rate, 1)
        reason = f"En consolidation : {failure_rate}% d'échec aux quiz (nécessite {raw_tier['min_rate']}% de réussite pour {raw_tier['label']})"

    return {
        "emoji": effective_tier["emoji"],
        "label": effective_tier["label"],
        "badge_count": count,
        "success_rate": success_rate,
        "adjusted_for_failures": is_adjusted,
        "adjustment_reason": reason,
        "target_label": raw_tier["label"] if is_adjusted else None,
    }


def get_student_ranks(user_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Calcule en requête groupée la médaille de chaque élève en tenant compte de ses réussites et échecs."""
    counts: Dict[int, int] = {int(u): 0 for u in user_ids}
    stats_map: Dict[int, Dict[str, Any]] = {
        int(u): {"total_score": 0, "total_questions": 0} for u in user_ids
    }
    if counts:
        conn = get_connection()
        try:
            placeholders = ",".join("?" for _ in counts)
            cur = conn.cursor()
            cur.execute(
                f"SELECT user_id, COUNT(*) AS cnt FROM user_badges WHERE user_id IN ({placeholders}) GROUP BY user_id",
                list(counts.keys()),
            )
            for r in cur.fetchall():
                counts[int(r["user_id"])] = int(r["cnt"])

            cur.execute(
                f"""
                SELECT user_id, COALESCE(SUM(score), 0) AS total_score, COALESCE(SUM(total_questions), 0) AS total_questions
                FROM quiz_attempts
                WHERE user_id IN ({placeholders})
                GROUP BY user_id
                """,
                list(counts.keys()),
            )
            for r in cur.fetchall():
                stats_map[int(r["user_id"])] = {
                    "total_score": int(r["total_score"]),
                    "total_questions": int(r["total_questions"]),
                }
        finally:
            conn.close()

    result = {}
    for uid, c in counts.items():
        st = stats_map[uid]
        tq = st["total_questions"]
        ts = st["total_score"]
        rate = round((ts / tq * 100), 1) if tq > 0 else None
        res = rank_from_badge_count(c, success_rate=rate)
        res["total_questions"] = tq
        res["total_score"] = ts
        res["total_errors"] = max(0, tq - ts) if tq > 0 else 0
        res["failure_rate"] = round(100.0 - rate, 1) if rate is not None else 0.0
        result[uid] = res
    return result


def get_student_rank(user_id: int) -> Dict[str, Any]:
    """Retourne la médaille de progression d'un élève (🌱 🥉 🥈 🥇 💎) en tenant compte de ses échecs."""
    return get_student_ranks([user_id])[int(user_id)]


def get_badge_catalog(course_mode: Optional[bool] = None) -> List[Dict[str, Any]]:
    """Retourne la liste des trophées et badges disponibles dans le catalogue."""
    if course_mode is True:
        cat = COURSE_BADGE_CATALOG
    elif course_mode is False:
        cat = GLOBAL_BADGE_CATALOG
    else:
        cat = BADGE_CATALOG
    return [dict(b) for b in cat]


def get_user_badges(user_id: int, course_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """Récupère les badges remportés par un utilisateur spécifique, avec filtre optionnel par cours."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        if course_id is not None:
            cur.execute(
                """
                SELECT id, user_id, course_id, badge_key, unlocked_at, metadata_json
                FROM user_badges
                WHERE user_id = ? AND course_id = ?
                ORDER BY unlocked_at ASC
                """,
                (user_id, course_id),
            )
        else:
            cur.execute(
                """
                SELECT id, user_id, course_id, badge_key, unlocked_at, metadata_json
                FROM user_badges
                WHERE user_id = ?
                ORDER BY unlocked_at ASC
                """,
                (user_id,),
            )
        badges = []
        for r in cur.fetchall():
            d = dict(r)
            b_info = ALL_BADGES_MAP.get(d["badge_key"])
            if b_info:
                d.update({
                    "title": b_info["title"],
                    "category": b_info["category"],
                    "description": b_info["description"],
                    "icon": b_info["icon"],
                    "target_value": b_info["target_value"],
                    "unit": b_info["unit"],
                })
            badges.append(d)
        return badges
    finally:
        conn.close()


def award_badge(
    user_id: int,
    badge_key: str,
    metadata: Optional[Dict[str, Any]] = None,
    course_id: Optional[int] = None,
) -> bool:
    """
    Attribue un badge à un utilisateur (éventuellement rattaché à un cours) s'il ne l'a pas déjà débloqué.
    Retourne True si le badge est nouvellement attribué, False s'il était déjà débloqué.
    """
    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            if course_id is not None:
                cur.execute(
                    "SELECT 1 FROM user_badges WHERE user_id = ? AND course_id = ? AND badge_key = ?",
                    (user_id, course_id, badge_key),
                )
            else:
                cur.execute(
                    "SELECT 1 FROM user_badges WHERE user_id = ? AND (course_id IS NULL OR course_id = 0) AND badge_key = ?",
                    (user_id, badge_key),
                )
            if cur.fetchone():
                return False

            meta_json = json.dumps(metadata or {}, ensure_ascii=False)
            try:
                cur.execute(
                    """
                    INSERT INTO user_badges (user_id, course_id, badge_key, metadata_json)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, course_id, badge_key, meta_json),
                )
                return cur.rowcount > 0
            except sqlite3.IntegrityError:
                # Déjà enregistré concurremment ou contrainte satisfaite
                return False
    finally:
        conn.close()


def evaluate_and_award_course_badges(user_id: int, course_id: int) -> List[Dict[str, Any]]:
    """
    Évalue et attribue en temps réel les trophées spécifiques à un cours pour un élève donné.
    Retourne la liste des nouveaux trophées débloqués sur ce cours.
    """
    course = get_course_by_id(course_id)
    if not course:
        return []

    conn = get_connection()
    try:
        cur = conn.cursor()
        # 1. Tentatives de quiz sur ce cours
        cur.execute("SELECT COUNT(id) as cnt FROM quiz_attempts WHERE user_id = ? AND course_id = ?", (user_id, course_id))
        course_quizzes = int(cur.fetchone()["cnt"])

        # 2. Quiz parfait sur ce cours (100%)
        cur.execute(
            """
            SELECT COUNT(id) as cnt 
            FROM quiz_attempts 
            WHERE user_id = ? AND course_id = ? AND score = total_questions AND total_questions > 0
            """,
            (user_id, course_id),
        )
        course_perfect = int(cur.fetchone()["cnt"])

        # 3. Questions posées à Sanad sur ce cours
        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM chat_messages
            WHERE user_id = ? AND course_id = ? AND role = 'user'
            """,
            (user_id, course_id),
        )
        course_sanad_questions = int(cur.fetchone()["cnt"])

        # 4. Notions assimilées sur ce cours
        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM concept_mastery
            WHERE user_id = ? AND course_id = ? AND status = 'mastered'
            """,
            (user_id, course_id),
        )
        course_mastered_concepts = int(cur.fetchone()["cnt"])
    finally:
        conn.close()

    has_summary = bool(course.get("summary_markdown") or course.get("raw_text"))
    has_mindmap = bool(course.get("mindmap_code") or get_course_mindmap(course_id))

    checks = [
        ("course_explored", has_summary, {"summary": True}),
        ("course_mindmap", has_mindmap, {"mindmap": True}),
        ("course_first_quiz", course_quizzes >= 1, {"attempts": course_quizzes}),
        ("course_perfect_score", course_perfect >= 1, {"perfect_quizzes": course_perfect}),
        ("course_three_quizzes", course_quizzes >= 3, {"attempts": course_quizzes}),
        ("course_sanad_dialogue", course_sanad_questions >= 2, {"sanad_questions": course_sanad_questions}),
        ("course_concept_master", course_mastered_concepts >= 2, {"mastered_concepts": course_mastered_concepts}),
    ]

    newly_awarded = []
    for badge_key, condition_met, meta in checks:
        if condition_met:
            if award_badge(user_id, badge_key, metadata=meta, course_id=course_id):
                info = COURSE_BADGE_CATALOG_MAP.get(badge_key, {})
                newly_awarded.append({
                    "key": badge_key,
                    "course_id": course_id,
                    "course_title": course.get("title", ""),
                    "title": info.get("title", badge_key),
                    "icon": info.get("icon", "🏆"),
                    "description": info.get("description", ""),
                })

    # Vérification du Grand Chelem du cours (les 7 autres trophées débloqués)
    current_badges = get_user_badges(user_id, course_id=course_id)
    unlocked_keys = {b["badge_key"] for b in current_badges}
    first_seven = [
        "course_explored", "course_mindmap", "course_first_quiz",
        "course_perfect_score", "course_three_quizzes", "course_sanad_dialogue",
        "course_concept_master"
    ]
    if all(k in unlocked_keys for k in first_seven):
        if award_badge(user_id, "course_grand_master", metadata={"grand_master": True}, course_id=course_id):
            info = COURSE_BADGE_CATALOG_MAP.get("course_grand_master", {})
            newly_awarded.append({
                "key": "course_grand_master",
                "course_id": course_id,
                "course_title": course.get("title", ""),
                "title": info.get("title", "Grand Chelem de la Leçon"),
                "icon": info.get("icon", "👑"),
                "description": info.get("description", ""),
            })

    return newly_awarded


def get_course_trophies_overview(user_id: int, course_id: int) -> Dict[str, Any]:
    """
    Construit l'état détaillé des trophées pour un cours spécifique :
    - Taux de complétion sur ce cours
    - Liste des 8 trophées avec statut (débloqué / en cours), progression et encouragement.
    """
    # 1. Évaluation dynamique préalable pour ce cours
    newly_awarded = evaluate_and_award_course_badges(user_id, course_id)

    course = get_course_by_id(course_id)
    if not course:
        return {
            "course_id": course_id,
            "course_title": "Cours introuvable",
            "subject": "",
            "total_trophies": len(COURSE_BADGE_CATALOG),
            "total_count": len(COURSE_BADGE_CATALOG),
            "unlocked_trophies": 0,
            "unlocked_count": 0,
            "completion_rate": 0.0,
            "badges": [],
            "newly_awarded": [],
        }

    unlocked_list = get_user_badges(user_id, course_id=course_id)
    unlocked_map = {b["badge_key"]: b for b in unlocked_list}

    # Métriques réelles sur ce cours
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(id) as cnt FROM quiz_attempts WHERE user_id = ? AND course_id = ?", (user_id, course_id))
        course_quizzes = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt 
            FROM quiz_attempts 
            WHERE user_id = ? AND course_id = ? AND score = total_questions AND total_questions > 0
            """,
            (user_id, course_id),
        )
        course_perfect = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM chat_messages
            WHERE user_id = ? AND course_id = ? AND role = 'user'
            """,
            (user_id, course_id),
        )
        course_sanad_questions = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM concept_mastery
            WHERE user_id = ? AND course_id = ? AND status = 'mastered'
            """,
            (user_id, course_id),
        )
        course_mastered_concepts = int(cur.fetchone()["cnt"])
    finally:
        conn.close()

    has_summary = bool(course.get("summary_markdown") or course.get("raw_text"))
    has_mindmap = bool(course.get("mindmap_code") or get_course_mindmap(course_id))

    current_metrics = {
        "course_explored": 1 if has_summary else 0,
        "course_mindmap": 1 if has_mindmap else 0,
        "course_first_quiz": course_quizzes,
        "course_perfect_score": course_perfect,
        "course_three_quizzes": course_quizzes,
        "course_sanad_dialogue": course_sanad_questions,
        "course_concept_master": course_mastered_concepts,
        "course_grand_master": len(unlocked_list),
    }

    badges_detail = []
    for b in COURSE_BADGE_CATALOG:
        key = b["key"]
        target = b["target_value"]
        current_val = current_metrics.get(key, 0)
        is_unlocked = key in unlocked_map
        unlocked_at = unlocked_map[key]["unlocked_at"] if is_unlocked else None

        if is_unlocked:
            progress_ratio = 1.0
            progress_percent = 100
            status_text = "✨ Trophée Débloqué !"
            encouragement = f"Magnifique ! Objectif atteint ({target} {b['unit']})."
        else:
            progress_ratio = min(1.0, current_val / target) if target > 0 else 0.0
            progress_percent = int(progress_ratio * 100)
            remaining = max(0, target - current_val)
            status_text = f"🔒 En cours ({current_val} / {target})"
            encouragement = f"Plus que {remaining} {b['unit']} pour décrocher ce trophée !"

        badges_detail.append({
            "key": key,
            "title": b["title"],
            "category": b["category"],
            "description": b["description"],
            "icon": b["icon"],
            "target_value": target,
            "unit": b["unit"],
            "current_value": current_val,
            "is_unlocked": is_unlocked,
            "unlocked_at": unlocked_at,
            "progress_ratio": progress_ratio,
            "progress_percent": progress_percent,
            "status_text": status_text,
            "encouragement": encouragement,
        })

    unlocked_count = len(unlocked_list)
    total_count = len(COURSE_BADGE_CATALOG)
    rate = round((unlocked_count / total_count * 100), 1) if total_count > 0 else 0.0

    return {
        "course_id": course_id,
        "course_title": course.get("title", ""),
        "subject": course.get("subject", ""),
        "total_trophies": total_count,
        "total_count": total_count,
        "unlocked_trophies": unlocked_count,
        "unlocked_count": unlocked_count,
        "completion_rate": rate,
        "badges": badges_detail,
        "newly_awarded": newly_awarded,
    }


def get_student_trophies_by_course(user_id: int, subject: Optional[str] = None) -> Dict[str, Any]:
    """
    Calcule la vitrine globale de trophées de l'élève regroupée par cours :
    - Taux d'accomplissement général sur l'ensemble de ses cours
    - Titre honorifique / Rang d'apprentissage
    - Détail des trophées pour chaque cours individuel.
    """
    courses = list_courses(user_id=user_id, subject=subject)
    courses_trophies = []
    total_unlocked = 0

    for c in courses:
        cid = c["id"]
        c_ov = get_course_trophies_overview(user_id, cid)
        courses_trophies.append(c_ov)
        total_unlocked += c_ov["unlocked_trophies"]

    total_courses_cnt = len(courses)
    total_trophies_possible = total_courses_cnt * len(COURSE_BADGE_CATALOG)
    overall_rate = round((total_unlocked / total_trophies_possible * 100), 1) if total_trophies_possible > 0 else 0.0

    # Titre de rang honorifique
    if overall_rate >= 90 or (total_courses_cnt > 0 and total_unlocked >= total_courses_cnt * 7):
        rank = "👑 Légende Vivante d'Excellence"
        rank_color = "#eab308"
        rank_quote = "Sommet absolu ! Tous les cours sont maîtrisés avec brio !"
    elif overall_rate >= 65:
        rank = "💎 Grand Champion Académique"
        rank_color = "#a855f7"
        rank_quote = "Niveau d'excellence remarquable, continuez ainsi !"
    elif overall_rate >= 40:
        rank = "🥇 Maître des Épreuves"
        rank_color = "#fbbf24"
        rank_quote = "Une solide maîtrise des matières clés du programme !"
    elif overall_rate >= 15:
        rank = "🥈 Érudit des Révisions"
        rank_color = "#38bdf8"
        rank_quote = "Belle régularité dans l'effort et les entraînements !"
    else:
        rank = "🥉 Apprenti Explorateur"
        rank_color = "#f97316"
        rank_quote = "Chaque grande réussite commence par une première leçon !"

    return {
        "total_courses": total_courses_cnt,
        "total_trophies": total_trophies_possible,
        "total_count": total_trophies_possible,
        "unlocked_trophies": total_unlocked,
        "unlocked_count": total_unlocked,
        "completion_rate": overall_rate,
        "rank": rank,
        "rank_color": rank_color,
        "rank_quote": rank_quote,
        "courses_trophies": courses_trophies,
    }


def evaluate_and_award_badges(user_id: int, course_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Évalue et attribue les trophées d'un cours (si course_id fourni) ou de l'ensemble
    des cours de l'élève, ainsi que les trophées globaux pour rétrocompatibilité.
    """
    newly_awarded = []

    # 1. Évaluation spécifique par cours
    if course_id is not None:
        newly_awarded.extend(evaluate_and_award_course_badges(user_id, course_id))
    else:
        # Parcours de tous les cours de l'élève
        courses = list_courses(user_id=user_id)
        for c in courses:
            newly_awarded.extend(evaluate_and_award_course_badges(user_id, c["id"]))

    # 2. Évaluation des badges globaux (rétrocompatibilité)
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(id) as cnt FROM quiz_attempts WHERE user_id = ?", (user_id,))
        total_quizzes = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt 
            FROM quiz_attempts 
            WHERE user_id = ? AND score = total_questions AND total_questions > 0
            """,
            (user_id,),
        )
        perfect_quizzes = int(cur.fetchone()["cnt"])

        cur.execute("SELECT COUNT(DISTINCT id) as cnt FROM courses WHERE user_id = ? OR user_id IS NULL", (user_id,))
        total_courses = int(cur.fetchone()["cnt"])

        cur.execute("SELECT COUNT(id) as cnt FROM chat_messages WHERE user_id = ? AND role = 'user'", (user_id,))
        sanad_questions = int(cur.fetchone()["cnt"])

        cur.execute("SELECT COUNT(id) as cnt FROM concept_mastery WHERE user_id = ? AND status = 'mastered'", (user_id,))
        mastered_concepts = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM courses
            WHERE (user_id = ? OR user_id IS NULL) 
              AND mindmap_code IS NOT NULL 
              AND TRIM(mindmap_code) != ''
            """,
            (user_id,),
        )
        mindmaps_count = int(cur.fetchone()["cnt"])
    finally:
        conn.close()

    global_checks = [
        ("first_quiz", total_quizzes >= 1, {"total_quizzes": total_quizzes}),
        ("perfect_score", perfect_quizzes >= 1, {"perfect_quizzes": perfect_quizzes}),
        ("quiz_five", total_quizzes >= 5, {"total_quizzes": total_quizzes}),
        ("quiz_ten", total_quizzes >= 10, {"total_quizzes": total_quizzes}),
        ("course_explorer", total_courses >= 3, {"total_courses": total_courses}),
        ("sanad_scholar", sanad_questions >= 5, {"sanad_questions": sanad_questions}),
        ("concept_master", mastered_concepts >= 3, {"mastered_concepts": mastered_concepts}),
        ("mindmap_pioneer", mindmaps_count >= 1, {"mindmaps_count": mindmaps_count}),
    ]

    for key, condition, meta in global_checks:
        if condition:
            is_new = award_badge(user_id, key, metadata=meta)
            if is_new and key in BADGE_CATALOG_MAP:
                newly_awarded.append(BADGE_CATALOG_MAP[key])

    return newly_awarded


def get_student_trophies_overview(user_id: int, course_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Construit la vue détaillée des trophées pour l'élève :
    - Si course_id spécifié : retourne l'overview spécifique à ce cours.
    - Si course_id None : retourne la vue globale multi-cours avec compatibilité ascendante.
    """
    if course_id is not None:
        return get_course_trophies_overview(user_id, course_id)

    # Évaluation générale préalable
    evaluate_and_award_badges(user_id)
    by_course = get_student_trophies_by_course(user_id)

    # Récupération de tous les badges de l'élève (cours + globaux)
    all_unlocked = get_user_badges(user_id)
    unlocked_map = {b["badge_key"]: b for b in all_unlocked}

    # Mesures réelles de progression pour les badges globaux
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(id) as cnt FROM quiz_attempts WHERE user_id = ?", (user_id,))
        total_quizzes = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt 
            FROM quiz_attempts 
            WHERE user_id = ? AND score = total_questions AND total_questions > 0
            """,
            (user_id,),
        )
        perfect_quizzes = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(DISTINCT id) as cnt
            FROM courses
            WHERE user_id = ? OR user_id IS NULL
            """,
            (user_id,),
        )
        total_courses = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM chat_messages
            WHERE user_id = ? AND role = 'user'
            """,
            (user_id,),
        )
        sanad_questions = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM concept_mastery
            WHERE user_id = ? AND status = 'mastered'
            """,
            (user_id,),
        )
        mastered_concepts = int(cur.fetchone()["cnt"])

        cur.execute(
            """
            SELECT COUNT(id) as cnt
            FROM courses
            WHERE (user_id = ? OR user_id IS NULL) 
              AND mindmap_code IS NOT NULL 
              AND TRIM(mindmap_code) != ''
            """,
            (user_id,),
        )
        mindmaps_count = int(cur.fetchone()["cnt"])
    finally:
        conn.close()

    current_metrics = {
        "first_quiz": total_quizzes,
        "perfect_score": perfect_quizzes,
        "quiz_five": total_quizzes,
        "quiz_ten": total_quizzes,
        "course_explorer": total_courses,
        "sanad_scholar": sanad_questions,
        "concept_master": mastered_concepts,
        "mindmap_pioneer": mindmaps_count,
    }

    # Liste formatée des badges pour compatibilité ascendante
    badges_detail = []
    for b in GLOBAL_BADGE_CATALOG:
        key = b["key"]
        target = b["target_value"]
        current_val = current_metrics.get(key, 0)
        is_unlocked = key in unlocked_map
        unlocked_at = unlocked_map[key]["unlocked_at"] if is_unlocked else None

        if is_unlocked:
            progress_ratio = 1.0
            progress_percent = 100
            status_text = "✨ Trophée Remporté !"
            encouragement = f"Bravo ! Tu as atteint l'objectif ({target} {b['unit']})."
        else:
            progress_ratio = min(1.0, current_val / target) if target > 0 else 0.0
            progress_percent = int(progress_ratio * 100)
            remaining = max(0, target - current_val)
            status_text = f"🔒 En cours ({current_val} / {target})"
            encouragement = f"Plus que {remaining} {b['unit']} pour remporter ce trophée !"

        badges_detail.append({
            "key": key,
            "title": b["title"],
            "category": b["category"],
            "description": b["description"],
            "icon": b["icon"],
            "target_value": target,
            "unit": b["unit"],
            "current_value": current_val,
            "is_unlocked": is_unlocked,
            "unlocked_at": unlocked_at,
            "progress_ratio": progress_ratio,
            "progress_percent": progress_percent,
            "status_text": status_text,
            "encouragement": encouragement,
        })

    # Rétrocompatibilité : inclut toutes les métriques de cours et de rang
    res = dict(by_course)
    res["badges"] = badges_detail
    return res

