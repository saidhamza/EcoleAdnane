"""Ecole Adnane — application web directe, sans Streamlit."""
from __future__ import annotations

import base64
import json
import os
import secrets
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import requests
from fastapi import BackgroundTasks, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markdown import markdown

from models.database import (
    MOROCCAN_SCHOOL_LEVELS,
    acknowledge_jobs,
    add_chat_message,
    complete_user_onboarding,
    create_background_job,
    create_or_get_google_user,
    create_user_session,
    delete_user_account,
    delete_user_session,
    get_chat_history,
    get_active_jobs,
    get_attempted_quiz_levels,
    get_unnotified_jobs,
    get_course_animation,
    get_course_by_id,
    get_course_explanatory_guide_pdf,
    get_course_mindmap,
    get_course_story_pdf,
    get_global_admin_kpis,
    get_latest_quiz,
    get_pedagogical_cycle,
    get_quiz_stats,
    get_student_concept_mastery,
    get_student_ranks,
    get_student_study_overview,
    get_student_trophies_by_course,
    get_user_badges,
    get_user_by_id,
    get_user_setting,
    get_user_from_session_token,
    init_db,
    list_courses,
    list_users,
    resolve_course_file_path,
    save_quiz,
    recover_interrupted_jobs,
    save_course_animation,
    save_quiz_attempt,
    set_user_approved_status,
    set_user_blocked_status,
    set_user_setting,
    update_background_job,
    update_course_metadata,
    update_user_age,
    update_user_level,
    update_user_name,
)
from services.ai_engine import (
    normalize_quiz_difficulty,
    socratic_tutor_response,
    transcribe_audio_with_ai,
)
from services.config_manager import get_openrouter_api_key, get_openrouter_model
from services.course_prep import prepare_course_core, quiz_has_three_modes
from services.course_sharing import promote_course_to_global
from services.downloader import ingest_pdf_bytes
from services.pdf_parser import ALL_SUBJECTS

AVATAR_CHOICES = ["🦁", "🐯", "🦊", "🐼", "🐬", "🚀", "🎓", "🧑‍🚀", "🧕", "👦", "👧", "🌟", "🐧", "🦅"]

COURSE_SUBJECT_OPTIONS = sorted(set(ALL_SUBJECTS) | {
    "Histoire-Géographie", "Histoire", "Géographie", "Éducation Civique",
    "Informatique", "Philosophie", "English", "Sciences",
})


def _subject_options(course: Optional[Dict[str, Any]] = None) -> List[str]:
    current = (course or {}).get("subject")
    return list(dict.fromkeys([current, *COURSE_SUBJECT_OPTIONS])) if current else COURSE_SUBJECT_OPTIONS
from services.explanatory_guide_engine import generate_complete_explanatory_guide
from services.story_engine import generate_complete_story_and_pdf
from services.simulation_engine import build_safe_simulation, generate_ai_simulation_html
from services.voice_manager import get_server_tts_audio_base64
from webapp.presenters import parse_concept_map
from webapp.learning_plan import build_learning_plan

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
WEB_STATIC_DIR = Path(__file__).resolve().parent / "static"
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
PUBLIC_BASE_URL = (os.getenv("PUBLIC_BASE_URL") or "https://ecole.code-xpert.net").rstrip("/")
SESSION_COOKIE = "ea_session"
OAUTH_STATE_COOKIE = "ea_oauth_state"

app = FastAPI(title="Ecole Adnane", docs_url=None, redoc_url=None)
app.mount("/assets", StaticFiles(directory=str(WEB_STATIC_DIR)), name="assets")
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["md"] = lambda value: markdown(value or "", extensions=["extra", "sane_lists", "nl2br"])
templates.env.filters["nl2br"] = lambda value: (value or "").replace("\n", "<br>")

PREPARING: set[tuple[int, Optional[int]]] = set()
PREP_ATTEMPTED: set[tuple[int, Optional[int]]] = set()
TASK_ERRORS: Dict[str, str] = {}

init_db()
try:
    recover_interrupted_jobs()
except Exception:
    pass


# ---------------------------------------------------------------------------
# OAuth / sessions
# ---------------------------------------------------------------------------

def _oauth_config() -> Dict[str, str]:
    client_id = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
    client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
    redirect_uri = (os.getenv("GOOGLE_REDIRECT_URI") or PUBLIC_BASE_URL).strip()
    for path in (BASE_DIR / "storage" / "credentials.json", BASE_DIR / "credentials.json"):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            info = data.get("web") or data.get("installed") or {}
            client_id = client_id or info.get("client_id", "")
            client_secret = client_secret or info.get("client_secret", "")
            if not os.getenv("GOOGLE_REDIRECT_URI"):
                uris = info.get("redirect_uris") or []
                https = [u for u in uris if str(u).startswith("https://")]
                if https:
                    redirect_uri = https[0]
                elif uris:
                    redirect_uri = uris[0]
        except Exception:
            pass
        break
    return {"client_id": client_id, "client_secret": client_secret, "redirect_uri": redirect_uri.rstrip("/") or PUBLIC_BASE_URL}


