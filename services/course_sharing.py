"""Partage d'un cours personnel au niveau global de l'établissement."""

import logging
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from models.database import (
    get_connection,
    get_course_by_hash,
    get_course_by_id,
    get_user_by_id,
    resolve_course_file_path,
)
from services.downloader import get_user_storage_dir

logger = logging.getLogger(__name__)


def promote_course_to_global(course_id: int, requesting_admin_id: int) -> Tuple[bool, str, Optional[int]]:
    """
    Rend un cours personnel visible par tous les élèves :
    - déplace le PDF dans storage/cours/ ;
    - passe courses.user_id à NULL ;
    - partage les quiz du cours (user_id NULL) pour éviter de les régénérer par élève.
    Retourne (succès, message, ancien_propriétaire).
    """
    admin = get_user_by_id(requesting_admin_id)
    if not admin or admin.get("role") != "admin":
        return False, "Action réservée à l'administrateur.", None

    course = get_course_by_id(course_id)
    if not course:
        return False, "Cours introuvable.", None
    owner_id = course.get("user_id")
    if owner_id is None:
        return True, "Ce cours est déjà global.", None

    existing_global = get_course_by_hash(course.get("file_hash") or "", user_id=None)
    if existing_global and existing_global.get("user_id") is None and existing_global["id"] != course_id:
        return False, "Un cours global avec le même fichier existe déjà.", owner_id

    old_path = resolve_course_file_path(
        course.get("file_path"),
        file_name=course.get("file_name"),
        file_hash=course.get("file_hash"),
        user_id=owner_id,
    )
    destination = None
    if old_path and Path(old_path).exists():
        source = Path(old_path)
        safe_name = re.sub(r"[^A-Za-z0-9._\-\u0600-\u06FF ]+", "_", source.name).strip() or f"cours_{course_id}.pdf"
        if not safe_name.lower().endswith(".pdf"):
            safe_name += ".pdf"
        destination = get_user_storage_dir(None) / safe_name
        try:
            if destination.resolve() != source.resolve():
                shutil.copy2(source, destination)
        except Exception as e:
            logger.warning("Déplacement PDF global impossible (%s) : %s", course_id, e)
            destination = None

    conn = get_connection()
    try:
        with conn:
            cur = conn.cursor()
            if destination:
                cur.execute(
                    "UPDATE courses SET user_id = NULL, file_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (str(destination), course_id),
                )
            else:
                cur.execute(
                    "UPDATE courses SET user_id = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (course_id,),
                )
            if cur.rowcount == 0:
                return False, "Cours introuvable.", owner_id
            # Les quiz deviennent partagés ; les tentatives restent rattachées aux élèves.
            cur.execute("UPDATE quizzes SET user_id = NULL WHERE course_id = ?", (course_id,))
    finally:
        conn.close()

    if old_path and destination:
        try:
            if Path(old_path).resolve() != destination.resolve():
                Path(old_path).unlink(missing_ok=True)
        except Exception:
            pass

    return True, "Cours rendu global : fiche, carte mentale, quiz et supports seront partagés.", owner_id
