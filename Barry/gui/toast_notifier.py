# File: gui/toast_notifier.py
"""Notifiche toast native di Windows per Barry AI OS."""

from __future__ import annotations

import logging

from plyer import notification

logger = logging.getLogger(__name__)

APP_NAME = "Barry AI OS"


def show_toast(title: str, message: str, timeout: int = 5) -> None:
    """
    Mostra una notifica toast nativa di Windows.

    Args:
        title: Titolo della notifica.
        message: Messaggio della notifica.
        timeout: Durata in secondi (default 5).
    """
    try:
        notification.notify(
            title=f"{APP_NAME}: {title}",
            message=message,
            app_icon=None,
            timeout=timeout,
        )
        logger.debug("Toast notificato: %s - %s", title, message)
    except Exception as exc:
        logger.warning("Impossibile mostrare toast: %s", exc)
