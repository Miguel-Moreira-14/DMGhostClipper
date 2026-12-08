from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image

from obs_ws import ObsWebSocket


HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parents[2]
OBSERVER = HERE / "observer.py"
PYTHON = HERE / ".venv" / "Scripts" / "python.exe"
CONFIG = Path(os.environ.get("APPDATA", str(Path.home()))) / "DMGhostClipperObserver" / "config.json"

BG = "#09111F"
PANEL = "#121E30"
PANEL_ALT = "#18273C"
TEXT = "#F2F6FC"
MUTED = "#91A3B9"
GREEN = "#21D07A"
RED = "#FF5263"
AMBER = "#F6B94A"

CATEGORY_STYLE = {
    "enemy_downed": ("DOWN  |  INIMIGO DERRUBADO", "#3A2B17", "#F5B942"),
    "enemy_killed": ("ELIMINATION  |  ELIMINAÇÃO", "#3A1926", "#FF5878"),
    "elimination": ("ELIMINATION  |  ELIMINAÇÃO", "#3A1926", "#FF5878"),
    "double_kill": ("DOUBLE KILL  |  DUPLA ELIMINAÇÃO", "#2B2050", "#B59BFF"),
    "triple_kill": ("TRIPLE KILL  |  TRIPLA ELIMINAÇÃO", "#453219", "#FFD166"),
    "squad_wipe": ("SQUAD WIPE  |  EQUIPA ELIMINADA", "#123B37", "#54E0C0"),
    "victory": ("VICTORY  |  VITÓRIA", "#153D2B", "#65E59A"),
    "headshot_elimination": ("HEADSHOT", "#16374A", "#68C8FF"),
    "headshot": ("HEADSHOT", "#16374A", "#68C8FF"),
    "combat_highlight": ("COMBATE", "#1B3150", "#78B9FF"),
    "other_highlight": ("MOMENTO DETETADO", "#24334A", "#B6C7DB"),
    "unknown": ("EVENTO POR CLASSIFICAR", "#24334A", "#B6C7DB"),
}


VIDEO_SOURCE_KIND_LABELS = {
    "game_capture": "Captura de jogo",
    "dshow_input": "Dispositivo de captura de vídeo (webcam/capturadora)",
    "monitor_capture": "Captura de ecrã",
    "window_capture": "Captura de janela",
    "browser_source": "Fonte de navegador",
    "image_source": "Fonte de imagem",
    "ffmpeg_source": "Fonte de vídeo/ficheiro",
}


def format_source_options(inputs: list[dict]) -> list[dict[str, str]]:
    """Build readable OBS source options while retaining exact source names."""
    options = []
    for item in inputs:
        name = str(item.get("inputName") or "").strip()
        if not name:
            continue
        kind = str(item.get("inputKind") or "").strip()
        kind_label = VIDEO_SOURCE_KIND_LABELS.get(kind, kind or "tipo não identificado")
        options.append({
            "label": f"{name}  |  {kind_label}",
            "name": name,
            "kind": kind,
        })
    return sorted(options, key=lambda item: item["label"].casefold())


def save_selected_source(config_path: Path, source_name: str) -> None:
    """Persist only the chosen OBS source without changing other settings."""
    source_name = str(source_name).strip()
    if not source_name:
        raise ValueError("A fonte OBS não pode ficar vazia.")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    obs_config = config.get("obs")
    if not isinstance(obs_config, dict):
        raise ValueError("A configuração não contém a secção OBS esperada.")
    obs_config["source_name"] = source_name
    temporary_path = config_path.with_name(config_path.name + ".tmp")
    try:
        temporary_path.write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_path, config_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def parse_dashboard_line(line: str) -> tuple[str, dict] | None:
    for marker in (
        "DASHBOARD_READY",
        "DASHBOARD_STATUS",
        "DASHBOARD_EVENT",
        "DASHBOARD_BATCH",
        "DASHBOARD_CLIP",
        "DASHBOARD_STOPPED",
    ):
        prefix = f"[{marker}] "
        if line.startswith(prefix):
            try:
                payload = json.loads(line[len(prefix):])
            except (json.JSONDecodeError, TypeError):
                return None
            if isinstance(payload, dict):
                return marker, payload
            return None
    return None