def _auth_url(state: str) -> str:
    cfg = _oauth_config()
    if not cfg["client_id"]:
        return ""
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "select_account",
        "state": state,
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)


def _exchange_code(code: str) -> Dict[str, Any]:
    cfg = _oauth_config()
    if not cfg["client_id"] or not cfg["client_secret"]:
        raise RuntimeError("Google OAuth n'est pas configuré.")
    resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": cfg["redirect_uri"],
            "grant_type": "authorization_code",
        },
        timeout=20,
    )
    if resp.status_code != 200:
        raise RuntimeError("Échange OAuth refusé par Google.")
    token = resp.json()
    profile_resp = requests.get(
        "https://www.googleapis.com/oauth2/v2/userinfo",
        headers={"Authorization": f"Bearer {token.get('access_token', '')}"},
        timeout=20,
    )
    if profile_resp.status_code != 200:
        raise RuntimeError("Profil Google indisponible.")
    return profile_resp.json()


def _current_user(request: Request) -> Optional[Dict[str, Any]]:
    token = request.cookies.get(SESSION_COOKIE)
    return get_user_from_session_token(token)


def _cookie_secure() -> bool:
    return PUBLIC_BASE_URL.startswith("https://")


def _set_session_cookie(response: RedirectResponse, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        secure=_cookie_secure(),
        samesite="lax",
        path="/",
    )


def _flash_redirect(url: str, message: str = "", error: str = "") -> RedirectResponse:
    sep = "&" if "?" in url else "?"
    query = urlencode({"msg": message, "err": error})
    return RedirectResponse(f"{url}{sep}{query}", status_code=303)


def _new_job(user_id: int, course_id: Optional[int], kind: str, label: str, url: Optional[str]) -> Optional[int]:
    try:
        return create_background_job(user_id, course_id, kind, label, url)
    except Exception:
        return None


def _gate(request: Request, admin_required: bool = False):
    user = _current_user(request)
    if not user:
        return None, RedirectResponse("/login", status_code=303)
    if if_blocked(user):
        return None, RedirectResponse("/blocked", status_code=303)
    if not int(user.get("onboarding_completed", 1)):
        return None, RedirectResponse("/onboarding", status_code=303)
    if not int(user.get("is_approved", 1)):
        return None, RedirectResponse("/pending", status_code=303)
    if admin_required and user.get("role") != "admin":
        return None, RedirectResponse("/", status_code=303)
    return user, None


def if_blocked(user: Dict[str, Any]) -> bool:
    return int(user.get("is_blocked", 0) or 0) == 1


def _avatar_value(user: Optional[Dict[str, Any]]) -> str:
    if not user:
        return "👤"
    try:
        saved = (get_user_setting(user["id"], "AVATAR_EMOJI") or "").strip()
    except Exception:
        saved = ""
    return saved if saved in AVATAR_CHOICES else (str(user.get("name") or "E")[:1].upper())


def _context(request: Request, user: Optional[Dict[str, Any]], **kwargs) -> Dict[str, Any]:
    return {
        "request": request,
        "user": user,
        "user_avatar": _avatar_value(user),
        "msg": request.query_params.get("msg", ""),
        "err": request.query_params.get("err", ""),
        "ai_ready": bool(get_openrouter_api_key()),
        **kwargs,
    }


def _render(request: Request, name: str, user: Optional[Dict[str, Any]], status_code: int = 200, **kwargs):
    return templates.TemplateResponse(request=request, name=name, context=_context(request, user, **kwargs), status_code=status_code)


# ---------------------------------------------------------------------------
# Authentication pages
# ---------------------------------------------------------------------------

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    user = _current_user(request)
    if user:
        if not int(user.get("onboarding_completed", 1)):
            return RedirectResponse("/onboarding", status_code=303)
        if not int(user.get("is_approved", 1)):
            return RedirectResponse("/pending", status_code=303)
        return RedirectResponse("/", status_code=303)
    state = secrets.token_urlsafe(24)
    response = _render(request, "login.html", None, auth_url=_auth_url(state), oauth_ready=bool(_oauth_config()["client_id"]))
    response.set_cookie(OAUTH_STATE_COOKIE, state, max_age=600, httponly=True, secure=_cookie_secure(), samesite="lax", path="/")
    return response


@app.get("/auth/google")
def auth_google(request: Request):
    state = secrets.token_urlsafe(24)
    url = _auth_url(state)
    if not url:
        return _flash_redirect("/login", error="Google OAuth n'est pas configuré.")
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(OAUTH_STATE_COOKIE, state, max_age=600, httponly=True, secure=_cookie_secure(), samesite="lax", path="/")
    return response


@app.get("/", response_class=HTMLResponse)
def root(request: Request):
    if "code" in request.query_params:
        return oauth_callback(request, code=request.query_params.get("code", ""), state=request.query_params.get("state", ""))
    user, redirect = _gate(request)
    if redirect:
        return redirect
    return dashboard_page(request, user)


