"""
Module de gestion sécurisée de la configuration et des clés API.
Gère la lecture/écriture dans .env et la base de données, ainsi que les tests de connectivité avec découverte dynamique des modèles.
"""

import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from dotenv import dotenv_values, set_key

from models.database import (
    delete_setting,
    delete_user_setting,
    get_connection,
    get_setting,
    get_user_setting,
    set_setting,
    set_user_setting,
)
from services.secret_store import (
    SECRET_SETTING_KEYS,
    decrypt_secret,
    encrypt_secret,
    is_encrypted,
    redact_secrets,
)

logger = logging.getLogger(__name__)
ENV_FILE_PATH = Path(__file__).parent.parent / ".env"


def get_env_path() -> Path:
    """Retourne le chemin vers le fichier .env."""
    return ENV_FILE_PATH


def _blank_env_secret(key: str) -> None:
    """Vide une clé secrète du fichier .env sans laisser sa valeur en clair."""
    try:
        env_path = get_env_path()
        if not env_path.exists():
            return
        set_key(str(env_path), key, "")
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
    except (OSError, PermissionError) as e_env:
        logger.warning("Impossible de nettoyer la clé %s du fichier .env : %s", key, e_env)


def save_global_secret(key: str, value: str) -> None:
    """Stocke un secret global chiffré dans SQLite et retire sa version en clair du .env."""
    clean_value = (value or "").strip()
    if clean_value:
        set_setting(key, encrypt_secret(clean_value))
    else:
        delete_setting(key)
    os.environ[key] = clean_value
    _blank_env_secret(key)


def save_user_secret(user_id: int, key: str, value: str) -> None:
    """Stocke un secret utilisateur chiffré dans SQLite."""
    clean_value = (value or "").strip()
    if clean_value:
        set_user_setting(user_id, key, encrypt_secret(clean_value))
    else:
        delete_user_setting(user_id, key)


def delete_global_secret(key: str) -> None:
    """Supprime un secret global de SQLite, de l'environnement et du .env."""
    delete_setting(key)
    os.environ.pop(key, None)
    _blank_env_secret(key)


def delete_user_secret(user_id: int, key: str) -> None:
    """Supprime un secret utilisateur de SQLite."""
    delete_user_setting(user_id, key)


def get_config_value(key: str, default: Optional[str] = None) -> Optional[str]:
    """
    Récupère une valeur de configuration dans l'ordre de priorité :
    1. Variable d'environnement active (os.environ)
    2. Streamlit Cloud Secrets (st.secrets)
    3. Fichier .env local
    4. Table SQLite settings (déchiffrée si nécessaire)
    5. Valeur par défaut
    """
    val = os.getenv(key)
    if val:
        return val

    try:
        import streamlit as st
        if hasattr(st, "secrets") and key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass

    env_path = get_env_path()
    if env_path.exists():
        try:
            env_dict = dotenv_values(str(env_path))
            val = env_dict.get(key)
            if val:
                return val
        except (OSError, PermissionError) as e_env:
            logger.warning(f"Impossible de lire le fichier d'environnement {env_path} : {e_env}")

    db_val = get_setting(key)
    if db_val:
        if key in SECRET_SETTING_KEYS:
            plain_value = decrypt_secret(db_val)
            if plain_value and not is_encrypted(db_val):
                try:
                    set_setting(key, encrypt_secret(plain_value))
                except Exception as e_migrate:
                    logger.debug("Migration chiffrée différée pour %s : %s", key, e_migrate)
            return plain_value
        return db_val

    return default


def save_config_value(key: str, value: str) -> None:
    """Sauvegarde une valeur non secrète dans .env et dans SQLite."""
    if key in SECRET_SETTING_KEYS:
        save_global_secret(key, value)
        return

    value = value.strip()
    os.environ[key] = value
    set_setting(key, value)

    try:
        env_path = get_env_path()
        if not env_path.exists():
            env_path.touch(mode=0o600)
        set_key(str(env_path), key, value)
        try:
            os.chmod(env_path, 0o600)
        except OSError:
            pass
    except (OSError, PermissionError) as e_env:
        logger.warning(f"Impossible d'écrire dans le fichier d'environnement {env_path} : {e_env}")


