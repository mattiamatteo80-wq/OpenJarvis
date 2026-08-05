# File: main.py
"""Barry AI OS — entry point con Agent Mode."""

import sys
import os
import json
import logging
from pathlib import Path

# Forza UTF-8 su stdout/stderr per supporto emoji e caratteri italiani completi
# su Windows (default cp1252 non li gestisce).
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from modules.web_search import search_web
from modules.file_ops import list_directory, read_file, write_file
from modules.pdf_ops import read_pdf
from modules.code_runner import execute_python
from modules.system_ops import get_system_info
from core.llm_engine import LLMEngine, LLMEngineError, OllamaModelError
from core.memory_manager import MemoryManager
from gui.tray_controller import TrayController
from gui.toast_notifier import show_toast

import queue
import threading

# Configurazione logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler("logs/barry.log", encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# Comandi di sistema espliciti. Tutto il resto è linguaggio naturale per l'Agente.
# Gli alias specializzati sono elencati dopo quelli di sistema e generano sia
# il testo di help sia i comandi slash (vedi SPECIALIZED_AGENTS).
COMMANDS_HELP = "/quit  /clear  /brain  /rebuild  /coder  /architect  /analyst  /researcher  /writer  /tutor"

# Massimo numero di iterazioni del loop agente (per evitare loop infiniti).
MAX_AGENT_ITERATIONS = 5

# Agenti specializzati esposti all'utente come comandi slash. L'ordine è
# quello mostrato in banner e help. Tutti questi alias devono esistere anche
# nella mappa `specialized_models` di LLMEngine.
SPECIALIZED_AGENTS: tuple[str, ...] = (
    "coder",
    "architect",
    "analyst",
    "researcher",
    "writer",
    "tutor",
)

# Dispatch table: tool name -> (factory che riceve memory e ritorna la funzione).
# Usiamo una factory perché alcuni strumenti (es. save_note) hanno bisogno del
# riferimento a `memory`, che esiste solo dopo l'inizializzazione in main().
def _build_dispatch(memory: MemoryManager) -> dict[str, callable]:
    return {
        "search_web": lambda args: search_web(args.get("query", ""), max_results=3),
        "read_file": lambda args: read_file(args.get("path", "")),
        "write_file": lambda args: write_file(
            args.get("path", ""), args.get("content", "")
        ),
        "list_directory": lambda args: list_directory(args.get("path", ".")),
        "save_note": lambda args: memory.save_note(args.get("content", "")).name,
        "read_pdf": lambda args: read_pdf(args.get("file_path", "")),
        "execute_python": lambda args: execute_python(args.get("code", "")),
        "get_system_info": lambda args: get_system_info(),
    }


def load_config() -> dict:
    """Carica la configurazione da config.json."""
    with open("config.json", "r", encoding="utf-8") as f:
        return json.load(f)


def format_tool_result(tool_name: str, result: str) -> str:
    """Formatta l'output del tool per la seconda passata al modello."""
    # Truncamento difensivo: se il tool restituisce output enorme, taglia.
    if len(result) > 4000:
        result = result[:4000] + "\n... [OUTPUT TRONCATO PER CONTESTO]"
    return f"[Strumento: {tool_name}]\n{result}"


def run_specialized_agent(
    llm: LLMEngine,
    agent_alias: str,
    prompt: str,
    source: str,
    output_callback: callable | None = None,
) -> None:
    """Inoltra un prompt a un agente specializzato (coder/analyst) e ne stampa la risposta.

    Args:
        llm: Motore LLM condiviso.
        agent_alias: Alias dell'agente ("coder" o "analyst").
        prompt: Prompt da inoltrare al modello specializzato.
        source: Etichetta di provenienza ("/coder", "/analyst", "auto-routing")
            usata solo per il log.
        output_callback: Callback per scrivere i risultati sulla GUI.
    """
    if not prompt.strip():
        _output(f"Barry: comando /{agent_alias} vuoto. Scrivi qualcosa dopo lo slash.", output_callback)
        return

    _output(f"\n🦾 Barry → {agent_alias} ({source})", output_callback)
    _output(f"Barry [{agent_alias}]: ", output_callback)
    try:
        llm.ask_specialized(prompt, agent_alias=agent_alias, stream=True, callback=output_callback)
    except OllamaModelError as exc:
        # Ollama ha risposto 404: modello non installato localmente.
        logger.error("Modello specializzato non disponibile: %s", exc)
        _output(f"\nBarry: ⚠️ {exc}", output_callback)
    except LLMEngineError as exc:
        logger.error("Errore routing verso %s: %s", agent_alias, exc)
        _output(f"\nBarry: Errore durante la delega a '{agent_alias}': {exc}", output_callback)
    _output("", output_callback)


