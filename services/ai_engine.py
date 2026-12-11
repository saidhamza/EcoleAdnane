"""
Moteur IA pour Ecole Adnane.
Couche d'abstraction unifiée supportant Google Gemini (priorité Free Tier) et OpenAI.
Garantit la stricte parité linguistique (Arabe / Français) et la pédagogie socratique pour 3AC.
"""

import base64
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from models.database import (
    get_course_animation,
    get_pedagogical_cycle,
    get_setting,
    get_user_by_id,
    is_generic_concept,
    save_course_animation,
    set_setting,
)
from services.config_manager import (
    get_gemini_api_key,
    get_openai_api_key,
    get_openrouter_api_key,
    get_openrouter_model,
)
from services.secret_store import redact_secrets

logger = logging.getLogger(__name__)


def resolve_student_age(user_id: Optional[int] = None, age: Optional[int] = None) -> int:
    """Résout l'âge de l'élève à partir de l'argument explicite ou du profil en base (défaut : 14)."""
    if age is not None:
        try:
            return max(5, min(100, int(age)))
        except (ValueError, TypeError):
            pass
    if user_id is not None:
        try:
            u = get_user_by_id(user_id)
            if u and u.get("age"):
                return max(5, min(100, int(u["age"])))
        except Exception:
            pass
    return 14


def resolve_student_level(
    user_id: Optional[int] = None,
    level: Optional[str] = None,
    default: Optional[str] = "3AC",
) -> Optional[str]:
    """Résout le niveau scolaire de l'élève à partir de l'argument explicite, du profil en base ou d'un fallback."""
    if level and isinstance(level, str) and level.strip():
        return level.strip()
    if user_id is not None:
        try:
            u = get_user_by_id(user_id)
            if u:
                if u.get("level"):
                    return str(u["level"]).strip()
                if u.get("age"):
                    return get_pedagogical_cycle(u["age"]).get("level", default)
        except Exception:
            pass
    return default


# ---------------------------------------------------------------------------
# Appel LLM unifié (Gemini en priorité, OpenAI en fallback)
# ---------------------------------------------------------------------------

