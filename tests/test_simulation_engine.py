"""Tests du moteur de simulation IA sécurisé."""

import json
import unittest
from unittest.mock import patch

from services.simulation_engine import generate_ai_simulation_html


class SimulationEngineTests(unittest.TestCase):
    def setUp(self):
        self.course = {"id": 1, "title": "Les volcans", "subject": "SVT", "language": "fr"}

    def test_ai_json_is_rendered_by_fixed_engine(self):
        spec = {
            "title": "Les volcans",
            "intro": "Découvre comment un volcan entre en éruption.",
            "cards": [{"term": "Magma", "detail": "Roche fondue sous terre."}],
            "steps": [{"title": "La pression monte", "text": "Le magma cherche une sortie.", "visual": "🌋", "tip": "Observe la pression."}],
            "simulator": {"kind": "graph", "title": "Pression et profondeur", "instructions": "Fais varier la profondeur.", "min": 0, "max": 100, "step": 1, "value": 20, "formula": "sqrt(x)", "output_label": "Pression", "unit": "bar"},
            "choices": [{"label": "Et si la pression augmente ?", "result": "L'éruption devient plus forte.", "icon": "💥"}],
            "quiz": [{"question": "Qu'est-ce que le magma ?", "options": ["Une roche fondue", "De l'eau"], "answer_index": 0, "explanation": "C'est une roche fondue."}],
        }
        with patch("services.ai_engine.call_llm", return_value=json.dumps(spec, ensure_ascii=False)):
            html = generate_ai_simulation_html(self.course, "", "", None, user_id=1)
        self.assertIn('id="sim-data"', html)
        self.assertIn("Les volcans", html)
        self.assertIn("La pression monte", html)
        self.assertIn("L'éruption devient plus forte.", html)
        self.assertIn("quiz-q", html)
        self.assertIn("sim-canvas", html)
        self.assertIn("sqrt(x)", html)
        import re
        payload = re.search(r'id="sim-data">(.*?)</script>', html, re.S).group(1)
        kinds = [s["kind"] for s in json.loads(payload)]
        self.assertEqual(kinds[0], "intro")
        self.assertEqual(kinds[1], "simulator")

    def test_invalid_ai_json_falls_back_to_safe_engine(self):
        with patch("services.ai_engine.call_llm", return_value="ceci n'est pas du JSON"):
            html = generate_ai_simulation_html(self.course, "# Carte\n### Notions\n- **Magma** : roche fondue", "Fiche", None, user_id=1)
        self.assertIn('id="sim-data"', html)
        self.assertIn("Magma", html)


if __name__ == "__main__":
    unittest.main()
