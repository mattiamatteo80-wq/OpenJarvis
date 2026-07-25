# File: gui/tray_controller.py
"""System Tray controller per Barry AI OS con interfaccia chat integrata."""

from __future__ import annotations

import atexit
import io
import logging
import queue
import threading
import tkinter as tk
from typing import Callable

import pystray
from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

# Dimensioni finestra chat.
CHAT_WIDTH = 500
CHAT_HEIGHT = 600
INPUT_HEIGHT = 80


def _create_default_icon() -> Image.Image:
    """Crea un'icona PNG semplice 64x64 con una 'B'."""
    size = 64
    img = Image.new("RGB", (size, size), color="#2D5A8C")
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, size - 8, size - 8], fill="#FFFFFF")
    draw.text((size // 2 - 8, size // 2 - 12), "B", fill="#2D5A8C")
    return img


class TrayController:
    """Gestisce la system tray e la finestra di chat di Barry."""

    def __init__(
        self,
        on_open_chat: Callable[[], None],
        on_show_status: Callable[[], str],
        on_quit: Callable[[], None],
        on_send: Callable[[str], None] | None = None,
    ):
        self._on_open_chat = on_open_chat
        self._on_show_status = on_show_status
        self._on_quit = on_quit
        self._on_send = on_send

        self._icon: pystray.Icon | None = None
        self._chat_window: ChatWindow | None = None
        self._chat_thread: threading.Thread | None = None
        self._running = False
        self._chat_ready = threading.Event()
        atexit.register(self.stop)

    def start(self) -> None:
        """Avvia l'icona nella system tray."""
        if self._running:
            return

        self._running = True

        def run_icon():
            self._icon = pystray.Icon(
                "Barry",
                _create_default_icon(),
                "Barry AI OS",
                self._build_menu(),
            )
            self._icon.run_detached()

        thread = threading.Thread(target=run_icon, daemon=True)
        thread.start()
        logger.info("TrayController avviato.")

    def stop(self) -> None:
        """Ferma l'icona e chiude la finestra di chat."""
        self._running = False
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass
        if self._chat_window:
            self._chat_window.close()
        logger.info("TrayController fermato.")

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem("Apri Chat", self._handle_open_chat),
            pystray.MenuItem("Mostra Stato", self._handle_show_status),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Esci", self._handle_quit),
        )

    def _handle_open_chat(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self._on_open_chat()
        if self._chat_thread is None or not self._chat_thread.is_alive():
            self._chat_thread = threading.Thread(target=self._run_chat, daemon=True)
            self._chat_thread.start()

    def _handle_show_status(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        status = self._on_show_status()
        logger.debug("Stato richiesto: %s", status)
        try:
            from gui.toast_notifier import show_toast
            show_toast("Stato Barry", status)
        except Exception as exc:
            logger.warning("Impossibile mostrare lo stato tramite toast: %s", exc)

    def _handle_quit(self, _icon: pystray.Icon, _item: pystray.MenuItem) -> None:
        self.stop()
        self._on_quit()

    def _run_chat(self) -> None:
        """Esegue la finestra di chat su thread separato."""
        self._chat_window = ChatWindow(
            on_send=self._on_send or (lambda _: None),
            on_close=self._close_chat,
        )
        self._chat_window.run()

    def _close_chat(self) -> None:
        """Chiude la finestra di chat."""
        if self._chat_window:
            self._chat_window = None

    def append_output(self, text: str) -> None:
        """Aggiunge testo all'output della chat."""
        window = self._chat_window
        if window:
            window.append_output(text)

    def set_input_enabled(self, enabled: bool) -> None:
        """Abilita/disabilita l'input utente."""
        window = self._chat_window
        if window:
            window.set_input_enabled(enabled)


class ChatWindow:
    """Finestra di chat leggera con tkinter."""

    def __init__(self, on_send: Callable[[str], None], on_close: Callable[[], None]):
        self._on_send = on_send
        self._on_close = on_close
        self._queue: queue.Queue[str] = queue.Queue()
        self._root = None
        self._output_text = None
        self._input_entry = None
        self._send_button = None

    def run(self) -> None:
        import tkinter as tk
        from tkinter import scrolledtext, ttk

        self._root = tk.Tk()
        self._root.title("Barry AI OS")
        self._root.geometry(f"{CHAT_WIDTH}x{CHAT_HEIGHT}")
        self._root.resizable(False, False)

        style = ttk.Style()
        style.theme_use("clam")

        self._output_text = scrolledtext.ScrolledText(
            self._root,
            wrap=tk.WORD,
            width=60,
            height=28,
            font=("Consolas", 10),
            bg="#1E1E2E",
            fg="#CDD6F4",
            insertbackground="#F5E0DC",
        )
        self._output_text.pack(padx=10, pady=(10, 5))
        self._output_text.config(state=tk.DISABLED)

        input_frame = ttk.Frame(self._root)
        input_frame.pack(fill=tk.X, padx=10, pady=(5, 10))

        self._input_entry = ttk.Entry(input_frame, font=("Consolas", 11))
        self._input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._input_entry.bind("<Return>", lambda _: self._handle_send())

        self._send_button = ttk.Button(
            input_frame, text="Invia", command=self._handle_send
        )
        self._send_button.pack(side=tk.RIGHT, padx=(5, 0))

        self._root.protocol("WM_DELETE_WINDOW", self._handle_close)
        self._root.after(100, self._process_queue)
        self._root.mainloop()

    def _handle_send(self, _icon: pystray.Icon | None = None, _item: pystray.MenuItem | None = None) -> None:
        if self._input_entry:
            try:
                text = self._input_entry.get().strip()
                if text:
                    self.append_output(f"Tu: {text}\n")
                    self._input_entry.delete(0, tk.END)
                    self._on_send(text)
            except Exception:
                pass

    def _handle_close(self) -> None:
        if self._root:
            try:
                self._root.destroy()
            except Exception:
                pass
            self._root = None
        self._on_close()

    def close(self) -> None:
        if self._root:
            try:
                self._root.destroy()
            except Exception:
                pass
            self._root = None

    def append_output(self, text: str) -> None:
        """Thread-safe: aggiunge testo alla text area."""
        self._queue.put(text)

    def set_input_enabled(self, enabled: bool) -> None:
        """Abilita/disabilita l'input (thread-safe tramite event loop di tkinter)."""
        if self._root and self._input_entry and self._send_button:
            try:
                state = "normal" if enabled else "disabled"
                self._root.after(0, lambda: self._update_input_state(state))
            except Exception:
                pass

    def _update_input_state(self, state: str) -> None:
        try:
            if self._input_entry:
                self._input_entry.config(state=state)
            if self._send_button:
                self._send_button.config(state=state)
        except Exception:
            pass

    def _process_queue(self) -> None:
        """Processa i messaggi in coda (thread-safe)."""
        try:
            while True:
                text = self._queue.get_nowait()
                if self._output_text:
                    try:
                        self._output_text.config(state=tk.NORMAL)
                        self._output_text.insert(tk.END, text)
                        self._output_text.see(tk.END)
                        self._output_text.config(state=tk.DISABLED)
                    except Exception:
                        pass
        except queue.Empty:
            pass
        if self._root:
            try:
                self._root.after(100, self._process_queue)
            except Exception:
                pass
