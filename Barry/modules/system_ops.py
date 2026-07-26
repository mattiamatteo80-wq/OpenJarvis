# File: modules/system_ops.py
"""Informazioni di sistema locali (solo stdlib)."""

from __future__ import annotations

import datetime
import logging
import os
import platform
import shutil

logger = logging.getLogger(__name__)

# Mese in italiano per la formattazione della data.
_MONTHS_IT: dict[int, str] = {
    1: "gennaio", 2: "febbraio", 3: "marzo", 4: "aprile",
    5: "maggio", 6: "giugno", 7: "luglio", 8: "agosto",
    9: "settembre", 10: "ottobre", 11: "novembre", 12: "dicembre",
}


def get_system_info() -> str:
    """
    Restituisce una stringa formattata con data/ora, PC, utente e spazio disco.

    Esempio: "Data: 22 luglio 2026, 14:30 | PC: MATTI-PC | Utente: matti | Disco C: libero 125.3 GB"

    Returns:
        Stringa leggibile con i dati di sistema, o messaggio d'errore parziale.
    """
    try:
        now = datetime.datetime.now()
        date_str = f"{now.day} {_MONTHS_IT.get(now.month, 'mese?sconosciuto')} {now.year}, {now.hour:02d}:{now.minute:02d}"
    except (OSError, ValueError) as exc:
        logger.error("Errore lettura data/ora: %s", exc)
        date_str = f"data non disponibile ({exc})"

    try:
        pc_name = platform.node() or "sconosciuto"
    except OSError as exc:
        logger.error("Errore platform.node(): %s", exc)
        pc_name = f"non disponibile ({exc})"

    try:
        user = os.getlogin()
    except OSError:
        # Su alcuni ambienti (es. servizi, container) getlogin() solleva.
        # Fallback robusto sulla variabile d'ambiente USERNAME (Windows) o USER (Unix).
        user = os.environ.get("USERNAME") or os.environ.get("USER") or "sconosciuto"

    try:
        free_gb = shutil.disk_usage("C:/").free / (1024 ** 3)
        disk_str = f"libero {free_gb:.1f} GB"
    except (OSError, ValueError) as exc:
        logger.error("Errore lettura disco C: %s", exc)
        disk_str = f"non disponibile ({exc})"

    info = (
        f"Data: {date_str} | PC: {pc_name} | "
        f"Utente: {user} | Disco C: {disk_str}"
    )
    logger.debug("get_system_info -> %s", info)
    return info