def handle_slash_command(llm: LLMEngine, user_input: str, output_callback: callable | None = None) -> bool:
    """Gestisce un comando slash di routing specializzato. Ritorna True se gestito.

    Args:
        llm: Motore LLM condiviso.
        user_input: Riga digitata dall'utente (già strippata).
        output_callback: Callback per scrivere i risultati sulla GUI.

    Returns:
        True se la riga era un comando slash di uno SPECIALIZED_AGENT (e
        quindi è già stata gestita), False altrimenti.
    """
    lower = user_input.lower()
    for alias in SPECIALIZED_AGENTS:
        prefix = f"/{alias} "
        if lower.startswith(prefix):
            prompt = user_input[len(prefix):].strip()
            run_specialized_agent(llm, alias, prompt, source=f"/{alias}", output_callback=output_callback)
            return True
        if lower == f"/{alias}":
            _output(f"Barry: comando /{alias} vuoto. Scrivi qualcosa dopo lo slash.", output_callback)
            return True
    return False


def _output(text: str, callback: callable | None = None) -> None:
    """Stampa su stdout e opzionalmente su callback (GUI)."""
    print(text, flush=True)
    if callback:
        callback(text)


def run_agent_turn(
    llm: LLMEngine,
    user_input: str,
    memory: MemoryManager,
    tool_dispatch: dict[str, callable],
    output_callback: callable | None = None,
    toast_callback: callable | None = None,
) -> None:
    """
    Esegue un turno dell'agente:
    1. Prima chiamata al modello con tool calling abilitato.
    2. Se il modello restituisce un tool call (nativo o testuale), lo esegue.
    3. Rimanda l'osservazione al modello per la risposta finale.
    4. Limita le iterazioni a MAX_AGENT_ITERATIONS per evitare loop.
    """
    out = lambda t: _output(t, output_callback)

    retrieved_context = memory.search_notes(user_input)
    if retrieved_context:
        logger.debug("Contesto RAG recuperato (%d caratteri).", len(retrieved_context))

    out("\nBarry: ")
    first = llm.ask(
        user_input,
        stream=True,
        retrieved_context=retrieved_context,
        agent_mode=True,
        callback=output_callback,
    )

    delegate = LLMEngine.extract_delegate(first.get("content", ""))
    if delegate is not None:
        alias, prompt = delegate
        enriched = f"{user_input}\n\n---\nRichiesta riformulata dall'orchestratore:\n{prompt}"
        run_specialized_agent(llm, alias, enriched, source="auto-routing", output_callback=output_callback)
        return

    tool_calls = first.get("tool_calls") or []

    if not tool_calls:
        text_response = first.get("content", "")
        parsed = LLMEngine.extract_tool_call(text_response)
        if parsed:
            tool_name = parsed["tool"]
            tool_args = parsed.get("args", {})
            logger.debug("Tool call (testuale): %s args=%s", tool_name, tool_args)
            tool_calls = [{
                "function": {
                    "name": tool_name,
                    "arguments": tool_args,
                }
            }]

    if not tool_calls:
        out("")
        return

    observations: list[str] = []
    for tc in tool_calls:
        if isinstance(tc, dict) and "function" in tc:
            fn = tc.get("function", {})
            tool_name = fn.get("name", "")
            tool_args = fn.get("arguments", {}) or {}
        else:
            tool_name = tc.get("tool", "")
            tool_args = tc.get("args", {}) or {}

        if not tool_name:
            logger.warning("Tool call senza nome: %s", tc)
            continue

        if tool_name not in tool_dispatch:
            logger.warning("Tool sconosciuto: %s", tool_name)
            observations.append(f"[Errore: strumento '{tool_name}' non disponibile]")
            continue

        out(f"\n🤖 Barry sta usando {tool_name}...")
        logger.debug("Esecuzione tool: %s args=%s", tool_name, tool_args)

        try:
            result = tool_dispatch[tool_name](tool_args)
        except Exception as exc:
            logger.error("Errore durante tool %s: %s", tool_name, exc)
            result = f"Errore: {exc}"

        result_str = result if isinstance(result, str) else str(result)
        observations.append(format_tool_result(tool_name, result_str))

        if toast_callback and tool_name in ("search_web", "save_note", "read_pdf"):
            toast_callback(f"{tool_name} completato", result_str[:100])

    if not observations:
        return

    observation_text = "\n\n".join(observations)
    out("\nBarry: ")

    final = llm.ask_with_observation(
        original_prompt=user_input,
        observation=observation_text,
        retrieved_context=retrieved_context,
        stream=True,
        agent_mode=True,
        callback=output_callback,
    )

    if final.get("tool_calls"):
        logger.warning("Modello ha tentato un secondo tool call (ignorato): %s", final["tool_calls"])

    if not final.get("content"):
        out("\n[Barry non ha prodotto testo — mostro il risultato del tool]")
        out(observation_text)
    out("")


