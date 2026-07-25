# File: api/server.py
"""FastAPI server per Barry AI OS — streaming chat API."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from core.llm_engine import LLMEngine
from core.memory_manager import MemoryManager
from modules.web_search import search_web
from modules.file_ops import list_directory, read_file, write_file
from modules.pdf_ops import read_pdf
from modules.code_runner import execute_python
from modules.system_ops import get_system_info

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Singleton globali.
_llm_engine: LLMEngine | None = None
_memory_manager: MemoryManager | None = None
_config: dict | None = None


def _get_llm() -> LLMEngine:
    if _llm_engine is None:
        raise RuntimeError("LLMEngine non inizializzato")
    return _llm_engine


def _get_memory() -> MemoryManager:
    if _memory_manager is None:
        raise RuntimeError("MemoryManager non inizializzato")
    return _memory_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _llm_engine, _memory_manager, _config

    base_dir = Path(__file__).resolve().parent.parent
    config_path = base_dir / "config.json"

    import json
    with open(config_path, encoding="utf-8") as f:
        _config = json.load(f)

    _llm_engine = LLMEngine(_config)
    _memory_manager = MemoryManager(_config["brain_path"])
    _memory_manager.build_index()

    logger.info("Barry API server avviato. LLM: %s", _llm_engine.model)

    yield

    logger.info("Barry API server terminato")


app = FastAPI(title="Barry AI OS API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:8080", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "model": _llm_engine.model if _llm_engine else "N/A"}


@app.get("/api/brain")
async def get_brain_status():
    mem = _get_memory()
    return {
        "indexed_notes": mem.index_size,
        "context": mem.load_context(),
    }


@app.post("/api/chat")
async def chat(request: dict):
    message = request.get("message", "")
    history = request.get("history", [])

    if not message:
        return {"error": "Messaggio vuoto"}

    llm = _get_llm()
    memory = _get_memory()

    tool_dispatch = {
        "search_web": lambda args: search_web(args.get("query", ""), max_results=3),
        "read_file": lambda args: read_file(args.get("path", "")),
        "write_file": lambda args: write_file(args.get("path", ""), args.get("content", "")),
        "list_directory": lambda args: list_directory(args.get("path", ".")),
        "save_note": lambda args: memory.save_note(args.get("content", "")).name,
        "read_pdf": lambda args: read_pdf(args.get("file_path", "")),
        "execute_python": lambda args: execute_python(args.get("code", "")),
        "get_system_info": lambda args: get_system_info(),
    }

    import queue
    import threading
    import asyncio

    async def generate():
        token_queue = queue.Queue()

        def token_callback(token: str) -> None:
            token_queue.put(token)

        try:
            retrieved_context = memory.search_notes(message)

            def run_first_ask():
                try:
                    res = llm.ask(
                        message,
                        stream=True,
                        retrieved_context=retrieved_context,
                        agent_mode=True,
                        callback=token_callback,
                    )
                    token_queue.put(res)
                except Exception as e:
                    token_queue.put(e)

            thread1 = threading.Thread(target=run_first_ask, daemon=True)
            thread1.start()

            first = None
            while True:
                try:
                    item = token_queue.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.01)
                    continue

                if isinstance(item, Exception):
                    raise item
                if isinstance(item, dict):
                    first = item
                    break
                yield f"data: {item}\n\n"

            delegate = llm.extract_delegate(first.get("content", ""))
            if delegate is not None:
                yield f"data: [DELEGATO a {delegate[0]}]\n\n"
                return

            tool_calls = first.get("tool_calls") or []
            if not tool_calls:
                return

            observations = []
            for tc in tool_calls:
                fn = tc.get("function", {})
                tool_name = fn.get("name", "")
                tool_args = fn.get("arguments", {}) or {}

                yield f"data: [Tool: {tool_name}]\n\n"

                if tool_name in tool_dispatch:
                    result = tool_dispatch[tool_name](tool_args)
                    observations.append(f"[Strumento: {tool_name}]\n{result}")

            if observations:
                obs_text = "\n\n".join(observations)
                yield f"data: [Osservazione: {obs_text[:500]}...]\n\n"

                while not token_queue.empty():
                    try:
                        token_queue.get_nowait()
                    except queue.Empty:
                        break

                def run_final_ask():
                    try:
                        res = llm.ask_with_observation(
                            original_prompt=message,
                            observation=obs_text,
                            retrieved_context=retrieved_context,
                            stream=True,
                            agent_mode=True,
                            callback=token_callback,
                        )
                        token_queue.put(res)
                    except Exception as e:
                        token_queue.put(e)

                thread2 = threading.Thread(target=run_final_ask, daemon=True)
                thread2.start()

                while True:
                    try:
                        item = token_queue.get_nowait()
                    except queue.Empty:
                        await asyncio.sleep(0.01)
                        continue

                    if isinstance(item, Exception):
                        raise item
                    if isinstance(item, dict):
                        break
                    yield f"data: {item}\n\n"

        except Exception as e:
            logger.error("Errore durante chat: %s", e)
            yield f"data: [Errore: {str(e)}]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")
