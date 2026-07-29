# File: core/llm_engine.py
"""Motore LLM locale via Ollama — nessuna API key richiesta.

Supporta due modalità di tool calling:
1. Tool calling nativo Ollama (campo `tools` nel payload) — preferito.
2. System prompt testuale + parser JSON a bilanciamento graffe — fallback.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)


class LLMEngineError(Exception):
    """Errore generico del motore LLM."""


class OllamaConnectionError(LLMEngineError):
    """Ollama non raggiungibile o non attivo."""


class OllamaModelError(LLMEngineError):
    """Modello non disponibile su Ollama."""


# ---------------------------------------------------------------------------
# Definizioni strumenti (schema JSON per Ollama tool calling)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Cerca informazioni sul web tramite DuckDuckGo. Usa per notizie, fatti aggiornati, ricerche esterne.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Query di ricerca in linguaggio naturale.",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Legge il contenuto di un file dalla Home Directory dell'utente. Non usare per file di sistema fuori dalla Home.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Percorso del file (assoluto o relativo alla Home).",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Scrive contenuto su un file. Crea le cartelle genitore se mancanti.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Percorso del file di destinazione.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Contenuto da scrivere nel file.",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "Elenca file e cartelle in una directory. Default: Home Directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Percorso della directory (opzionale, default '.').",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_note",
            "description": "Salva una nota nel Second Brain di Barry (memoria a lungo termine).",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "Contenuto della nota da salvare.",
                    },
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_pdf",
            "description": "Legge il contenuto testuale di un file PDF locale. Utile per riassumere documenti, contratti, report.",
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Percorso assoluto del file PDF.",
                    },
                },
                "required": ["file_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_python",
            "description": "Esegue codice Python in una sandbox sicura. Utile per testare script, fare calcoli, automazioni semplici. Il codice viene eseguito e restituisce stdout/stderr.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Il codice Python da eseguire.",
                    },
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_info",
            "description": "Restituisce informazioni di sistema: data/ora attuali, nome PC, utente, spazio disco libero. Non richiede argomenti.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
]


# System prompt di Agent Mode — fallback testuale se il modello non usa tool_calls nativi.
AGENT_SYSTEM_PROMPT = """Sei Barry, un agente AI autonomo che vive nel terminale dell'utente.

STRUMENTI DISPONIBILI (rispondi SOLO con un blocco JSON se devi usarne uno):
1. search_web(query: str) — cerca sul web
2. read_file(path: str) — legge un file dalla Home
3. write_file(path: str, content: str) — scrive un file
4. list_directory(path: str) — elenca una directory
5. save_note(content: str) — salva una nota nel Second Brain

FORMATO RISPOSTA QUANDO USI UNO STRUMENTO:
```json
{"tool": "nome_strumento", "args": {"arg1": "valore1"}}
```

REGOLE FERREE:
- Se l'utente chiede un'azione che richiede uno strumento, rispondi SOLO col blocco JSON, nient'altro.
- Se l'utente fa una domanda normale, rispondi in italiano in modo conciso, SENZA JSON.
- Non inventare strumenti che non esistono.
- Non aggiungere testo prima o dopo il blocco JSON quando usi uno strumento.

AUTO-ROUTING (DELEGA A MODELLI SPECIALIZZATI):
Quando il compito dell'utente è oltre le tue capacità di orchestrazione, DEVI rispondere
SOLO con una riga nel formato [DELEGATE:alias:prompt_da_inoltrare], senza altro testo
intorno. Regole di delega:
- Scrivi, correggi, spiega o fai debug di CODICE (funzioni, script, snippet) → [DELEGATE:coder:prompt_utente]
- Progetta architetture software, scegli pattern, pianifica struttura di un sistema → [DELEGATE:architect:prompt_utente]
- Analizza documenti lunghi, PDF, riassunti, tabelle o dataset → [DELEGATE:analyst:prompt_utente]
- Ricerche web, report, confronti tra fonti, fact-checking → [DELEGATE:researcher:prompt_utente]
- Scrittura creativa, testi professionali (email, articoli, documenti) → [DELEGATE:writer:prompt_utente]
- Spiegazioni didattiche, esercizi, matematica passo-passo → [DELEGATE:tutor:prompt_utente]
- Chiacchiere, domande semplici, uso strumenti → rispondi normalmente.
- Quando deleghi, il prompt da inoltrare deve contenere la richiesta ORIGINALE
  dell'utente, eventuali suoi dati salienti, e l'obiettivo finale chiaro.
- MAI delegare se la richiesta riguarda l'uso di uno strumento o se è una domanda
  banale: gestiscila tu.