def migrate_plaintext_secrets() -> Dict[str, int]:
    """
    Chiffre les anciens secrets encore stockés en clair dans SQLite
    (settings / user_settings). Les variables d'environnement et le fichier .env
    restent la référence serveur pour OPENROUTER_API_KEY et ne sont pas déplacés.
    Retourne uniquement des compteurs, jamais les valeurs.
    """
    stats = {"encrypted": 0, "env_cleaned": 0, "errors": 0}

    placeholders = ",".join("?" for _ in SECRET_SETTING_KEYS)
    keys = tuple(SECRET_SETTING_KEYS)

    try:
        conn = get_connection()
        try:
            rows = conn.execute(
                f"SELECT key, value FROM settings WHERE key IN ({placeholders})", keys
            ).fetchall()
            for row in rows:
                value = row["value"]
                if value and not is_encrypted(value):
                    try:
                        conn.execute(
                            "UPDATE settings SET value = ? WHERE key = ?",
                            (encrypt_secret(decrypt_secret(value)), row["key"]),
                        )
                        stats["encrypted"] += 1
                    except Exception:
                        stats["errors"] += 1
            user_rows = conn.execute(
                f"SELECT user_id, key, value FROM user_settings WHERE key IN ({placeholders})", keys
            ).fetchall()
            for row in user_rows:
                value = row["value"]
                if value and not is_encrypted(value):
                    try:
                        conn.execute(
                            "UPDATE user_settings SET value = ? WHERE user_id = ? AND key = ?",
                            (encrypt_secret(decrypt_secret(value)), row["user_id"], row["key"]),
                        )
                        stats["encrypted"] += 1
                    except Exception:
                        stats["errors"] += 1
            conn.commit()
        finally:
            conn.close()
    except Exception as e_db:
        logger.error("Migration chiffrée des secrets impossible : %s", redact_secrets(e_db))
        stats["errors"] += 1

    # Les variables d'environnement (.env inclus) restent la référence serveur
    # pour OPENROUTER_API_KEY : elles ne sont plus déplacées vers SQLite.
    # Seuls les anciens secrets stockés en base sont chiffrés ci-dessus.
    return stats


def _get_server_config_value(key: str, default: Optional[str] = None) -> Optional[str]:
    """Lit une valeur serveur uniquement : environnement, Streamlit Secrets, .env."""
    value = (os.getenv(key) or "").strip()
    if value:
        return value

    try:
        import streamlit as st
        if hasattr(st, "secrets") and key in st.secrets:
            value = str(st.secrets[key]).strip()
            if value:
                return value
    except Exception:
        pass

    env_path = get_env_path()
    if env_path.exists():
        try:
            value = (dotenv_values(str(env_path)).get(key) or "").strip()
            if value:
                return value
        except (OSError, PermissionError):
            pass
    return default


def get_gemini_api_key() -> Optional[str]:
    """Récupère la clé Gemini globale côté serveur (facultative, transcription audio)."""
    return _get_server_config_value("GEMINI_API_KEY")


def get_user_gemini_api_key(user_id: Optional[int] = None) -> Optional[str]:
    """
    Récupère la clé API Gemini de l'utilisateur actif.
    Stricte étanchéité : si user_id est fourni, cherche EXCLUSIVEMENT
    dans les paramètres individuels de cet utilisateur (aucun fallback système
    pour garantir que chaque élève utilise sa propre clé personnelle).
    """
    if user_id is not None:
        user_key = get_user_setting(user_id, "GEMINI_API_KEY")
        if user_key and user_key.strip():
            plain_value = decrypt_secret(user_key)
            if plain_value and not is_encrypted(user_key):
                try:
                    set_user_setting(user_id, "GEMINI_API_KEY", encrypt_secret(plain_value))
                except Exception:
                    pass
            return plain_value.strip() if plain_value else None
        return None
    return get_gemini_api_key()


def save_user_gemini_api_key(user_id: int, api_key: str) -> None:
    """Enregistre la clé API Gemini individuelle d'un utilisateur, chiffrée au repos."""
    save_user_secret(user_id, "GEMINI_API_KEY", api_key)


def delete_user_gemini_api_key(user_id: int) -> None:
    """Supprime la clé API Gemini personnelle d'un utilisateur."""
    delete_user_secret(user_id, "GEMINI_API_KEY")


def get_openai_api_key() -> Optional[str]:
    """Récupère la clé API OpenAI globale côté serveur (facultative, transcription audio)."""
    return _get_server_config_value("OPENAI_API_KEY")


def get_user_openai_api_key(user_id: Optional[int] = None) -> Optional[str]:
    """
    Récupère la clé API OpenAI de l'utilisateur actif.
    Stricte étanchéité : si user_id est fourni, cherche EXCLUSIVEMENT
    dans les paramètres individuels de cet utilisateur.
    """
    if user_id is not None:
        user_key = get_user_setting(user_id, "OPENAI_API_KEY")
        if user_key and user_key.strip():
            plain_value = decrypt_secret(user_key)
            if plain_value and not is_encrypted(user_key):
                try:
                    set_user_setting(user_id, "OPENAI_API_KEY", encrypt_secret(plain_value))
                except Exception:
                    pass
            return plain_value.strip() if plain_value else None
        return None
    return get_openai_api_key()