def oauth_callback(request: Request, code: str, state: str):
    expected_state = request.cookies.get(OAUTH_STATE_COOKIE)
    if not expected_state or not secrets.compare_digest(expected_state, state or ""):
        return _render(request, "error.html", None, status_code=400, title="Connexion refusée", detail="État OAuth invalide. Réessayez.")
    try:
        profile = _exchange_code(code)
        user = create_or_get_google_user(
            email=profile.get("email", ""),
            name=profile.get("name") or profile.get("email", "").split("@")[0],
            avatar_url=profile.get("picture"),
        )
        token = create_user_session(user["id"])
        target = "/onboarding" if not int(user.get("onboarding_completed", 1)) else ("/pending" if not int(user.get("is_approved", 1)) else "/")
        response = RedirectResponse(target, status_code=303)
        _set_session_cookie(response, token)
        response.delete_cookie(OAUTH_STATE_COOKIE, path="/")
        return response
    except PermissionError as e:
        return _render(request, "error.html", None, status_code=403, title="Compte suspendu", detail=str(e))
    except Exception as e:
        return _render(request, "error.html", None, status_code=400, title="Connexion impossible", detail=str(e))


@app.get("/logout")
def logout(request: Request):
    delete_user_session(request.cookies.get(SESSION_COOKIE))
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/blocked", response_class=HTMLResponse)
def blocked_page(request: Request):
    user = _current_user(request)
    return _render(request, "blocked.html", user)


@app.get("/pending", response_class=HTMLResponse)
def pending_page(request: Request):
    user = _current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if int(user.get("is_approved", 1)):
        return RedirectResponse("/", status_code=303)
    return _render(request, "pending.html", user)


@app.get("/onboarding", response_class=HTMLResponse)
def onboarding_page(request: Request):
    user = _current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if int(user.get("onboarding_completed", 1)):
        return RedirectResponse("/", status_code=303)
    return _render(request, "onboarding.html", user, levels=MOROCCAN_SCHOOL_LEVELS)


@app.post("/onboarding")
def onboarding_submit(
    request: Request,
    name: str = Form(...),
    age: int = Form(...),
    level: str = Form(...),
):
    user = _current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    ok, message, updated = complete_user_onboarding(user["id"], name, age, level)
    if not ok:
        return _flash_redirect("/onboarding", error=message)
    return _flash_redirect("/", message="Profil enregistré. Bienvenue !")


# ---------------------------------------------------------------------------
# Student pages
# ---------------------------------------------------------------------------

def dashboard_page(request: Request, user: Dict[str, Any], view_as: Optional[Dict[str, Any]] = None, page: str = "home"):
    profile = view_as or user
    courses = list_courses(user_id=profile["id"])
    study = get_student_study_overview(profile["id"])
    stats = get_quiz_stats(user_id=profile["id"])
    trophies = get_student_trophies_by_course(profile["id"])
    rank = get_student_ranks([profile["id"]]).get(profile["id"], {"emoji": "🌱", "label": "Apprenti"})
    cycle = get_pedagogical_cycle(profile.get("age"), level=profile.get("level"))
    course_progress = study.get("courses", {})
    continue_course = courses[0] if courses else None
    last_saved = None
    try:
        last_saved = int(get_user_setting(profile["id"], "LAST_COURSE_ID") or 0)
    except (TypeError, ValueError):
        last_saved = None
    for c in courses:
        if last_saved and c["id"] == last_saved:
            continue_course = c
            break
    else:
        for c in courses:
            if study.get("last_course_id") == c["id"]:
                continue_course = c
                break
    return _render(
        request,
        "dashboard.html",
        user,
        courses=courses,
        continue_course=continue_course,
        course_progress=course_progress,
        study=study,
        stats=stats,
        trophies=trophies,
        rank=rank,
        cycle=cycle,
        profile=profile,
        view_as=view_as,
        read_only=bool(view_as),
        page=page,
    )


@app.get("/courses", response_class=HTMLResponse)
def courses_page(request: Request):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    profile = user
    courses = list_courses(user_id=profile["id"])
    study = get_student_study_overview(profile["id"])
    personal_courses = [c for c in courses if c.get("user_id") is not None]
    global_courses = [c for c in courses if c.get("user_id") is None]
    return _render(
        request,
        "courses.html",
        user,
        courses=courses,
        personal_courses=personal_courses,
        global_courses=global_courses,
        course_progress=study.get("courses", {}),
        profile=profile,
        view_as=None,
        read_only=False,
        page="courses",
    )


@app.get("/admin/student/{student_id}", response_class=HTMLResponse)
def admin_student_dashboard(request: Request, student_id: int):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    student = get_user_by_id(student_id)
    if not student or student.get("role") != "student":
        return _render(request, "error.html", user, status_code=404, title="Élève introuvable", detail="Ce compte élève n'existe pas.")
    return dashboard_page(request, user, view_as=student, page="admin")


@app.get("/admin/student/{student_id}/courses", response_class=HTMLResponse)
def admin_student_courses(request: Request, student_id: int):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    student = get_user_by_id(student_id)
    if not student or student.get("role") != "student":
        return _render(request, "error.html", user, status_code=404, title="Élève introuvable", detail="Ce compte élève n'existe pas.")
    courses = list_courses(user_id=student["id"])
    study = get_student_study_overview(student["id"])
    personal_courses = [c for c in courses if c.get("user_id") is not None]
    global_courses = [c for c in courses if c.get("user_id") is None]
    return _render(
        request,
        "courses.html",
        user,
        courses=courses,
        personal_courses=personal_courses,
        global_courses=global_courses,
        course_progress=study.get("courses", {}),
        profile=student,
        view_as=student,
        read_only=True,
        page="admin",
    )