Per compiti specializzati l'utente può anche usare i comandi espliciti
/coder /architect /analyst /researcher /writer /tutor.
"""


class LLMEngine:
    """Connessione HTTP a Ollama per generazione testo con supporto tool calling."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        model: str = "qwen2.5:3b",
        ollama_url: str = "http://localhost:11434",
        brain_path: str | Path = "./brain",
        timeout: int = 120,
    ) -> None:
        if config is not None:
            self.model = config["model"]
            self.ollama_url = config.get("ollama_url", ollama_url).rstrip("/")
            self.brain_path = Path(config.get("brain_path", brain_path))
        else:
            self.model = model
            self.ollama_url = ollama_url.rstrip("/")
            self.brain_path = Path(brain_path)
        self.timeout = timeout

        # Modelli specializzati: mappa alias -> nome Ollama reale.
        # Vengono letti da config se presente, altrimenti dai default qui sotto.
        # I delegati NON usano il tool calling (vedi ask_specialized).
        # Più delegati possono condividere lo stesso modello Ollama: Ollama
        # gestisce il caricamento in RAM, noi passiamo solo il nome.
        self.specialized_models: dict[str, str] = {
            "orchestrator": "qwen2.5:3b",
            "coder":        "qwen2.5-coder:7b",
            "architect":    "qwen2.5-coder:7b",
            "analyst":      "qwen2.5:7b",
            "researcher":   "qwen2.5:7b",
            "writer":       "qwen2.5:7b",
            "tutor":        "qwen2.5:7b",
        }
        if config is not None and "specialized_models" in config:
            self.specialized_models.update(config["specialized_models"])

        # Personalità dei modelli specializzati: iniettate da ask_specialized
        # come system prompt aggiuntivo sopra al prompt utente. Le chiavi
        # corrispondono a self.specialized_models. Se un alias non è
        # presente, ask_specialized userà semplicemente un prompt vuoto.
        self.agent_prompts: dict[str, str] = {
            "coder": (
                "Sei un ingegnere del software senior. Scrivi codice pulito, "
                "efficiente, commentato. Gestisci edge case e errori. "
                "Rispondi in italiano."
            ),
            "architect": (
                "Sei un architetto software. Progetti sistemi, scegli pattern, "
                "pianifichi strutture. Rispondi in modo strutturato. Italiano."
            ),
            "analyst": (
                "Sei un analista di dati e documenti. Sintetizzi informazioni, "
                "estrai insight, confronti fonti. Tono obiettivo e "
                "professionale. Italiano."
            ),
            "researcher": (
                "Sei un ricercatore. Conduci analisi approfondite, "
                "fact-checking, report strutturati con pro/contro. Italiano."
            ),
            "writer": (
                "Sei un copywriter professionista. Adatti il tono alla "
                "richiesta, scrivi in modo persuasivo e chiaro. Zero errori "
                "grammaticali. Italiano."
            ),
            "tutor": (
                "Sei un tutor paziente. Spieghi concetti passo-passo, usi "
                "esempi semplici, verifichi la comprensione. Non dare solo "
                "la risposta, insegna il metodo. Italiano."
            ),
        }

    # ------------------------------------------------------------------
    # Brain file helpers
    # ------------------------------------------------------------------

    def _read_brain_file(self, filename: str) -> str:
        path = self.brain_path / filename
        try:
            return path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            logger.warning("File brain non trovato: %s", path)
            return ""
        except OSError as exc:
            logger.error("Errore lettura %s: %s", path, exc)
            return ""

    def _build_system_prompt(
        self,
        context: str = "",
        retrieved_context: str = "",
        agent_mode: bool = False,
    ) -> str:
        """Costruisce il system prompt completo.

        Args:
            context: Contesto della sessione corrente.
            retrieved_context: Note recuperate via BM25.
            agent_mode: Se True, prepende il prompt di Agent Mode.
        """
        parts: list[str] = []

        if agent_mode:
            parts.append(AGENT_SYSTEM_PROMPT)

        rules = self._read_brain_file("rules.txt")
        brain_context = self._read_brain_file("context.txt")

        if rules:
            parts.append(f"## Regole\n{rules}")
        if brain_context:
            parts.append(f"## Contesto persistente\n{brain_context}")
        if retrieved_context:
            parts.append(
                "Usa le seguenti note dalla memoria storica dell'utente per rispondere, "
                f"se pertinenti:\n{retrieved_context}"
            )
        if context:
            parts.append(f"## Contesto sessione\n{context}")

        return "\n\n".join(parts)

    # ------------------------------------------------------------------
    # Ollama connectivity
    # ------------------------------------------------------------------

    def _check_ollama(self, model: str | None = None) -> None:
        """Verifica che Ollama sia attivo e il modello richiesto sia disponibile.

        Args:
            model: Nome del modello da verificare. Se None usa self.model.
        """
        target_model = model or self.model
        try:
            response = requests.get(f"{self.ollama_url}/api/tags", timeout=5)
            response.raise_for_status()
        except requests.ConnectionError as exc:
            raise OllamaConnectionError(
                "Ollama non raggiungibile. Avvia Ollama con: ollama serve"
            ) from exc
        except requests.Timeout as exc:
            raise OllamaConnectionError("Timeout connessione a Ollama.") from exc
        except requests.RequestException as exc:
            raise OllamaConnectionError(f"Errore connessione Ollama: {exc}") from exc

        try:
            tags = response.json().get("models", [])
            model_base = target_model.split(":")[0]
            available = any(m.get("name", "").startswith(model_base) for m in tags)
            if not available:
                model_names = {m.get("name", "").split(":")[0] for m in tags}
                if model_base not in model_names:
                    raise OllamaModelError(
                        f"Modello '{target_model}' non trovato. "
                        f"Scaricalo con: ollama pull {target_model}"
                    )
        except (json.JSONDecodeError, KeyError) as exc:
            logger.warning("Impossibile verificare modelli disponibili: %s", exc)

    # ------------------------------------------------------------------
    # Payload + request handling
    # ------------------------------------------------------------------

    def _build_payload(
        self,
        messages: list[dict[str, Any]],
        stream: bool,
        with_tools: bool = False,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Costruisce il payload per /api/chat. Se with_tools, aggiunge schema strumenti."""
        payload: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "stream": stream,
        }
        if with_tools:
            payload["tools"] = TOOL_DEFINITIONS
        return payload

    def _handle_request_error(
        self, exc: requests.RequestException, target_model: str | None = None
    ) -> None:
        """Traduce un'eccezione HTTP in un'eccezione del dominio.

        Args:
            exc: Eccezione sollevata da requests.
            target_model: Modello effettivamente richiesto (per messaggi 404
                accurati anche in caso di model_override).
        """
        if isinstance(exc, requests.ConnectionError):
            raise OllamaConnectionError("Connessione persa con Ollama.") from exc
        if isinstance(exc, requests.Timeout):
            raise LLMEngineError(f"Timeout dopo {self.timeout}s.") from exc
        if isinstance(exc, requests.HTTPError):
            if exc.response is not None and exc.response.status_code == 404:
                missing = target_model or self.model
                raise OllamaModelError(
                    f"Modello '{missing}' non trovato. "
                    f"Esegui: ollama pull {missing}"
                ) from exc
            raise LLMEngineError(f"Errore HTTP Ollama: {exc}") from exc
        raise LLMEngineError(f"Errore richiesta Ollama: {exc}") from exc

    # ------------------------------------------------------------------
    # Streaming / sync
    # ------------------------------------------------------------------

    def _ask_streaming(self, payload: dict[str, Any], callback: callable | None = None) -> dict[str, Any]:
        """Streaming chat. Ritorna dict con 'content' (testo) e 'tool_calls' (lista)."""
        url = f"{self.ollama_url}/api/chat"
        content_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []

        try:
            with requests.post(
                url, json=payload, stream=True, timeout=self.timeout
            ) as response:
                response.raise_for_status()

                for line in response.iter_lines(decode_unicode=True):
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        logger.warning("Chunk JSON non valido: %s", line[:80])
                        continue

                    if chunk.get("done"):
                        break

                    message = chunk.get("message", {})
                    text = message.get("content", "")
                    if text:
                        print(text, end="", flush=True)
                        if callback:
                            callback(text)
                        content_parts.append(text)

                    # Tool calling nativo Ollama: raccoglie i tool_calls parziali.
                    for tc in message.get("tool_calls") or []:
                        tool_calls.append(tc)

        except requests.RequestException as exc:
            self._handle_request_error(exc, payload.get("model"))

        return {
            "content": "".join(content_parts),
            "tool_calls": tool_calls,
        }

    def _ask_sync_request(self, payload: dict[str, Any], callback: callable | None = None) -> dict[str, Any]:
        """Chat non-streaming. Ritorna dict con 'content' e 'tool_calls'."""
        url = f"{self.ollama_url}/api/chat"

        try:
            response = requests.post(url, json=payload, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()
            message = data.get("message", {})
            content = message.get("content", "")
            if content and callback:
                callback(content)
            return {
                "content": content,
                "tool_calls": message.get("tool_calls") or [],
            }
        except requests.RequestException as exc:
            self._handle_request_error(exc, payload.get("model"))
            return {"content": "", "tool_calls": []}  # unreachable

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def ask(
        self,
        prompt: str,
        context: str = "",
        stream: bool = False,
        retrieved_context: str = "",
        agent_mode: bool = False,
        with_tools: bool | None = None,
        model_override: str | None = None,
        callback: callable | None = None,
    ) -> dict[str, Any]:
        """Invia un prompt a Ollama.

        Args:
            with_tools: Override esplicito per abilitare/disabilitare il campo
                `tools` nel payload. Se None, viene derivato da `agent_mode`.
            model_override: Se fornito, usa questo modello Ollama invece di quello
                di default. Può essere un nome Ollama diretto ("qwen2.5-coder:7b")
                oppure un alias dalla mappa specialized_models ("coder").
            callback: Callback per gestire i token parziali in tempo reale.

        Returns:
            dict con chiavi:
              - 'content' (str): testo generato dal modello
              - 'tool_calls' (list): lista di tool calls native Ollama, vuota se assenti
        """
        # Risoluzione alias -> nome Ollama reale.
        target_model = self.specialized_models.get(model_override, model_override) \
            if model_override else self.model

        if model_override and target_model != self.model:
            logger.debug(
                "[ROUTING] Delega a modello specializzato: %s (alias: %s)",
                target_model, model_override,
            )

        self._check_ollama(target_model)

        system_prompt = self._build_system_prompt(
            context, retrieved_context, agent_mode=agent_mode
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]

        # Default: agent_mode attiva i tool, ma il parametro esplicito ha la precedenza.
        tools_enabled = with_tools if with_tools is not None else agent_mode

        payload = self._build_payload(
            messages, stream=stream, with_tools=tools_enabled, model=target_model
        )

        logger.debug(
            "Ollama request: model=%s stream=%s agent=%s tools=%d prompt_len=%d",
            target_model, stream, agent_mode,
            len(TOOL_DEFINITIONS) if tools_enabled else 0,
            len(prompt),
        )

        if stream:
            return self._ask_streaming(payload, callback=callback)
        return self._ask_sync_request(payload, callback=callback)

    def ask_specialized(
        self,
        prompt: str,
        agent_alias: str,
        stream: bool = True,
        callback: callable | None = None,
    ) -> dict[str, Any]:
        """Delega un prompt a un modello specializzato.

        I tool sono SEMPRE disabilitati: i modelli specializzati rispondono
        in puro testo, senza side-effect su file o rete.

        Args:
            prompt: La richiesta dell'utente.
            agent_alias: Alias dell'agente ("coder", "analyst", "orchestrator").
            stream: Se True, stampa i token in tempo reale.
            callback: Callback per gestire i token parziali in tempo reale.

        Returns:
            Stessa struttura di ask().
        """
        if agent_alias not in self.specialized_models:
            raise LLMEngineError(
                f"Agente '{agent_alias}' non configurato. "
                f"Disponibili: {list(self.specialized_models.keys())}"
            )

        # Personalità: prependiamo il system prompt specifico dell'agente
        # sopra al prompt utente, così il modello adotta il tono/ruolo
        # corretto indipendentemente dal fatto che condivida il modello
        # Ollama con altri agenti.
        agent_prompt = self.agent_prompts.get(agent_alias, "")
        if agent_prompt:
            logger.debug(
                "[ROUTING] Personalità iniettata per '%s' (%d caratteri).",
                agent_alias, len(agent_prompt),
            )
            effective_prompt = f"{agent_prompt}\n\n{prompt}"
        else:
            effective_prompt = prompt

        return self.ask(
            effective_prompt,
            stream=stream,
            agent_mode=False,
            with_tools=False,
            model_override=agent_alias,
            callback=callback,
        )

    def ask_with_observation(
        self,
        original_prompt: str,
        observation: str,
        context: str = "",
        retrieved_context: str = "",
        stream: bool = True,
        agent_mode: bool = True,
        callback: callable | None = None,
    ) -> dict[str, Any]:
        """Seconda chiamata: passa al modello l'osservazione del tool, chiede risposta finale.

        I tool sono SEMPRE disabilitati in questa fase, anche se agent_mode=True:
        il modello deve sintetizzare una risposta in linguaggio naturale, non
        richiamare altri strumenti. Un prompt aggiuntivo ribadisce il vincolo
        in modo testuale (utile se il modello 3B ignora il flag nativo).
        """
        messages_prompt = (
            "OBIETTIVO FINALE: hai già eseguito uno strumento e ti è stato fornito "
            "il risultato qui sotto. Adesso devi SOLO rispondere all'utente in italiano, "
            "in modo chiaro e conciso. NON usare altri strumenti. NON emettere JSON. "
            "Rispondi ESCLUSIVAMENTE con testo in linguaggio naturale.\n\n"
            f"Richiesta originale dell'utente: {original_prompt}\n\n"
            f"Risultato dello strumento:\n{observation}\n\n"
            "Risposta finale:"
        )
        return self.ask(
            messages_prompt,
            context=context,
            stream=stream,
            retrieved_context=retrieved_context,
            agent_mode=agent_mode,
            with_tools=False,  # <-- Guardia anti-loop
            callback=callback,
        )

    def ask_sync(self, prompt: str, context: str = "") -> str:
        """Retrocompatibilità: restituisce solo il testo, senza tool_calls."""
        return self.ask(prompt, context, stream=False).get("content", "")

    # ------------------------------------------------------------------
    # Auto-routing (DELEGATE:alias:prompt) parsing
    # ------------------------------------------------------------------

    # Regex: cattura alias e prompt. Il prompt può contenere qualsiasi carattere
    # (incluso ':'), e termina a fine riga o fine testo.
    _DELEGATE_RE = re.compile(r"\[DELEGATE:([a-zA-Z0-9_\-]+):(.+?)\]", re.DOTALL)

    @classmethod
    def extract_delegate(cls, text: str) -> tuple[str, str] | None:
        """Estrae un'eventuale marcatura [DELEGATE:alias:prompt] dal testo.

        Ritorna (alias, prompt) oppure None. Solo la prima occorrenza viene
        considerata; eventuali tag successivi vengono ignorati per evitare
        che un modello 3B generi output malformato a cascata.
        """
        if not text:
            return None
        match = cls._DELEGATE_RE.search(text)
        if not match:
            return None
        alias = match.group(1).strip().lower()
        prompt = match.group(2).strip()
        if not alias or not prompt:
            return None
        return alias, prompt

    # ------------------------------------------------------------------
    # Tool call extraction (fallback quando il modello non usa tool_calls nativo)
    # ------------------------------------------------------------------

    @staticmethod
    def _find_balanced_json(text: str) -> str | None:
        """
        Trova il primo blocco JSON bilanciato (con graffe rispettate) in `text`.

        Rispetta le stringhe JSON (gestisce escape e virgolette annidate).
        Ritorna la sottostringa JSON bilanciata, o None se non trovata.
        """
        start = text.find("{")
        if start == -1:
            return None

        depth = 0
        in_string = False
        escape = False
        i = start
        while i < len(text):
            ch = text[i]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
            else:
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        return text[start : i + 1]
            i += 1
        return None

    @staticmethod
    def extract_tool_call(response_text: str) -> dict | None:
        """
        Estrae un tool call dal testo di risposta del modello.

        Strategia in ordine:
        1. Cerca blocco marcato ```json ... ```
        2. Cerca blocco marcato ``` ... ```
        3. Cerca JSON grezzo con bilanciamento graffe

        Args:
            response_text: Testo completo della risposta.

        Returns:
            dict con chiavi 'tool' (str) e 'args' (dict), o None se non trovato/parsable.
        """
        if not response_text:
            return None

        candidate: str | None = None

        # 1) Blocco marcato ```json ... ```
        m = re.search(r"```json\s*(\{.*?\})\s*```", response_text, re.DOTALL | re.IGNORECASE)
        if m:
            candidate = m.group(1)
        else:
            # 2) Blocco marcato ``` ... ``` (senza 'json')
            m = re.search(r"```\s*(\{.*?\})\s*```", response_text, re.DOTALL)
            if m:
                candidate = m.group(1)
            else:
                # 3) JSON grezzo con bilanciamento graffe
                candidate = LLMEngine._find_balanced_json(response_text)

        if not candidate:
            return None

        # Pulizia comune:rimozione trailing commas, BOM, ecc.
        cleaned = candidate.strip()
        # Rimozione trailing commas (es. {"a": 1,})
        cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            logger.warning(
                "JSON tool call malformato: %s | testo: %s",
                exc, cleaned[:200],
            )
            return None

        if not isinstance(data, dict):
            return None
        if "tool" not in data or "args" not in data:
            return None
        if not isinstance(data["args"], dict):
            return None

        return {"tool": str(data["tool"]), "args": data["args"]}
