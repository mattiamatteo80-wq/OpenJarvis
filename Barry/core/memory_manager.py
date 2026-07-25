# File: core/memory_manager.py
"""Gestione del Second Brain: note, contesto, regole e indice BM25."""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path

from rank_bm25 import BM25Okapi

logger = logging.getLogger(__name__)

_TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)


def _normalize(text: str) -> str:
    """Normalizza il testo in lowercase per ricerca case-insensitive."""
    return text.lower().strip()


def _tokenize(text: str) -> list[str]:
    """Estrae token alfanumerici da testo normalizzato (ignora punteggiatura)."""
    return _TOKEN_PATTERN.findall(_normalize(text))


class MemoryManager:
    """Legge e scrive la memoria persistente di Barry (solo filesystem)."""

    def __init__(self, brain_path: str | Path = "./brain") -> None:
        """Inizializza i percorsi del brain e crea le cartelle se mancanti."""
        self.brain_path = Path(brain_path)
        self.notes_path = self.brain_path / "notes"
        self.context_file = self.brain_path / "context.txt"
        self.rules_file = self.brain_path / "rules.txt"

        self.notes_path.mkdir(parents=True, exist_ok=True)
        self.brain_path.mkdir(parents=True, exist_ok=True)

        # Indice BM25 in memoria
        self._bm25: BM25Okapi | None = None
        self._note_texts: list[str] = []
        self._note_paths: list[Path] = []

    def load_context(self) -> str:
        """Legge e restituisce il contenuto di context.txt."""
        try:
            return self.context_file.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            logger.warning("context.txt non trovato, uso valore predefinito.")
            return "Barry è stato inizializzato. In attesa di contesto dall'utente."
        except OSError as exc:
            logger.error("Errore lettura context.txt: %s", exc)
            return ""

    def load_rules(self) -> str:
        """Legge e restituisce il contenuto di rules.txt."""
        try:
            return self.rules_file.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            logger.warning("rules.txt non trovato.")
            return ""
        except OSError as exc:
            logger.error("Errore lettura rules.txt: %s", exc)
            return ""

    def save_note(self, content: str) -> Path:
        """
        Salva una nota in brain/notes/ con timestamp nel nome file.

        Returns:
            Percorso del file creato.
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        note_path = self.notes_path / f"note_{timestamp}.txt"

        try:
            note_path.write_text(content.strip() + "\n", encoding="utf-8")
            logger.info("Nota salvata: %s", note_path.name)
            return note_path
        except OSError as exc:
            logger.error("Errore salvataggio nota: %s", exc)
            raise

    def add_rule(self, rule: str) -> None:
        """Aggiunge una regola a rules.txt."""
        rule = rule.strip()
        if not rule:
            raise ValueError("La regola non può essere vuota.")

        try:
            with self.rules_file.open("a", encoding="utf-8") as f:
                f.write(rule + "\n")
            logger.info("Regola aggiunta: %s", rule[:60])
        except OSError as exc:
            logger.error("Errore scrittura rules.txt: %s", exc)
            raise

    def update_context(self, info: str) -> None:
        """Aggiorna context.txt con nuove informazioni."""
        info = info.strip()
        if not info:
            raise ValueError("Il contesto non può essere vuoto.")

        try:
            self.context_file.write_text(info + "\n", encoding="utf-8")
            logger.info("Contesto aggiornato (%d caratteri).", len(info))
        except OSError as exc:
            logger.error("Errore scrittura context.txt: %s", exc)
            raise

    def append_context(self, info: str) -> None:
        """Aggiunge informazioni al contesto esistente senza sovrascriverlo."""
        info = info.strip()
        if not info:
            raise ValueError("Le informazioni non possono essere vuote.")

        current = self.load_context()
        updated = f"{current}\n{info}" if current else info
        self.update_context(updated)

    def list_notes(self) -> list[Path]:
        """Restituisce la lista delle note salvate, ordinate per data."""
        try:
            return sorted(self.notes_path.glob("*.txt"))
        except OSError as exc:
            logger.error("Errore lettura cartella note: %s", exc)
            return []

    def build_index(self) -> int:
        """
        Legge tutte le note .txt, le tokenizza e costruisce l'indice BM25 in memoria.

        Returns:
            Numero di note indicizzate.
        """
        self._bm25 = None
        self._note_texts = []
        self._note_paths = []

        note_files = self.list_notes()
        if not note_files:
            logger.info("Indice BM25: nessuna nota trovata in %s", self.notes_path)
            return 0

        tokenized_corpus: list[list[str]] = []

        for note_path in note_files:
            try:
                content = note_path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                logger.warning("Impossibile leggere %s: %s", note_path.name, exc)
                continue

            if not content:
                continue

            normalized_content = _normalize(content)
            tokens = _tokenize(normalized_content)
            if not tokens:
                continue

            self._note_texts.append(content)
            self._note_paths.append(note_path)
            tokenized_corpus.append(tokens)
            logger.debug(
                "BM25 indicizzata %s: tokens=%s",
                note_path.name,
                tokens[:10],
            )

        if not tokenized_corpus:
            logger.info("Indice BM25: note presenti ma nessun contenuto indicizzabile.")
            return 0

        try:
            self._bm25 = BM25Okapi(tokenized_corpus)
            logger.info("Indice BM25 costruito: %d note indicizzate.", len(tokenized_corpus))
            return len(tokenized_corpus)
        except Exception as exc:
            logger.error("Errore costruzione indice BM25: %s", exc)
            self._bm25 = None
            self._note_texts = []
            self._note_paths = []
            return 0

    def _format_notes(self, indices: list[int]) -> str:
        """Formatta una lista di indici note come stringa di contesto."""
        parts: list[str] = []
        for idx in indices:
            note_name = self._note_paths[idx].name
            note_text = self._note_texts[idx]
            parts.append(f"[Nota: {note_name}]\n{note_text}")
        return "\n\n".join(parts)

    def _fallback_notes(self, top_k: int) -> str:
        """Restituisce le ultime note salvate come contesto di fallback."""
        if not self._note_texts:
            return ""
        start = max(0, len(self._note_texts) - top_k)
        indices = list(range(start, len(self._note_texts)))
        logger.debug(
            "BM25 fallback: uso ultime %d note -> %s",
            len(indices),
            [self._note_paths[i].name for i in indices],
        )
        return self._format_notes(indices)

    def search_notes(self, query: str, top_k: int = 2) -> str:
        """
        Cerca la query nell'indice BM25 e restituisce le note più pertinenti.

        Args:
            query: Testo della domanda dell'utente.
            top_k: Numero massimo di note da restituire.

        Returns:
            Stringa formattata con le note rilevanti, o fallback sulle ultime note.
        """
        if not query.strip():
            return ""

        if self._bm25 is None or not self._note_texts:
            logger.debug("Ricerca BM25: indice non disponibile o vuoto.")
            return ""

        normalized_query = _normalize(query)
        query_tokens = _tokenize(normalized_query)
        evaluated_files = [p.name for p in self._note_paths]

        logger.debug("BM25 query normalizzata: '%s'", normalized_query)
        logger.debug("BM25 query tokens: %s", query_tokens)
        logger.debug("BM25 file valutati: %s", evaluated_files)

        if not query_tokens:
            logger.debug("BM25: nessun token estratto dalla query, uso fallback.")
            return self._fallback_notes(top_k)

        try:
            scores = self._bm25.get_scores(query_tokens)
        except Exception as exc:
            logger.error("Errore ricerca BM25: %s", exc)
            return self._fallback_notes(top_k)

        score_details = [
            f"{self._note_paths[i].name}={float(scores[i]):.4f}"
            for i in range(len(scores))
        ]
        logger.debug("BM25 punteggi (tutti): %s", score_details)

        ranked = sorted(
            enumerate(scores),
            key=lambda item: item[1],
            reverse=True,
        )

        matched_indices = [idx for idx, score in ranked if score > 0][:top_k]
        max_score = float(max(scores)) if len(scores) > 0 else 0.0

        if matched_indices:
            selected_indices = matched_indices
            logger.debug(
                "BM25 match positivi: %s",
                [(self._note_paths[i].name, float(scores[i])) for i in selected_indices],
            )
        elif max_score <= 0:
            logger.debug(
                "BM25: nessun punteggio > 0 (max=%.4f), attivo fallback.",
                max_score,
            )
            return self._fallback_notes(top_k)
        else:
            selected_indices = [idx for idx, _ in ranked[:top_k]]
            logger.debug(
                "BM25: uso top-%d per punteggio (max=%.4f).",
                top_k,
                max_score,
            )

        result = self._format_notes(selected_indices)
        logger.debug(
            "BM25: %d note recuperate per '%s'.",
            len(selected_indices),
            normalized_query[:60],
        )
        return result

    @property
    def index_size(self) -> int:
        """Numero di note attualmente presenti nell'indice BM25."""
        return len(self._note_texts)
