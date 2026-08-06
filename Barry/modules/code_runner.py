# File: modules/code_runner.py
"""Esecuzione sandbox di codice Python via subprocess."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# Directory sandbox: creata se non esiste, contiene lo script temporaneo.
# Su Windows è "C:\Users\matti\Barry\sandbox"; cross-platform: Path.home().
SANDBOX_DIR: Path = Path(__file__).resolve().parent.parent / "sandbox"
SCRIPT_NAME = "temp_script.py"
EXEC_TIMEOUT_SEC = 15

# Pattern pericolosi (case-insensitive). Match su sottostringa.
# Lista deliberatamente conservativa: blocca solo ciò che è davvero
# pericoloso per un agente che esegue codice non supervisionato.
FORBIDDEN_PATTERNS: tuple[str, ...] = (
    "os.system",
    "subprocess",
    "shutil.rmtree",
    "__import__",
    "eval(",
    "exec(",
)


def _is_dangerous(code: str) -> str | None:
    """
    Controlla se il codice contiene pattern vietati.

    Returns:
        Il primo pattern trovato (in lowercase) o None se sicuro.
    """
    lowered = code.lower()
    for pattern in FORBIDDEN_PATTERNS:
        if pattern in lowered:
            return pattern
    return None


def execute_python(code: str) -> str:
    """
    Esegue codice Python in una sandbox isolata e ne restituisce stdout+stderr.

    Args:
        code: Codice Python da eseguire.

    Returns:
        Output combinato di stdout e stderr, o un messaggio d'errore.
    """
    if not code or not code.strip():
        return "Errore: codice vuoto."

    forbidden = _is_dangerous(code)
    if forbidden is not None:
        logger.warning("Blocco sicurezza: pattern '%s' rilevato nel codice.", forbidden)
        return (
            f"Errore: codice rifiutato per motivi di sicurezza "
            f"(pattern vietato: '{forbidden}')."
        )

    # Prepara la sandbox.
    try:
        SANDBOX_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Impossibile creare sandbox %s: %s", SANDBOX_DIR, exc)
        return f"Errore: impossibile creare la directory sandbox ({exc})."

    script_path = SANDBOX_DIR / SCRIPT_NAME

    try:
        script_path.write_text(code, encoding="utf-8")
    except OSError as exc:
        logger.error("Impossibile scrivere lo script %s: %s", script_path, exc)
        return f"Errore: impossibile scrivere lo script nella sandbox ({exc})."

    try:
        result = subprocess.run(
            [sys.executable, SCRIPT_NAME],
            capture_output=True,
            text=True,
            timeout=EXEC_TIMEOUT_SEC,
            cwd=str(SANDBOX_DIR),
        )
    except subprocess.TimeoutExpired:
        logger.warning("Timeout esecuzione script dopo %ds.", EXEC_TIMEOUT_SEC)
        return f"Errore: script interrotto dopo {EXEC_TIMEOUT_SEC} secondi."
    except FileNotFoundError as exc:
        logger.error("Eseguibile Python non trovato: %s", exc)
        return f"Errore: interprete Python non trovato ({exc})."
    except OSError as exc:
        logger.error("Errore avvio subprocess: %s", exc)
        return f"Errore: impossibile avviare l'esecuzione ({exc})."
    finally:
        # Pulizia: rimuovi sempre lo script temporaneo, anche in caso di errore.
        try:
            if script_path.exists():
                script_path.unlink()
        except OSError as exc:
            logger.warning("Impossibile rimuovere %s: %s", script_path, exc)

    # Combina stdout e stderr in modo leggibile.
    parts: list[str] = []
    if result.stdout:
        parts.append(f"[STDOUT]\n{result.stdout.rstrip()}")
    if result.stderr:
        parts.append(f"[STDERR]\n{result.stderr.rstrip()}")

    output = "\n\n".join(parts) if parts else "(nessun output)"
    if result.returncode != 0:
        output = f"Exit code: {result.returncode}\n{output}"

    logger.debug(
        "Script eseguito: %d caratteri, exit=%d, stdout=%d, stderr=%d.",
        len(code), result.returncode, len(result.stdout), len(result.stderr),
    )
    return output
