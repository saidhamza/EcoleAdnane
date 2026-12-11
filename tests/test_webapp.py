"""Tests de l'application FastAPI directe (remplacement de Streamlit)."""

import os
import tempfile
import unittest
from pathlib import Path

# La base et l'environnement doivent être prêts avant l'import de l'application.
_TMP = tempfile.TemporaryDirectory()
os.environ["DATABASE_PATH"] = str(Path(_TMP.name) / "webapp_test.db")
os.environ["IS_DEDICATED_SERVER"] = "true"
os.environ.pop("OPENROUTER_API_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

from models.database import (  # noqa: E402
    add_chat_message,
    complete_user_onboarding,
    create_background_job,
    create_or_get_google_user,
    create_user_session,
    get_chat_history,
    get_course_animation,
    get_latest_quiz,
    get_quiz_stats,
    get_user_by_id,
    get_user_setting,
    update_background_job,
    get_user_from_session_token,
    save_course,
    save_course_mindmap,
    save_quiz,
    set_user_approved_status,
)
from webapp.main import app  # noqa: E402

_BOOTSTRAP_ADMIN = create_or_get_google_user("web_bootstrap@ecole.test", "Admin Bootstrap")
_BOOTSTRAP_TOKEN = create_user_session(_BOOTSTRAP_ADMIN["id"])


def _client(token: str | None = None) -> TestClient:
    client = TestClient(app, follow_redirects=False)
    if token:
        client.cookies.set("ea_session", token)
    return client


class WebAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = _BOOTSTRAP_ADMIN
        cls.admin_token = _BOOTSTRAP_TOKEN

    def _student(self, email: str, approved: bool = True, onboarded: bool = True):
        student = create_or_get_google_user(email, "Élève Web")
        if onboarded:
            complete_user_onboarding(student["id"], "Élève Web", 13, "3AC")
        if approved:
            set_user_approved_status(student["id"], True, requesting_admin_id=self.admin["id"])
        student = get_user_by_id(student["id"])
        return student, create_user_session(student["id"])

    def test_login_and_anonymous_redirect(self):
        anonymous = _client()
        response = anonymous.get("/")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/login")
        login = anonymous.get("/login")
        self.assertEqual(login.status_code, 200)
        self.assertIn("Ecole Adnane", login.text)

    def test_admin_dashboard_and_static_css(self):
        client = _client(self.admin_token)
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Bonjour, Admin Bootstrap", response.text)
        css = client.get("/assets/app.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("--primary", css.text)
        viewer_js = client.get("/assets/pdf-viewer.js")
        self.assertEqual(viewer_js.status_code, 200)
        self.assertIn("pdfjsLib", viewer_js.text)
        app_js = client.get("/assets/app.js")
        self.assertIn("pickMicrosoftVoice", app_js.text)
        self.assertIn("sanad-auto-tts", app_js.text)
        for asset in ("/assets/vendor/pdf.min.js", "/assets/vendor/pdf.worker.min.js"):
            resp = client.get(asset)
            self.assertEqual(resp.status_code, 200)

    def test_pending_student_is_gated(self):
        student = create_or_get_google_user("web_pending@ecole.test", "Élève Attente")
        complete_user_onboarding(student["id"], "Élève Attente", 14, "3AC")
        token = create_user_session(student["id"])
        response = _client(token).get("/")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/pending")
        pending = _client(token).get("/pending")
        self.assertEqual(pending.status_code, 200)
        self.assertIn("Inscription en attente", pending.text)

    def test_onboarding_flow(self):
        student = create_or_get_google_user("web_onboard@ecole.test", "Élève Nouveau")
        token = create_user_session(student["id"])
        client = _client(token)
        response = client.get("/")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/onboarding")
        posted = client.post(
            "/onboarding",
            data={"name": "Adnane Test", "age": "13", "level": "2AC"},
        )
        self.assertEqual(posted.status_code, 303)
        refreshed = get_user_by_id(student["id"])
        self.assertEqual(refreshed["name"], "Adnane Test")
        self.assertEqual(refreshed["age"], 13)
        self.assertEqual(refreshed["level"], "2AC")
        self.assertEqual(refreshed["onboarding_completed"], 1)

    def test_courses_and_course_workspace(self):
        student, token = self._student("web_course@ecole.test")
        cid = save_course(
            title="Pythagore",
            subject="Mathématiques",
            language="fr",
            file_path="/tmp/webapp_pythagore.pdf",
            file_hash="webapp_hash_1",
            file_name="pythagore.pdf",
            raw_text="Le théorème de Pythagore...",
            user_id=student["id"],
        )
        client = _client(token)
        courses = client.get("/courses")
        self.assertEqual(courses.status_code, 200)
        self.assertIn("Pythagore", courses.text)
        workspace = client.get(f"/courses/{cid}")
        self.assertEqual(workspace.status_code, 200)
        self.assertIn("Apprendre", workspace.text)
        self.assertIn("S'entraîner", workspace.text)
        self.assertIn("Mon parcours personnalisé", workspace.text)
        self.assertIn("Document", workspace.text)

    def test_quiz_submission_is_saved(self):
        student, token = self._student("web_quiz@ecole.test")
        cid = save_course(
            title="Quiz test",
            subject="Sciences",
            language="fr",
            file_path="/tmp/webapp_quiz.pdf",
            file_hash="webapp_hash_quiz",
            file_name="quiz.pdf",
            raw_text="Contenu du quiz.",
            user_id=student["id"],
        )
        questions = [
            {"question": "Question 1 ?", "options": ["A", "B"], "answer_index": 1, "difficulty": "moyen"},
            {"question": "Question 2 ?", "options": ["A", "B"], "answer_index": 0, "difficulty": "moyen"},
        ]
        save_quiz(cid, questions, user_id=student["id"])
        response = _client(token).post(f"/courses/{cid}/quiz/submit", data={"q_0": "1", "q_1": "1", "level": "moyen"})
        self.assertEqual(response.status_code, 303)
        stats = get_quiz_stats(user_id=student["id"])
        self.assertEqual(stats["total_attempts"], 1)
        quiz = get_latest_quiz(cid, user_id=student["id"])
        self.assertIsNotNone(quiz)

    def test_tutor_message_persists(self):
        from unittest.mock import patch

        student, token = self._student("web_tutor@ecole.test")
        cid = save_course(
            title="Tuteur test",
            subject="Français",
            language="fr",
            file_path="/tmp/webapp_tutor.pdf",
            file_hash="webapp_hash_tutor",
            file_name="tutor.pdf",
            raw_text="Texte du cours.",
            user_id=student["id"],
        )
        with patch("webapp.main.get_openrouter_api_key", return_value="sk-or-test"), \
             patch("webapp.main.socratic_tutor_response", return_value="Indice : observe la figure."):
            response = _client(token).post(f"/courses/{cid}/tutor", data={"message": "Comment faire ?"})
        self.assertEqual(response.status_code, 303)
        page = _client(token).get(f"/courses/{cid}?tab=tutor")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Tuteur socratique", page.text)
        self.assertIn("réponses audio", page.text)
        history = get_chat_history(cid, user_id=student["id"])
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["content"], "Comment faire ?")
        self.assertIn("Indice", history[1]["content"])

    def test_admin_can_approve_student(self):
        student = create_or_get_google_user("web_approve@ecole.test", "Élève À Approuver")
        complete_user_onboarding(student["id"], "Élève À Approuver", 14, "3AC")
        response = _client(self.admin_token).post(f"/admin/users/{student['id']}/approve")
        self.assertEqual(response.status_code, 303)
        approved = get_user_by_id(student["id"])
        self.assertEqual(approved["is_approved"], 1)

    def test_upload_creates_course_and_redirects(self):
        from unittest.mock import patch

        student, token = self._student("web_upload@ecole.test")
        fake_result = {"status": "success", "course_id": 999, "title": "Upload", "subject": "Maths", "language": "fr"}
        with patch("webapp.main.ingest_pdf_bytes", return_value=fake_result):
            response = _client(token).post(
                "/upload",
                files=[("files", ("cours.pdf", b"%PDF-1.4 test", "application/pdf"))],
            )
        self.assertEqual(response.status_code, 303)
        self.assertIn("/courses/999", response.headers["location"])

    def test_tutor_audio_endpoint_returns_transcript(self):
        from unittest.mock import patch

        student, token = self._student("web_mic@ecole.test")
        cid = save_course(
            title="Micro test",
            subject="Français",
            language="fr",
            file_path="/tmp/mic.pdf",
            file_hash="webapp_hash_mic",
            file_name="mic.pdf",
            raw_text="Contenu micro",
            user_id=student["id"],
        )
        with patch("webapp.main.transcribe_audio_with_ai", return_value="Comment calculer ?"):
            response = _client(token).post(
                f"/courses/{cid}/tutor/audio",
                files={"audio": ("voice.webm", b"0" * 300, "audio/webm")},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["transcript"], "Comment calculer ?")
        page = _client(token).get(f"/courses/{cid}?tab=tutor")
        self.assertIn("sanad-mic", page.text)
        self.assertIn("data-audio-endpoint", page.text)

    def test_server_tts_route_returns_microsoft_audio(self):
        from unittest.mock import patch

        student, token = self._student("web_tts@ecole.test")
        cid = save_course(
            title="TTS test",
            subject="Français",
            language="ar",
            file_path="/tmp/tts.pdf",
            file_hash="webapp_hash_tts",
            file_name="tts.pdf",
            raw_text="نص عربي",
            user_id=student["id"],
        )
        add_chat_message(cid, "assistant", "مَرْحَبًا بِكَ", user_id=student["id"])
        fake_audio = "data:audio/mp3;base64," + ("SUQz" * 20)
        with patch("webapp.main.get_server_tts_audio_base64", return_value=fake_audio):
            response = _client(token).get(f"/courses/{cid}/tts/0")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("content-type"), "audio/mpeg")
        other, other_token = self._student("web_tts_other@ecole.test")
        denied = _client(other_token).get(f"/courses/{cid}/tts/0")
        self.assertEqual(denied.status_code, 404)

    def test_pdf_is_inline_and_download_is_attachment(self):
        student, token = self._student("web_pdf@ecole.test")
        pdf_path = Path(_TMP.name) / "inline_test.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF")
        cid = save_course(
            title="PDF inline",
            subject="Maths",
            language="fr",
            file_path=str(pdf_path),
            file_hash="webapp_hash_pdf",
            file_name="inline_test.pdf",
            raw_text="Contenu PDF",
            user_id=student["id"],
        )
        client = _client(token)
        inline = client.get(f"/courses/{cid}/pdf")
        self.assertEqual(inline.status_code, 200)
        self.assertIn("inline", inline.headers.get("content-disposition", "").lower())
        download = client.get(f"/courses/{cid}/pdf?download=1")
        self.assertEqual(download.status_code, 200)
        self.assertIn("attachment", download.headers.get("content-disposition", "").lower())

    def test_document_pdf_requires_ownership(self):
        student, token = self._student("web_owner@ecole.test")
        other, other_token = self._student("web_other@ecole.test")
        cid = save_course(
            title="Privé",
            subject="Maths",
            language="fr",
            file_path="/tmp/does_not_exist.pdf",
            file_hash="webapp_hash_private",
            file_name="private.pdf",
            raw_text="Privé",
            user_id=student["id"],
        )
        response = _client(other_token).get(f"/courses/{cid}/pdf")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/courses")