@app.get("/courses/{course_id}", response_class=HTMLResponse)
def course_page(request: Request, course_id: int, background: BackgroundTasks):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return _render(request, "error.html", user, status_code=404, title="Cours introuvable", detail="Ce cours n'existe pas ou ne vous appartient pas.")
    try:
        set_user_setting(user["id"], "LAST_COURSE_ID", str(course_id))
    except Exception:
        pass
    tab = request.query_params.get("tab", "learn")
    if tab not in {"learn", "practice", "create", "tutor", "document"}:
        tab = "learn"
    mindmap = get_course_mindmap(course_id)
    quiz = get_latest_quiz(course_id, user_id=user["id"])
    needs_core = bool(get_openrouter_api_key()) and (
        not (course.get("summary_markdown") or "").strip()
        or not mindmap
        or not quiz_has_three_modes(quiz)
    ) and bool((course.get("raw_text") or "").strip())
    prep_owner_id = course.get("user_id")
    prep_key = (course_id, prep_owner_id)
    if needs_core and prep_key not in PREPARING and prep_key not in PREP_ATTEMPTED:
        job_id = _new_job(user["id"], course_id, "prep", f"Préparation du cours « {course.get('title', 'Cours')} »", f"/courses/{course_id}")
        PREPARING.add(prep_key)
        PREP_ATTEMPTED.add(prep_key)
        background.add_task(_run_prep, course_id, prep_owner_id, job_id)
    preparing = prep_key in PREPARING
    prep_error = TASK_ERRORS.get(f"prep:{course_id}", "") if (needs_core and prep_key not in PREPARING) else ""
    quiz_levels = ("facile", "moyen", "difficile")
    quiz_counts = {level: 0 for level in quiz_levels}
    quiz_questions = []
    for q in (quiz or {}).get("questions") or []:
        if not isinstance(q, dict):
            continue
        level = normalize_quiz_difficulty(q.get("difficulty")) or "moyen"
        item = dict(q)
        item["difficulty"] = level
        quiz_counts[level] = quiz_counts.get(level, 0) + 1
        quiz_questions.append(item)
    selected_level = request.query_params.get("level", "").lower()
    if selected_level not in quiz_levels:
        selected_level = ""
    quiz_view = None
    if quiz:
        quiz_view = dict(quiz)
        quiz_view["questions"] = [q for q in quiz_questions if not selected_level or q["difficulty"] == selected_level]
    chat_history = get_chat_history(course_id, limit=30, user_id=user["id"])
    guide_pdf = get_course_explanatory_guide_pdf(course_id)
    story_pdf = get_course_story_pdf(course_id)
    animation = get_course_animation(course_id)
    learning_plan = build_learning_plan(
        {**course, "mindmap": mindmap},
        age=user.get("age") or 14,
        level=user.get("level"),
        quiz_counts=quiz_counts,
        attempted_levels=get_attempted_quiz_levels(user["id"], course_id),
        chat_count=len(chat_history),
        has_creative=bool(guide_pdf or story_pdf or animation),
        course_base=f"/courses/{course_id}",
    )
    context = dict(
        course=course,
        tab=tab,
        mindmap=mindmap,
        quiz=quiz_view,
        quiz_counts=quiz_counts,
        selected_level=selected_level,
        learning_plan=learning_plan,
        create_in_progress=bool(get_active_jobs(user["id"], course_id)),
        mastery=get_student_concept_mastery(user["id"], course_id),
        chat=chat_history,
        guide_pdf=guide_pdf,
        story_pdf=story_pdf,
        animation=animation,
        preparing=preparing,
        prep_error=prep_error,
        concept_map=parse_concept_map(mindmap or ""),
        course_base=f"/courses/{course_id}",
        text_unavailable=not bool((course.get("raw_text") or "").strip()),
        subjects=_subject_options(course),
        view_as=None,
        profile=user,
        profile_avatar=_avatar_value(user),
        read_only=False,
        page="courses",
    )
    return _render(request, "course.html", user, **context)


