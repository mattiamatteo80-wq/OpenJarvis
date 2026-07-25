# File: modules/web_search.py
"""Ricerca web leggera via DuckDuckGo (nessuna API key richiesta)."""

from __future__ import annotations

import logging

from duckduckgo_search import DDGS

logger = logging.getLogger(__name__)


def search_web(query: str, max_results: int = 3) -> str:
    """
    Esegue una ricerca web e restituisce i risultati formattati come testo.

    Args:
        query: Termine o frase da cercare.
        max_results: Numero massimo di risultati da includere.

    Returns:
        Stringa con titolo, snippet e fonte per ogni risultato trovato.
    """
    logger.info("Esecuzione ricerca web per: '%s'", query)

    try:
        results_text: list[str] = []
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))

        if not results:
            return "Nessun risultato trovato per questa ricerca."

        for i, result in enumerate(results, 1):
            title = result.get("title", "Senza titolo")
            snippet = result.get("body", "Nessun snippet disponibile")
            href = result.get("href", "")
            results_text.append(
                f"Risultato {i}:\nTitolo: {title}\nContenuto: {snippet}\nFonte: {href}\n"
            )

        return "\n---\n".join(results_text)

    except Exception as exc:
        logger.error("Errore durante la ricerca web: %s", exc)
        return f"Errore nella ricerca: {exc}."