if __name__ == "__main__":
    unittest.main()


class WebAppExtendedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = _BOOTSTRAP_ADMIN
        cls.admin_token = _BOOTSTRAP_TOKEN
        cls.student = create_or_get_google_user("web_student_ext@ecole.test", "Élève Ext")
        complete_user_onboarding(cls.student["id"], "Élève Ext", 12, "1AC")
        set_user_approved_status(cls.student["id"], True, requesting_admin_id=cls.admin["id"])
        cls.student = get_user_by_id(cls.student["id"])
        cls.student_token = create_user_session(cls.student["id"])
        cls.course_id = save_course(
            title="Cours extensions",
            subject="Histoire-Géographie",
            language="fr",
            file_path="/tmp/webapp_ext.pdf",
            file_hash="webapp_hash_ext",
            file_name="ext.pdf",
            raw_text="Contenu d'histoire.",
            user_id=cls.student["id"],
        )

    def test_admin_page_renders(self):
        response = _client(self.admin_token).get("/admin")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Utilisateurs", response.text)
        self.assertIn("Élève Ext", response.text)

    def test_settings_page_and_save(self):
        client = _client(self.student_token)
        page = client.get("/settings")
        self.assertEqual(page.status_code, 200)
        posted = client.post("/settings", data={"name": "Nouveau Nom", "age": "13", "level": "2AC", "avatar": "🦁"})
        self.assertEqual(posted.status_code, 303)
        user = get_user_by_id(self.student["id"])
        self.assertEqual(user["name"], "Nouveau Nom")
        self.assertEqual(user["age"], 13)
        self.assertEqual(user["level"], "2AC")
        self.assertEqual(get_user_setting(self.student["id"], "AVATAR_EMOJI"), "🦁")
        self.assertIn("🦁", client.get("/").text)

    def test_create_actions_are_queued(self):
        from unittest.mock import patch

        client = _client(self.student_token)
        with patch("webapp.main.get_openrouter_api_key", return_value="sk-or-test"), \
             patch("webapp.main.generate_complete_explanatory_guide", return_value=("p", "h")):
            response = client.post(f"/courses/{self.course_id}/create/guide")
        self.assertEqual(response.status_code, 303)
        self.assertIn("tab=create", response.headers["location"])

    def test_create_simulation_is_persisted_and_notified(self):
        from unittest.mock import patch

        response = _client(self.student_token).post(f"/courses/{self.course_id}/create/simulation")
        self.assertEqual(response.status_code, 303)
        stored = get_course_animation(self.course_id) or ""
        self.assertIn("<html", stored)
        self.assertIn('id="sim-data"', stored)
        self.assertIn("quiz-q", stored)
        jobs = _client(self.student_token).get("/api/notifications").json()["jobs"]
        self.assertTrue(any(j["kind"] == "simulation" and j["status"] == "done" for j in jobs))
        create_page = _client(self.student_token).get(f"/courses/{self.course_id}?tab=create")
        self.assertIn('title="Régénérer la simulation"', create_page.text)
        simulation = _client(self.student_token).get(f"/courses/{self.course_id}/simulation")
        self.assertEqual(simulation.status_code, 200)
        self.assertIn("no-store", simulation.headers.get("cache-control", ""))

    def test_dashboard_remembers_last_visited_course(self):
        second_id = save_course(
            title="Dernier cours visité",
            subject="Mathématiques",
            language="fr",
            file_path="/tmp/webapp_last.pdf",
            file_hash="webapp_hash_last",
            file_name="last.pdf",
            raw_text="Dernier cours",
            user_id=self.student["id"],
        )
        client = _client(self.student_token)
        self.assertEqual(client.get(f"/courses/{second_id}").status_code, 200)
        dashboard = client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Dernier cours visité", dashboard.text)

    def test_create_progress_is_visible(self):
        create_background_job(self.student["id"], self.course_id, "guide", "Guide en cours", f"/courses/{self.course_id}")
        page = _client(self.student_token).get(f"/courses/{self.course_id}?tab=create")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Création en cours", page.text)

    def test_quiz_mode_chooser_and_filter(self):
        save_quiz(
            self.course_id,
            [
                {"question": "Facile ?", "options": ["A", "B"], "answer_index": 0, "difficulty": "facile"},
                {"question": "Moyen ?", "options": ["A", "B"], "answer_index": 0, "difficulty": "moyen"},
                {"question": "Difficile ?", "options": ["A", "B"], "answer_index": 0, "difficulty": "difficile"},
            ],
            user_id=self.student["id"],
        )
        client = _client(self.student_token)
        chooser = client.get(f"/courses/{self.course_id}?tab=practice")
        self.assertEqual(chooser.status_code, 200)
        self.assertIn("Facile", chooser.text)
        self.assertIn("Moyen", chooser.text)
        self.assertIn("Difficile", chooser.text)
        self.assertNotIn("Nouveau quiz", chooser.text)
        easy = client.get(f"/courses/{self.course_id}?tab=practice&level=facile")
        self.assertIn("Facile ?", easy.text)
        self.assertNotIn("Difficile ?", easy.text)

    def test_logout_invalidates_session(self):
        student, token = (lambda u: (u, create_user_session(u["id"])))(self.student)
        client = _client(token)
        response = client.get("/logout")
        self.assertEqual(response.status_code, 303)
        self.assertIsNone(get_user_from_session_token(token))

    def test_unknown_page_returns_404(self):
        response = _client(self.student_token).get("/page-inconnue")
        self.assertEqual(response.status_code, 404)
        self.assertIn("Page introuvable", response.text)

    def test_background_notifications_are_delivered_and_acknowledged(self):
        job_id = create_background_job(
            self.student["id"], self.course_id, "guide", "Guide visuel prêt", f"/courses/{self.course_id}"
        )
        update_background_job(job_id, "done", "Le guide est prêt.")
        client = _client(self.student_token)
        first = client.get("/api/notifications")
        self.assertEqual(first.status_code, 200)
        jobs = first.json()["jobs"]
        self.assertTrue(any(j["id"] == job_id for j in jobs))
        ack = client.post("/api/notifications/ack", json={"ids": [job_id]})
        self.assertEqual(ack.status_code, 200)
        second = client.get("/api/notifications")
        self.assertFalse(any(j["id"] == job_id for j in second.json()["jobs"]))

    def test_personal_and_global_courses_are_separated(self):
        global_id = save_course(
            title="Cours global test",
            subject="SVT",
            language="fr",
            file_path="/tmp/global_web.pdf",
            file_hash="webapp_global_hash",
            file_name="global.pdf",
            raw_text="Contenu global",
            user_id=None,
        )
        client = _client(self.student_token)
        page = client.get("/courses")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Mes cours personnels", page.text)
        self.assertIn("Cours globaux de l'établissement", page.text)
        self.assertIn("Nouveau titre", page.text)
        self.assertIn("Cours global test", page.text)
        # Le cours global est visible pour un autre élève aussi.
        other = create_or_get_google_user("web_global_other@ecole.test", "Autre Global")
        complete_user_onboarding(other["id"], "Autre Global", 14, "3AC")
        set_user_approved_status(other["id"], True, requesting_admin_id=self.admin["id"])
        other_token = create_user_session(other["id"])
        other_page = _client(other_token).get(f"/courses/{global_id}")
        self.assertEqual(other_page.status_code, 200)

    def test_admin_can_view_student_workspace_read_only(self):
        save_course_mindmap(
            self.course_id,
            "# Carte test\n### Définitions\n- **Notion A** : définition A.\n- **Notion B** : définition B.",
        )
        client = _client(self.admin_token)
        dashboard = client.get(f"/admin/student/{self.student['id']}")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Élève Ext", dashboard.text)
        courses = client.get(f"/admin/student/{self.student['id']}/courses")
        self.assertEqual(courses.status_code, 200)
        self.assertIn("Cours extensions", courses.text)
        learn = client.get(f"/admin/student/{self.student['id']}/courses/{self.course_id}?tab=learn")
        self.assertEqual(learn.status_code, 200)
        self.assertIn("Carte des notions", learn.text)
        self.assertIn("Notion A", learn.text)
        self.assertIn("Rendre global", learn.text)
        document = client.get(f"/admin/student/{self.student['id']}/courses/{self.course_id}?tab=document")
        self.assertEqual(document.status_code, 200)
        self.assertIn("texte extrait du cours", document.text)

    def test_course_metadata_can_be_edited(self):
        client = _client(self.student_token)
        page = client.get(f"/courses/{self.course_id}/edit")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Modifier le cours", page.text)
        posted = client.post(
            f"/courses/{self.course_id}/edit",
            data={"title": "Nouveau titre", "subject": "Français", "language": "ar"},
        )
        self.assertEqual(posted.status_code, 303)
        from models.database import get_course_by_id
        course = get_course_by_id(self.course_id, user_id=self.student["id"])
        self.assertEqual(course["title"], "Nouveau titre")
        self.assertEqual(course["subject"], "Français")
        self.assertEqual(course["language"], "ar")

    def test_metadata_edit_rejects_other_student(self):
        other = create_or_get_google_user("web_edit_other@ecole.test", "Autre Élève")
        complete_user_onboarding(other["id"], "Autre Élève", 14, "3AC")
        set_user_approved_status(other["id"], True, requesting_admin_id=self.admin["id"])
        other_token = create_user_session(other["id"])
        response = _client(other_token).get(f"/courses/{self.course_id}/edit")
        self.assertEqual(response.status_code, 404)

    def test_math_is_rendered_with_katex(self):
        page = _client(self.student_token).get(f"/courses/{self.course_id}?tab=learn")
        self.assertIn("renderMathInElement", page.text)
        self.assertIn("katex", page.text)

    def test_original_course_text_is_available_on_site(self):
        response = _client(self.student_token).get(f"/courses/{self.course_id}?tab=document")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Contenu d'histoire.", response.text)
        self.assertIn("pdf-viewer", response.text)
        self.assertIn("/assets/vendor/pdf.min.js", response.text)
        self.assertIn("Télécharger", response.text)

    def test_concept_map_parser(self):
        from webapp.presenters import parse_concept_map

        parsed = parse_concept_map("# Cours\n### Définitions\n- **Notion A** : texte A\n### Exemples\n- Exemple simple")
        self.assertEqual(parsed["root"], "Cours")
        self.assertEqual(parsed["total"], 2)
        self.assertEqual(parsed["sections"][0]["title"], "Définitions")
        self.assertEqual(parsed["sections"][0]["items"][0]["term"], "Notion A")