@app.get("/admin/student/{student_id}/courses/{course_id}", response_class=HTMLResponse)
def admin_student_course(request: Request, student_id: int, course_id: int):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    student = get_user_by_id(student_id)
    if not student or student.get("role") != "student":
        return _render(request, "error.html", user, status_code=404, title="Élève introuvable", detail="Ce compte élève n'existe pas.")
    course = get_course_by_id(course_id, user_id=student["id"])
    if not course:
        return _render(request, "error.html", user, status_code=404, title="Cours introuvable", detail="Ce cours n'appartient pas à cet élève.")
    tab = request.query_params.get("tab", "learn")
    if tab not in {"learn", "practice", "create", "tutor", "document"}:
        tab = "learn"
    mindmap = get_course_mindmap(course_id)
    admin_quiz = get_latest_quiz(course_id, user_id=student["id"])
    admin_counts = {level: 0 for level in ("facile", "moyen", "difficile")}
    admin_questions = []
    for q in (admin_quiz or {}).get("questions") or []:
        if isinstance(q, dict):
            level = normalize_quiz_difficulty(q.get("difficulty")) or "moyen"
            item = dict(q)
            item["difficulty"] = level
            admin_counts[level] += 1
            admin_questions.append(item)
    admin_level = request.query_params.get("level", "").lower()
    if admin_level not in ("facile", "moyen", "difficile"):
        admin_level = ""
    admin_quiz_view = None
    if admin_quiz:
        admin_quiz_view = dict(admin_quiz)
        admin_quiz_view["questions"] = [q for q in admin_questions if not admin_level or q["difficulty"] == admin_level]
    admin_chat = get_chat_history(course_id, limit=30, user_id=student["id"])
    admin_guide = get_course_explanatory_guide_pdf(course_id)
    admin_story = get_course_story_pdf(course_id)
    admin_animation = get_course_animation(course_id)
    admin_plan = build_learning_plan(
        {**course, "mindmap": mindmap},
        age=student.get("age") or 14,
        level=student.get("level"),
        quiz_counts=admin_counts,
        attempted_levels=get_attempted_quiz_levels(student["id"], course_id),
        chat_count=len(admin_chat),
        has_creative=bool(admin_guide or admin_story or admin_animation),
        course_base=f"/admin/student/{student_id}/courses/{course_id}",
    )
    context = dict(
        course=course,
        tab=tab,
        mindmap=mindmap,
        quiz=admin_quiz_view,
        quiz_counts=admin_counts,
        selected_level=admin_level,
        learning_plan=admin_plan,
        create_in_progress=bool(get_active_jobs(student["id"], course_id)),
        mastery=get_student_concept_mastery(student["id"], course_id),
        chat=admin_chat,
        guide_pdf=admin_guide,
        story_pdf=admin_story,
        animation=admin_animation,
        preparing=False,
        prep_error="",
        concept_map=parse_concept_map(mindmap or ""),
        course_base=f"/admin/student/{student_id}/courses/{course_id}",
        text_unavailable=not bool((course.get("raw_text") or "").strip()),
        subjects=_subject_options(course),
        view_as=student,
        profile=student,
        profile_avatar=_avatar_value(student),
        read_only=True,
        page="admin",
    )
    return _render(request, "course.html", user, **context)


@app.get("/admin/student/{student_id}/courses/{course_id}/simulation", response_class=HTMLResponse)
def admin_student_course_simulation(request: Request, student_id: int, course_id: int):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=student_id)
    if not course:
        return RedirectResponse(f"/admin/student/{student_id}/courses", status_code=303)
    return HTMLResponse(get_course_animation(course_id) or "", headers={"Cache-Control": "no-store, max-age=0"})


@app.post("/admin/courses/{course_id}/make-global")
def admin_make_course_global(request: Request, course_id: int):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    ok, message, owner_id = promote_course_to_global(course_id, user["id"])
    target = f"/admin/student/{owner_id}/courses" if owner_id else "/courses"
    if ok:
        return _flash_redirect(target, message=message)
    return _flash_redirect(target, error=message)


@app.get("/courses/{course_id}/edit", response_class=HTMLResponse)
def edit_course_page(request: Request, course_id: int):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return _render(request, "error.html", user, status_code=404, title="Cours introuvable", detail="Ce cours ne peut pas être modifié depuis votre compte.")
    return _render(request, "course_edit.html", user, course=course, subjects=_subject_options(course), page="courses")


@app.post("/courses/{course_id}/edit")
async def edit_course_submit(request: Request, course_id: int):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return RedirectResponse("/courses", status_code=303)
    form = await request.form()
    title = str(form.get("title", "")).strip()
    subject = str(form.get("subject", "")).strip()
    language = str(form.get("language", "")).strip()
    if len(title) < 2 or not subject or language not in {"fr", "ar", "en"}:
        return _flash_redirect(f"/courses/{course_id}/edit", error="Titre, catégorie et langue sont obligatoires.")
    update_course_metadata(course_id, title, subject, language, user_id=user["id"])
    return _flash_redirect(f"/courses/{course_id}", message="Métadonnées du cours mises à jour.")


@app.get("/admin/student/{student_id}/courses/{course_id}/pdf")
def admin_student_course_pdf(request: Request, student_id: int, course_id: int, download: int = 0):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=student_id)
    if not course:
        return RedirectResponse(f"/admin/student/{student_id}/courses", status_code=303)
    path = resolve_course_file_path(course.get("file_path"), file_name=course.get("file_name"), file_hash=course.get("file_hash"), user_id=student_id)
    if not path or not Path(path).exists():
        return _render(request, "error.html", user, status_code=404, title="PDF introuvable", detail="Le fichier source n'est plus disponible.")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=course.get("file_name") or f"cours_{course_id}.pdf",
        content_disposition_type="attachment" if download else "inline",
    )


