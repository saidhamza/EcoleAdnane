"""
Préparation automatique d'un cours après import :
fiche de révision, carte mentale et premier quiz.
"""

import logging
from typing import Any, Callable, Dict, Optional

from models.database import (
    get_course_by_id,
    get_course_mindmap,
    get_latest_quiz,
    save_course_mindmap,
    save_quiz,
    update_course_summary,
)
from services.ai_engine import generate_course_mindmap, generate_quiz_bank, generate_revision_sheet, normalize_quiz_difficulty

logger = logging.getLogger(__name__)

ProgressCallback = Optional[Callable[[int, int, str], None]]

def quiz_has_three_modes(quiz: Optional[dict]) -> bool:
    levels = {
        normalize_quiz_difficulty(q.get("difficulty"))
        for q in (quiz or {}).get("questions", [])
        if isinstance(q, dict)
    }
    return {"facile", "moyen", "difficile"}.issubset(levels)


def prepare_course_core(
    course_id: int,
    user_id: Optional[int] = None,
    progress_callback: ProgressCallback = None,
) -> Dict[str, Any]:
    """
    Génère ce qui manque pour qu'un cours soit immédiatement utilisable :
    fiche express, carte mentale et quiz. Ne régénère jamais un contenu existant.
    """
    result: Dict[str, Any] = {
        "course_id": course_id,
        "summary": False,
        "mindmap": False,
        "quiz": False,
        "skipped": False,
        "errors": [],
    }

    course = get_course_by_id(course_id, user_id=user_id)
    if not course:
        result["errors"].append("Cours introuvable.")
        return result

    raw_text = course.get("raw_text") or ""
    title = course.get("title") or "Cours"
    subject = course.get("subject") or "Général"
    language = course.get("language") or "fr"

    if not raw_text.strip():
        result["errors"].append("Texte du cours indisponible (PDF non lisible).")
        return result

    has_summary = bool((course.get("summary_markdown") or "").strip())
    has_mindmap = bool((get_course_mindmap(course_id) or "").strip())
    has_quiz = quiz_has_three_modes(get_latest_quiz(course_id, user_id=user_id))

    if has_summary and has_mindmap and has_quiz:
        result["skipped"] = True
        if progress_callback:
            progress_callback(1, 1, "Cours déjà prêt")
        return result

    total_steps = (0 if has_summary else 1) + (0 if has_mindmap else 1) + (0 if has_quiz else 1)
    done = 0

    def _step(label: str) -> None:
        nonlocal done
        done += 1
        if progress_callback:
            progress_callback(done, total_steps, label)

    if not has_summary:
        try:
            if progress_callback:
                progress_callback(done, total_steps, "Rédaction de la fiche de révision…")
            summary = generate_revision_sheet(
                raw_text=raw_text,
                subject=subject,
                language=language,
                user_id=user_id,
            )
            if summary and summary.strip():
                update_course_summary(course_id, summary, user_id=course.get("user_id"))
                course["summary_markdown"] = summary
                result["summary"] = True
        except Exception as e:
            logger.warning("Préparation fiche impossible (%s) : %s", course_id, e)
            result["errors"].append(f"Fiche : {e}")
        _step("Fiche de révision prête")

    if not has_mindmap:
        try:
            if progress_callback:
                progress_callback(done, total_steps, "Construction de la carte mentale…")
            source = course.get("summary_markdown") or raw_text
            mindmap = generate_course_mindmap(
                course_text_or_summary=source,
                course_title=title,
                subject=subject,
                language=language,
                user_id=user_id,
            )
            if mindmap and mindmap.strip():
                save_course_mindmap(course_id, mindmap)
                result["mindmap"] = True
        except Exception as e:
            logger.warning("Préparation carte mentale impossible (%s) : %s", course_id, e)
            result["errors"].append(f"Carte mentale : {e}")
        _step("Carte mentale prête")

    if not has_quiz:
        try:
            if progress_callback:
                progress_callback(done, total_steps, "Création du quiz d'entraînement…")
            quiz = generate_quiz_bank(
                raw_text=raw_text,
                subject=subject,
                language=language,
                questions_per_level=6,
                user_id=user_id,
            )
            if quiz:
                save_quiz(course_id, quiz, user_id=user_id)
                result["quiz"] = True
        except Exception as e:
            logger.warning("Préparation quiz impossible (%s) : %s", course_id, e)
            result["errors"].append(f"Quiz : {e}")
        _step("Quiz prêt")

    if progress_callback and total_steps == 0:
        progress_callback(1, 1, "Cours déjà prêt")
    return result
