# File: modules/pdf_ops.py
"""Lettura di file PDF locali, con sandbox e troncamento difensivo."""

from __future__ import annotations

import logging

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from modules.file_ops import _is_safe_path

logger = logging.getLogger(__name__)

# Limite testo estratto per evitare di saturare il contesto di Ollama.
MAX_PDF_CHARS = 4000
TRUNCATION_MARKER = "\n\n... [TESTO TRONCATO: {N} caratteri totali, mostrati i primi 4000] ..."


def read_pdf(file_path: str) -> str:
    """
    Estrae il testo da tutte le pagine di un PDF.

    Args:
        file_path: Percorso del file PDF (assoluto o relativo alla Home).

    Returns:
        Testo concatenato delle pagine (eventualmente troncato), o un
        messaggio d'errore leggibile.
    """
    target = _is_safe_path(file_path)
    if target is None:
        return f"Errore: percorso non consentito o non risolvibile ('{file_path}')."

    if not target.exists():
        return f"Errore: il file '{target}' non esiste."

    if not target.is_file():
        return f"Errore: '{target}' non è un file regolare."

    if target.suffix.lower() != ".pdf":
        return f"Errore: '{target}' non è un file PDF (estensione '{target.suffix}')."

    try:
        reader = PdfReader(str(target))
        if reader.is_encrypted:
            logger.warning("PDF criptato, tentativo di decifratura vuota: %s", target)
            # Tentiamo con password vuota; alcuni PDF "criptati" lo consentono.
            try:
                reader.decrypt("")
            except Exception as exc:
                logger.error("PDF criptato e non decifrabile: %s (%s)", target, exc)
                return f"Errore: PDF protetto da password ('{target}')."

        pages_text: list[str] = []
        for i, page in enumerate(reader.pages):
            try:
                pages_text.append(page.extract_text() or "")
            except Exception as exc:
                # Una pagina rotta non deve bloccare l'intero PDF.
                logger.warning("Errore estrazione pagina %d di %s: %s", i, target, exc)
                pages_text.append(f"[Pagina {i} non leggibile: {exc}]")

        full_text = "\n\n".join(pages_text)
    except FileNotFoundError:
        return f"Errore: file non trovato durante l'apertura ('{target}')."
    except PdfReadError as exc:
        logger.error("PDF non leggibile: %s (%s)", target, exc)
        return f"Errore: PDF corrotto o non valido ({exc})."
    except PermissionError as exc:
        logger.error("Permesso negato su %s: %s", target, exc)
        return f"Errore: permesso negato sul file ('{target}')."
    except OSError as exc:
        logger.error("Errore I/O su %s: %s", target, exc)
        return f"Errore: impossibile leggere il PDF ({exc})."

    if len(full_text) > MAX_PDF_CHARS:
        truncated = full_text[:MAX_PDF_CHARS] + TRUNCATION_MARKER.format(N=len(full_text))
        logger.debug(
            "PDF %s troncato: %d -> %d caratteri (%d pagine).",
            target, len(full_text), MAX_PDF_CHARS, len(reader.pages),
        )
        return truncated

    logger.debug(
        "PDF %s letto: %d caratteri (%d pagine).",
        target, len(full_text), len(reader.pages),
    )
    return full_text