def _run_prep(course_id: int, user_id: Optional[int], job_id: Optional[int] = None) -> None:
    key = (course_id, user_id)
    if job_id:
        update_background_job(job_id, "running")
    try:
        prep_result = prepare_course_core(course_id, user_id)
        if prep_result.get("errors"):
            message = " ".join(str(x) for x in prep_result["errors"])[:500]
            TASK_ERRORS[f"prep:{course_id}"] = message
            if job_id:
                update_background_job(job_id, "error", message)
        elif job_id:
            update_background_job(job_id, "done", "Fiche, carte mentale et quiz prêts.")
    except Exception as e:
        TASK_ERRORS[f"prep:{course_id}"] = str(e)
        if job_id:
            update_background_job(job_id, "error", str(e))
    finally:
        PREPARING.discard(key)


@app.post("/courses/{course_id}/refresh")
def refresh_course(course_id: int, request: Request, background: BackgroundTasks):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    if not get_openrouter_api_key():
        return _flash_redirect(f"/courses/{course_id}", error="Le service IA n'est pas configuré.")
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return RedirectResponse("/courses", status_code=303)
    owner_id = course.get("user_id")
    key = (course_id, owner_id)
    if key not in PREPARING:
        job_id = _new_job(user["id"], course_id, "prep", f"Préparation du cours « {course.get('title', 'Cours')} »", f"/courses/{course_id}")
        PREPARING.add(key)
        PREP_ATTEMPTED.add(key)
        background.add_task(_run_prep, course_id, owner_id, job_id)
    return _flash_redirect(f"/courses/{course_id}?tab=learn", message="Préparation relancée.")


@app.post("/courses/{course_id}/quiz/submit")
async def submit_quiz(request: Request, course_id: int):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    form = await await_form(request)
    quiz = get_latest_quiz(course_id, user_id=user["id"])
    if not quiz:
        return _flash_redirect(f"/courses/{course_id}?tab=practice", error="Aucun quiz disponible.")
    selected_level = str(form.get("level", "")).lower()
    if selected_level not in {"facile", "moyen", "difficile"}:
        return _flash_redirect(f"/courses/{course_id}?tab=practice", error="Choisissez un niveau de difficulté.")
    questions = [
        q for q in quiz.get("questions") or []
        if (normalize_quiz_difficulty(q.get("difficulty")) or "moyen") == selected_level
    ]
    if not questions:
        return _flash_redirect(f"/courses/{course_id}?tab=practice", error="Aucune question pour ce niveau.")
    score = 0
    answers: Dict[str, Any] = {"_difficulty": selected_level}
    for idx, q in enumerate(questions):
        selected = form.get(f"q_{idx}")
        answers[str(idx)] = selected
        try:
            if selected is not None and int(selected) == int(q.get("answer_index", -1)):
                score += 1
        except (TypeError, ValueError):
            pass
    save_quiz_attempt(
        course_id,
        quiz["id"],
        score,
        len(questions),
        answers,
        user_id=user["id"],
        allow_duplicate=True,
    )
    return _flash_redirect(
        f"/courses/{course_id}?tab=practice&level={selected_level}",
        message=f"Résultat niveau {selected_level} : {score}/{len(questions)}.",
    )


async def await_form(request: Request) -> Dict[str, str]:
    data = await request.form()
    return {k: str(v) for k, v in data.items()}


@app.post("/courses/{course_id}/tutor")
async def tutor_message(request: Request, course_id: int):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    form = await request.form()
    question = str(form.get("message", "")).strip()
    if not question:
        return _flash_redirect(f"/courses/{course_id}?tab=tutor", error="Écrivez une question.")
    if not get_openrouter_api_key():
        return _flash_redirect(f"/courses/{course_id}?tab=tutor", error="Le service IA n'est pas configuré.")
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return RedirectResponse("/courses", status_code=303)
    add_chat_message(course_id, "user", question, user_id=user["id"])
    history = [{"role": m["role"], "content": m["content"]} for m in get_chat_history(course_id, limit=12, user_id=user["id"])]
    try:
        answer = socratic_tutor_response(
            messages=history,
            course_context=course.get("summary_markdown") or course.get("raw_text") or "",
            subject=course.get("subject") or "Général",
            language=course.get("language") or "fr",
            user_id=user["id"],
            age=user.get("age"),
        )
        add_chat_message(course_id, "assistant", answer, user_id=user["id"])
        return _flash_redirect(f"/courses/{course_id}?tab=tutor")
    except Exception as e:
        return _flash_redirect(f"/courses/{course_id}?tab=tutor", error=f"Sanad n'a pas pu répondre : {e}")


@app.post("/courses/{course_id}/tutor/audio")
async def tutor_audio(request: Request, course_id: int, audio: UploadFile = File(...)):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return JSONResponse({"error": "Cours introuvable."}, status_code=404)
    data = await audio.read()
    if len(data) < 100:
        return JSONResponse({"error": "Enregistrement trop court."}, status_code=400)
    try:
        transcript = transcribe_audio_with_ai(
            data,
            mime_type=audio.content_type or "audio/webm",
            language=course.get("language") or "fr",
            user_id=user["id"],
        )
    except Exception as e:
        return JSONResponse({"error": "Transcription indisponible côté serveur."}, status_code=503)
    return JSONResponse({"transcript": (transcript or "").strip()})


