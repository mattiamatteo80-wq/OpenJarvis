# File: modules/file_ops.py
"""Operazioni sicure su file locali, confinate nella Home Directory dell'utente (sandbox)."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# Limite di lettura per evitare di saturare la RAM o il contesto di Ollama.
MAX_READ_CHARS = 2000

# Messaggio standardizzato di troncamento.
TRUNCATION_MARKER = f"... [FILE TROPPO LUNGO, TRONCATO A {MAX_READ_CHARS} CARATTERI] ..."

# Home Directory risolta una sola volta (cache module-level per efficienza).
_HOME = Path.home().resolve()


def _is_safe_path(path_str: str) -> Path | None:
    """
    Risolve un percorso e verifica che resti dentro la Home Directory dell'utente.

    Args:
        path_str: Percorso fornito dall'utente (assoluto o relativo).

    Returns:
        Path risoluto se sicuro, None se fuori dalla sandbox o non valido.
    """
    try:
        candidate = Path(path_str)
        if not candidate.is_absolute():
            # I percorsi relativi sono interpretati rispetto alla Home.
            candidate = _HOME / candidate

        resolved = candidate.resolve()

        # Blocco di sicurezza: deve essere sotto la Home Directory.
        if not resolved.is_relative_to(_HOME):
            logger.warning(
                "Blocco sicurezza: '%s' è fuori dalla sandbox (%s).",
                path_str, _HOME,
            )
            return None

        return resolved
    except (OSError, RuntimeError) as exc:
        # Errori di risoluzione (es. symlink circolari, percorsi troppo lunghi).
        logger.error("Impossibile risolvere '%s': %s", path_str, exc)
        return None


def list_directory(path_str: str = ".") -> str:
    """
    Elenca il contenuto di una directory con prefissi [DIR] e [FILE].

    Args:
        path_str: Percorso della directory. Se "." usa la Home Directory.

    Returns:
        Stringa formattata con l'elenco, o messaggio d'errore.
    """
    target = _is_safe_path(path_str)
    if target is None:
        return f"Errore: percorso non consentito o non risolvibile ('{path_str}')."

    if not target.exists():
        return f"Errore: il percorso '{target}' non esiste."

    if not target.is_dir():
        return f"Errore: '{target}' non è una directory."

    try:
        entries = sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError as exc:
        logger.error("Errore lettura directory %s: %s", target, exc)
        return f"Errore: impossibile leggere la directory ({exc})."

    if not entries:
        return f"Directory '{target}' vuota."

    lines: list[str] = [f"Contenuto di '{target}':"]
    for entry in entries:
        prefix = "[DIR] " if entry.is_dir() else "[FILE]"
        try:
            size = "" if entry.is_dir() else f"  ({entry.stat().st_size} bytes)"
        except OSError:
            size = ""
        lines.append(f"  {prefix} {entry.name}{size}")

    result = "\n".join(lines)
    logger.debug("list_directory('%s') -> %d elementi.", path_str, len(entries))
    return result


def write_file(path_str: str, content: str) -> str:
    """
    Scrive contenuto su un file, creando le cartelle padre se mancanti.

    Args:
        path_str: Percorso del file (assoluto o relativo alla Home).
        content: Contenuto da scrivere.

    Returns:
        Messaggio di successo o errore.
    """
    target = _is_safe_path(path_str)
    if target is None:
        return f"Errore: percorso non consentito o non risolvibile ('{path_str}')."

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as exc:
        logger.error("Errore scrittura file %s: %s", target, exc)
        return f"Errore: impossibile scrivere il file ({exc})."

    logger.debug("File scritto: %s (%d caratteri).", target, len(content))
    return f"File scritto con successo: {target} ({len(content)} caratteri)."


def read_file(path_str: str) -> str:
    """
    Legge un file, troncandolo a MAX_READ_CHARS se troppo lungo.

    Args:
        path_str: Percorso del file.

    Returns:
        Contenuto del file (eventualmente troncato), o messaggio d'errore.
    """
    target = _is_safe_path(path_str)
    if target is None:
        return f"Errore: percorso non consentito o non risolvibile ('{path_str}')."

    if not target.exists():
        return f"Errore: il file '{target}' non esiste."

    if not target.is_file():
        return f"Errore: '{target}' non è un file regolare."

    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # File binario o encoding non UTF-8: proviamo a leggere come binario
        # e sostituire i caratteri non decodificabili, per non bloccare del tutto.
        try:
            content = target.read_bytes().decode("utf-8", errors="replace")
            logger.warning("File %s contiene caratteri non UTF-8, decodifica parziale.", target)
        except OSError as exc:
            logger.error("Errore lettura file binario %s: %s", target, exc)
            return f"Errore: impossibile leggere il file ({exc})."
    except OSError as exc:
        logger.error("Errore lettura file %s: %s", target, exc)
        return f"Errore: impossibile leggere il file ({exc})."

    if len(content) > MAX_READ_CHARS:
        truncated = content[:MAX_READ_CHARS] + TRUNCATION_MARKER
        logger.debug(
            "File %s troncato: %d -> %d caratteri.",
            target, len(content), MAX_READ_CHARS,
        )
        return truncated

    logger.debug("File letto: %s (%d caratteri).", target, len(content))
    return content