def save_user_openai_api_key(user_id: int, api_key: str) -> None:
    """Enregistre la clé API OpenAI individuelle d'un utilisateur, chiffrée au repos."""
    save_user_secret(user_id, "OPENAI_API_KEY", api_key)


def get_openrouter_api_key() -> Optional[str]:
    """
    Récupère la clé API OpenRouter depuis l'environnement du système
    (ou Streamlit Secrets sur le Cloud). Le fichier .env de l'application,
    SQLite et le navigateur ne sont jamais consultés.
    """
    value = (os.getenv("OPENROUTER_API_KEY") or "").strip()
    if value:
        return value

    try:
        import streamlit as st
        if hasattr(st, "secrets") and "OPENROUTER_API_KEY" in st.secrets:
            value = str(st.secrets["OPENROUTER_API_KEY"]).strip()
            if value:
                return value
    except Exception:
        pass

    return None


def save_openrouter_api_key(api_key: str) -> None:
    """Obsolète : les clés OpenRouter sont désormais définies côté serveur uniquement."""
    logger.warning("save_openrouter_api_key ignoré : configurez OPENROUTER_API_KEY dans l'environnement serveur.")


def delete_openrouter_api_key() -> None:
    """Obsolète : supprimez OPENROUTER_API_KEY de l'environnement serveur."""
    logger.warning("delete_openrouter_api_key ignoré : modifiez OPENROUTER_API_KEY dans l'environnement serveur.")


DECOMMISSIONED_OPENROUTER_MODELS = {
    "google/gemini-2.5-flash",
    "google/gemini-2.0-flash-001",
    "google/gemini-2.0-flash",
}
DEFAULT_OPENROUTER_MODEL = "deepseek/deepseek-v4-flash"


def get_openrouter_model() -> str:
    """Retourne le modèle OpenRouter configuré, en remplaçant les modèles retirés du catalogue."""
    val = get_config_value("OPENROUTER_MODEL")
    clean = val.strip() if val and val.strip() else ""
    if not clean or clean in DECOMMISSIONED_OPENROUTER_MODELS:
        if clean:
            logger.warning("Modèle OpenRouter retiré (%s) : bascule sur %s.", clean, DEFAULT_OPENROUTER_MODEL)
        return DEFAULT_OPENROUTER_MODEL
    return clean


def get_openrouter_image_model() -> str:
    """Retourne le modèle image OpenRouter configuré (optionnel)."""
    val = get_config_value("OPENROUTER_IMAGE_MODEL")
    return val if val and val.strip() else "google/gemini-nano-banana-2.1"


def save_openrouter_model(model_name: str) -> None:
    """Enregistre le modèle OpenRouter préféré."""
    save_config_value("OPENROUTER_MODEL", model_name.strip())


def test_user_gemini_connection(user_id: Optional[int] = None, api_key: Optional[str] = None) -> Dict[str, Any]:
    """Teste la connexion avec la clé API Gemini spécifique d'un utilisateur."""
    key = api_key or get_user_gemini_api_key(user_id)
    return test_gemini_connection(key)


def discover_gemini_model(client: Any) -> str:
    """
    Découvre dynamiquement le modèle Gemini le plus adapté disponible pour cette clé API.
    Privilégie les modèles Flash (2.0 ou 1.5) supportant generateContent.
    """
    try:
        available_models: List[str] = []
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                available_models.append(m.name)

        if available_models:
            preferred_order = [
                "gemini-3.5-flash",
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
                "gemini-3-flash-preview",
                "gemini-3.8-flash",
                "gemini-flash-latest",
                "gemini-2.0-flash",
                "gemini-1.5-flash",
            ]
            for pref in preferred_order:
                for m_name in available_models:
                    clean = m_name.replace("models/", "")
                    if pref == clean:
                        return clean

            # Tout modèle Gemini flash disponible
            for m_name in available_models:
                clean = m_name.replace("models/", "")
                if "gemini" in clean.lower() and "flash" in clean.lower():
                    return clean
    except Exception as e:
        logger.warning(f"Impossible de lister les modèles Gemini ({e})")

    # Modèle par défaut standard
    return "gemini-3.5-flash"