@app.get("/courses/{course_id}/pdf")
def course_pdf(request: Request, course_id: int, download: int = 0):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return RedirectResponse("/courses", status_code=303)
    path = resolve_course_file_path(course.get("file_path"), file_name=course.get("file_name"), file_hash=course.get("file_hash"), user_id=course.get("user_id"))
    if not path or not Path(path).exists():
        return _render(request, "error.html", user, status_code=404, title="PDF introuvable", detail="Le fichier source n'est plus disponible.")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=course.get("file_name") or f"cours_{course_id}.pdf",
        content_disposition_type="attachment" if download else "inline",
    )


@app.post("/courses/{course_id}/create/{kind}")
def create_asset(request: Request, course_id: int, kind: str, background: BackgroundTasks):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return RedirectResponse("/courses", status_code=303)
    if kind not in {"guide", "story", "simulation"}:
        return RedirectResponse(f"/courses/{course_id}?tab=create", status_code=303)
    if kind != "simulation" and not get_openrouter_api_key():
        return _flash_redirect(f"/courses/{course_id}?tab=create", error="Le service IA n'est pas configuré.")
    labels = {"guide": "Guide visuel", "story": "Album illustré", "simulation": "Simulation"}
    job_id = _new_job(user["id"], course_id, kind, f"{labels.get(kind, 'Support')} · « {course.get('title', 'Cours')} »", f"/courses/{course_id}?tab=create")
    background.add_task(_run_create, kind, course, user["id"], job_id)
    return _flash_redirect(f"/courses/{course_id}?tab=create", message="Création lancée en arrière-plan. Vous serez averti dès que c'est prêt.")


def _run_create(kind: str, course: Dict[str, Any], user_id: int, job_id: Optional[int] = None) -> None:
    if job_id:
        update_background_job(job_id, "running")
    try:
        text = f"{course.get('title', '')}\n\n{course.get('summary_markdown', '')}\n\n{course.get('raw_text', '')}".strip()
        if kind == "guide":
            generate_complete_explanatory_guide(
                course_id=course["id"],
                course_text=text,
                subject=course.get("subject") or "Général",
                course_title=course.get("title") or "Cours",
                language=course.get("language") or "fr",
                user_id=user_id,
            )
        elif kind == "story":
            generate_complete_story_and_pdf(
                course_id=course["id"],
                course_text=text,
                subject=course.get("subject") or "Général",
                course_title=course.get("title") or "Cours",
                language=course.get("language") or "fr",
                user_id=user_id,
            )
        else:
            simulation_html = generate_ai_simulation_html(
                course,
                get_course_mindmap(course["id"]) or course.get("mindmap_code") or "",
                course.get("summary_markdown") or "",
                get_latest_quiz(course["id"], user_id=user_id),
                user_id=user_id,
            )
            if not simulation_html or len(simulation_html) < 200:
                raise RuntimeError("La simulation générée est incomplète.")
            save_course_animation(course["id"], simulation_html)
        if job_id:
            labels = {"guide": "Guide visuel", "story": "Album illustré", "simulation": "Simulation"}
            update_background_job(job_id, "done", f"{labels.get(kind, 'Support')} prêt.")
    except Exception as e:
        TASK_ERRORS[f"{kind}:{course['id']}"] = str(e)
        if job_id:
            update_background_job(job_id, "error", str(e))


@app.get("/courses/{course_id}/simulation", response_class=HTMLResponse)
def course_simulation(request: Request, course_id: int):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    course = get_course_by_id(course_id, user_id=user["id"])
    if not course:
        return RedirectResponse("/courses", status_code=303)
    html = get_course_animation(course_id) or ""
    return HTMLResponse(html, headers={"Cache-Control": "no-store, max-age=0"})


@app.get("/api/notifications")
def api_notifications(request: Request):
    user = _current_user(request)
    if not user:
        return JSONResponse({"jobs": []}, status_code=401)
    return JSONResponse({"jobs": get_unnotified_jobs(user["id"])})


@app.post("/api/notifications/ack")
async def api_notifications_ack(request: Request):
    user = _current_user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    try:
        payload = await request.json()
        ids = [int(x) for x in payload.get("ids", [])][:20]
    except Exception:
        ids = []
    acknowledge_jobs(user["id"], ids)
    return JSONResponse({"ok": True})


