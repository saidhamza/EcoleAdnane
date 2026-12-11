"""
Protection des secrets d'API (clés Gemini, OpenAI, OpenRouter, jetons OAuth).

Les secrets sont chiffrés au repos dans SQLite avec Fernet. La clé maître provient de
la variable d'environnement EA_SECRET_KEY, ou à défaut d'un fichier local 0600
storage/.ea_master_key créé automatiquement. Ce fichier n'est jamais inclus dans les
sauvegardes ni dans les exports.

Le module fournit aussi un filtre de journalisation qui masque les clés qui auraient
été glissées dans un message d'erreur ou une trace.
"""

import base64
import hashlib
import logging
import os
import re
import secrets as _secrets
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

ENCRYPTED_PREFIX = "enc:v1:"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
MASTER_KEY_FILE = PROJECT_ROOT / "storage" / ".ea_master_key"

SECRET_SETTING_KEYS = frozenset({
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "OPENROUTER_API_KEY",
    "google_oauth_tokens",
    "google_drive_oauth_tokens",
    "google_drive_refresh_token",
})

SENSITIVE_ENV_KEYS = SECRET_SETTING_KEYS | {
    "EA_SECRET_KEY",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_REDIRECT_URI",
}

_master_cache: Optional[str] = None
_fernet_cache: Any = None

_REDACTION_PATTERNS = (
    re.compile(r"sk-or-v1-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;\"'}]+"),
    re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret)\s*[:=]\s*[\"']?)[^\s,;\"'}]+"),
)


def _read_master_secret() -> str:
    """Retourne la clé maître sans jamais l'exposer dans les logs."""
    global _master_cache
    if _master_cache:
        return _master_cache

    env_value = (os.getenv("EA_SECRET_KEY") or "").strip()
    if not env_value:
        try:
            from dotenv import dotenv_values
            env_value = (dotenv_values(str(PROJECT_ROOT / ".env")).get("EA_SECRET_KEY") or "").strip()
        except Exception:
            env_value = ""
    if env_value:
        _master_cache = env_value
        return _master_cache

    MASTER_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if MASTER_KEY_FILE.exists():
        try:
            value = MASTER_KEY_FILE.read_text(encoding="utf-8").strip()
            if value:
                try:
                    os.chmod(MASTER_KEY_FILE, 0o600)
                except OSError:
                    pass
                _master_cache = value
                return _master_cache
        except OSError as e:
            logger.warning("Lecture impossible du fichier de clé maître : %s", e)

    value = _secrets.token_urlsafe(48)
    try:
        fd = os.open(MASTER_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        existing = MASTER_KEY_FILE.read_text(encoding="utf-8").strip()
        if existing:
            _master_cache = existing
            return _master_cache
        fd = os.open(MASTER_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(value)
    _master_cache = value
    return value


def _get_fernet() -> Any:
    global _fernet_cache
    if _fernet_cache is not None:
        return _fernet_cache

    try:
        from cryptography.fernet import Fernet
    except ImportError as e:
        raise RuntimeError(
            "Le module 'cryptography' est requis pour chiffrer les clés API. "
            "Installez les dépendances avec 'pip install -r requirements.txt'."
        ) from e

    derived = base64.urlsafe_b64encode(hashlib.sha256(_read_master_secret().encode("utf-8")).digest())
    _fernet_cache = Fernet(derived)
    return _fernet_cache


def is_encrypted(value: Optional[str]) -> bool:
    return bool(value) and str(value).startswith(ENCRYPTED_PREFIX)


def encrypt_secret(value: Optional[str]) -> str:
    """Chiffre une valeur ; une valeur déjà chiffrée ou vide est renvoyée inchangée."""
    if not value:
        return value or ""
    text = str(value)
    if is_encrypted(text):
        return text
    token = _get_fernet().encrypt(text.encode("utf-8")).decode("ascii")
    return f"{ENCRYPTED_PREFIX}{token}"


def decrypt_secret(value: Optional[str]) -> Optional[str]:
    """Déchiffre une valeur ; une valeur legacy en clair est renvoyée telle quelle."""
    if not value:
        return value
    text = str(value)
    if not is_encrypted(text):
        return text
    try:
        payload = text[len(ENCRYPTED_PREFIX):].encode("ascii")
        return _get_fernet().decrypt(payload).decode("utf-8")
    except Exception as e:
        logger.error("Impossible de déchiffrer un secret stocké (clé maître changée ?) : %s", e)
        return ""


def redact_secrets(value: Any) -> str:
    """Masque les motifs de clés connus dans un texte destiné aux logs ou à l'UI."""
    text = str(value if value is not None else "")
    for pattern in _REDACTION_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def scrub_environment(environment: Optional[dict] = None) -> dict:
    """Retourne une copie d'environnement sans secrets, pour les sous-processus."""
    source = dict(os.environ if environment is None else environment)
    for key in SENSITIVE_ENV_KEYS:
        source.pop(key, None)
    return source


class SecretRedactionFilter(logging.Filter):
    """Filtre de logging qui retire les secrets des messages et des arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            redacted = redact_secrets(message)
            if redacted != message:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def install_log_redaction() -> None:
    """Installe le filtre sur le logger racine et ses handlers existants."""
    redaction_filter = SecretRedactionFilter()
    root = logging.getLogger()
    if not any(isinstance(f, SecretRedactionFilter) for f in root.filters):
        root.addFilter(redaction_filter)
    for handler in root.handlers:
        if not any(isinstance(f, SecretRedactionFilter) for f in handler.filters):
            handler.addFilter(redaction_filter)