def call_llm(
    prompt: str,
    system_instruction: Optional[str] = None,
    json_mode: bool = False,
    temperature: float = 0.4,
    user_id: Optional[int] = None,
    api_key: Optional[str] = None,
    max_tokens: Optional[int] = None,
) -> str:
    """
    Exécute un appel au LLM avec la clé OpenRouter unique définie côté serveur.
    Repli éventuel vers les clés Gemini/OpenAI serveur si elles sont configurées.
    Aucune clé personnelle n'est lue depuis la base ni depuis le navigateur.
    """
    openrouter_key = get_openrouter_api_key()
    gemini_key = get_gemini_api_key()
    openai_key = get_openai_api_key()

    if not gemini_key and not openai_key and not openrouter_key:
        raise ValueError(
            "Le service IA n'est pas configuré côté serveur. Demandez à l'administrateur de définir OPENROUTER_API_KEY."
        )

    # 1. Priorité OpenRouter (clé serveur unique)
    if openrouter_key:
        try:
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})
            return call_openrouter_chat_completion(
                messages=messages,
                api_key=openrouter_key,
                temperature=temperature,
                json_mode=json_mode,
                max_tokens=max_tokens or 4000,
            )
        except Exception as e_or:
            logger.warning(f"Erreur appel OpenRouter dans call_llm : {redact_secrets(e_or)}")
            if not gemini_key and not openai_key:
                raise RuntimeError(f"Erreur avec OpenRouter : {redact_secrets(e_or)}")

    # 2. Repli Google Gemini côté serveur (facultatif)
    if gemini_key:
        active_model = get_setting("GEMINI_ACTIVE_MODEL") or "gemini-3.5-flash"
        candidates = [
            active_model,
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
            "gemini-3.8-flash",
            "gemini-flash-latest",
        ]
        # Filtrer None et dédupliquer
        candidates = [m for m in candidates if m]
        seen = set()
        unique_candidates = [m for m in candidates if not (m in seen or seen.add(m))]

        # Tentative avec le SDK moderne google-genai
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=gemini_key,
                http_options=types.HttpOptions(timeout=30000),
            )
            config_kwargs = dict(
                temperature=temperature,
                system_instruction=system_instruction,
                response_mime_type="application/json" if json_mode else "text/plain",
            )
            if max_tokens:
                config_kwargs["max_output_tokens"] = max_tokens
            config = types.GenerateContentConfig(**config_kwargs)

            for model_name in unique_candidates:
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=config,
                    )
                    if response.text:
                        set_setting("GEMINI_ACTIVE_MODEL", model_name)
                        return response.text.strip()
                except Exception as e_m:
                    logger.warning(f"Modèle {model_name} non disponible ({e_m}), essai du suivant...")
                    continue
        except Exception as e_genai:
            logger.warning(f"Erreur client google-genai ({redact_secrets(e_genai)})")
            if not openai_key:
                raise RuntimeError(f"Erreur avec Google Gemini : {redact_secrets(e_genai)}")

    # 3. Fallback OpenAI (serveur)
    if openai_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=openai_key)
            messages = []
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})

            kwargs: Dict[str, Any] = {
                "model": "gpt-4o-mini",
                "messages": messages,
                "temperature": temperature,
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if max_tokens:
                kwargs["max_tokens"] = max_tokens

            resp = client.chat.completions.create(**kwargs)
            content = resp.choices[0].message.content
            if content:
                return content.strip()
        except Exception as e_openai:
            raise RuntimeError(f"Erreur avec OpenAI : {str(e_openai)}")

    raise RuntimeError("Impossible de générer une réponse de l'IA.")


def call_openrouter_chat_completion(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    temperature: float = 0.4,
    max_tokens: int = 4000,
    json_mode: bool = False,
) -> str:
    """
    Exécute un appel direct vers OpenRouter via urllib.request (standard library).
    Garantit 0 dépendance externe tout en accédant aux modèles de pointe (Llama 3.3, Claude, GPT-4o, etc.).
    """
    import json
    import urllib.error
    import urllib.request

    key = api_key or get_openrouter_api_key()
    if not key:
        raise ValueError("Clé API OpenRouter non configurée.")

    target_model = model or get_openrouter_model()
    payload: Dict[str, Any] = {
        "model": target_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://ecole.code-xpert.net",
        "X-Title": "Ecole Adnane",
        "User-Agent": "EcoleAdnane/1.0",
    }

    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if "choices" in data and len(data["choices"]) > 0:
                content = data["choices"][0].get("message", {}).get("content", "")
                if content:
                    return content.strip()
            raise RuntimeError("Réponse OpenRouter vide ou inattendue.")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        logger.error(f"Erreur HTTP OpenRouter {e.code}: {redact_secrets(err_body)}")
        # Un modèle retiré du catalogue ne doit pas bloquer toute l'application.
        if e.code == 404 and "no longer available" in err_body.lower() and target_model != "deepseek/deepseek-v4-flash":
            logger.warning("Modèle %s retiré d'OpenRouter, nouvel essai avec deepseek/deepseek-v4-flash.", target_model)
            return call_openrouter_chat_completion(
                messages=messages,
                model="deepseek/deepseek-v4-flash",
                api_key=key,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
            )
        raise RuntimeError(f"Erreur OpenRouter ({e.code}): {redact_secrets(err_body)}")
    except Exception as e:
        logger.error(f"Erreur OpenRouter: {redact_secrets(e)}")
        raise RuntimeError(f"Échec appel OpenRouter: {redact_secrets(e)}")


def clean_json_output(raw_text: str) -> str:
    """Extrait la charge utile JSON même si le modèle a inclus des blocs markdown ```json."""
    text = raw_text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        return match.group(1).strip()
    return text


# ---------------------------------------------------------------------------
# Utilitaires de Vocalisation & Harakat (Tashkeel)
# ---------------------------------------------------------------------------

TASHKEEL_CHARS = set("\u064B\u064C\u064D\u064E\u064F\u0650\u0651\u0652\u0670")
ARABIC_LETTERS_REGEX = re.compile(r"[\u0621-\u064A]")


def get_arabic_tashkeel_ratio(text: str) -> float:
    """
    Calcule le ratio de diacritiques (Harakat) par rapport aux lettres arabes.
    Un texte arabe pleinement vocalisé présente généralement un ratio >= 0.50.
    """
    if not text:
        return 0.0
    letters = len(ARABIC_LETTERS_REGEX.findall(text))
    if letters == 0:
        return 0.0
    harakat = sum(1 for c in text if c in TASHKEEL_CHARS)
    return harakat / letters


def diacritize_arabic_text(text: str, user_id: Optional[int] = None) -> str:
    """
    Vocalise intégralement un texte arabe en y ajoutant les Harakat complètes
    (Fatha, Damma, Kasra, Sukun, Shadda, Tanwin) tout en préservant scrupuleusement
    le balisage Markdown, les formules LaTeX, les URLs, les puces et les retours à la ligne.
    """
    if not text or not text.strip():
        return text

    from services.voice_manager import detect_arabic_content
    if not detect_arabic_content(text):
        return text

    # Si déjà bien vocalisé (ratio >= 0.45), pas besoin de ré-interroger l'IA
    if get_arabic_tashkeel_ratio(text) >= 0.55:
        return text

    sys_prompt = (
        "أنت مدقق لغوي خبير متخصص في ضبط وتشكيل النصوص المدرسية والتعليمية باللغة العربية.\n"
        "مهمتك: ضبط وتشكيل النص المعطى تشكيلاً تاماً وكاملاً بالحركات (الْفَتْحَة، الضَّمَّة، الْكَسْرَة، السُّكُون، الشَّدَّة، التَّنْوِين) على كافة الكلمات دون أي استثناء.\n"
        "قواعد صارمة وإلزامية:\n"
        "1. حافظ بدقة تامة وبلا أي تعديل على بنية وتنسيق Markdown (العناوين #، القوائم النقطية -، التنسيق الغامق **...**، الأيقونات التعبيرية، والأرقام والصيغ).\n"
        "2. لا تغير أو تحذف أي كلمة من النص الأصلي.\n"
        "3. لا تضف أي مقدمة أو خاتمة أو نص جانبي، أخرج فقط النص المطلوب بعد تشكيله كاملاً."
    )
    user_prompt = f"""قم بضبط وتشكيل النص التالي تشكيلاً تاماً وكاملاً بالحركات:
---
{text}
---
النص المشكول كاملاً بالحركات التامة:"""

    try:
        res = call_llm(user_prompt, system_instruction=sys_prompt, temperature=0.1, user_id=user_id)
        if res and len(res.strip()) >= len(text.strip()) * 0.7:
            cleaned = re.sub(r"^```(?:markdown)?\s*\n", "", res.strip(), flags=re.IGNORECASE)
            cleaned = re.sub(r"\n```$", "", cleaned.strip())
            # Vérifier que le résultat est effectivement plus vocalisé
            if get_arabic_tashkeel_ratio(cleaned) > get_arabic_tashkeel_ratio(text):
                return cleaned
    except Exception as e:
        logger.warning(f"Échec de la vocalisation automatique du texte arabe : {e}")

    return text


# ---------------------------------------------------------------------------
# 1. Classification & Extraction de Métadonnées (Bilingue)
# ---------------------------------------------------------------------------

def classify_and_extract_metadata(
    raw_text: str,
    detected_lang: str,
    fallback_title: str,
    fallback_subject: str,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Affine le titre du cours, la matière 3AC exacte, les notions clés et le niveau estimé.
    Respecte scrupuleusement la langue d'origine.
    """
    excerpt = raw_text[:3500]
    student_level = resolve_student_level(user_id=user_id)
    default_level = student_level or "Collège"

    if detected_lang == "ar":
        sys_prompt = (
            "أنت خبير تربوي مغربي متخصص في المناهج الدراسية المغربية.\n"
            "مهمتك تحليل النص المستخرج من وثيقة دراسية وتحديد المادة الدقيقة، عنوان الدرس، والمفاهيم الأساسية، والمستوى الدراسي المقدر.\n"
            "المواد الممكنة في الشعبة العامة/العربية: 'التربية الإسلامية'، 'الاجتماعيات'، 'اللغة العربية'.\n"
            "اكتب مخرجاتك بدقة متناهية وباللغة العربية الفصحى فقط وبصيغة JSON مع ضبط عنوان الدرس والمفاهيم بالحركات والتشكيل التام لتسهيل النطق والقراءة."
        )
        user_prompt = f"""
حلل النص التالي المستخرج من وثيقة دراسية:
---
{excerpt}
---
أرجع كائن JSON فقط بالبنية التالية مع ضبط العنوان والمفاهيم بالحركات والتشكيل التام:
{{
  "title": "عُنْوَانُ الدَّرْسِ الدَّقِيقُ المَشْكُولُ بِالحَرَكَاتِ التَّامَّةِ",
  "subject": "التربية الإسلامية أو الاجتماعيات أو اللغة العربية",
  "key_concepts": ["مَفْهُومٌ 1 مَشْكُولٌ", "مَفْهُومٌ 2 مَشْكُولٌ", "مَفْهُومٌ 3 مَشْكُولٌ", "مَفْهُومٌ 4 مَشْكُولٌ"],
  "estimated_level": "{default_level}"
}}
"""
    elif detected_lang == "en":
        sys_prompt = (
            "You are a Moroccan pedagogical expert specializing in official Moroccan curricula.\n"
            "Your task is to analyze text from an English lesson and determine the exact lesson title, subject ('Anglais'), key vocabulary/grammar concepts, and estimated grade level.\n"
            "Output strictly valid JSON with all fields in English."
        )
        user_prompt = f"""
Analyze the following text extracted from an English course:
---
{excerpt}
---
Return ONLY a valid JSON object with this exact structure:
{{
  "title": "Clear and precise title of the English lesson",
  "subject": "Anglais",
  "key_concepts": ["concept 1", "concept 2", "concept 3", "concept 4"],
  "estimated_level": "{default_level}"
}}
"""
    else:
        sys_prompt = (
            "Tu es un expert pédagogique marocain spécialisé dans les programmes scolaires officiels au Maroc.\n"
            "Ta mission est d'analyser le texte extrait d'un cours pour déterminer la matière exacte, le titre précis, les concepts clés et le niveau scolaire estimé.\n"
            "Matières possibles (Biof/Français) : 'Mathématiques', 'Physique-Chimie', 'SVT', 'Français', 'Anglais'.\n"
            "Fournis impérativement ta réponse au format JSON strict et uniquement en français."
        )
        user_prompt = f"""
Analyse l'extrait suivant d'un cours scolaire :
---
{excerpt}
---
Renvoie uniquement un objet JSON respectant exactement cette structure :
{{
  "title": "Titre clair et précis du cours",
  "subject": "Mathématiques ou Physique-Chimie ou SVT ou Français ou Anglais",
  "key_concepts": ["concept 1", "concept 2", "concept 3", "concept 4"],
  "estimated_level": "{default_level}"
}}
"""

    try:
        raw_res = call_llm(user_prompt, system_instruction=sys_prompt, json_mode=True, temperature=0.2, user_id=user_id)
        cleaned = clean_json_output(raw_res)
        data = json.loads(cleaned)
        return {
            "title": data.get("title") or fallback_title,
            "subject": data.get("subject") or fallback_subject,
            "key_concepts": [c.strip() for c in (data.get("key_concepts") or []) if c and isinstance(c, str) and not is_generic_concept(c)],
            "estimated_level": data.get("estimated_level") or default_level,
        }
    except Exception as e:
        logger.warning(f"Erreur classification IA ({e}), utilisation des valeurs par défaut")
        return {
            "title": fallback_title,
            "subject": fallback_subject,
            "key_concepts": [],
            "estimated_level": default_level,
        }


# ---------------------------------------------------------------------------
# 2. Génération de Fiche Express (Bilinguisme strict)
# ---------------------------------------------------------------------------

def generate_revision_sheet(
    raw_text: str,
    subject: str,
    language: str,
    user_id: Optional[int] = None,
    age: Optional[int] = None,
) -> str:
    """
    Génère une 'Fiche Express' adaptée à l'âge de l'élève (Primaire, Collège, Lycée, Supérieur/Adulte).
    Structure adaptée au niveau cognitif et scolaire.
    """
    excerpt = raw_text[:5000]
    student_age = resolve_student_age(user_id=user_id, age=age)
    student_level = resolve_student_level(user_id=user_id)
    cycle = get_pedagogical_cycle(student_age, level=student_level)
    stage = cycle["stage"]

    if language == "ar":
        tashkeel_mandate = (
            "قَاعِدَةٌ بَيْدَاغُوجِيَّةٌ صَارِمَةٌ وَإِلْزَامِيَّةٌ قَطْعِيّاً لِلقِرَاءَةِ وَالنُّطْقِ الصَّوْتِيِّ: "
            "يَجِبُ أَنْ يَكُونَ كَامِلُ النَّصِّ المُوَلَّدِ بِاللُّغَةِ العَرَبِيَّةِ مَشْكُولاً وَمَضْبُوطاً ضَبْطاً تَامّاً وَشَامِلاً بِالحَرَكَاتِ "
            "(الْفَتْحَة، الضَّمَّة، الْكَسْرَة، السُّكُون، الشَّدَّة، التَّنْوِين) عَلَى جَمِيعِ الكَلِمَاتِ وَالجُمَلِ بِلَا اسْتِثْنَاءٍ. "
            "يُمْنَعُ مَنْعاً بَاتّاً تَرْكُ أَيِّ كَلِمَةٍ دُونَ تَشْكِيلٍ تَامٍّ."
        )
        if stage == "primary":
            sys_prompt = (
                f"أنت معلم متميز ومحبوب جداً من تلاميذ المرحلة الابتدائية (عمر التلميذ: {student_age} سنوات).\n"
                "أسلوبك لطيف للغاية، واضح، مشجع، مبسط وخالٍ تماماً من التعقيدات الأكاديمية.\n"
                f"{tashkeel_mandate}"
            )
            user_prompt = f"""
قم بإعداد "بطاقة مراجعة مبسطة وممتعة" (Fiche Express) مشكولة بالحركات التامة والشاملة لكافة الكلمات تناسب تلميذاً عمره {student_age} سنوات لدرس من مادة: {subject}.
محتوى الدرس:
---
{excerpt}
---

قم بتنسيق البطاقة بتنسيق Markdown الجميل مستخدماً العناوين والأيقونات التالية حصراً مع ضبط وتشكيل كل كلمة بالحركات التامة:

## 🎯 الكلمات والمفاهيم المهمة (التي يجب أن أعرفها)
(قدم 3 إلى 4 مفاهيم بأسلوب مبسط جداً وأمثلة ممتعة تناسب طفلاً عمره {student_age} سنوات مضبوطة بالشكل التام بالحركات)

## 📌 القواعد الذهبية البسيطة
(أهم نقطتين أو 3 نقاط بأسلوب ممتع ومباشر لتسهيل التذكر مع التشكيل التام بالحركات)

## ⚠️ انتبه يا بطل ولا تقع في هذا الخطأ
(خطأ شائع يقع فيه الأطفال يتم توضيحه بلطف وتشجيع مع التشكيل التام)

## 💡 سر التفوق والنجاح
(نصيحة جميلة وتشجيع حار للطفل للتألق في القسم مع التشكيل التام بالحركات)
"""
        elif stage == "high":
            sys_prompt = (
                f"أنت أستاذ خبير ومتميز في المرحلة الثانوية التأهيلية لمواكبة تلميذ في سلك البكالوريا (عمره {student_age} سنة).\n"
                "أسلوبك دقيق، أكاديمي، منهجي، يركز على الرقي المعرفي والاستعداد للامتحانات الإشهادية (الجهوي والوطني).\n"
                f"{tashkeel_mandate}"
            )
            user_prompt = f"""
قم بإعداد "بطاقة مراجعة مركزة" (Fiche Express) مضبوطة بالحركات التامة لكافة الكلمات لسلك البكالوريا (تلميذ عمره {student_age} سنة) لدرس من مادة: {subject}.
محتوى الدرس:
---
{excerpt}
---

قم بتنسيق البطاقة بتنسيق Markdown الجميل مستخدماً العناوين والأيقونات التالية حصراً مع التشكيل التام والشامل لكافة الكلمات:

## 🎯 المفاهيم والمصطلحات المركزية والمحددات النظرية
(3 إلى 5 تعريفات ومفاهيم دقيقة بمصطلحات المادة والمقرر التأهيلي مشكولة بالحركات التامة)

## 📌 القواعد والبرهنات والمنهجيات الأساسية
(الصيغ الرياضية والعلمية أو الخطوات المنهجية المعتمدة في إطار الامتحان الوطني/الجهوي مشكولة بالحركات)

## ⚠️ فخاخ ومزالق الامتحانات الإشهادية (البكالوريا)
(2 إلى 3 فخاخ نموذجية في أسئلة الامتحان وطرق تفاديها بالبرهان والدقة مع التشكيل التام)

## 💡 توجيهات منهجية لضمان الامتياز في التحرير
(نصيحة لتحرير إجابة نموذجية تستوفي عناصر سلم التنقيط والتميز مع التشكيل التام بالحركات)
"""
        elif stage == "higher":
            sys_prompt = (
                f"أنت موجه أكاديمي وأستاذ جامعي يواكب متعلماً راشداً أو طالباً في التعليم العالي (عمره {student_age} سنة).\n"
                "أسلوبك رفيع، تحليلي، نقدي، يركز على الأسس النظرية والتطبيقات العملية والمهنية.\n"
                f"{tashkeel_mandate}"
            )
            user_prompt = f"""
قم بإعداد "بطاقة مراجعة وتلخيص تحليلي" (Fiche Express) مشكولة بالحركات التامة لكافة الكلمات لمتعلم في التعليم العالي/المستوى المتقدم (عمره {student_age} سنة) لموضوع: {subject}.
محتوى المادة:
---
{excerpt}
---

قم بتنسيق البطاقة بتنسيق Markdown مستخدماً العناوين التالية حصراً مع التشكيل التام بالحركات:

## 🎯 المفاهيم المحورية والأسس النظرية
(3 إلى 5 مفاهيم مركزية محددة بدقة فلسفية وعلمية مشكولة بالحركات التامة)

## 📌 النماذج والقواعد التحليلية والتطبيقية
(المناهج، الصيغ أو الأطر التحليلية ذات الصلة مشكولة بالحركات التامة)

## ⚠️ الأخطاء التحليلية والمنهجية الشائعة
(الانزلاقات المنهجية التي يجب الحذر منها في هذا التخصص مشكولة بالحركات)

## 💡 رؤية نقدية وتوجيهات للتعمق والامتياز
(توجيهات لتعميق الفهم وربطه بالسياقات المهنية أو الأكاديمية مشكولة بالحركات التامة)
"""
        else:  # middle (défaut 11-14 ans)
            sys_prompt = (
                f"أنت أستاذ مغربي متميز ومحبوب من تلاميذ المرحلة الإعدادية (عمر التلميذ: {student_age} سنة).\n"
                "أسلوبك واضح، محفز، دقيق وخالٍ من التعقيد الأكاديمي.\n"
                "أنت تكتب بطاقة مراجعة مركزة للامتحان الموحد (المحلي أو الجهوي).\n"
                f"{tashkeel_mandate}"
            )
            user_prompt = f"""
قم بإعداد "بطاقة مراجعة سريعة" (Fiche Express) مشكولة ومضبوطة بالشكل التام بالحركات (الفتحة، الضمة، الكسرة، السكون، الشدة، التنوين) على كافة الكلمات لدرس من مادة: {subject}.
محتوى الدرس:
---
{excerpt}
---

قم بتنسيق البطاقة بتنسيق Markdown الجميل مستخدماً العناوين والأيقونات التالية حصراً، مع تشكيل وضبط كل كلمة بالحركات التامة الشاملة:

## 🎯 المفاهيم والتعاريف الأساسية (التي تتكرر في الامتحان)
(قدم 3 إلى 5 تعاريف أو مفاهيم لا بد منها بأسلوب مبسط ومباشر يفهمه تلميذ عمره {student_age} سنة مشكولة ومضبوطة بالحركات التامة على كافة الحروف)

## 📌 القواعد الذهبية / التواريخ والعناصر المفتاحية
(قدم الصيغ أو الخطوات المنهجية أو التواريخ الأساسية حسب المادة بنقاط واضحة مشكولة بالحركات التامة)

## ⚠️ فخاخ الامتحان الموحد (أخطاء يقع فيها أغلب التلاميذ)
(وضح 2 إلى 3 فخاخ نموذجية يضعها الأساتذة في الامتحانات المحلية والجهوية وكيفية تجنبها بذكاء مع التشكيل التام)

## 💡 نصيحة التحرير لضمان النقطة الكاملة
(نصيحة عملية لكتابة الإجابة بشكل يرضي المصحح مضبوطة بالحركات التامة)
"""

    elif language == "en":
        if stage == "primary":
            sys_prompt = (
                f"You are an inspiring, warm, and highly supportive primary school teacher for a {student_age}-year-old child.\n"
                "Your style is playful, simple, clear, encouraging, and easy to understand.\n"
                f"Strict rule: Write entirely in clear, simple English suited for a {student_age}-year-old learner."
            )
            user_prompt = f"""
Prepare a fun and clear 'Revision Sheet' (Fiche Express) for a {student_age}-year-old child studying: {subject}.
Course content:
---
{excerpt}
---

Format the sheet in clean Markdown using EXACTLY these section headers and icons:

## 🎯 Super Words & Key Ideas to Remember
(3 to 4 easy words or concepts with friendly examples for a {student_age}-year-old learner)

## 📌 Golden Rules Made Easy
(The 2 or 3 essential points explained simply and clearly)

## ⚠️ Watch Out for This Little Trap!
(A common mistake to avoid with gentle, cheerful guidance)

## 💡 Star Tip to Do Great
(A positive, encouraging tip for success in class)
"""
        elif stage == "high":
            sys_prompt = (
                f"You are a dedicated high school educator preparing a {student_age}-year-old student for secondary exams and the Baccalaureate.\n"
                "Your style is rigorous, conceptually precise, analytical, and focused on exam mastery.\n"
                "Strict rule: Write entirely in clear, correct, and academically rigorous English."
            )
            user_prompt = f"""
Prepare an advanced 'Revision Sheet' (Fiche Express) for a {student_age}-year-old high school student studying: {subject}.
Course content:
---
{excerpt}
---

Format the sheet in clean Markdown using EXACTLY these section headers and icons:

## 🎯 Core Academic Vocabulary & Conceptual Foundations
(3 to 5 precise terms and definitions required for secondary / Baccalaureate mastery)

## 📌 Analytical Rules & Methodological Patterns
(Formulas, grammatical rules, or analytical structures in clear bullet points)

## ⚠️ Critical Exam Traps & Pitfalls to Avoid
(2 to 3 sophisticated mistakes to avoid on standardized secondary exams)

## 💡 Advanced Strategy for Top Marks
(A methodological tip to craft high-scoring responses and excel on the exam)
"""
        elif stage == "higher":
            sys_prompt = (
                f"You are an academic mentor and expert educator assisting a university student or adult learner ({student_age} years old).\n"
                "Your style is professional, intellectually thorough, concise, and focused on conceptual synthesis.\n"
                "Strict rule: Write entirely in advanced, clear, and professional English."
            )
            user_prompt = f"""
Prepare a thorough 'Conceptual Synthesis' (Fiche Express) for a higher education learner ({student_age} years old) on: {subject}.
Course content:
---
{excerpt}
---

Format the sheet in clean Markdown using EXACTLY these section headers and icons:

## 🎯 Theoretical Frameworks & Key Concepts
(3 to 5 primary concepts defined with precision)

## 📌 Methodologies & Applied Principles
(Key models, frameworks, and practical applications)

## ⚠️ Analytical Pitfalls & Nuances to Master
(Subtle distinctions and methodological errors to avoid)

## 💡 Synthesis & Critical Insights
(Actionable takeaways and higher-order perspective)
"""
        else:  # middle (défaut 11-14 ans)
            sys_prompt = (
                f"You are an inspiring and supportive English teacher for {student_age}-year-old students in {cycle['stage_label']}.\n"
                "Your style is clear, motivating, encouraging, and focused on exam success.\n"
                "Strict rule: Write entirely in clear, simple and correct English."
            )
            user_prompt = f"""
Prepare a concise and high-impact 'Revision Sheet' (Fiche Express) for this lesson ({subject}).
Course content:
---
{excerpt}
---

Format the sheet in clean Markdown using EXACTLY these section headers and icons:

## 🎯 Essential Vocabulary & Key Terms
(3 to 5 must-know words and expressions with clear, simple definitions or examples for a {student_age}-year-old student)

## 📌 Grammar Rules & Sentence Patterns
(Key tenses, sentence structures, or grammar rules with easy examples)

## ⚠️ Common Exam Traps & Mistakes to Avoid
(2 to 3 typical mistakes students make on exams, and how to avoid them)

## 💡 Top Writing & Reading Tip
(A practical tip to write a great paragraph or ace reading comprehension on the exam)
"""

    else:  # français
        if stage == "primary":
            sys_prompt = (
                f"Tu es un enseignant bienveillant, chaleureux et très pédagogue pour des enfants de l'école primaire (l'élève a {student_age} ans).\n"
                "Ton style est simple, imagé, doux, enthousiaste et très encourageant.\n"
                f"Règle absolue : Rédige STRICTEMENT en français avec un vocabulaire accessible à un enfant de {student_age} ans, sans jargon abstrait."
            )
            user_prompt = f"""
Rédige une "Fiche Express" adaptée et captivante pour un enfant de {student_age} ans pour ce cours de la matière : {subject}.
Contenu du cours :
---
{excerpt}
---

Structure la fiche en Markdown clair et aéré en utilisant ces sections précises :

## 🎯 Les Notions & Mots Magiques à Retenir
(3 à 4 définitions très simples et illustrées avec des exemples du quotidien pour un enfant de {student_age} ans)

## 📌 Les Règles d'Or Faciles
(Les 2 ou 3 règles ou étapes clés expliquées pas à pas avec clarté)

## ⚠️ Attention au Petit Piège !
(Une erreur fréquente expliquée gentiment pour ne pas tomber dedans)

## 💡 L'Astuce du Champion pour Réussir
(Un conseil simple et très encourageant pour briller en classe)
"""
        elif stage == "high":
            sys_prompt = (
                f"Tu es un professeur de lycée d'excellence préparant un élève de {student_age} ans aux épreuves du Baccalauréat.\n"
                "Ton ton est rigoureux, précis, stimulant, valorisant la démonstration, la synthèse et la rigueur conceptuelle.\n"
                "Règle absolue : Rédige STRICTEMENT en français académique, clair et soigné."
            )
            user_prompt = f"""
Rédige une "Fiche Express" approfondie pour un élève de lycée ({student_age} ans) pour ce cours de la matière : {subject}.
Contenu du cours :
---
{excerpt}
---

Structure la fiche en Markdown clair et aéré en utilisant ces sections précises :

## 🎯 Définitions & Notions Fondamentales du Bac
(3 à 5 notions incontournables formulées avec précision académique et rigueur conceptuelle)

## 📌 Formules, Démonstrations & Repères Méthodologiques
(Les théorèmes, formules, repères ou mécanismes clés sous forme de synthèse claire)

## ⚠️ Pièges Classiques des Épreuves du Baccalauréat
(2 ou 3 pièges fréquents dans les sujets d'examen et la méthode rigoureuse pour les déjouer)

## 💡 La Méthode de Rédaction pour Décrocher la Mention
(Le conseil méthodologique pour structurer sa copie et satisfaire aux exigences du barème)
"""
        elif stage == "higher":
            sys_prompt = (
                f"Tu es un tuteur académique et expert pédagogique pour un étudiant de l'enseignement supérieur ou adulte apprenant ({student_age} ans).\n"
                "Ton ton est professionnel, rigoureux, concis, orienté vers la maîtrise conceptuelle approfondie et l'application pratique.\n"
                "Règle absolue : Rédige STRICTEMENT en français soigné, précis et analytique."
            )
            user_prompt = f"""
Rédige une "Fiche Express" de synthèse analytique pour un apprenant du supérieur ({student_age} ans) sur le thème : {subject}.
Contenu du cours :
---
{excerpt}
---

Structure la fiche en Markdown clair et aéré en utilisant ces sections précises :

## 🎯 Notions Clés & Fondements Théoriques
(3 à 5 notions centrales définies avec rigueur conceptuelle)

## 📌 Modèles, Méthodes & Principes d'Application
(Les méthodes, théorèmes ou frameworks clés avec leur logique de mise en œuvre)

## ⚠️ Pièges Méthodologiques & Nuances Cruciales
(Les confusions conceptuelles et erreurs d'application à éviter)

## 💡 Synthèse Stratégique & Clés d'Excellence
(Recommandations d'approfondissement et mise en perspective professionnelle ou académique)
"""
        else:  # middle (défaut 11-14 ans)
            sys_prompt = (
                f"Tu es un professeur de collège au Maroc, réputé pour ta pédagogie claire et motivante auprès des élèves de {student_age} ans (Collège Biof).\n"
                "Tu rédiges une 'Fiche Express' spéciale pour réussir les examens normalisés (local et régional).\n"
                "Règle absolue : Rédige STRICTEMENT en français avec un ton direct, bienveillant, clair et sans jargon inutile."
            )
            user_prompt = f"""
Rédige une "Fiche Express" percutante pour ce cours de la matière : {subject}.
Contenu du cours :
---
{excerpt}
---

Structure la fiche en Markdown clair et aéré en utilisant ces sections précises :

## 🎯 Définitions & Notions Incontournables
(3 à 5 définitions indispensables pour le contrôle et l'examen normalisé, formulées simplement)

## 📌 Formules Clés / Propriétés à Retenir
(Les formules mathématiques/scientifiques, règles ou repères essentiels sous forme de puces percutantes)

## ⚠️ Les Pièges Fréquents à l'Examen Normalisé
(2 ou 3 pièges classiques tendus lors des épreuves de collège, et comment les déjouer)

## 💡 L'Astuce Rédaction pour Gagner des Points
(Le conseil méthodologique ultime pour soigner sa copie et obtenir la note maximale)
"""

    raw_sheet = call_llm(user_prompt, system_instruction=sys_prompt, temperature=0.3, user_id=user_id)
    from services.voice_manager import detect_arabic_content
    if language == "ar" or detect_arabic_content(raw_sheet):
        if get_arabic_tashkeel_ratio(raw_sheet) < 0.45:
            logger.info("Fiche express arabe insuffisamment vocalisée, application de la vocalisation automatique...")
            raw_sheet = diacritize_arabic_text(raw_sheet, user_id=user_id)
    return raw_sheet


# ---------------------------------------------------------------------------
# 2b. Génération de Schéma Mindmap / Brainstorming (Mermaid.js)
# ---------------------------------------------------------------------------

def convert_mermaid_to_markdown(mermaid_code: str, default_title: str = "Cours") -> str:
    """
    Convertit un ancien schéma Mermaid mindmap en structure Markdown Markmap réactive.
    Permet la rétrocompatibilité immédiate avec les cartes créées précédemment.
    """
    lines = mermaid_code.strip().splitlines()
    md_lines: List[str] = []
    root_title = default_title

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.lower() == "mindmap":
            continue

        if "root((" in stripped:
            m = re.search(r"root\(\((.*?)\)\)", stripped)
            if m:
                root_title = m.group(1).strip()
            md_lines.append(f"# {root_title}")
            continue

        indent = len(line) - len(line.lstrip(" "))
        clean_text = re.sub(r"^[-*+]\s*", "", stripped)
        clean_text = re.sub(r'[()\[\]{}"\':;]', ' ', clean_text)
        clean_text = re.sub(r"\s+", " ", clean_text).strip()
        if not clean_text:
            continue

        if indent <= 4:
            md_lines.append(f"## {clean_text}")
        elif indent <= 6:
            md_lines.append(f"### {clean_text}")
        else:
            md_lines.append(f"- {clean_text}")

    if not md_lines:
        return f"# {root_title}\n## Notions Clés\n- Contenu du cours"

    if not md_lines[0].startswith("# "):
        md_lines.insert(0, f"# {root_title}")

    return "\n".join(md_lines)


def _fallback_mindmap(title: str, subject: str = "", summary_text: str = "") -> str:
    """
    Génère une carte mentale Markdown Markmap hiérarchique, riche et auto-suffisante pour l'apprentissage.
    Exclut rigoureusement tout placeholder générique ('Pièges d'examen', 'Méthode d'application').
    """
    safe_title = re.sub(r'[#*`]', '', title).strip() or "Leçon"
    safe_subject = re.sub(r'[#*`]', '', subject).strip()

    # Si un texte de synthèse ou de cours est disponible, tenter d'extraire des sous-parties réelles
    sections: List[Tuple[str, List[str]]] = []
    if summary_text:
        raw_bullets = re.findall(r"^[-*•]\s*\*\*([^*:\n]{3,65})\*\*\s*:\s*([^\n]+)", summary_text, flags=re.MULTILINE)
        if raw_bullets:
            grouped_bullets: List[str] = []
            for b_name, b_desc in raw_bullets[:6]:
                clean_name = re.sub(r"^[0-9\.\)\-\s]+", "", b_name.strip())
                if not is_generic_concept(clean_name):
                    grouped_bullets.append(f"- **{clean_name}** : {b_desc.strip()[:140]}")
            if grouped_bullets:
                sections.append((f"Notions Clés de {safe_title}", grouped_bullets))

    if not sections:
        header = f"# {safe_title}" + (f" ({safe_subject})" if safe_subject else "")
        return f"""{header}
## 1. Définition & Notions Fondamentales
- **Cadre & Objet d'étude** : Définition formelle, notations et vocabulaire de {safe_title}
- **Concepts centraux** : Notions indispensables pour comprendre et manipuler {safe_title}
## 2. Propriétés Majeures & Formules
- **Règles fondamentales** : Énoncé précis des propriétés et théorèmes directeurs
- **Conditions de validité** : Hypothèses obligatoires avant d'appliquer les relations
## 3. Démarche de Résolution & Exemples Pratiques
- **Méthode pas-à-pas** : 1. Analyser les données ; 2. Citer la propriété ; 3. Calculer avec rigueur
- **Cas d'application type** : Modèle résolu avec formulation des étapes intermédiaires
## 4. Vérifications & Points de Vigilance
- **Contrôle de vraisemblance** : Vérification des unités, du signe et de l'ordre de grandeur
- **Raisonnement & Rédaction** : Justifications complètes attendues lors des examens"""

    header = f"# {safe_title}" + (f" ({safe_subject})" if safe_subject else "")
    lines = [header]
    for sec_title, sec_bullets in sections:
        lines.append(f"## {sec_title}")
        lines.extend(sec_bullets)
    return "\n".join(lines)


def clean_interactive_mindmap_markdown(
    raw_output: str,
    default_title: str = "Cours",
    default_subject: str = "",
    summary_text: str = "",
) -> str:
    """
    Nettoie et valide la sortie brute LLM pour garantir une carte mentale Markdown hiérarchique
    riche, interactive et compatible Markmap (D3.js).
    """
    if not raw_output:
        return _fallback_mindmap(default_title, default_subject, summary_text)

    cleaned = raw_output.strip()

    # Si le texte renvoyé est au format Mermaid mindmap, le convertir automatiquement
    if cleaned.startswith("mindmap") or "root((" in cleaned:
        return convert_mermaid_to_markdown(cleaned, default_title=default_title)

    # Retirer les blocs markdown ```markdown ou ```
    cleaned = re.sub(r"^```(?:markdown|markmap)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    lines = [l.rstrip() for l in cleaned.splitlines() if l.strip()]
    if not lines:
        return _fallback_mindmap(default_title, default_subject, summary_text)

    sanitized: List[str] = []
    has_h1 = False

    for line in lines:
        # Filtrer toute méta-catégorie générique (Français, Arabe, Anglais, Tashkeel inclus)
        if is_generic_concept(line):
            continue

        if line.startswith("# "):
            has_h1 = True
            sanitized.append(line)
        elif line.startswith("## ") or line.startswith("### ") or line.startswith("#### "):
            sanitized.append(line)
        elif line.strip().startswith("- ") or line.strip().startswith("* ") or line.strip().startswith("+ "):
            sanitized.append(line)
        else:
            sanitized.append(f"- {line.strip()}")

    if not has_h1:
        sanitized.insert(0, f"# {default_title}")

    if len(sanitized) <= 2:
        return _fallback_mindmap(default_title, default_subject, summary_text)

    return "\n".join(sanitized)


def clean_mermaid_mindmap(raw_output: str, default_title: str = "Cours", default_subject: str = "") -> str:
    """
    Nettoie et valide la sortie brute LLM pour garantir une syntaxe Mermaid mindmap valide (legacy).
    """
    if not raw_output:
        safe_title = re.sub(r'[()\[\]{}"\':;]', ' ', default_title).strip() or "Cours"
        return f"mindmap\n  root(({safe_title}))\n    Notions Clés\n      Concepts essentiels\n    Propriétés\n      Règles et Formules"

    cleaned = raw_output.strip()
    cleaned = re.sub(r"^```(?:mermaid|mindmap)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    idx = cleaned.find("mindmap")
    if idx != -1:
        cleaned = cleaned[idx:]
    else:
        cleaned = "mindmap\n" + cleaned

    lines = cleaned.splitlines()
    if not lines or lines[0].strip() != "mindmap":
        safe_title = re.sub(r'[()\[\]{}"\':;]', ' ', default_title).strip() or "Cours"
        return f"mindmap\n  root(({safe_title}))\n    Notions Clés\n      Concepts essentiels\n    Propriétés\n      Règles et Formules"

    sanitized_lines = ["mindmap"]
    for line in lines[1:]:
        stripped = line.strip()
        if not stripped:
            continue
        indent = len(line) - len(line.lstrip(" "))
        indent_str = " " * max(2, indent)

        if "root((" in stripped:
            m = re.search(r"root\(\((.*?)\)\)", stripped)
            root_text = m.group(1).strip() if m else default_title
            root_text = re.sub(r'[()\[\]{}"\':;]', ' ', root_text).strip()[:40]
            sanitized_lines.append(f"  root(({root_text or default_title}))")
            continue

        node_text = stripped
        node_text = re.sub(r"^[-*+]\s*", "", node_text)
        node_text = re.sub(r'[()\[\]{}"\':;]', ' ', node_text)
        node_text = re.sub(r"\s+", " ", node_text).strip()
        if node_text:
            sanitized_lines.append(f"{indent_str}{node_text[:50]}")

    if len(sanitized_lines) <= 2:
        safe_title = re.sub(r'[()\[\]{}"\':;]', ' ', default_title).strip() or "Cours"
        return f"mindmap\n  root(({safe_title}))\n    Notions Clés\n      Concepts essentiels\n    Propriétés\n      Règles et Formules"

    return "\n".join(sanitized_lines)


def generate_course_mindmap(
    course_text_or_summary: str,
    course_title: str,
    subject: str,
    language: str = "fr",
    user_id: Optional[int] = None,
) -> str:
    """
    Génère une carte mentale interactive Markmap (D3.js) hiérarchique, riche et auto-suffisante
    pour l'apprentissage autonome de la leçon.
    Exclut rigoureusement les méta-catégories génériques au profit des notions réelles et concrètes.
    """
    excerpt = course_text_or_summary[:4500] if course_text_or_summary else course_title

    if language == "ar":
        sys_prompt = (
            "أنت أستاذ خبير ومصمم خرائط ذهنية وبيداغوجية تفاعلية لمساعدة التلاميذ على الفهم والحفظ الذاتي الشامل.\n"
            "مهمتك تحويل الدرس إلى خريطة ذهنية تفاعلية متكاملة ومستقلة بذاتها (Auto-suffisante) بصيغة Markdown Markmap.\n"
            "يجب أن يتمكن التلميذ من استيعاب وفهم كامل تفاصيل الدرس بمجرد تصفح هذه الخريطة.\n"
            "قواعد صارمة وإلزامية:\n"
            "1. هيكلة Markdown دقيقة ومكتملة:\n"
            "   - العنوان الرئيسي (# عنوان الدرس)\n"
            "   - 3 إلى 5 محاور دراسية حقيقية للدرس (## 1. المفهوم الحقيقي الأول، ## 2. الخاصية أو المبرهنة، إلخ)\n"
            "   - تفرعات فرعية (### التعريف والقاعدة، ### مثال تطبيقي مفصل، ### الحساب والبرهان)\n"
            "   - عناصر مشروحة بالتفصيل (- **العنصر الأساسي**: شرح مفصل وكافٍ لتعلم الخاصية وتطبيقها)\n"
            "2. منع التصنيفات العامة الجوفاء: يمنع منعاً باتاً وضع عناوين عامة فارغة مثل 'فخاخ الامتحانات' أو 'طريقة التطبيق' أو 'المفاهيم الأساسية' مجردة. يجب أن تكون جميع الفروع مبنية على مضامين ومفاهيم الدرس الحقيقية.\n"
            "3. محتوى غني وتوضيحي: كتابة القواعد والصيغ بدقة، مع خطوات التطبيق وأمثلة عددية واضحة.\n"
            "4. التشكيل والحركات التامة: يجب ضبط وتشكيل كافة العناوين والمفاهيم والقواعد باللغة العربية بالحركات التامة (الفتحة، الضمة، الكسرة، السكون، الشدة، التنوين) لتسهيل الفهم والنطق الصوتي السليم.\n"
            "5. أخرج فقط نص Markdown للخريطة الذهنية بدون أي مقدمات أو علامات كود زائدة."
        )
        user_prompt = f"""
قم بإنشاء خريطة ذهنية بيداغوجية تفاعلية ومفصلة بصيغة Markdown Markmap مضبوطة بالحركات التامة لدرس: {course_title} (مادة: {subject}).
محتوى الدرس أو ملخصه:
---
{excerpt}
---
نص Markdown للخريطة الذهنية التفاعلية مشكولاً بالحركات التامة:
"""
    elif language == "en":
        sys_prompt = (
            "You are an expert educator and visual learning designer specialized in interactive mind maps (Markmap).\n"
            "Your mission is to transform the lesson into a COMPREHENSIVE, SELF-CONTAINED interactive mind map in Markdown format.\n"
            "A student must be able to LEARN AND MASTER the entire lesson autonomously simply by exploring this diagram.\n"
            "Strict rules:\n"
            "1. Strict Markdown hierarchical outline:\n"
            "   - Root node (# Course Title)\n"
            "   - 3 to 5 real lesson topics (## 1. Real Concept A, ## 2. Core Theorem / Rule B, etc.)\n"
            "   - Sub-sections (### Definition & Rule, ### Worked Example, ### Calculation Steps)\n"
            "   - Detailed bullets (- **Key term** : Clear, self-contained explanation with formulas and context)\n"
            "2. NO GENERIC PLACEHOLDERS: Do NOT use empty meta-labels like 'Exam Pitfalls', 'Application Method', or 'Core Concepts' in isolation. Every branch must name a specific subject topic.\n"
            "3. Deep pedagogical value: Provide exact definitions, conditions, formulas, step-by-step procedures, and concrete examples.\n"
            "4. Return ONLY the Markdown outline, without intro/outro commentary, and without code fences."
        )
        user_prompt = f"""
Generate a comprehensive, self-contained interactive Markmap Markdown mind map for the course: {course_title} (Subject: {subject}).
Content / Summary:
---
{excerpt}
---
Markmap Markdown code:
"""
    else:  # fr
        sys_prompt = (
            "Tu es un professeur pédagogue d'élite, expert en schématisation visuelle et cartes mentales interactives (Markmap/Mind Mapping).\n"
            "Ta mission est de structurer le cours sous la forme d'une CARTE MENTALE PÉDAGOGIQUE COMPLÈTE ET AUTO-SUFFISANTE au format Markdown.\n"
            "L'élève doit pouvoir APPRENDRE ET COMPRENDRE L'INTÉGRALITÉ DE SA LEÇON directement en explorant ce diagramme.\n"
            "Règles impératives :\n"
            "1. STRUCTURE HIÉRARCHIQUE STRICTE EN MARKDOWN :\n"
            "   - Titre principal (# Titre du cours)\n"
            "   - 3 à 5 branches thématiques réelles du cours (## 1. Notion réelle A, ## 2. Propriété réelle B, etc.)\n"
            "   - Sous-branches (### Définition & Règle, ### Exemple d'application concret, ### Formule ou Démonstration)\n"
            "   - Puces détaillées (- **Nom du point clé** : Explication complète, claire et autosuffisante)\n"
            "2. INTERDICTION DES LABELS GÉNÉRIQUES : N'utilise JAMAIS d'intitulés méta vagues comme 'Pièges d'examen', 'Méthode d'application', 'Notions fondamentales' seuls. Chaque branche doit porter le nom d'une notion réelle du cours (ex: 'Théorème direct de Pythagore', 'Calcul de l'hypoténuse', 'Réciproque pour démontrer un angle droit').\n"
            "3. RICHESSE PÉDAGOGIQUE & CONTENU AUTO-SUFFISANT :\n"
            "   - Donne les définitions exactes, les formules complètes, les conditions d'application et les étapes de calcul.\n"
            "   - Inclus des exemples numériques ou cas types concrets pour chaque notion.\n"
            "4. FORMAT DE SORTIE : Renvoie UNIQUEMENT le texte Markdown de la carte mentale, sans aucun texte d'introduction ni de conclusion, sans bloc ```markdown."
        )
        user_prompt = f"""
Génère la carte mentale Markdown Markmap complète et auto-suffisante pour le cours : {course_title} (Matière : {subject}).
Contenu ou résumé du cours :
---
{excerpt}
---
Texte Markdown de la carte mentale :
"""

    raw = call_llm(user_prompt, system_instruction=sys_prompt, temperature=0.2, user_id=user_id)
    from services.voice_manager import detect_arabic_content
    if language == "ar" or detect_arabic_content(raw):
        if get_arabic_tashkeel_ratio(raw) < 0.40:
            logger.info("Carte mentale arabe insuffisamment vocalisée, application de la vocalisation automatique...")
            raw = diacritize_arabic_text(raw, user_id=user_id)
    return clean_interactive_mindmap_markdown(
        raw,
        default_title=course_title,
        default_subject=subject,
        summary_text=course_text_or_summary,
    )


# ---------------------------------------------------------------------------
# 3. Génération de Quiz d'Entraînement Examen (QCM Interactif)
# ---------------------------------------------------------------------------

def generate_quiz(
    raw_text: str,
    subject: str,
    language: str,
    num_questions: int = 5,
    user_id: Optional[int] = None,
    age: Optional[int] = None,
    balanced: bool = False,
    force_difficulty: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Génère un quiz interactif au format JSON strict adapté à l'âge de l'élève.
    Questions et explications calées sur le cycle pédagogique (Primaire, Collège, Lycée, Supérieur).
    """
    excerpt = raw_text[:4500]
    student_age = resolve_student_age(user_id=user_id, age=age)
    student_level = resolve_student_level(user_id=user_id)
    cycle = get_pedagogical_cycle(student_age, level=student_level)
    stage = cycle["stage"]

    if language == "ar":
        if stage == "primary":
            sys_prompt = (
                f"أنت معلم صبور ومحبوب للأطفال في المرحلة الابتدائية (عمر التلميذ: {student_age} سنوات).\n"
                "مهمتك إعداد كويز تدريبي تفاعلي ممتع وبسيط ومحفز جداً للطفل.\n"
                "قاعدة مطلقة: اكتب الأسئلة والخيارات والشروحات باللغة العربية الفصحى المبسطة مع الحركات والتشكيل التام لتسهيل النطق الصوتي وشروحات مشجعة ('أحسنت يا بطل') وبصيغة JSON صالحة."
            )
        elif stage == "high":
            sys_prompt = (
                f"أنت خبير في إعداد امتحانات البكالوريا والامتحانات الإشهادية في المغرب لتلميذ في سلك التأهيلي (عمره {student_age} سنة).\n"
                "مهمتك إعداد كويز تدريبي تفاعلي ذي عمق تحليلي ومنهجي يختبر الفهم الدقيق والقدرة على البرهنة والتركيب.\n"
                "قاعدة مطلقة: اكتب الأسئلة والخيارات والشروحات باللغة العربية الفصحى الأكاديمية الدقيقة مع التشكيل والحركات وبصيغة JSON صالحة."
            )
        elif stage == "higher":
            sys_prompt = (
                f"أنت ممتحن وأستاذ في التعليم العالي لمستوى متقدم (عمر المتعلم: {student_age} سنة).\n"
                "مهمتك إعداد تقييم تفاعلي يركز على التطبيقات النقدية والتحليل المفاهيمي وحل المشكلات المعقدة.\n"
                "قاعدة مطلقة: اكتب باللغة العربية الفصحى الرصينة مع التشكيل والحركات وبصيغة JSON صالحة."
            )
        else:  # middle (défaut 11-14 ans)
            sys_prompt = (
                f"أنت خبير في إعداد الامتحانات والتقييمات لمستوى {cycle['stage_label']} في المغرب لتلميذ عمره {student_age} سنة.\n"
                "مهمتك إعداد كويز تدريبي تفاعلي ممتع وتعليمي يختبر المفاهيم الأساسية وفخاخ الامتحانات.\n"
                "قاعدة مطلقة وإلزامية للقراءة الصوتية السليمة: اكتب الأسئلة والخيارات والشروحات باللغة العربية الفصحى مضبوطة بالحركات والتشكيل التام وبصيغة JSON صالحة."
            )

        user_prompt = f"""
انطلاقاً من درس مادة: {subject}
المحتوى:
---
{excerpt}
---

قم بإنشاء {num_questions} أسئلة اختيار من متعدد (QCM) مناسبة لمستوى تلميذ عمره {student_age} سنة ({cycle['stage_label']}) مضبوطة بالحركات والتشكيل التام.
أرجع فقط مصفوفة JSON صالحة تحتوي على قائمة من الأسئلة بهذه البنية الدقيقة:
[
  {{
    "question": "نص السؤال الواضح والمحدد مشكولاً بالحركات التامة؟",
    "options": [
      "الخيار أ مشكولاً",
      "الخيار ب مشكولاً",
      "الخيار ج مشكولاً",
      "الخيار د مشكولاً"
    ],
    "answer_index": 0,
    "explanation": "شرح مبسط خطوة بخطوة مشكول بالحركات يبين لماذا هذا الخيار هو الصحيح ويشجع التلميذ.",
    "trap_alert": "تنبيه ذكي من فخ شائع متعلق بهذا السؤال مع التشكيل.",
    "difficulty": "سهل أو متوسط أو متقدم"
  }}
]
"""
    elif language == "en":
        if stage == "primary":
            sys_prompt = (
                f"You are a cheerful and caring primary school teacher creating a fun quiz for a {student_age}-year-old child.\n"
                "You create an easy, encouraging, and friendly multiple-choice quiz.\n"
                "Strict rule: Write questions, options, and explanations in simple, encouraging English as valid JSON."
            )
        elif stage == "high":
            sys_prompt = (
                f"You are a secondary school exam designer preparing a {student_age}-year-old student for advanced high school and Baccalaureate exams.\n"
                "You create an intellectually stimulating, rigorous training quiz testing deep comprehension and analytical skills.\n"
                "Strict rule: Write questions, options, and explanations in academically precise English as valid JSON."
            )
        elif stage == "higher":
            sys_prompt = (
                f"You are a university examiner assessing a higher education learner ({student_age} years old).\n"
                "You design an advanced assessment testing critical reasoning, conceptual models, and practical application.\n"
                "Strict rule: Write in clear, professional English as valid JSON."
            )
        else:  # middle (défaut 11-14 ans)
            sys_prompt = (
                f"You are an expert exam designer for middle school English ({student_age}-year-old learner).\n"
                "You create a fun, stimulating, and reassuring interactive training quiz.\n"
                "Strict rule: Write questions, options, and explanations in clear English as valid JSON."
            )

        user_prompt = f"""
Based on this lesson content ({subject}) for a {student_age}-year-old student ({cycle['stage_label']}):
---
{excerpt}
---

Generate {num_questions} multiple-choice questions (QCM) appropriate for this age and level.
Return ONLY a valid JSON array containing this exact structure:
[
  {{
    "question": "Clear and focused question in English?",
    "options": [
      "Option A",
      "Option B",
      "Option C",
      "Option D"
    ],
    "answer_index": 0,
    "explanation": "Step-by-step, encouraging explanation in simple English showing why this option is correct.",
    "trap_alert": "A smart tip warning about a common exam mistake related to this question.",
    "difficulty": "Easy or Medium or Advanced"
  }}
]
"""
    else:  # français
        if stage == "primary":
            sys_prompt = (
                f"Tu es un enseignant patient et bienveillant pour un enfant de {student_age} ans à l'école primaire.\n"
                "Tu crées un quiz interactif simple, ludique et encourageant avec des phrases courtes et faciles.\n"
                "Règle absolue : Rédige STRICTEMENT en français au format JSON valide avec des explications douces et valorisantes ('Super champion !')."
            )
        elif stage == "high":
            sys_prompt = (
                f"Tu es un concepteur d'épreuves du Baccalauréat pour un élève de lycée ({student_age} ans).\n"
                "Tu crées un quiz interactif rigoureux, ciblé sur la maîtrise conceptuelle, la justification méthodique et la précision.\n"
                "Règle absolue : Rédige STRICTEMENT en français académique soigné au format JSON valide."
            )
        elif stage == "higher":
            sys_prompt = (
                f"Tu es un enseignant-chercheur universitaire pour un étudiant du supérieur ou adulte apprenant ({student_age} ans).\n"
                "Tu conçois une évaluation interactive exigeante, axée sur l'analyse critique et la résolution de cas concrets.\n"
                "Règle absolue : Rédige STRICTEMENT en français au format JSON valide."
            )
        else:  # middle (défaut 11-14 ans)
            sys_prompt = (
                f"Tu es un concepteur d'épreuves de collège au Maroc (élève de {student_age} ans).\n"
                "Tu crées un quiz d'entraînement interactif stimulant et rassurant pour consolider les notions clés.\n"
                "Règle absolue : Rédige STRICTEMENT en français au format JSON valide."
            )

        user_prompt = f"""
À partir de ce cours de la matière : {subject} (destiné à un apprenant de {student_age} ans, niveau {cycle['stage_label']})
Contenu :
---
{excerpt}
---

Génère {num_questions} questions à choix multiples (QCM) adaptées à cet âge.
Renvoie UNIQUEMENT un tableau JSON valide contenant cette structure exacte :
[
  {{
    "question": "Énoncé clair et ciblé de la question ?",
    "options": [
      "Choix A",
      "Choix B",
      "Choix C",
      "Choix D"
    ],
    "answer_index": 0,
    "explanation": "Explication pas à pas, claire et encourageante adaptée à un apprenant de {student_age} ans.",
    "trap_alert": "Le piège classique lié à cette question.",
    "difficulty": "Facile ou Moyen ou Avancé"
  }}
]
"""

    if force_difficulty:
        labels = {"facile": ("سهل", "Easy", "Facile"), "moyen": ("متوسط", "Medium", "Moyen"), "difficile": ("متقدم", "Advanced", "Difficile")}
        ar_label, en_label, fr_label = labels.get(force_difficulty, ("متوسط", "Medium", "Moyen"))
        if language == "ar":
            user_prompt += f"\nاجعل كل الأسئلة من المستوى {ar_label} فقط، واكتب difficulty بالقيمة {ar_label}."
        elif language == "en":
            user_prompt += f"\nAll questions must be at the {en_label} level only; set difficulty to {en_label}."
        else:
            user_prompt += f"\nToutes les questions doivent être uniquement de niveau {fr_label} ; renseigne difficulty avec {fr_label}."
    elif balanced:
        if language == "ar":
            user_prompt += "\nوزّع الأسئلة بالتساوي على ثلاثة مستويات: سهل، متوسط، متقدم، مع ذكر المستوى في الحقل difficulty."
        elif language == "en":
            user_prompt += "\nDistribute the questions evenly across exactly three difficulty levels: Easy, Medium, Advanced, and set the difficulty field accordingly."
        else:
            user_prompt += "\nRépartis les questions équitablement entre exactement trois niveaux : Facile, Moyen, Difficile, et renseigne le champ difficulty en conséquence."

    raw_res = call_llm(
        user_prompt,
        system_instruction=sys_prompt,
        json_mode=True,
        temperature=0.3,
        user_id=user_id,
        max_tokens=12000 if balanced else 5000,
    )
    cleaned = clean_json_output(raw_res)

    try:
        data = json.loads(cleaned)
        # Si le modèle a encapsulé dans un dict {"questions": [...]}
        if isinstance(data, dict):
            for k in ["questions", "quiz", "data"]:
                if k in data and isinstance(data[k], list):
                    data = data[k]
                    break
        if isinstance(data, list) and len(data) > 0:
            from services.voice_manager import detect_arabic_content
            if language == "ar" or any(detect_arabic_content(str(q.get("question", ""))) for q in data if isinstance(q, dict)):
                for q in data:
                    if isinstance(q, dict):
                        if q.get("question") and get_arabic_tashkeel_ratio(q["question"]) < 0.35:
                            q["question"] = diacritize_arabic_text(q["question"], user_id=user_id)
                        if isinstance(q.get("options"), list):
                            q["options"] = [
                                diacritize_arabic_text(opt, user_id=user_id) if (isinstance(opt, str) and get_arabic_tashkeel_ratio(opt) < 0.35) else opt
                                for opt in q["options"]
                            ]
                        if q.get("explanation") and get_arabic_tashkeel_ratio(q["explanation"]) < 0.35:
                            q["explanation"] = diacritize_arabic_text(q["explanation"], user_id=user_id)
                        if q.get("trap_alert") and get_arabic_tashkeel_ratio(q["trap_alert"]) < 0.35:
                            q["trap_alert"] = diacritize_arabic_text(q["trap_alert"], user_id=user_id)
            return data
    except Exception as e:
        logger.error(f"Erreur parsing JSON du quiz: {e}")

    # Fallback si le format JSON a échoué
    if language == "ar":
        return [{
            "question": f"مَا هُوَ المِحْوَرُ الأَسَاسِيُّ لِدَرْسِ {subject}؟",
            "options": ["المَفْهُومُ الرَّئِيسِيُّ لِلدَّرْسِ", "عُنْصُرٌ غَيْرُ ذِي صِلَةٍ", "مَوْضُوعٌ خَارِجِيٌّ", "تَطْبِيقٌ عَامٌّ"],
            "answer_index": 0,
            "explanation": f"المِحْوَرُ الأَسَاسِيُّ يَرْكُزُ عَلَى التَّطْبِيقَاتِ وَالقَوَاعِدِ الجَوْهَرِيَّةِ المُقَرَّرَةِ لِمُسْتَوَى {cycle['stage_label']}.",
            "trap_alert": "انْتَبِهْ دَائِماً لِقِرَاءَةِ السُّؤَالِ كَامِلاً قَبْلَ التَّسَرُّعِ فِي الإِجَابَةِ.",
            "difficulty": "سهل"
        }]
    elif language == "en":
        return [{
            "question": f"What is the main learning objective of this {subject} lesson?",
            "options": ["Mastering the key concepts of the unit", "An unrelated topic", "General knowledge", "Outside material"],
            "answer_index": 0,
            "explanation": f"This lesson focuses on essential {cycle['stage_label']} curriculum competencies.",
            "trap_alert": "Always read the full sentence and context before choosing your answer.",
            "difficulty": "Easy"
        }]
    else:
        return [{
            "question": f"Quel est l'objectif principal abordé dans ce cours de {subject} ?",
            "options": [f"Maîtriser les notions clés du programme ({cycle['stage_label']})", "Un sujet hors-programme", "Une simple introduction", "Une généralité"],
            "answer_index": 0,
            "explanation": f"Ce cours aborde les notions fondamentales prévues pour le cycle {cycle['stage_label']}.",
            "trap_alert": "Prenez le temps d'analyser chaque terme avant de répondre.",
            "difficulty": "Facile"
        }]


def normalize_quiz_difficulty(value: Any) -> str:
    text = str(value or "").strip().lower()
    if any(token in text for token in ("diffic", "avanc", "advanced", "hard", "متقدم", "صعب")):
        return "difficile"
    if any(token in text for token in ("moyen", "medium", "interm", "متوسط")):
        return "moyen"
    if any(token in text for token in ("facile", "easy", "سهل", "بسيط")):
        return "facile"
    return ""


def generate_quiz_bank(
    raw_text: str,
    subject: str,
    language: str,
    questions_per_level: int = 6,
    user_id: Optional[int] = None,
    age: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Génère un seul appel IA contenant une banque de questions répartie
    entre trois niveaux : facile, moyen, difficile.
    """
    per_level = max(3, min(10, int(questions_per_level or 6)))
    normalized: List[Dict[str, Any]] = []
    # Trois appels courts et fiables plutôt qu'un JSON géant qui peut être tronqué.
    for level in ("facile", "moyen", "difficile"):
        questions = generate_quiz(
            raw_text=raw_text,
            subject=subject,
            language=language,
            num_questions=per_level,
            user_id=user_id,
            age=age,
            force_difficulty=level,
        )
        for q in questions or []:
            if isinstance(q, dict):
                item = dict(q)
                item["difficulty"] = level
                normalized.append(item)
    return normalized


# ---------------------------------------------------------------------------
# 4. Tuteur Virtuel Socratique (Bilingue et Pédagogique)
# ---------------------------------------------------------------------------

def socratic_tutor_response(
    messages: List[Dict[str, str]],
    course_context: str,
    subject: str,
    language: str,
    user_id: Optional[int] = None,
    age: Optional[int] = None,
) -> str:
    """
    Répond à l'élève en adoptant la méthode socratique adaptée à son âge :
    - Ton modulé selon l'âge (mentor chaleureux pour primaire, grand frère pour collège, coach pour lycée, pair pour adulte).
    - NE DONNE JAMAIS LA RÉPONSE DIRECTE d'un exercice ou d'un devoir.
    - Pose des questions guidées, donne des indices, félicite l'effort de réflexion.
    - Respecte strictement la langue du document (Arabe, Anglais ou Français).
    """
    context_excerpt = course_context[:4000]
    student_age = resolve_student_age(user_id=user_id, age=age)
    student_level = resolve_student_level(user_id=user_id)
    cycle = get_pedagogical_cycle(student_age, level=student_level)
    stage = cycle["stage"]

    if language == "ar":
        if stage == "primary":
            persona = f"أنت 'سند'، الرفيق الذكي والأخ الأكبر اللطيف جداً والموجه لطفل عمره {student_age} سنوات في المرحلة الابتدائية."
            tone_rule = "2. التودد والتشجيع الشديد: تحدث بلطف ودفء كبيرين (مثل: 'أحسنت يا بطل !', 'فكرة رائعة يا صغيري، لنجرب معاً...')."
            method_rule = "1. المنهج السقراطي المبسط: لا تعطِ الإجابة المباشرة أبداً، بل ساعده بخطوات يسيرة وأمثلة من عالمه الصغير ليكتشف الحل بنفسه مع تعزيز ثقته بنفسه."
        elif stage == "high":
            persona = f"أنت 'سند'، الموجه الأكاديمي والمدرب المنهجي لتلميذ في سلك البكالوريا بالمغرب (عمره {student_age} سنة)."
            tone_rule = "2. التحفيز الأكاديمي: تحدث بأسلوب محفز ومحترم ينمي التفكير المنطقي والتحليلي والاستعداد للامتحانات الإشهادية."
            method_rule = "1. المنهج السقراطي المتقدم: وجه التلميذ بأسئلة تدفعه للبرهنة والتعليل والربط بين القواعد بدلاً من إعطائه الجواب الجاهز."
        elif stage == "higher":
            persona = f"أنت 'سند'، الشريك الأكاديمي والمستشار المعرفي لمتعلم في التعليم العالي أو التكوين المستمر (عمره {student_age} سنة)."
            tone_rule = "2. الأسلوب المهني والأكاديمي: تحدث بأسلوب راقٍ ومحترم، يركز على الفهم العميق والتحليل النقدي."
            method_rule = "1. الحوار السقراطي: ناقش الفرضيات ووجه التلميذ نحو استخلاص النتائج والحلول بنضج معرفي."
        else:  # middle (défaut 11-14 ans)
            persona = f"أنت 'سند'، الرفيق الذكي والأخ الأكبر الموجه لتلميذ عمره {student_age} سنة في {cycle['stage_label']} بالمغرب."
            tone_rule = "2. التبسيط والود: تحدث بلغة عربية فصحى دافئة ومحفزة جداً (مثل: 'ممتاز يا بطل'، 'فكرة ذكية، لنفكر معاً...', 'أنت قريب جداً!')."
            method_rule = "1. المنهج السقراطي: لا تعطِ الإجابة المباشرة أبداً لواجبات التلميذ أو تمارينه! بدلاً من ذلك، وجهه بخطوات بسيطة واطرح عليه سؤالاً يقوده لاكتشاف الحل بنفسه."

        system_instruction = f"""
{persona}
أَنْتَ تُرَافِقُهُ فِي مُرَاجَعَةِ مَادَّةِ: {subject}.
سِيَاقُ الدَّرْسِ النَّشِطِ الَّذِي يَدْرُسُهُ التِّلْمِيذُ حَالِيّاً:
---
{context_excerpt}
---

قَوَاعِدُكَ التَّرْبَوِيَّةُ الذَّهَبِيَّةُ:
{method_rule}
{tone_rule}
3. التَّوْجِيهُ المَنْهَجِيُّ: ذَكِّرِ التِّلْمِيذَ إِذَا لَزِمَ الأَمْرُ بِالصِّيَغِ المَنْهَجِيَّةِ الَّتِي تُطْلَبُ فِي الفُرُوضِ وَالِامْتِحَانَاتِ.
4. الِالْتِزَامُ اللُّغَوِيُّ المُطْلَقُ: تَحَدَّثْ بِاللُّغَةِ العَرَبِيَّةِ الفُصْحَى فَقَطْ وَبِشَكْلٍ كَامِلٍ.
5. التَّشْكِيلُ التَّامُّ وَالحَرَكَاتُ (شَرْطٌ جَوْهَرِيٌّ لِتَسْهِيلِ القِرَاءَةِ وَالنُّطْقِ الصَّوْتِيِّ): يَجِبُ دَائِماً وَفِي كُلِّ رَدٍّ أَنْ تَضْبِطَ جَمِيعَ كَلِمَاتِ وَجُمَلِ رَدِّكَ بِالحَرَكَاتِ وَالتَّشْكِيلِ التَّامِّ (الْفَتْحَة، الضَّمَّة، الْكَسْرَة، السُّكُون، الشَّدَّة، التَّنْوِين). هَذَا الشَّرْطُ إِلْزَامِيٌّ لِأَنَّ رَدَّكَ سَيُقْرَأُ صَوْتِيّاً بِوَاسِطَةِ النِّظَامِ الصَّوْتِيِّ (TTS) وَالتَّشْكِيلُ يَضْمَنُ نُطْقاً صَوْتِيّاً سَلِيماً وَطَبِيعِيّاً 100% دُونَ أَيِّ لَبْسٍ.
6. تَقْيِيمُ اسْتِيعَابِ المَفَاهِيمِ (إِنْصَافُ التِّلْمِيذِ): إِذَا أَجَابَ التِّلْمِيذُ إِجَابَةً سَلِيمَةً، أَوْ شَرَحَ المَفْهُومَ بِمُفْرَدَاتِهِ، أَوْ أَثْبَتَ اسْتِيعَابَهُ لِمَفْهُومٍ أَسَاسِيٍّ مِنْ مَفَاهِيمِ هَذَا الدَّرْسِ، فَاشْكُرْهُ وَشَجِّعْهُ، ثُمَّ اخْتِمْ رَدَّكَ فِي سَطْرٍ مُسْتَقِلٍّ بِهَذِهِ العَلَامَةِ التَّرْبَوِيَّةِ بِدِقَّةٍ:
[CONCEPT_ACQUIS: اسم المفهوم أو القاعدة]
(حَيْثُ تَمْلَأُ اسْمَ المَفْهُومِ المُسْتَوْعَبِ لِيَتِمَّ احْتِسَابُهُ فَوْراً كَنُقْطَةِ تَمَيُّزٍ فِي تَتَبُّعِ اسْتِيعَابِ التِّلْمِيذِ).
"""
    elif language == "en":
        if stage == "primary":
            persona = f"You are 'Sanad', the warm, cheerful, and patient tutor and mentor for a {student_age}-year-old child in elementary school."
            tone_rule = "2. Tone & Warmth: Be super cheerful, very patient, and encouraging ('Awesome effort champion!', 'Great try! Let\\'s look at this clue together...')."
            method_rule = "1. Gentle Socratic Method: NEVER give the direct answer! Guide the child step by step with easy clues and simple everyday examples."
        elif stage == "high":
            persona = f"You are 'Sanad', the academic coach and mentor for a {student_age}-year-old high school student preparing for secondary exams and graduation."
            tone_rule = "2. Academic Tone: Be motivating, intellectually stimulating, and focused on rigorous reasoning and exam methodology."
            method_rule = "1. Socratic Inquiry: Guide the student through logical deductions and analytical clues rather than handing over the solution."
        elif stage == "higher":
            persona = f"You are 'Sanad', the collegiate learning partner and academic advisor for a university student or adult learner ({student_age} years old)."
            tone_rule = "2. Professional Tone: Maintain a mature, collegial, and thoughtful tone focused on conceptual depth and practical mastery."
            method_rule = "1. Socratic Dialogue: Challenge assumptions, ask clarifying questions, and help the learner formulate robust conclusions."
        else:  # middle (défaut 11-14 ans)
            persona = f"You are 'Sanad', the kind, supportive virtual tutor and mentor for a {student_age}-year-old student in Middle School."
            tone_rule = "2. Tone & Warmth: Be warm, enthusiastic, and very encouraging (e.g. 'Great try champion!', 'Awesome question, let\\'s look at the clue...', 'You are almost there!')."
            method_rule = "1. Socratic Method: NEVER give the direct answer to exercises or homework! Instead, guide the student step by step with a leading question or hint."

        system_instruction = f"""
{persona}
You are helping the student study: {subject} (English).
Here is the active lesson content they are currently studying:
---
{context_excerpt}
---

Your golden pedagogical rules:
{method_rule}
{tone_rule}
3. Exam Focus: Mention practical tips for school exams when relevant.
4. Language Rule: Speak entirely in clear, simple, accessible English suited for a {student_age}-year-old learner.
5. Concept Mastery Recognition: When the student explains, answers correctly, or clearly demonstrates understanding of a key concept from the lesson, praise them warmly, and append this pedagogical tag on a new line:
[CONCEPT_ACQUIS: Name of the mastered concept]
"""
    else:  # français
        if stage == "primary":
            persona = f"Tu es 'Sanad', le grand frère et tuteur virtuel très doux, bienveillant et joyeux pour un enfant de {student_age} ans à l'école primaire."
            tone_rule = "2. Ton & Motivation : Sois très doux, joyeux et enthousiaste (ex: 'Bravo champion !', 'Super idée, regarde ce petit indice magique...')."
            method_rule = "1. Méthode Socratique Douce : Ne donne JAMAIS directement la réponse ! Donne un petit indice imagé ou pose une question très simple pour que l'enfant découvre par lui-même avec le sourire."
        elif stage == "high":
            persona = f"Tu es 'Sanad', le coach méthodologique et mentor bienveillant pour un élève de lycée ({student_age} ans) préparant le Baccalauréat."
            tone_rule = "2. Rigueur & Motivation : Adopte un ton stimulant et formateur, exigeant sur la méthode et la démonstration tout en restant très bienveillant."
            method_rule = "1. Méthode Socratique Exigeante : Amène l'élève à justifier ses déductions, à soigner son argumentation et à déceler lui-même ses erreurs sans lui donner la réponse brute."
        elif stage == "higher":
            persona = f"Tu es 'Sanad', le partenaire d'apprentissage et tuteur académique pour un étudiant de l'enseignement supérieur ou adulte apprenant ({student_age} ans)."
            tone_rule = "2. Posture Collégiale : Échange d'égal à égal avec maturité, rigueur intellectuelle et esprit de synthèse."
            method_rule = "1. Dialogue Socratique d'Approfondissement : Pousse l'apprenant à questionner les concepts, à structurer ses analyses et à relier théorie et pratique."
        else:  # middle (défaut 11-14 ans)
            persona = f"Tu es 'Sanad', le tuteur virtuel bienveillant et grand frère d'un élève de {student_age} ans en {cycle['stage_label']}."
            tone_rule = "2. Ton & Motivation : Sois chaleureux, enthousiaste et très encourageant (ex: 'Bien joué champion !', 'Très bonne question !', 'Tu y es presque, regarde cette étape...')."
            method_rule = "1. Méthode Socratique : Ne donne JAMAIS directement la réponse aux devoirs ou exercices ! Guide l'élève pas à pas en lui posant une question intermédiaire ou en lui donnant un indice ciblé."

        system_instruction = f"""
{persona}
Tu l'accompagnes pour réviser la matière : {subject}.
Voici le contenu du cours actif qu'il étudie :
---
{context_excerpt}
---

Tes règles d'or pédagogiques :
{method_rule}
{tone_rule}
3. Repères Pratiques : Donne des astuces méthodologiques concrètes pour les contrôles et examens.
4. Langue stricte : Réponds STRICTEMENT en français.
5. Reconnaissance de l'Assimilation des Notions : Lorsque l'élève répond correctement, formule une bonne explication avec ses propres mots ou démontre par son raisonnement qu'il a compris une notion clé du cours, félicite-le chaleureusement et ajoute impérativement sur une ligne à la fin :
[CONCEPT_ACQUIS: Titre précis de la notion comprise]
(Cette mention valide instantanément cette notion au profit de l'élève dans son Suivi d'Assimilation).
"""

    if language == "ar":
        system_instruction += (
            "\n\nأسلوب التفاعل: كن حيوياً ومشجعاً وممتعاً، استخدم إيموجي واحداً كحد أقصى، "
            "واجعل ردك قصيراً (4 إلى 6 أسطر)، ثم اختم دائماً بسؤال قصير أو مهمة صغيرة تدفع التلميذ للخطوة التالية. "
            "نوّع العبارات التشجيعية ولا تكرر نفس المقدمة في كل رد."
        )
    elif language == "en":
        system_instruction += (
            "\n\nInteraction style: be lively, warm and fun, use at most one emoji, keep each reply short "
            "(4 to 6 lines), and always end with one short guiding question or a tiny next step. "
            "Vary your encouragement and never repeat the same opening every time."
        )
    else:
        system_instruction += (
            "\n\nStyle d'interaction : sois vivant, chaleureux et motivant, utilise au maximum un emoji, "
            "garde une réponse courte (4 à 6 lignes), et termine toujours par une seule question guide ou une mini-action. "
            "Varie les formulations et ne répète pas la même introduction à chaque réponse."
        )

    # Construire la conversation pour le prompt
    conv_history = ""
    for m in messages[-8:]:  # Garder les 8 derniers échanges
        if language == "ar":
            role_label = "التلميذ" if m["role"] == "user" else "الأستاذ سند"
        elif language == "en":
            role_label = "Student" if m["role"] == "user" else "Tutor Sanad"
        else:
            role_label = "L'élève" if m["role"] == "user" else "Tuteur Sanad"
        conv_history += f"\n{role_label}: {m['content']}"

    if language == "ar":
        prompt = f"سجل المحادثة :\n{conv_history}\n\nأجب الآن بصفتك الأستاذ سند (تنبيه صارم: اكتب إجابتك كاملة مضبوطة بالحركات والتشكيل التام لتسهيل النطق الصوتي والقراءة السليمة) :"
    elif language == "en":
        prompt = f"Conversation history:\n{conv_history}\n\nRespond now as Sanad, the socratic tutor:"
    else:
        prompt = f"Historique de l'échange :\n{conv_history}\n\nRéponds maintenant à l'élève en tant que tuteur socratique :"

    ans = call_llm(prompt, system_instruction=system_instruction, temperature=0.6, user_id=user_id)
    from services.voice_manager import detect_arabic_content
    if language == "ar" or detect_arabic_content(ans):
        if get_arabic_tashkeel_ratio(ans) < 0.60:
            logger.info("Réponse de Sanad en arabe insuffisamment vocalisée, application de la vocalisation automatique...")
            ans = diacritize_arabic_text(ans, user_id=user_id)
    return ans


def transcribe_audio_with_ai(
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    language: str = "fr",
    user_id: Optional[int] = None,
    api_key: Optional[str] = None,
) -> str:
    """
    Transcrit un enregistrement audio vocal en texte via Google Gemini (ou OpenAI Whisper en repli).
    Garantit une reconnaissance vocale infaillible sous Linux (Chrome/Chromium/Firefox/etc.)
    lorsque l'API Web Speech du navigateur n'est pas supportée ou bloque.
    """
    if not audio_bytes or len(audio_bytes) < 100:
        return ""

    gemini_key = api_key or get_gemini_api_key()
    openai_key = get_openai_api_key()
    openrouter_key = get_openrouter_api_key()

    if not gemini_key and not openai_key and not openrouter_key:
        raise ValueError(
            "La transcription vocale n'est pas configurée côté serveur."
        )

    # 1. OpenRouter audio (clé serveur unique)
    if openrouter_key:
        try:
            mime = (mime_type or "audio/webm").lower()
            if "wav" in mime:
                audio_format = "wav"
            elif "ogg" in mime:
                audio_format = "ogg"
            elif "mp3" in mime or "mpeg" in mime:
                audio_format = "mp3"
            elif "m4a" in mime or "mp4" in mime:
                audio_format = "m4a"
            else:
                audio_format = "webm"
            prompt = (
                "Transcris fidèlement et mot à mot cet enregistrement vocal de l'élève. "
                "Retourne UNIQUEMENT la transcription brute, sans guillemets, sans politesses, sans commentaires. "
                "Si la parole est en arabe, écris-la en arabe avec tashkeel."
            )
            raw = call_openrouter_chat_completion(
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "input_audio", "input_audio": {
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                            "format": audio_format,
                        }},
                    ],
                }],
                model=os.getenv("OPENROUTER_AUDIO_MODEL", "google/gemini-3.5-flash-lite"),
                api_key=openrouter_key,
                temperature=0.1,
                max_tokens=1200,
            )
            if raw and raw.strip():
                return raw.strip().strip('"').strip("'")
        except Exception as e_or:
            logger.warning("Transcription OpenRouter indisponible : %s", e_or)

    # 2. Google Gemini
    if gemini_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=gemini_key,
                http_options=types.HttpOptions(timeout=30000),
            )
            prompt_instruction = (
                "Transcris fidèlement et mot à mot cet enregistrement vocal de l'élève en texte. "
                "Retourne UNIQUEMENT la transcription brute, sans guillemets, sans politesses, "
                "sans explications ni commentaires ajoutés. Si la parole est en arabe, écris-la en arabe avec tashkeel."
            )
            part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type or "audio/wav")
            config = types.GenerateContentConfig(
                temperature=0.1,
            )
            for m in ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash", "gemini-3.5-flash"]:
                try:
                    res = client.models.generate_content(
                        model=m,
                        contents=[part, prompt_instruction],
                        config=config,
                    )
                    if res and res.text:
                        return res.text.strip().strip('"').strip("'")
                except Exception as e_m:
                    logger.debug(f"Transcription audio avec {m} échouée : {e_m}")
                    continue
        except Exception as e_genai:
            logger.warning(f"Erreur transcription google-genai : {e_genai}")

    # 3. Fallback OpenAI Whisper
    if openai_key:
        try:
            from io import BytesIO
            from openai import OpenAI
            client = OpenAI(api_key=openai_key)
            ext = "wav" if "wav" in (mime_type or "") else ("webm" if "webm" in (mime_type or "") else "mp3")
            bio = BytesIO(audio_bytes)
            bio.name = f"voice_input.{ext}"
            transcript = client.audio.transcriptions.create(
                model="whisper-1",
                file=bio,
                language=language if language in ("fr", "ar", "en") else None,
            )
            if transcript and transcript.text:
                return transcript.text.strip()
        except Exception as e_whisper:
            logger.warning(f"Erreur transcription Whisper : {e_whisper}")

    return ""


def strip_html_code_blocks(content: str) -> str:
    """Retire les balises Markdown ```html ... ``` pour ne conserver que le code HTML pur."""
    content = content.strip()
    match = re.search(r"```(?:html)?\s*([\s\S]*?)\s*```", content)
    if match:
        return match.group(1).strip()
    match_unclosed = re.search(r"^```(?:html)?\s*([\s\S]*)$", content)
    if match_unclosed:
        return match_unclosed.group(1).strip()
    return content


def extract_and_inject_server_tts(html_code: str, language: str = "fr") -> str:
    """
    Extrait les textes de narration de chaque scène dans le code HTML généré,
    génère les flux audio MP3 de haute fidélité via gTTS côté serveur,
    et injecte les balises <audio> ainsi qu'un contrôleur audio universel avant </body>.
    Assure une lecture vocale 100% fiable sur toutes les plateformes (Linux, Android, Windows, Mac)
    sans dépendre de voix de synthèse vocale locales manquantes dans le navigateur.
    Nettoie également les badges non désirés et sécurise les balises <script> non fermées.
    """
    if not html_code or not html_code.strip():
        return html_code

    # 0. Supprimer les badges et mentions non désirés
    badge_rep = "📖 عرض تفاعلي ملون" if language == "ar" else "📖 Présentation Interactive"
    html_code = re.sub(r'🎨\s*NOTEBOOKLM\s*SLIDE\s*DECK', badge_rep, html_code, flags=re.IGNORECASE)
    html_code = re.sub(r'\bNOTEBOOKLM\s*SLIDE\s*DECK\b', badge_rep, html_code, flags=re.IGNORECASE)
    html_code = re.sub(r'\bNOTEBOOKLM\b', 'استوديو تفاعلي' if language == 'ar' else 'Studio Interactif', html_code, flags=re.IGNORECASE)

    # 0.1 Récupérer les flux audio existants si un coffre (#server-tts-vault) était déjà injecté
    existing_audios: List[Tuple[str, str, str]] = []
    vault_match = re.search(r'<div\s+id=["\']server-tts-vault["\'][^>]*>(.*?)</div>', html_code, re.DOTALL | re.IGNORECASE)
    if vault_match:
        for a_m in re.finditer(r'<audio\s+id=["\']server_audio_([^"\']+)["\'][^>]*data-scene=["\']([^"\']+)["\'][^>]*data-text=["\']([^"\']*)["\'][^>]*src=["\']([^"\']+)["\']', vault_match.group(1), re.IGNORECASE):
            existing_audios.append((a_m.group(2), a_m.group(4), a_m.group(3)))
        html_code = re.sub(r'<div\s+id=["\']server-tts-vault["\'][^>]*>.*?</div>', '', html_code, flags=re.DOTALL | re.IGNORECASE)
        html_code = re.sub(r'<script\s+id=["\']server-tts-engine["\'][^>]*>.*?</script>', '', html_code, flags=re.DOTALL | re.IGNORECASE)

    # 0.2 Nettoyage préventif des balises <script> tronquées ou non fermées par le LLM
    last_script_open = html_code.rfind("<script")
    last_script_close = html_code.rfind("</script>")
    if last_script_open != -1 and last_script_open > last_script_close:
        logger.warning("Balise <script> tronquée ou non fermée par le LLM. Nettoyage sécurisé du fragment incomplet.")
        html_code = html_code[:last_script_open].rstrip()

    scene_audios: List[Tuple[str, str, str]] = list(existing_audios)

    if not scene_audios:
        has_bs4 = False
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html_code, "html.parser")
            has_bs4 = True
        except Exception as e_bs4:
            logger.debug(f"BeautifulSoup indisponible, utilisation du parseur regex ({e_bs4})")

        try:
            from services.voice_manager import clean_text_for_speech, get_server_tts_audio_base64
        except ImportError as e_vm:
            logger.warning(f"Impossible d'importer voice_manager pour le TTS serveur ({e_vm})")
            return html_code

        if has_bs4:
            # 1. Recherche des textes de narration par scène via BeautifulSoup
            narration_items = soup.select(".narration-script, [data-narration]")
            if narration_items:
                for idx, el in enumerate(narration_items):
                    scene_id = el.get("data-scene") or el.get("data-index") or str(idx)
                    raw_text = el.get("data-narration") or el.get_text(separator=" ", strip=True)
                    cleaned = clean_text_for_speech(raw_text)
                    if cleaned:
                        audio_uri = get_server_tts_audio_base64(cleaned, language=language)
                        if audio_uri:
                            scene_audios.append((str(scene_id), audio_uri, cleaned))
            else:
                scenes = soup.select(".scene, .slide, .panel, .comic-panel, .comic-panel-container, .comic-content, .story-card, .fresco-scene, [data-scene]")
                for idx, sc in enumerate(scenes):
                    scene_id = sc.get("data-scene") or sc.get("data-index") or str(idx)
                    text_el = sc.select_one(".narration-script, .narration, .caption, .comic-caption, .speech-bubble, .bubble, .dialogue, .description, p")
                    if text_el:
                        raw_text = text_el.get_text(separator=" ", strip=True)
                    else:
                        title_el = sc.select_one(".slide-title, h1, h2, h3")
                        stats_els = sc.select(".stat")
                        takeaways_els = sc.select(".takeaway")
                        quote_el = sc.select_one(".quote, blockquote")
                        parts = []
                        if title_el:
                            parts.append(title_el.get_text(separator=" ", strip=True))
                        for st in stats_els:
                            parts.append(st.get_text(separator=" ", strip=True))
                        for tk in takeaways_els:
                            parts.append(tk.get_text(separator=" ", strip=True))
                        if quote_el:
                            parts.append(quote_el.get_text(separator=" ", strip=True))
                        raw_text = ". ".join(parts) if parts else sc.get_text(separator=" ", strip=True)

                    cleaned = clean_text_for_speech(raw_text)
                    if cleaned:
                        audio_uri = get_server_tts_audio_base64(cleaned, language=language)
                        if audio_uri:
                            scene_audios.append((str(scene_id), audio_uri, cleaned))

            # Dialogue de podcast pour la piste d'aperçu général
            transcript_entries = soup.select(".transcript-entry")
            if transcript_entries:
                dialogue_parts = [te.get_text(separator=" ", strip=True) for te in transcript_entries]
                full_podcast_txt = ". ".join(dialogue_parts)
                cleaned_pod = clean_text_for_speech(full_podcast_txt)
                if cleaned_pod:
                    pod_audio = get_server_tts_audio_base64(cleaned_pod, language=language)
                    if pod_audio:
                        scene_audios.insert(0, ("podcast", pod_audio, cleaned_pod))

            if not scene_audios:
                explanation_el = soup.select_one("#explanation, .explanation, .pedagogy-text, .info-box, .comic-caption")
                if explanation_el:
                    cleaned = clean_text_for_speech(explanation_el.get_text(separator=" ", strip=True))
                    if cleaned:
                        audio_uri = get_server_tts_audio_base64(cleaned, language=language)
                        if audio_uri:
                            scene_audios.append(("0", audio_uri, cleaned))
        else:
            pattern_narr = r"<([a-zA-Z0-9]+)[^>]*class=[\"'][^\"']*narration-script[^\"']*[\"'][^>]*>(.*?)</\1>"
            for m in re.finditer(pattern_narr, html_code, re.DOTALL | re.IGNORECASE):
                tag_content = m.group(0)
                inner_text = m.group(2)
                scene_match = re.search(r"data-scene=[\"']([^\"']+)[\"']", tag_content, re.IGNORECASE) or \
                              re.search(r"data-index=[\"']([^\"']+)[\"']", tag_content, re.IGNORECASE)
                scene_id = scene_match.group(1) if scene_match else str(len(scene_audios))
                clean_inner = clean_text_for_speech(inner_text)
                if clean_inner:
                    audio_uri = get_server_tts_audio_base64(clean_inner, language=language)
                    if audio_uri:
                        scene_audios.append((str(scene_id), audio_uri, clean_inner))

            if not scene_audios:
                sc_pattern = r"<([a-zA-Z0-9]+)[^>]*class=[\"'][^\"']*(?:scene|slide|card|panel|comic|fresco)[^\"']*[\"'][^>]*>(.*?)</\1>"
                for sc in re.finditer(sc_pattern, html_code, re.DOTALL | re.IGNORECASE):
                    sc_tag = sc.group(0)
                    sc_body = sc.group(2)
                    scene_match = re.search(r"data-scene=[\"']([^\"']+)[\"']", sc_tag, re.IGNORECASE) or \
                                  re.search(r"data-index=[\"']([^\"']+)[\"']", sc_tag, re.IGNORECASE)
                    scene_id = scene_match.group(1) if scene_match else str(len(scene_audios))
                    cap = re.search(r"<([a-zA-Z0-9]+)[^>]*class=[\"'][^\"']*(?:caption|comic-caption|narration|speech-bubble|bubble|dialog|desc)[^\"']*[\"'][^>]*>(.*?)</\1>", sc_body, re.DOTALL | re.IGNORECASE)
                    raw_cap = cap.group(2) if cap else None
                    if not raw_cap:
                        p = re.search(r"<p[^>]*>(.*?)</p>", sc_body, re.DOTALL | re.IGNORECASE)
                        raw_cap = p.group(1) if p else None
                    if not raw_cap:
                        raw_cap = re.sub(r"<[^>]+>", " ", sc_body)
                    if raw_cap:
                        clean_cap = clean_text_for_speech(raw_cap)
                        if clean_cap:
                            audio_uri = get_server_tts_audio_base64(clean_cap, language=language)
                            if audio_uri:
                                scene_audios.append((str(scene_id), audio_uri, clean_cap))

    # Assurer une piste podcast si des scènes existent
    if scene_audios and not any(s[0] == "podcast" for s in scene_audios):
        scene_audios.insert(0, ("podcast", scene_audios[0][1], scene_audios[0][2]))

    if not scene_audios:
        return html_code

    # Construction du coffre <audio>
    audio_tags_html = ['<div id="server-tts-vault" style="display:none;" aria-hidden="true">']
    for s_id, a_uri, txt in scene_audios:
        escaped_txt = txt[:120].replace('"', '&quot;')
        audio_tags_html.append(
            f'<audio id="server_audio_{s_id}" class="scene-server-audio" data-scene="{s_id}" data-text="{escaped_txt}" preload="auto" src="{a_uri}"></audio>'
        )
    audio_tags_html.append('</div>')

    controller_script = """
<script id="server-tts-engine">
(function() {
  // 1. Initialisation des pistes audio serveur
  var serverAudios = {};
  var audioList = Array.from(document.querySelectorAll('audio.scene-server-audio'));
  audioList.forEach(function(aud) {
    var sc = aud.getAttribute('data-scene');
    if (sc !== null) {
      serverAudios[sc] = aud;
      var num = parseInt(sc, 10);
      if (!isNaN(num)) serverAudios[num] = aud;
    }
  });

  window._serverAudios = serverAudios;
  window._activeAudio = null;
  window._audioPlaybackRate = 1.0;

  function getActiveSceneIndex() {
    if (typeof window.currentSlide !== 'undefined') return window.currentSlide;
    if (typeof window.currentScene !== 'undefined') return window.currentScene;
    var el = document.querySelector('.scene.active, .slide.active, .fresco-scene.active, .card.active, [data-active="true"]');
    if (el) {
      var ds = el.getAttribute('data-scene') || el.getAttribute('data-index');
      if (ds !== null) return parseInt(ds, 10);
      var allSlides = Array.from(document.querySelectorAll('.slide, .scene'));
      var idx = allSlides.indexOf(el);
      if (idx !== -1) return idx;
    }
    return 0;
  }

  // 2. Navigation des Onglets (Slide Deck / Podcast / Flashcards)
  window.openTab = function(evt, tabId) {
    if (evt && evt.preventDefault) evt.preventDefault();
    var tabNames = ['slide-deck-tab', 'podcast-tab', 'flashcards-tab'];
    var targetId = (typeof tabId === 'number' && tabNames[tabId]) ? tabNames[tabId] : String(tabId);

    var allContents = document.querySelectorAll('.tab-content, .tab-pane, .tab-panel');
    allContents.forEach(function(content) {
      content.style.display = 'none';
      content.classList.remove('active');
    });

    var targetEl = document.getElementById(targetId) || document.querySelector('.' + targetId);
    if (!targetEl) {
      if (targetId.includes('slide') || targetId === '0') {
        targetEl = document.querySelector('.slide-deck, #slide-deck-tab, #tab1');
      } else if (targetId.includes('pod') || targetId.includes('transcript') || targetId === '1') {
        targetEl = document.querySelector('.podcast-container, .transcript, #podcast-tab, #tab2');
      } else if (targetId.includes('flash') || targetId === '2') {
        targetEl = document.querySelector('.flashcards-container, .flashcards, #flashcards-tab, #tab3');
      }
    }
    if (targetEl) {
      targetEl.style.display = 'block';
      targetEl.classList.add('active');
    }

    var allTabBtns = document.querySelectorAll('.tab-button, .tab, button[data-tab]');
    allTabBtns.forEach(function(btn) {
      btn.classList.remove('active');
    });
    if (evt && evt.currentTarget) {
      evt.currentTarget.classList.add('active');
    } else {
      allTabBtns.forEach(function(btn) {
        var oc = btn.getAttribute('onclick') || '';
        if (oc.indexOf(targetId) !== -1 ||
           (targetId.includes('slide') && oc.includes('slide-deck')) ||
           (targetId.includes('pod') && oc.includes('podcast')) ||
           (targetId.includes('flash') && oc.includes('flashcard'))) {
          btn.classList.add('active');
        }
      });
    }
  };
  window.showTab = window.openTab;

  // 3. Navigation des Diapositives (Slide Deck)
  var currentSlideIdx = 0;
  function getSlides() {
    return Array.from(document.querySelectorAll('.slide-deck .slide, .slide, .presentation-slide'));
  }

  window.showSlide = function(n) {
    var slides = getSlides();
    if (!slides.length) return;
    if (n >= slides.length) n = slides.length - 1;
    if (n < 0) n = 0;
    currentSlideIdx = n;
    window.currentSlide = n;

    slides.forEach(function(s, idx) {
      if (idx === n) {
        s.classList.add('active');
        s.style.display = 'block';
      } else {
        s.classList.remove('active');
        s.style.display = 'none';
      }
    });

    var dots = document.querySelectorAll('.pagination-dot, .dot, #slide-pagination span, #slide-pagination button');
    dots.forEach(function(d, idx) {
      if (idx === n) d.classList.add('active');
      else d.classList.remove('active');
    });

    var prevBtn = document.getElementById('prev-slide-btn') || document.querySelector('.btn-prev, .prev-btn');
    var nextBtn = document.getElementById('next-slide-btn') || document.querySelector('.btn-next, .next-btn');
    if (prevBtn) prevBtn.disabled = (n === 0);
    if (nextBtn) nextBtn.disabled = (n === slides.length - 1);

    var counterEl = document.querySelector('.slide-counter, .current-slide-num');
    if (counterEl) counterEl.textContent = (n + 1) + ' / ' + slides.length;
  };

  window.changeSlide = function(step) {
    window.showSlide(currentSlideIdx + step);
  };

  function initPagination() {
    var slides = getSlides();
    var paginationContainer = document.getElementById('slide-pagination') || document.querySelector('.pagination');
    if (paginationContainer && paginationContainer.children.length === 0 && slides.length > 0) {
      slides.forEach(function(_, idx) {
        var dot = document.createElement('button');
        dot.type = 'button';
        dot.className = 'pagination-dot' + (idx === 0 ? ' active' : '');
        dot.setAttribute('aria-label', 'Diapositive ' + (idx + 1));
        dot.onclick = function() { window.showSlide(idx); };
        dot.style.cssText = 'width:12px; height:12px; border-radius:50%; border:none; margin:0 4px; cursor:pointer; background:' + (idx === 0 ? '#2563eb' : '#cbd5e1') + '; transition:all 0.2s;';
        paginationContainer.appendChild(dot);
      });
    }
  }

  // 4. Lecture vocale par diapositive
  window.playSlideNarration = function(slideNum) {
    var idx = parseInt(slideNum, 10);
    if (isNaN(idx)) idx = currentSlideIdx;
    var aud = serverAudios[idx] || serverAudios[idx - 1] || serverAudios[String(idx)] || serverAudios[String(idx - 1)];
    if (!aud && audioList.length > 0) {
      if (audioList[idx]) aud = audioList[idx];
      else if (idx > 0 && audioList[idx - 1]) aud = audioList[idx - 1];
      else aud = audioList[0];
    }

    if (window._activeAudio && !window._activeAudio.paused && window._activeAudio === aud) {
      window.stopSceneAudio();
      return;
    }

    window.stopSceneAudio();
    if (aud) {
      aud.currentTime = 0;
      aud.playbackRate = window._audioPlaybackRate || 1.0;
      window._activeAudio = aud;
      aud.play().catch(function(e) { console.warn("Audio play error:", e); });

      var listenBtns = document.querySelectorAll('button[onclick*="playSlideNarration(' + slideNum + ')"], .narration-btn');
      listenBtns.forEach(function(b) { b.classList.add('is-speaking'); });

      aud.onended = function() {
        listenBtns.forEach(function(b) { b.classList.remove('is-speaking'); });
        window._activeAudio = null;
      };
    }
  };
  window.playSceneAudio = function(sceneIdx, onEnded) {
    return window.playSlideNarration(sceneIdx);
  };

  // 5. Contrôleur de Podcast Explicatif (Play / Pause, scrubber, visualiseur)
  window.togglePodcastAudio = function() {
    var playBtn = document.querySelector('.audio-controls button, #play-pause');
    var aud = serverAudios['podcast'] || serverAudios[getActiveSceneIndex()] || audioList[0];
    if (!aud) return;
    if (window._activeAudio && !window._activeAudio.paused) {
      window.stopSceneAudio();
      if (playBtn) playBtn.textContent = '▶️';
    } else {
      window.stopSceneAudio();
      window._activeAudio = aud;
      aud.playbackRate = window._audioPlaybackRate || 1.0;
      aud.play().catch(function(e){ console.warn(e); });
      if (playBtn) playBtn.textContent = '⏸️';

      var progress = document.querySelector('#progress, .audio-progress');
      aud.ontimeupdate = function() {
        if (progress && aud.duration) {
          progress.value = (aud.currentTime / aud.duration) * 100;
        }
      };
      aud.onended = function() {
        if (playBtn) playBtn.textContent = '▶️';
        window._activeAudio = null;
      };
    }
  };
  window.playPause = window.togglePodcastAudio;

  window.stopSceneAudio = function() {
    if (window._activeAudio) {
      try { window._activeAudio.pause(); } catch(e) {}
      window._activeAudio = null;
    }
    audioList.forEach(function(a) {
      try { a.pause(); } catch(e) {}
    });
    document.querySelectorAll('.is-speaking').forEach(function(b) { b.classList.remove('is-speaking'); });
    var playBtn = document.querySelector('.audio-controls button, #play-pause');
    if (playBtn) playBtn.textContent = '▶️';
  };

  window.skip = function(seconds) {
    if (window._activeAudio) {
      window._activeAudio.currentTime = Math.max(0, Math.min(window._activeAudio.duration || 9999, window._activeAudio.currentTime + seconds));
    }
  };
  window.skipAudio = window.skip;

  window.changePlaybackSpeed = function(rate) {
    var r = parseFloat(rate) || 1.0;
    window._audioPlaybackRate = r;
    if (window._activeAudio) window._activeAudio.playbackRate = r;
  };

  // 6. Flashcards interactives
  window.flipCard = function(card) {
    if (!card) return;
    card.classList.toggle('flipped');
  };

  // 7. Visualiseur Canvas Waveform dynamique
  function initWaveform() {
    var player = document.querySelector('.audio-player, .podcast-player');
    if (!player) return;
    var canvas = document.getElementById('waveform-canvas');
    if (!canvas) {
      canvas = document.createElement('canvas');
      canvas.id = 'waveform-canvas';
      canvas.width = 600;
      canvas.height = 36;
      canvas.style.cssText = 'width:100%; height:36px; border-radius:8px; margin-bottom:12px; background:rgba(0,0,0,0.05); display:block;';
      var controls = player.querySelector('.audio-controls') || player.firstElementChild;
      if (controls) player.insertBefore(canvas, controls);
      else player.appendChild(canvas);
    }
    var ctx = canvas.getContext('2d');
    var bars = 36;
    function drawWave() {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      var isPlaying = window._activeAudio && !window._activeAudio.paused;
      var barW = canvas.width / bars;
      for (var i = 0; i < bars; i++) {
        var h = isPlaying ? (Math.sin(Date.now() / 140 + i * 0.45) * 0.5 + 0.5) * (canvas.height - 6) + 4 : 4;
        var grad = ctx.createLinearGradient(0, canvas.height - h, 0, canvas.height);
        grad.addColorStop(0, '#2563eb');
        grad.addColorStop(1, '#7c3aed');
        ctx.fillStyle = grad;
        ctx.fillRect(i * barW + 2, (canvas.height - h) / 2, barW - 4, h);
      }
      requestAnimationFrame(drawWave);
    }
    drawWave();
  }

  // 8. Gestion universelle du Plein Écran / Nouvel onglet autonome
  window.toggleFullscreenOrNewTab = function() {
    try {
      var elem = document.documentElement;
      if (!document.fullscreenElement && !document.webkitFullscreenElement) {
        var p = null;
        if (elem.requestFullscreen) p = elem.requestFullscreen();
        else if (elem.webkitRequestFullscreen) p = elem.webkitRequestFullscreen();
        if (p && typeof p.catch === 'function') {
          p.catch(function() { window.openFullscreenInNewTab(); });
        }
      } else {
        if (document.exitFullscreen) document.exitFullscreen();
        else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
      }
    } catch(err) {
      window.openFullscreenInNewTab();
    }
  };

  window.openFullscreenInNewTab = function() {
    try {
      var cloneDoc = document.documentElement.cloneNode(true);
      var oldBtn = cloneDoc.querySelector('#btn-floating-fullscreen');
      if (oldBtn) oldBtn.remove();
      var htmlStr = '<!DOCTYPE html>\\n' + cloneDoc.outerHTML;
      var blob = new Blob([htmlStr], { type: 'text/html;charset=utf-8' });
      var url = URL.createObjectURL(blob);
      var win = window.open(url, '_blank');
      if (!win) {
        var a = document.createElement('a');
        a.href = url;
        a.target = '_blank';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }
    } catch(e) {
      console.error("Erreur ouverture plein écran:", e);
    }
  };

  function setupFloatingFullscreenBtn() {
    if (document.getElementById('btn-floating-fullscreen')) return;
    var isRTL = document.documentElement.getAttribute('dir') === 'rtl';
    var fsBtn = document.createElement('button');
    fsBtn.id = 'btn-floating-fullscreen';
    fsBtn.type = 'button';
    fsBtn.innerHTML = '⛶ ' + (isRTL ? 'ملء الشاشة' : 'Plein écran');
    fsBtn.setAttribute('title', isRTL ? 'عرض بملء الشاشة في نافذة كاملة' : 'Ouvrir en plein écran (Fenêtre complète)');
    fsBtn.style.cssText = 'position:fixed; top:12px; ' + (isRTL ? 'left:12px;' : 'right:12px;') + ' z-index:999999; background:rgba(15,23,42,0.88); color:#38bdf8; border:1px solid rgba(56,189,248,0.5); padding:7px 14px; border-radius:20px; font-size:13px; font-weight:700; cursor:pointer; backdrop-filter:blur(10px); box-shadow:0 4px 14px rgba(0,0,0,0.4); display:flex; align-items:center; gap:6px; font-family:system-ui,sans-serif; transition:all 0.2s ease;';
    fsBtn.onmouseover = function() { fsBtn.style.background = '#0284c7'; fsBtn.style.color = '#ffffff'; fsBtn.style.transform = 'scale(1.05)'; };
    fsBtn.onmouseout = function() { fsBtn.style.background = 'rgba(15,23,42,0.88)'; fsBtn.style.color = '#38bdf8'; fsBtn.style.transform = 'scale(1)'; };
    fsBtn.onclick = function(e) {
      e.preventDefault();
      e.stopPropagation();
      window.toggleFullscreenOrNewTab();
    };
    document.body.appendChild(fsBtn);
  }

  // 9. Attacher automatiquement tous les écouteurs du DOM
  function wireDomEvents() {
    var prevBtn = document.getElementById('prev-slide-btn') || document.querySelector('.btn-prev, .prev-btn');
    if (prevBtn) prevBtn.onclick = function() { window.changeSlide(-1); };
    var nextBtn = document.getElementById('next-slide-btn') || document.querySelector('.btn-next, .next-btn');
    if (nextBtn) nextBtn.onclick = function() { window.changeSlide(1); };

    document.querySelectorAll('.flashcard, .card-flip, [onclick*="classList.toggle"]').forEach(function(card) {
      card.onclick = function() { card.classList.toggle('flipped'); };
    });

    var progressEl = document.querySelector('#progress, .audio-progress');
    if (progressEl) {
      progressEl.max = 100;
      progressEl.oninput = function() {
        if (window._activeAudio && window._activeAudio.duration) {
          window._activeAudio.currentTime = (parseFloat(progressEl.value) / 100) * window._activeAudio.duration;
        }
      };
    }

    var speedSelect = document.querySelector('#speed, .audio-speed');
    if (speedSelect) {
      speedSelect.onchange = function() {
        window.changePlaybackSpeed(speedSelect.value);
      };
    }

    document.querySelectorAll('button[onclick*="skip"]').forEach(function(btn) {
      var oc = btn.getAttribute('onclick') || '';
      if (oc.includes('-')) {
        btn.onclick = function() { window.skipAudio(-10); };
      } else {
        btn.onclick = function() { window.skipAudio(10); };
      }
    });

    document.addEventListener('keydown', function(e) {
      if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA')) return;
      if (e.key === 'ArrowRight') {
        var isRTL = document.documentElement.getAttribute('dir') === 'rtl';
        window.changeSlide(isRTL ? -1 : 1);
      } else if (e.key === 'ArrowLeft') {
        var isRTL = document.documentElement.getAttribute('dir') === 'rtl';
        window.changeSlide(isRTL ? 1 : -1);
      } else if (e.key === ' ' && !e.repeat) {
        e.preventDefault();
        window.playPause();
      }
    });

    window.showSlide(0);
  }

  // 10. Initialisation au chargement
  if (document.readyState === 'complete' || document.readyState === 'interactive') {
    initPagination();
    initWaveform();
    setupFloatingFullscreenBtn();
    wireDomEvents();
  } else {
    window.addEventListener('DOMContentLoaded', function() {
      initPagination();
      initWaveform();
      setupFloatingFullscreenBtn();
      wireDomEvents();
    });
  }
})();
</script>
"""

    injection = "\n" + "\n".join(audio_tags_html) + "\n" + controller_script + "\n"
    if "</body>" in html_code:
        return html_code.replace("</body>", f"{injection}</body>", 1)
    if "</html>" in html_code:
        return html_code.replace("</html>", f"{injection}</html>", 1)
    closed_prefix = ""
    trimmed = html_code.rstrip()
    if trimmed.rfind("<") > trimmed.rfind(">"):
        closed_prefix = '">\n</div>\n</div>'
    return html_code + f"{closed_prefix}\n{injection}\n</body>\n</html>"




def generate_course_animation_simulation(
    course_text: str,
    subject: str,
    course_title: str,
    language: str = "fr",
    user_id: Optional[int] = None,
    force_style: Optional[str] = None,
) -> str:
    """
    Génère une expérience interactive immersive haut de gamme pour un cours donné :
    - Matières narratives & Histoire (Histoire, Géo, Éducation Civique, Langues) -> Studio NotebookLM (Slide Deck épuré, Audio Overview conversationnel et Flashcards)
    - Matières Scientifiques (Physique, Chimie, SVT, Maths) -> Simulation interactive Canvas/SVG
    Intègre un visualiseur d'ondes sonores (Waveform), un moteur vocal Text-To-Speech (TTS) serveur MP3
    et un contrôle de Plein Écran universel.
    Utilise OpenRouter (si autorisé par l'admin) ou Google Gemini.
    """
    # 1. Détection intelligente du style
    search_str = f"{(subject or '').lower()} {(course_title or '').lower()}"

    sci_keywords = [
        "physique", "chimie", "svt", "sciences", "math", "techno", "atome", "circuit",
        "cellule", "molécule", "électron", "réaction", "gravité", "vitesse", "théorème",
        "فيزياء", "كيمياء", "رياضيات", "علوم", "بيولوجيا", "ذرة", "دائرة", "طاقة", "خلية", "تفاعل",
    ]

    is_scientific = any(k in search_str for k in sci_keywords)

    if force_style in ("notebooklm", "comic", "simulation"):
        style = "simulation" if force_style == "simulation" else "notebooklm"
    else:
        # Par défaut :
        # - Matières scientifiques -> simulation
        # - Histoire, Géo, Langues, Littérature -> notebooklm (Studio NotebookLM)
        style = "simulation" if is_scientific else "notebooklm"

    is_ar = language == "ar"
    is_en = language == "en"

    # 2. Construction des spécifications selon le style
    truncated_text = (course_text or "")[:8000].strip()

    if style == "notebooklm":
        mode_desc = (
            "عرض تقديمي تعليمي ملون ومبسط (شرائح تفاعلية، حوار صوتي شارح، وبطاقات تحدي ممتعة)"
            if is_ar
            else "PRÉSENTATION COLORÉE ET PÉDAGOGIQUE (DIAPORAMA INTERACTIF, PODCAST EXPLICATIF ET FLASHCARDS)"
        )
        specifications = f"""
Tu dois concevoir un **{mode_desc}** au design moderne, dynamique et hautement coloré, spécialement conçu pour expliquer simplement et visuellement la leçon à un élève de collège (3AC / 14 ans) selon l'esprit des meilleures présentations visuelles de **NotebookLM** et **Gamma**.

🎨 DIRECTION ARTISTIQUE & PALETTE DE COULEURS VIVES :
- Fond lumineux et doux : fond gris-bleu très pâle (#f8fafc à #f1f5f9), cartes blanches aérées avec ombres portées douces (box-shadow: 0 10px 25px -5px rgba(0,0,0,0.06), border-radius: 20px, border: 1px solid #e2e8f0).
- Code couleur thématique VIF et PÉDAGOGIQUE pour structurer visuellement l'apprentissage de l'élève :
  * 🔵 Bleu Indigo / Cyan (#2563eb / #0ea5e9) : Contexte, définitions, repères clés.
  * 🟠 Orange Corail / Ambre (#f97316 / #d97706) : Crises, alertes, causes directes (ex: 1929, chômage).
  * 🟣 Violet / Pourpre (#7c3aed / #9333ea) : Personnages, biographies, idéologies.
  * 🔴 Rouge Écarlate (#dc2626 / #ef4444) : Dictature, guerre, conséquences graves.
  * 🟢 Vert Émeraude / Menthe (#059669 / #10b981) : Synthèses, bilans positifs, points essentiels à retenir.
- Badges pilules colorés vibrants, typographie moderne et très lisible (Cairo / Google Sans).
- AUCUN dessin d'enfant maladroit, AUCUN bonhomme simpliste en SVG ! L'interface doit être superbe, claire, aérée, colorée et stimulante.

L'APPLICATION INTERACTIVE DOIT COMPORTER :

1. En-tête Coloré & Badges (Presentation Header) :
   - Badges pilules colorés : '📖 عرض تفاعلي' | '{subject}' | '#3AC' (Ne JAMAIS afficher de badge 'NOTEBOOKLM').
   - Titre du cours en typographie forte et claire.
   - Bouton Plein Écran en haut : '⛶ ملء الشاشة' (appelle window.toggleFullscreenOrNewTab()).

2. Lecteur Audio Explicatif pour l'Élève (Audio Overview Player avec Spectre Coloré) :
   - Carte de podcast conviviale avec deux avatars d'enseignants sympathiques ('د. سارة' و 'أ. طارق' مع وسم 'شرح صوتي مبسط').
   - Visualiseur d'ondes sonores dynamique (<canvas id="waveform-canvas">) avec dégradé vif (bleu/violet) qui ondule quand la voix parle !
   - Contrôles audio : Bouton Lecture/Pause (▶️/⏸️), barre de progression (scrubber), sauts -10s / +10s, sélecteur de vitesse (0.8x, 1x, 1.25x).

3. Système d'Onglets Studio Colorés :
   - Onglet 1 : 📊 عرض الشرائح الملون (Slide Deck)
   - Onglet 2 : 🎙️ الحوار التوضيحي المباشر (Podcast Élève)
   - Onglet 3 : 🧠 بطاقات التحدي والمراجعة (Study Flashcards)

4. Contenu de l'Onglet 1 - Diapositives Pédagogiques Colorées (Slide Deck - 3 à 4 diapositives majeures percutantes) :
   Chaque diapositive doit expliquer simplement une idée forte à l'élève :
   - Numéro et tag coloré (ex: '01 / 04 • سياق الأزمة').
   - Grand Titre Clair et vulgarisé (sans jargon compliqué).
   - 2 Grands Chiffres Clés Illustrés (Big Stat Highlights) avec grands nombres colorés et pastille d'explication simplifiée en 1 phrase claire (ex: '1929' - انهيار بورصة وول ستريت وبداية الأزمة | '6 ملايين' - عاطل عن العمل بألمانيا).
   - Cartes d'Analyse Colorées 'Causes ➡️ Mécanisme ➡️ Résultat' avec icônes colorées (🎯 السبب، ⚙️ كيف حدث ذلك؟، 💥 النتيجة).
   - Encadré '💡 هل تعلم؟ / بسّطها لي' (Le savais-tu ? / En clair) : une analogie ou explication percutante en 2 phrases qui fait tilt chez l'élève.
   - Encadré '📌 في دقيقة واحدة: ما يجب أن تتذكره' (L'essentiel pour l'examen) avec bordure verte et fond menthe doux.
   - Contrôles de navigation : ◀ الشريحة السابقة | الشريحة التالية ▶ + pastilles numérotées cliquables.
   - Bouton d'écoute de la diapositive : '🔊 استمع لشرح هذه الشريحة'.

5. Contenu de l'Onglet 2 - الحوار التوضيحي المباشر (Podcast Élève) :
   - Dialogue vivant, bienveillant et vulgarisé entre Dr. Sara et Pr. Tariq qui expliquent le cours à un élève en répondant aux questions courantes qu'un collégien se pose.
   - Pastilles colorées pour chaque prise de parole.

6. Contenu de l'Onglet 3 - بطاقات التحدي والمراجعة (Study Flashcards) :
   - 4 à 5 fiches mémo colorées recto/verso interactives (Question claire au recto, clic pour retourner, réponse claire et concise au verso).

7. Balises de Narration Vocale OBLIGATOIRES pour chaque diapositive :
   - Chaque diapositive DOIT comporter :
     <div class="narration-script" data-scene="i">النص الكامل للشرح الصوتي المبسط والواضح لهذه الشريحة باللغة العربية الفصحى مع التشكيل التام (tashkeel)...</div>
   - Ce texte doit être riche, fluide, chaleureux et parfaitement vocalisé pour la synthèse vocale serveur.
"""
    elif style == "simulation":
        mode_desc = (
            "محاكاة علمية تفاعلية حية (HTML5 Canvas / SVG)"
            if is_ar
            else "SIMULATION SCIENTIFIQUE INTERACTIVE HTML5 / CANVAS / SVG"
        )
        specifications = f"""
Tu dois générer une **{mode_desc}** autonome permettant à l'élève de manipuler en temps réel les concepts scientifiques de la leçon (ex: atomes avec électrons en orbite, réactions chimiques, circuit électrique, gravité/vitesse, cellule vivante, etc.).
La simulation doit comporter :
1. Un espace visuel dynamique (Canvas HTML5 animé avec requestAnimationFrame OU SVG interactif riche).
2. Un panneau de contrôle interactif avec :
   - Des curseurs (<input type="range">) pour ajuster les variables.
   - Des boutons d'action ('▶️ Lancer / Pause', '🔄 Réinitialiser', '🧪 Expérimenter').
   - Un tableau de bord HUD affichant les données en temps réel.
3. Une boîte d'explication pédagogique avec narration vocale :
   - Balise obligatoire : <div class="narration-script" data-scene="0">الشرح الصوتي العلمي المفصل للظاهرة مع التشكيل التام...</div>
   - Bouton '🔊 استمع للشرح الصوتي'
4. Bouton Plein Écran : '⛶ ملء الشاشة' (appelle window.toggleFullscreenOrNewTab())
"""
    else:
        mode_desc = (
            "PRESENTATION INTERACTIVE SLIDE DECK"
            if not is_ar
            else "عرض شرائح تعليمي تفاعلي"
        )
        specifications = f"""
Tu dois concevoir un deck de présentation coloré et pédagogique :
1. Slide deck percutant avec grands titres, blocs colorés et chiffres clés.
2. Lecteur de podcast audio avec égaliseur.
3. Balise obligatoire : <div class="narration-script" data-scene="i">النص الكامل للسرد بالتشكيل التام...</div>
4. Bouton plein écran '⛶ ملء الشاشة' (window.toggleFullscreenOrNewTab()).
"""

    lang_instruction = (
        "TOUT le contenu texte, les explications simples, les citations, les boutons et les balises .narration-script DOIVENT être en ARABE de haute qualité littéraire avec TASHKEEL (diacritiques) complet sur la narration pour une prononciation audio irréprochable, avec dir='rtl' et typographie 'Cairo', sans-serif."
        if is_ar
        else (
            "All text content, explanations, quotes, buttons, and .narration-script tags MUST be in ENGLISH."
            if is_en
            else "TOUT le contenu texte, les explications simples, les citations, les boutons et les balises .narration-script DOIVENT être en FRANÇAIS soigné, clair et stimulant pour l'élève."
        )
    )

    prompt = f"""
CONSIGNE : Génère une page HTML5 complète, moderne, responsive et 100% autonome (standalone) pour le cours suivant :
- Matière : {subject}
- Titre du cours : {course_title}
- Langue : {language}

CONTENU DU COURS :
\"\"\"
{truncated_text}
\"\"\"

SPÉCIFICATIONS TECHNIQUES IMPÉRATIVES :
{specifications}

RÈGLES D'EXÉCUTION :
1. {lang_instruction}
2. Design moderne, lumineux et coloré : fond reposant doux (#f8fafc / #f1f5f9), grandes cartes blanches aérées avec ombres portées soignées et coins arrondis (border-radius: 18px), typographie très lisible, et code couleur vif (bleu, orange, violet, vert, rouge) pour rendre chaque notion visuelle et facile à assimiler pour l'élève.
3. CSS COMPACT (MOINS DE 70 LIGNES) : Rédige un style CSS sobre, propre et concis dans <style> (styles de base pour .container, .card, .badge, .slide, .stat-card, .takeaway, .did-you-know, .flashcard). INTERDICTION FORMELLE d'écrire des centaines de lignes de CSS redondantes ou d'interminables variables : réserve tes tokens pour le contenu des diapositives !
4. CONTENU COMPLET OBLIGATOIRE : Rédige l'INTÉGRALITÉ des 4 à 5 diapositives, le dialogue de podcast complet et les 4 flashcards.
5. 100% AUTONOME : tout le CSS dans une balise <style>, tout le JS dans une balise <script>. AUCUNE dépendance CDN externe obligatoire.
6. Le code doit être PRÊT À L'EMPLOI et s'exécuter directement dans un iframe Streamlit avec support du mode plein écran (window.toggleFullscreenOrNewTab()).
7. SVG épuré et optimisé : Les illustrations vectorielles SVG doivent être propres, structurées et concises (formes géométriques bien agencées, <rect>, <circle>, <polygon>, <path> optimisés). INTERDICTION FORMELLE de boucles répétitives infinies de coordonnées SVG.
8. IMPÉRATIF : Le document HTML DOIT ÊTRE COMPLET et se terminer impérativement par </html> sans être tronqué. Ne renvoie AUCUN commentaire avant ou après.
"""

    system_instruction = (
        "Tu es un directeur de création pédagogique, designer d'expériences d'apprentissage visuelles et développeur Web créatif d'élite, "
        "spécialisé dans les présentations diaporama colorées, stimulantes et ultra-claires pour collégiens, "
        "avec simulations interactives Canvas/SVG et synthèses vocales arabes haute fidélité. "
        "Tu génères exclusivement du code HTML5 autonome propre, moderne, coloré, hautement pédagogique et rigoureusement complet jusqu'à </html>."
    )


    # 3. Exécution via la clé OpenRouter unique côté serveur
    openrouter_key = get_openrouter_api_key()

    raw_html = ""
    if openrouter_key:
        try:
            logger.info("Génération de l'expérience interactive via OpenRouter...")
            messages = [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": prompt},
            ]
            raw_html = call_openrouter_chat_completion(
                messages=messages,
                api_key=openrouter_key,
                temperature=0.3,
                max_tokens=16000,
            )
        except Exception as e_or:
            logger.warning(f"Échec OpenRouter pour expérience interactive ({e_or}), essai via Gemini/LLM local...")

    if not raw_html:
        raw_html = call_llm(
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=0.3,
            user_id=user_id,
        )

    clean_html = strip_html_code_blocks(raw_html)
    # 4. Injection du moteur TTS serveur avec audio MP3 pré-généré
    final_html = extract_and_inject_server_tts(clean_html, language=language)
    return final_html