def _tts_response(course_id: int, learner_id: int, message_index: int):
    course = get_course_by_id(course_id, user_id=learner_id)
    if not course:
        return Response(status_code=404)
    history = get_chat_history(course_id, limit=30, user_id=learner_id)
    if message_index < 0 or message_index >= len(history):
        return Response(status_code=404)
    message = history[message_index]
    if message.get("role") != "assistant":
        return Response(status_code=404)
    data_uri = get_server_tts_audio_base64(message.get("content") or "", language=course.get("language") or "fr")
    if not data_uri or "," not in data_uri:
        return Response(status_code=503)
    try:
        audio = base64.b64decode(data_uri.split(",", 1)[1])
    except Exception:
        return Response(status_code=503)
    return Response(content=audio, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/courses/{course_id}/tts/{message_index}")
def course_tts(request: Request, course_id: int, message_index: int):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    return _tts_response(course_id, user["id"], message_index)


@app.get("/admin/student/{student_id}/courses/{course_id}/tts/{message_index}")
def admin_course_tts(request: Request, student_id: int, course_id: int, message_index: int):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    return _tts_response(course_id, student_id, message_index)


@app.get("/progress", response_class=HTMLResponse)
def progress_page(request: Request):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    stats = get_quiz_stats(user_id=user["id"])
    overview = get_student_study_overview(user["id"])
    trophies = get_student_trophies_by_course(user["id"])
    return _render(request, "progress.html", user, stats=stats, overview=overview, trophies=trophies, page="progress")


@app.get("/trophies", response_class=HTMLResponse)
def trophies_page(request: Request):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    trophies = get_student_trophies_by_course(user["id"])
    return _render(request, "trophies.html", user, trophies=trophies, page="trophies")


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    return _render(
        request,
        "settings.html",
        user,
        page="settings",
        model=get_openrouter_model(),
        levels=MOROCCAN_SCHOOL_LEVELS,
        avatar_choices=AVATAR_CHOICES,
        user_avatar=_avatar_value(user),
    )


@app.post("/settings")
async def settings_save(request: Request):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    form = await request.form()
    errors = []
    avatar_value = str(form.get("avatar", "")).strip()
    if avatar_value and avatar_value not in AVATAR_CHOICES:
        errors.append("Avatar invalide.")
    try:
        age_value = int(form.get("age", 14) or 14)
    except (TypeError, ValueError):
        age_value = 14
    for fn, value, label in (
        (update_user_name, str(form.get("name", "")), "nom"),
        (update_user_age, age_value, "âge"),
        (update_user_level, str(form.get("level", "")), "niveau"),
    ):
        try:
            ok, message = fn(user["id"], value)
            if not ok:
                errors.append(message)
        except Exception as e:
            errors.append(f"{label} : {e}")
    if errors:
        return _flash_redirect("/settings", error=" ".join(errors))
    if avatar_value:
        try:
            set_user_setting(user["id"], "AVATAR_EMOJI", avatar_value)
        except Exception:
            pass
    return _flash_redirect("/settings", message="Profil mis à jour.")


@app.get("/upload", response_class=HTMLResponse)
def upload_page(request: Request):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    target_users = list_users(role="student") if user.get("role") == "admin" else []
    return _render(request, "upload.html", user, target_users=target_users, page="upload")


@app.post("/upload")
async def upload_course(request: Request, background: BackgroundTasks, files: List[UploadFile] = File(...), target_id: str = Form("")):
    user, redirect = _gate(request)
    if redirect:
        return redirect
    if user.get("role") == "admin" and target_id:
        target_user_id = int(target_id)
    elif user.get("role") == "admin":
        target_user_id = None
    else:
        target_user_id = user["id"]
    added: List[int] = []
    duplicates = 0
    for file in files:
        content = await file.read()
        if not content:
            continue
        result = ingest_pdf_bytes(content, file.filename or "cours.pdf", user_id=target_user_id)
        if result.get("status") == "success":
            added.append(result["course_id"])
        else:
            duplicates += 1
    if added and get_openrouter_api_key():
        notify_user_id = target_user_id if target_user_id is not None else user["id"]
        for cid in added:
            job_url = f"/courses/{cid}"
            job_id = _new_job(notify_user_id, cid, "prep", "Préparation de votre nouveau cours", job_url)
            PREPARING.add((cid, target_user_id))
            PREP_ATTEMPTED.add((cid, target_user_id))
            background.add_task(_run_prep, cid, target_user_id, job_id)
    if added:
        return _flash_redirect(f"/courses/{added[0]}?tab=learn", message="Cours ajouté. Préparation automatique lancée." if get_openrouter_api_key() else "Cours ajouté.")
    return _flash_redirect("/upload", error=f"Aucun nouveau cours ({duplicates} doublon(s)).")


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

@app.get("/admin", response_class=HTMLResponse)
def admin_page(request: Request):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    users = list_users()
    kpis = get_global_admin_kpis()
    return _render(request, "admin.html", user, users=users, kpis=kpis, page="admin")


@app.post("/admin/users/{target_id}/{action}")
def admin_user_action(request: Request, target_id: int, action: str):
    user, redirect = _gate(request, admin_required=True)
    if redirect:
        return redirect
    if action == "approve":
        ok, message = set_user_approved_status(target_id, True, requesting_admin_id=user["id"])
    elif action == "block":
        ok, message = set_user_blocked_status(target_id, True, requesting_admin_id=user["id"])
    elif action == "unblock":
        ok, message = set_user_blocked_status(target_id, False, requesting_admin_id=user["id"])
    elif action == "delete":
        ok, message = delete_user_account(target_id, requesting_admin_id=user["id"])
    else:
        ok, message = False, "Action inconnue."
    return _flash_redirect("/admin", message=message if ok else "", error="" if ok else message)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

@app.exception_handler(404)
def not_found(request: Request, exc):
    return _render(request, "error.html", _current_user(request), status_code=404, title="Page introuvable", detail="La page demandée n'existe pas.")