def test_gemini_connection(api_key: Optional[str] = None) -> Dict[str, Any]:
    """
    Effectue un test de connexion ("ping") robuste vers l'API Google Gemini.
    Teste les modèles disponibles et enregistre automatiquement le modèle fonctionnel.
    """
    key = api_key or get_gemini_api_key()
    if not key:
        return {
            "success": False,
            "error": "Aucune clé API Gemini renseignée. Veuillez saisir votre clé.",
            "provider": "gemini",
        }

    start_time = time.time()
    last_err = ""

    # Utilisation du SDK officiel moderne google-genai
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=10000))

        # Découverte du modèle
        discovered_model = discover_gemini_model(client)
        candidates = [
            discovered_model,
            "gemini-3.5-flash",
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
            "gemini-3.8-flash",
            "gemini-flash-latest",
        ]
        # Déduplication
        seen = set()
        unique_candidates = [m for m in candidates if not (m in seen or seen.add(m))]

        for model_name in unique_candidates:
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents="Réponds uniquement par: OK",
                )
                elapsed = round(time.time() - start_time, 2)
                reply = (response.text or "").strip()
                # Sauvegarde du modèle fonctionnel en base
                set_setting("GEMINI_ACTIVE_MODEL", model_name)
                return {
                    "success": True,
                    "provider": "gemini",
                    "sdk": "google-genai",
                    "model": model_name,
                    "latency": elapsed,
                    "message": f"Connexion Gemini établie avec succès en {elapsed}s (modèle : '{model_name}') ! Réponse : {reply}",
                }
            except Exception as e_model:
                last_err = str(e_model)
                continue
    except Exception as e_genai:
        last_err = str(e_genai)

    return {
        "success": False,
        "provider": "gemini",
        "error": f"Échec de connexion à Gemini : {redact_secrets(last_err)}",
        "tip": "Vérifiez que votre clé est bien issue de https://aistudio.google.com/api-keys et que le projet est actif.",
    }


def test_openai_connection(api_key: Optional[str] = None) -> Dict[str, Any]:
    """Effectue un test de connexion rapide vers OpenAI."""
    key = api_key or get_openai_api_key()
    if not key:
        return {
            "success": False,
            "error": "Aucune clé API OpenAI renseignée.",
            "provider": "openai",
        }

    start_time = time.time()
    try:
        from openai import OpenAI
        client = OpenAI(api_key=key)
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": "Ping"}],
            max_tokens=5,
        )
        elapsed = round(time.time() - start_time, 2)
        return {
            "success": True,
            "provider": "openai",
            "model": "gpt-4o-mini",
            "latency": elapsed,
            "message": f"Connexion OpenAI établie avec succès en {elapsed}s !",
        }
    except Exception as e:
        return {
            "success": False,
            "provider": "openai",
            "error": f"Échec OpenAI : {redact_secrets(e)}",
        }


def test_openrouter_connection(api_key: Optional[str] = None, model: Optional[str] = None) -> Dict[str, Any]:
    """
    Effectue un test de connexion direct et robuste vers l'API OpenRouter.
    Utilise urllib.request de la bibliothèque standard Python (0 dépendance externe).
    """
    import json
    import urllib.error
    import urllib.request

    key = api_key or get_openrouter_api_key()
    if not key:
        return {
            "success": False,
            "error": "Aucune clé API OpenRouter renseignée. Veuillez saisir la clé administrateur.",
            "provider": "openrouter",
        }

    target_model = model or get_openrouter_model()
    payload = {
        "model": target_model,
        "messages": [{"role": "user", "content": "Ping: Réponds uniquement par OK"}],
        "max_tokens": 10,
    }

    headers = {
        "Authorization": f"Bearer {key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://ecole.code-xpert.net",
        "X-Title": "Ecole Adnane",
        "User-Agent": "EcoleAdnane/1.0",
    }

    start_time = time.time()
    req = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            elapsed = round(time.time() - start_time, 2)
            reply = ""
            if "choices" in data and len(data["choices"]) > 0:
                reply = data["choices"][0].get("message", {}).get("content", "").strip()
            return {
                "success": True,
                "provider": "openrouter",
                "model": target_model,
                "latency": elapsed,
                "message": f"Connexion OpenRouter établie en {elapsed}s avec le modèle '{target_model}' ! Réponse : {reply}",
            }
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="replace")
        return {
            "success": False,
            "provider": "openrouter",
            "error": f"Erreur OpenRouter HTTP {e.code} : {redact_secrets(err_msg)}",
        }
    except Exception as e:
        return {
            "success": False,
            "provider": "openrouter",
            "error": f"Échec de connexion OpenRouter : {redact_secrets(e)}",
        }


def test_active_connection() -> Dict[str, Any]:
    """Teste la connexion active."""
    if get_gemini_api_key():
        return test_gemini_connection()
    elif get_openrouter_api_key():
        return test_openrouter_connection()
    elif get_openai_api_key():
        return test_openai_connection()
    return {
        "success": False,
        "error": "Aucune clé API configurée. Veuillez ajouter votre clé Gemini gratuite dans l'onglet Configuration.",
    }
