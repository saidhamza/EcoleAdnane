"""Plan d'apprentissage progressif adapté à l'âge de l'élève."""

from typing import Any, Dict, List


def build_learning_plan(
    course: Dict[str, Any],
    age: int,
    level: str | None,
    quiz_counts: Dict[str, int],
    attempted_levels: List[str],
    chat_count: int,
    has_creative: bool,
    course_base: str,
) -> Dict[str, Any]:
    age = int(age or 14)
    if age < 12:
        stage = "primary"
        wanted_levels = ["facile", "moyen"]
    elif age < 16:
        stage = "middle"
        wanted_levels = ["facile", "moyen", "difficile"]
    else:
        stage = "high"
        wanted_levels = ["moyen", "difficile"]

    has_summary = bool((course.get("summary_markdown") or "").strip())
    has_mindmap = bool((course.get("mindmap") or course.get("mindmap_code") or "").strip())
    attempted = set(attempted_levels or [])

    steps: List[Dict[str, Any]] = [
        {
            "key": "fiche",
            "icon": "📖",
            "title": "Lire la fiche du cours",
            "detail": "Commence par le résumé clair, avec les formules et les idées essentielles.",
            "url": f"{course_base}?tab=learn",
            "done": has_summary,
        },
        {
            "key": "notions",
            "icon": "🧠",
            "title": "Explorer les notions",
            "detail": "Ouvre les cartes de notions et vérifie que tu peux expliquer chaque terme.",
            "url": f"{course_base}?tab=learn",
            "done": has_mindmap,
        },
    ]

    level_titles = {
        "facile": ("🌱 Quiz facile", "Vérifie les bases sans pression."),
        "moyen": ("⚡ Quiz moyen", "Applique les notions dans des exercices variés."),
        "difficile": ("🔥 Quiz difficile", "Prépare-toi aux questions d'examen."),
    }
    for lvl in wanted_levels:
        if quiz_counts.get(lvl, 0) <= 0:
            continue
        title, detail = level_titles[lvl]
        steps.append({
            "key": f"quiz_{lvl}",
            "icon": title.split()[0],
            "title": title,
            "detail": detail,
            "url": f"{course_base}?tab=practice&level={lvl}",
            "done": lvl in attempted,
        })

    steps.append({
        "key": "sanad",
        "icon": "🤖",
        "title": "Poser une question à Sanad",
        "detail": "Bloqué sur une notion ? Demande un indice et avance à ton rythme.",
        "url": f"{course_base}?tab=tutor",
        "done": chat_count > 0,
    })

    if stage in {"middle", "high"}:
        steps.append({
            "key": "creative",
            "icon": "🎨",
            "title": "Créer un support de révision",
            "detail": "Guide visuel, album illustré ou simulation pour mémoriser autrement.",
            "url": f"{course_base}?tab=create",
            "done": has_creative,
        })

    done_count = sum(1 for s in steps if s["done"])
    next_step = next((s for s in steps if not s["done"]), None)
    return {
        "stage": stage,
        "steps": steps,
        "done": done_count,
        "total": len(steps),
        "progress": round(done_count / len(steps) * 100) if steps else 0,
        "next_step": next_step,
    }