class ObserverDashboard:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("DMGhostPT | Observer Control")
        self.root.configure(bg=BG)
        self.root.geometry("1120x820")
        self.root.minsize(940, 700)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.messages: queue.Queue = queue.Queue()
        self.process: subprocess.Popen | None = None
        self.reader_thread: threading.Thread | None = None
        self.dialog: tk.Toplevel | None = None
        self.password_entry: tk.Entry | None = None
        self.dialog_message: tk.Label | None = None
        self.load_sources_button: tk.Button | None = None
        self.start_button: tk.Button | None = None
        self.source_combo: ttk.Combobox | None = None
        self.source_options: dict[str, dict[str, str]] = {}
        self.source_caption: tk.Label | None = None
        self.ready = False
        self.close_requested = False
        self.last_start_error = ""
        self.stop_file: Path | None = None
        self.clip_count = 0
        self.timer_deadline: float | None = None
        self.timer_waiting_for_finish = False
        self.last_log = tk.StringVar(value="À espera de ligação ao OBS.")
        self.status_widgets: dict[str, tuple[tk.Label, tk.Label, tk.Label]] = {}

        self._build_dashboard()
        self._show_password_dialog()
        self.root.after(100, self._poll_messages)
        self.root.after(100, self._update_timer)

    def _label(self, parent, text, size=10, color=TEXT, weight="normal", **kwargs):
        return tk.Label(
            parent,
            text=text,
            bg=kwargs.pop("bg", parent.cget("bg")),
            fg=color,
            font=("Segoe UI", size, weight),
            anchor=kwargs.pop("anchor", "w"),
            **kwargs,
        )

    def _build_dashboard(self) -> None:
        outer = tk.Frame(self.root, bg=BG, padx=24, pady=20)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x", pady=(0, 18))
        left = tk.Frame(header, bg=BG)
        left.pack(side="left", fill="x", expand=True)
        self._label(left, "DMGHOST  |  OBSERVER", 22, TEXT, "bold").pack(anchor="w")
        self._label(left, "THE HUNTER  •  WARZONE LIVE MONITOR", 9, MUTED, "bold").pack(anchor="w", pady=(3, 0))
        self.source_caption = self._label(left, "FONTE OBS: —", 8, MUTED)
        self.source_caption.pack(anchor="w", pady=(5, 0))

        self.stop_button = tk.Button(
            header,
            text="PARAR OBSERVER",
            command=self.stop_observer,
            bg="#49202A",
            fg="#FFE8EC",
            activebackground="#642A37",
            activeforeground="white",
            relief="flat",
            bd=0,
            padx=18,
            pady=11,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            state="disabled",
        )
        self.stop_button.pack(side="right", padx=(10, 0))

        status_row = tk.Frame(outer, bg=BG)
        status_row.pack(fill="x", pady=(0, 15))
        for index, (key, title, subtitle) in enumerate((
            ("observer", "OBSERVER", "Processo de análise"),
            ("backtrack", "BACKTRACK", "Buffer Aitum"),
            ("recording", "GRAVAÇÃO", "Canvas vertical Aitum"),
            ("clips", "CLIPS", "Pedidos aceites"),
        )):
            status_row.grid_columnconfigure(index, weight=1, uniform="status")
            card = tk.Frame(status_row, bg=PANEL, padx=16, pady=14, highlightthickness=1, highlightbackground="#22334A")
            card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))
            self._label(card, title, 9, MUTED, "bold").pack(anchor="w")
            value = tk.Frame(card, bg=PANEL)
            value.pack(fill="x", pady=(8, 2))
            if key == "clips":
                main = self._label(value, "0", 25, TEXT, "bold")
                main.pack(side="left")
                dot = self._label(value, "●", 15, MUTED, "bold")
                dot.pack(side="right", pady=(5, 0))
                detail = self._label(card, subtitle, 8, MUTED)
            else:
                dot = self._label(value, "●", 16, "#64748B", "bold")
                dot.pack(side="left", padx=(0, 8))
                main = self._label(value, "A AGUARDAR", 14, MUTED, "bold")
                main.pack(side="left")
                detail = self._label(card, subtitle, 8, MUTED)
            detail.pack(anchor="w", pady=(3, 0))
            self.status_widgets[key] = (dot, main, detail)

        timer_card = tk.Frame(outer, bg=PANEL_ALT, padx=20, pady=16, highlightthickness=1, highlightbackground="#2D4563")
        timer_card.pack(fill="x", pady=(0, 16))
        timer_top = tk.Frame(timer_card, bg=PANEL_ALT)
        timer_top.pack(fill="x")
        timer_left = tk.Frame(timer_top, bg=PANEL_ALT)
        timer_left.pack(side="left", fill="x", expand=True)
        self._label(timer_left, "PRÓXIMO CLIP  |  JANELA DE SILÊNCIO", 9, "#AFC5DE", "bold").pack(anchor="w")
        self.timer_caption = self._label(timer_left, "À espera do primeiro evento", 10, MUTED)
        self.timer_caption.pack(anchor="w", pady=(5, 0))
        self.timer_value = self._label(timer_top, "—", 34, TEXT, "bold", bg=PANEL_ALT)
        self.timer_value.pack(side="right", padx=(12, 4))
        self._label(timer_card, "Cada novo evento reinicia os 10 segundos. Só é enviado um pedido ao Aitum quando a janela termina.", 8, MUTED, bg=PANEL_ALT).pack(anchor="w", pady=(10, 0))

        feed_header = tk.Frame(outer, bg=BG)
        feed_header.pack(fill="x", pady=(0, 8))
        self._label(feed_header, "EVENTOS DETETADOS", 11, TEXT, "bold").pack(side="left")
        self.event_total = self._label(feed_header, "0 eventos", 9, MUTED)
        self.event_total.pack(side="right")

        feed_shell = tk.Frame(outer, bg=PANEL, padx=10, pady=10)
        feed_shell.pack(fill="both", expand=True)
        self.feed_canvas = tk.Canvas(feed_shell, bg=PANEL, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(feed_shell, orient="vertical", command=self.feed_canvas.yview)
        self.feed_canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.feed_canvas.pack(side="left", fill="both", expand=True)
        self.feed_inner = tk.Frame(self.feed_canvas, bg=PANEL)
        self.feed_window = self.feed_canvas.create_window((0, 0), window=self.feed_inner, anchor="nw")
        self.feed_inner.bind("<Configure>", lambda _event: self.feed_canvas.configure(scrollregion=self.feed_canvas.bbox("all")))
        self.feed_canvas.bind("<Configure>", lambda event: self.feed_canvas.itemconfigure(self.feed_window, width=event.width))
        self.feed_canvas.bind_all("<MouseWheel>", self._mousewheel)

        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        self._label(footer, "ESTADO", 8, MUTED, "bold").pack(side="left")
        self.log_label = self._label(footer, "À espera de ligação ao OBS.", 8, MUTED)
        self.log_label.pack(side="left", padx=(10, 0), fill="x", expand=True)

    def _mousewheel(self, event) -> None:
        try:
            self.feed_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except tk.TclError:
            pass

    def _show_password_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        self.dialog = dialog
        dialog.title("Ligar ao OBS")
        dialog.configure(bg=PANEL)
        dialog.resizable(False, False)
        dialog.geometry("560x470")
        # The main root stays withdrawn until OBS is ready. On Windows,
        # making this dialog transient for a withdrawn owner can hide it.
        dialog.protocol("WM_DELETE_WINDOW", self.close)

        body = tk.Frame(dialog, bg=PANEL, padx=28, pady=24)
        body.pack(fill="both", expand=True)
        self._label(body, "LIGAÇÃO OBS WEBSOCKET", 15, TEXT, "bold").pack(anchor="w")
        self._label(
            body,
            "Introduz a palavra-passe e escolhe a fonte de imagem que o Observer deve analisar.",
            9,
            MUTED,
            wraplength=480,
            justify="left",
        ).pack(anchor="w", pady=(7, 16))
        self._label(body, "PALAVRA-PASSE", 8, "#B8C7D9", "bold").pack(anchor="w", pady=(0, 6))

        self.password_entry = tk.Entry(
            body,
            show="•",
            bg="#0A1423",
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            font=("Segoe UI", 12),
        )
        self.password_entry.pack(fill="x", ipady=11)
        self.password_entry.bind("<Return>", lambda _event: self._load_obs_sources())

        self.load_sources_button = tk.Button(
            body,
            text="CARREGAR FONTES DO OBS",
            command=self._load_obs_sources,
            bg="#243B59",
            fg="white",
            activebackground="#345477",
            activeforeground="white",
            relief="flat",
            bd=0,
            padx=16,
            pady=10,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.load_sources_button.pack(fill="x", pady=(12, 16))

        self._label(body, "FONTE DE IMAGEM", 8, "#B8C7D9", "bold").pack(anchor="w", pady=(0, 6))
        style = ttk.Style(dialog)
        style.configure(
            "Observer.TCombobox",
            fieldbackground="#0A1423",
            background="#0A1423",
            foreground=TEXT,
            arrowcolor=TEXT,
        )
        self.source_combo = ttk.Combobox(
            body,
            state="readonly",
            style="Observer.TCombobox",
            font=("Segoe UI", 10),
        )
        self.source_combo.pack(fill="x", ipady=5)
        self._label(
            body,
            "PC: normalmente Game Capture. PS5: seleciona Dispositivo de captura de vídeo "
            "(dshow_input) ou o nome da tua capturadora.",
            8,
            MUTED,
            wraplength=480,
            justify="left",
        ).pack(anchor="w", pady=(7, 12))

        self.dialog_message = self._label(
            body,
            "A password não é guardada. A fonte escolhida fica memorizada para a próxima sessão.",
            8,
            MUTED,
            wraplength=480,
            justify="left",
        )
        self.dialog_message.pack(anchor="w", pady=(0, 12))
        self.start_button = tk.Button(
            body,
            text="TESTAR FONTE E INICIAR OBSERVER",
            command=self._submit_password,
            bg="#176B4B",
            fg="white",
            activebackground="#20875F",
            activeforeground="white",
            relief="flat",
            bd=0,
            padx=16,
            pady=11,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            state="disabled",
        )
        self.start_button.pack(fill="x")
        dialog.update_idletasks()
        dialog.lift()
        dialog.grab_set()
        self.password_entry.focus_set()

    def _dialog_status(self, text: str, color: str = MUTED) -> None:
        if self.dialog_message is not None and self.dialog_message.winfo_exists():
            self.dialog_message.configure(text=text, fg=color)

    def _read_obs_connection(self) -> tuple[str, str]:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        obs_config = config.get("obs")
        if not isinstance(obs_config, dict):
            raise ValueError("A configuração não contém a secção OBS esperada.")
        url = str(obs_config.get("url") or "ws://127.0.0.1:4455")
        current_source = str(obs_config.get("source_name") or "")
        return url, current_source

    def _load_obs_sources(self) -> None:
        if self.process is not None and self.process.poll() is None:
            return
        if not CONFIG.is_file():
            self._dialog_status("Falta config.json. Executa primeiro configure.ps1.", RED)
            return
        password = self.password_entry.get() if self.password_entry is not None else ""
        if not password:
            self._dialog_status("Introduz a palavra-passe do OBS.", AMBER)
            return
        try:
            url, current_source = self._read_obs_connection()
        except Exception as exc:
            self._dialog_status(f"Não foi possível ler a configuração OBS: {exc}", RED)
            return

        self.load_sources_button.configure(state="disabled", text="A CARREGAR FONTES...")
        self.start_button.configure(state="disabled")
        self._dialog_status("A ligar ao OBS e a consultar as fontes disponíveis...", AMBER)
        threading.Thread(
            target=self._fetch_obs_sources,
            args=(url, password, current_source),
            daemon=True,
            name="obs-source-list",
        ).start()

    def _fetch_obs_sources(self, url: str, password: str, current_source: str) -> None:
        try:
            with ObsWebSocket(url, password, timeout=10) as obs:
                version = obs.get_version()
                options = format_source_options(obs.get_inputs())
            if not options:
                raise RuntimeError("O OBS não devolveu fontes de entrada.")
            self.messages.put(("sources_loaded", {
                "options": options,
                "current_source": current_source,
                "obs_version": str(version.get("obsVersion") or "OBS"),
            }))
        except Exception as exc:
            self.messages.put(("sources_error", str(exc)))

    def _apply_loaded_sources(self, payload: dict) -> None:
        options = payload.get("options") or []
        self.source_options = {
            str(item["label"]): item
            for item in options
            if isinstance(item, dict) and item.get("label") and item.get("name")
        }
        labels = list(self.source_options)
        self.source_combo.configure(values=labels)
        current_source = str(payload.get("current_source") or "")
        selected = next(
            (label for label, item in self.source_options.items() if item["name"] == current_source),
            "",
        )
        if not selected:
            preferred = ("game_capture", "dshow_input", "monitor_capture", "window_capture")
            selected = next(
                (
                    label for kind in preferred
                    for label, item in self.source_options.items()
                    if item.get("kind") == kind
                ),
                labels[0] if labels else "",
            )
        self.source_combo.set(selected)
        self.load_sources_button.configure(state="normal", text="ATUALIZAR FONTES")
        self.start_button.configure(
            state="normal" if selected else "disabled",
            text="TESTAR FONTE E INICIAR OBSERVER",
        )
        self._dialog_status(
            f"{payload.get('obs_version', 'OBS')} ligado. {len(labels)} fontes encontradas. "
            "Escolhe a fonte que contém o jogo.",
            GREEN,
        )

    def _validate_source_and_start(self, url: str, password: str, source_name: str) -> None:
        try:
            with ObsWebSocket(url, password, timeout=10) as obs:
                inputs = obs.get_inputs()
                available_names = {str(item.get("inputName") or "") for item in inputs}
                if source_name not in available_names:
                    raise RuntimeError(f"A fonte '{source_name}' já não existe no OBS. Atualiza a lista.")
                image_data = obs.get_source_screenshot(source_name, 1280, 720, 78)
            with Image.open(BytesIO(image_data)) as image:
                image.load()
                dimensions = image.size
                if dimensions[0] < 2 or dimensions[1] < 2:
                    raise RuntimeError("O OBS devolveu uma imagem sem dimensões válidas.")
            save_selected_source(CONFIG, source_name)
            self.messages.put(("source_validated", {
                "password": password,
                "source_name": source_name,
                "width": dimensions[0],
                "height": dimensions[1],
            }))
        except Exception as exc:
            self.messages.put(("source_validation_error", str(exc)))

    def _submit_password(self) -> None:
        if self.process is not None and self.process.poll() is None:
            return
        if not PYTHON.is_file():
            self._dialog_status("Ambiente Python não encontrado. Executa primeiro install.ps1.", RED)
            return
        if not OBSERVER.is_file() or not CONFIG.is_file():
            self._dialog_status("Falta observer.py ou config.json. Executa configure.ps1.", RED)
            return
        password = self.password_entry.get() if self.password_entry is not None else ""
        if not password:
            self._dialog_status("Introduz a palavra-passe do OBS.", AMBER)
            return
        selected_label = self.source_combo.get() if self.source_combo is not None else ""
        selected = self.source_options.get(selected_label)
        if not selected:
            self._dialog_status("Carrega as fontes do OBS e escolhe a fonte de imagem.", AMBER)
            return
        try:
            url, _current_source = self._read_obs_connection()
        except Exception as exc:
            self._dialog_status(f"Não foi possível ler a configuração OBS: {exc}", RED)
            return

        source_name = str(selected["name"])
        self.last_start_error = ""
        self.load_sources_button.configure(state="disabled")
        self.start_button.configure(state="disabled", text="A TESTAR A FONTE...")
        self._dialog_status(f"A testar a imagem de '{source_name}' antes de iniciar...", AMBER)
        threading.Thread(
            target=self._validate_source_and_start,
            args=(url, password, source_name),
            daemon=True,
            name="obs-source-validation",
        ).start()

    def _start_observer_process(self, payload: dict) -> None:
        password = str(payload.get("password") or "")
        source_name = str(payload.get("source_name") or "")
        self._dialog_status(
            f"Fonte validada: {source_name} ({payload.get('width')}×{payload.get('height')}). "
            "A iniciar Observer...",
            GREEN,
        )
        command = [
            str(PYTHON),
            "-u",
            str(OBSERVER),
            "run",
            "--config",
            str(CONFIG),
            "--password-stdin",
        ]
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self.password_entry.delete(0, "end")
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation_flags,
                cwd=str(PROJECT_ROOT),
            )
            assert self.process.stdin is not None
            self.process.stdin.write(password + "\n")
            self.process.stdin.flush()
            self.process.stdin.close()
            self.reader_thread = threading.Thread(target=self._read_process_output, daemon=True)
            self.reader_thread.start()
        except Exception as exc:
            self.process = None
            self.load_sources_button.configure(state="normal")
            self.start_button.configure(state="normal", text="TENTAR NOVAMENTE")
            self._dialog_status(f"Não foi possível iniciar: {exc}", RED)

    def _read_process_output(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            return
        try:
            for raw_line in process.stdout:
                self.messages.put(("line", raw_line.rstrip("\r\n")))
            code = process.wait()
            self.messages.put(("exit", code))
        except Exception as exc:
            self.messages.put(("reader_error", str(exc)))

    def _poll_messages(self) -> None:
        try:
            while True:
                kind, value = self.messages.get_nowait()
                if kind == "line":
                    self._handle_line(value)
                elif kind == "exit":
                    self._handle_exit(int(value))
                elif kind == "reader_error":
                    self._set_log(f"Erro a ler o Observer: {value}", RED)
                elif kind == "sources_loaded":
                    self._apply_loaded_sources(value)
                elif kind == "sources_error":
                    self.load_sources_button.configure(state="normal", text="TENTAR CARREGAR FONTES")
                    self.start_button.configure(state="disabled")
                    self._dialog_status(f"Não foi possível carregar as fontes: {value}", RED)
                elif kind == "source_validated":
                    self._start_observer_process(value)
                elif kind == "source_validation_error":
                    self.load_sources_button.configure(state="normal", text="ATUALIZAR FONTES")
                    self.start_button.configure(state="normal", text="TENTAR NOVAMENTE")
                    self._dialog_status(f"Não foi possível usar esta fonte: {value}", RED)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_messages)

    def _handle_line(self, line: str) -> None:
        parsed = parse_dashboard_line(line)
        if parsed is not None:
            event, payload = parsed
            if event == "DASHBOARD_READY":
                self.ready = True
                self.stop_file = Path(payload["stop_file"]) if payload.get("stop_file") else None
                self._apply_status(payload)
                source_name = str(payload.get("source_name") or "")
                if source_name and self.source_caption is not None:
                    self.source_caption.configure(text=f"FONTE OBS: {source_name}")
                if self.dialog is not None and self.dialog.winfo_exists():
                    self.dialog.grab_release()
                    self.dialog.destroy()
                    self.dialog = None
                self.root.deiconify()
                self.stop_button.configure(state="normal")
                self._set_log("Observer iniciado e ligado ao OBS.", GREEN)
            elif event == "DASHBOARD_STATUS":
                self._apply_status(payload)
            elif event == "DASHBOARD_EVENT":
                self._add_event(payload)
            elif event == "DASHBOARD_BATCH":
                self._set_batch(payload)
            elif event == "DASHBOARD_CLIP":
                if payload.get("accepted") is True:
                    self.clip_count += 1
                    self._set_clip_count()
                    self._clear_batch()
                    self._set_log(
                        f"Pedido de clip aceite pelo Aitum ({payload.get('event_count', 1)} evento(s)).",
                        GREEN,
                    )
                else:
                    self._clear_batch()
                    self._set_log(f"Falha no pedido Aitum: {payload.get('error', 'erro desconhecido')}", RED)
            elif event == "DASHBOARD_STOPPED":
                self._set_log("Observer parado.", AMBER)
            return

        if line.startswith("ERRO:") or "[ERRO AITUM]" in line or "Traceback" in line:
            self.last_start_error = line[-260:]
            self._set_log(line[-220:], RED)
            if self.dialog is not None and self.dialog.winfo_exists():
                self._dialog_status(line[-220:], RED)
        elif line.startswith("[CLIP AGRUPADO]"):
            self._set_log(line, AMBER)
        elif line.startswith("[AVISO"):
            self._set_log(line, AMBER)

    def _apply_status(self, payload: dict) -> None:
        self._set_status("observer", payload.get("observer") is True, "ONLINE" if payload.get("observer") else "PARADO")
        if payload.get("aitum_connected") is True:
            self._set_status("backtrack", payload.get("backtrack") is True, "ATIVO" if payload.get("backtrack") else "INATIVO")
            self._set_status("recording", payload.get("recording") is True, "A GRAVAR" if payload.get("recording") else "PARADO")
            self.status_widgets["backtrack"][2].configure(
                text=(
                    f"60s definidos no Aitum • {payload.get('canvas_width', '—')}×{payload.get('canvas_height', '—')}"
                    if payload.get("canvas_width") else "60s definidos no Aitum (confirmar manualmente)"
                )
            )
        else:
            self._set_status("backtrack", False, "SEM LIGAÇÃO")
            self._set_status("recording", False, "SEM LIGAÇÃO")
        if payload.get("error"):
            self._set_log(str(payload["error"]), RED)

    def _set_status(self, key: str, active: bool, value: str) -> None:
        dot, main, _detail = self.status_widgets[key]
        color = GREEN if active else RED
        dot.configure(fg=color)
        main.configure(text=value, fg=color)

    def _set_clip_count(self) -> None:
        dot, main, detail = self.status_widgets["clips"]
        main.configure(text=str(self.clip_count), fg=TEXT)
        dot.configure(fg=GREEN)
        detail.configure(text="Pedidos aceites pelo Aitum")

    def _set_batch(self, payload: dict) -> None:
        remaining = max(0.0, float(payload.get("remaining_seconds", 10.0)))
        self.timer_deadline = time.monotonic() + remaining
        self.timer_waiting_for_finish = False
        count = int(payload.get("event_count", 1))
        self.timer_caption.configure(
            text=f"{count} evento(s) agrupado(s) • A aguardar {int(payload.get('quiet_seconds', 10))}s sem novos eventos"
        )
        self._update_timer_display(remaining)

    def _clear_batch(self) -> None:
        self.timer_deadline = None
        self.timer_waiting_for_finish = False
        self.timer_value.configure(text="—", fg=TEXT)
        self.timer_caption.configure(text="Clip enviado ao Aitum • À espera do próximo evento")

    def _update_timer(self) -> None:
        if self.timer_deadline is not None:
            remaining = max(0.0, self.timer_deadline - time.monotonic())
            self._update_timer_display(remaining)
            if remaining <= 0.0:
                self.timer_caption.configure(text="Janela concluída • A finalizar análise e a enviar ao Aitum")
                self.timer_value.configure(fg=AMBER)
        self.root.after(100, self._update_timer)

    def _update_timer_display(self, remaining: float) -> None:
        self.timer_value.configure(text=f"{remaining:04.1f}s", fg=GREEN if remaining > 3 else AMBER)

    def _add_event(self, payload: dict) -> None:
        category = str(payload.get("category", "unknown")).lower()
        title, card_bg, accent = CATEGORY_STYLE.get(category, CATEGORY_STYLE["unknown"])
        decision = str(payload.get("decision", "uncertain")).lower()
        if decision == "ignore":
            title = "EVENTO IGNORADO  |  " + title
            accent = MUTED
        elif decision == "uncertain":
            title = "EVENTO INCERTO  |  " + title
            accent = AMBER

        card = tk.Frame(self.feed_inner, bg=card_bg, padx=14, pady=11, highlightthickness=1, highlightbackground=accent)
        card.pack(fill="x", pady=(0, 9))
        top = tk.Frame(card, bg=card_bg)
        top.pack(fill="x")
        self._label(top, title, 11, accent, "bold", bg=card_bg).pack(side="left")
        timestamp = datetime.now().strftime("%H:%M:%S")
        self._label(top, timestamp, 8, MUTED, bg=card_bg).pack(side="right")
        summary = str(payload.get("summary") or payload.get("decision") or "Evento detetado.")
        self._label(card, summary, 10, TEXT, bg=card_bg, wraplength=950, justify="left").pack(anchor="w", pady=(7, 4))
        meta = f"{payload.get('source', 'HUD')}  •  {payload.get('event_id', '')}"
        self._label(card, meta, 8, MUTED, bg=card_bg).pack(anchor="w")
        children = self.feed_inner.winfo_children()
        while len(children) > 30:
            children[0].destroy()
            children = self.feed_inner.winfo_children()
        self.event_total.configure(text=f"{len(children)} eventos")
        self.feed_canvas.update_idletasks()
        self.feed_canvas.yview_moveto(1.0)

    def _set_log(self, text: str, color: str = MUTED) -> None:
        self.log_label.configure(text=text, fg=color)

    def stop_observer(self) -> None:
        if self.process is None or self.process.poll() is not None:
            self._set_log("Observer já está parado.", MUTED)
            return
        if self.stop_file is None:
            self._set_log("Ainda não foi recebido o canal de paragem segura.", AMBER)
            return
        try:
            self.stop_file.touch(exist_ok=True)
            self.stop_button.configure(state="disabled")
            self._set_log("A terminar o Observer e a fechar o lote de clips pendente...", AMBER)
        except OSError as exc:
            self._set_log(f"Não foi possível pedir a paragem: {exc}", RED)

    def _handle_exit(self, code: int) -> None:
        self._set_status("observer", False, "PARADO")
        self.stop_button.configure(state="disabled")
        if self.dialog is not None and self.dialog.winfo_exists():
            self.load_sources_button.configure(state="normal", text="ATUALIZAR FONTES")
            self.start_button.configure(state="normal", text="TENTAR NOVAMENTE")
            detail = self.last_start_error or (
                "Não foi possível iniciar. Confirma a password OBS, OBS aberto e Aitum ativo."
            )
            self._dialog_status(f"{detail} (código de saída: {code})", RED)
        else:
            self._set_log(f"Observer terminou (código {code}).", AMBER if code == 0 else RED)
        if self.close_requested:
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    def _wait_for_shutdown_before_close(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.root.after(250, self._wait_for_shutdown_before_close)
            return
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def close(self) -> None:
        if self.close_requested:
            return
        self.close_requested = True
        if self.process is not None and self.process.poll() is None:
            if self.stop_file is not None:
                try:
                    self.stop_file.touch(exist_ok=True)
                    self._set_log("A terminar o Observer de forma segura...", AMBER)
                    self.root.after(250, self._wait_for_shutdown_before_close)
                    return
                except OSError:
                    pass
            self.process.terminate()
            self.root.after(250, self._wait_for_shutdown_before_close)
            return
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    ObserverDashboard().run()
