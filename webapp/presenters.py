"""Transformations d'affichage (carte de notions, texte de cours)."""

import re
from typing import Any, Dict, List


def _clean_markdown(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text or "")
    text = text.replace("**", "").replace("__", "").replace("`", "")
    return re.sub(r"\s+", " ", text).strip()


def parse_concept_map(mindmap_markdown: str) -> Dict[str, Any]:
    """
    Transforme la carte mentale Markdown en sections de notions lisibles.
    Format typique : # Titre, ### Section, puis - **Notion** : définition.
    """
    root = ""
    sections: List[Dict[str, Any]] = []
    current: Dict[str, Any] | None = None

    for raw_line in (mindmap_markdown or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("# ") and not root:
            root = _clean_markdown(line[2:])
            continue
        if line.startswith("### "):
            current = {"title": _clean_markdown(line[4:]), "items": []}
            sections.append(current)
            continue
        if line.startswith("## "):
            current = {"title": _clean_markdown(line[3:]), "items": []}
            sections.append(current)
            continue
        if line.startswith(("- ", "* ", "+ ")):
            item_text = _clean_markdown(line[2:])
            term = ""
            detail = item_text
            match = re.match(r"^(.{1,120}?)\s*[:：]\s*(.+)$", item_text)
            if match:
                term, detail = match.group(1).strip(), match.group(2).strip()
            elif len(item_text) > 90:
                term, detail = item_text[:80].rstrip() + "…", item_text
            else:
                term, detail = item_text, ""
            if not current:
                current = {"title": "Notions clés", "items": []}
                sections.append(current)
            current["items"].append({"term": term, "detail": detail})
            continue
        if current:
            existing = [i for i in current["items"] if i["term"]]
            if existing:
                existing[-1]["detail"] = (existing[-1]["detail"] + " " + item_text).strip()
            else:
                current["items"].append({"term": item_text, "detail": ""})

    if not sections and root:
        sections = [{"title": "Notions clés", "items": [{"term": root, "detail": ""}]}]
    total = sum(len(s["items"]) for s in sections)
    return {"root": root, "sections": sections, "total": total}