def main() -> None:
    logger.info("Avvio di Barry AI OS (System Tray & Chat GUI)...")

    # Carica configurazione
    config = {}
    try:
        config = load_config()
    except Exception as exc:
        logger.warning("Impossibile caricare config.json, uso defaults: %s", exc)

    # Inizializza i motori
    llm = LLMEngine(config)
    memory = MemoryManager(config.get("brain_path", "./brain"))

    logger.info("Costruzione indice BM25 iniziale...")
    memory.build_index()

    tool_dispatch = _build_dispatch(memory)

    input_queue = queue.Queue()
    shutdown_event = threading.Event()

    def on_send(text: str) -> None:
        input_queue.put(text)

    def on_open_chat() -> None:
        logger.info("Finestra di chat aperta.")

    def on_show_status() -> str:
        return f"Barry AI OS attivo. Memoria: {memory.index_size} note indicizzate."

    def on_quit() -> None:
        logger.info("Chiusura dell'applicazione richiesta.")
        shutdown_event.set()
        input_queue.put(None)

    # Inizializza ed avvia Tray Controller
    tray = TrayController(
        on_open_chat=on_open_chat,
        on_show_status=on_show_status,
        on_quit=on_quit,
        on_send=on_send,
    )
    tray.start()

    def background_loop() -> None:
        logger.info("Thread di background per il loop agente avviato.")
        while not shutdown_event.is_set():
            try:
                # Aspetta un messaggio dall'interfaccia utente
                user_input = input_queue.get(timeout=0.5)
                if user_input is None:
                    break

                user_input_stripped = user_input.strip()
                if not user_input_stripped:
                    input_queue.task_done()
                    continue

                # Disabilita l'input nella GUI durante la risposta per evitare race conditions
                tray.set_input_enabled(False)

                if user_input_stripped == "/quit":
                    tray.append_output("\nChiusura dell'applicazione...\n")
                    tray.stop()
                    shutdown_event.set()
                    input_queue.task_done()
                    break

                elif user_input_stripped == "/clear":
                    # Il comando /clear pulisce la chat
                    tray.append_output("\n[Comando /clear inviato. La chat continuerà di seguito.]\n")

                elif user_input_stripped == "/brain":
                    notes = memory.list_notes()
                    if not notes:
                        tray.append_output("\nBarry: Nessuna nota salvata nella memoria a lungo termine.\n")
                    else:
                        tray.append_output(f"\nBarry: Ho trovato {len(notes)} note salvate:\n")
                        for n in notes:
                            tray.append_output(f"- {n.name}\n")

                elif user_input_stripped == "/rebuild":
                    count = memory.build_index()
                    tray.append_output(f"\nBarry: Indice ricostruito con successo. Note indicizzate: {count}\n")

                else:
                    # Gestione comandi slash agenti (es. /coder, /analyst)
                    handled = handle_slash_command(llm, user_input, output_callback=tray.append_output)
                    if not handled:
                        # Turno agente standard con tool calling abilitato
                        run_agent_turn(
                            llm,
                            user_input,
                            memory,
                            tool_dispatch,
                            output_callback=tray.append_output,
                            toast_callback=show_toast,
                        )

            except queue.Empty:
                continue
            except Exception as exc:
                logger.error("Errore nel loop dell'agente: %s", exc, exc_info=True)
                tray.append_output(f"\n[Errore Barry: {exc}]\n")
            finally:
                # Riabilita l'input nella GUI
                try:
                    tray.set_input_enabled(True)
                except Exception:
                    pass
                try:
                    input_queue.task_done()
                except ValueError:
                    pass

    # Avvia il thread di background per l'elaborazione dei messaggi
    bg_thread = threading.Thread(target=background_loop, daemon=True)
    bg_thread.start()

    print("\n" + "=" * 50)
    print("BARRY — AI Operating System (TRAY MODE)")
    print("Barry è attivo nella System Tray. Fai click destro per visualizzare il menu.")
    print("=" * 50 + "\n")

    # Mantieni il thread principale attivo finché non viene richiesto lo shutdown
    while not shutdown_event.is_set():
        try:
            shutdown_event.wait(1.0)
        except (KeyboardInterrupt, SystemExit):
            logger.info("Chiusura interrotta da tastiera.")
            on_quit()
            break

    # Assicurati che tutto sia chiuso pulitamente
    tray.stop()


if __name__ == "__main__":
    Path("logs").mkdir(exist_ok=True)
    Path("brain/notes").mkdir(parents=True, exist_ok=True)
    main()
