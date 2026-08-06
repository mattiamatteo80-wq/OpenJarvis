# File: modules/scheduler.py
"""Scheduler leggero per task periodici in background."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from typing import Callable

logger = logging.getLogger(__name__)


class TaskScheduler:
    """Programma ed esegue task ricorrenti usando threading.Timer."""

    def __init__(self) -> None:
        """Inizializza lo scheduler con liste vuote."""
        self._timers: list[threading.Timer] = []
        self._running = False

    def schedule(
        self,
        func: Callable[[], None],
        interval_seconds: float,
        name: str = "task",
        repeat: bool = True,
    ) -> None:
        """
        Programma un task da eseguire dopo interval_seconds.

        Args:
            func: Funzione da eseguire (senza argomenti).
            interval_seconds: Intervallo in secondi.
            name: Nome descrittivo per il logging.
            repeat: Se True, ripete il task periodicamente.
        """
        def _wrapper() -> None:
            try:
                logger.debug("Esecuzione task '%s' alle %s", name, datetime.now().isoformat())
                func()
            except Exception as exc:
                logger.error("Errore nel task '%s': %s", name, exc)
            finally:
                if repeat and self._running:
                    self.schedule(func, interval_seconds, name, repeat=True)

        timer = threading.Timer(interval_seconds, _wrapper)
        timer.daemon = True
        timer.name = name
        self._timers.append(timer)
        timer.start()
        logger.info(
            "Task '%s' programmato ogni %.0fs (prima esecuzione tra %.0fs).",
            name, interval_seconds, interval_seconds,
        )

    def schedule_at(
        self,
        func: Callable[[], None],
        target_time: datetime,
        name: str = "task_once",
    ) -> None:
        """Programma un task una tantum a un orario specifico."""
        now = datetime.now()
        delay = (target_time - now).total_seconds()
        if delay <= 0:
            logger.warning("Orario '%s' già passato per task '%s'.", target_time, name)
            return

        def _wrapper() -> None:
            try:
                logger.debug("Esecuzione task una tantum '%s'.", name)
                func()
            except Exception as exc:
                logger.error("Errore nel task '%s': %s", name, exc)

        timer = threading.Timer(delay, _wrapper)
        timer.daemon = True
        timer.name = name
        self._timers.append(timer)
        timer.start()
        logger.info("Task '%s' programmato per %s.", name, target_time.isoformat())

    def start(self) -> None:
        """Segnala lo scheduler come attivo."""
        self._running = True
        logger.debug("Scheduler avviato.")

    def stop(self) -> None:
        """Ferma tutti i timer pendenti."""
        self._running = False
        for timer in self._timers:
            timer.cancel()
        self._timers.clear()
        logger.info("Scheduler fermato.")

    @property
    def active_tasks(self) -> int:
        """Numero di timer attualmente registrati."""
        return len(self._timers)
