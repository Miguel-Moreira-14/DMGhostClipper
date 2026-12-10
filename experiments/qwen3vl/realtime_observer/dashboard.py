from __future__ import annotations

import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import tkinter as tk
from tkinter import filedialog, ttk
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageTk

from obs_ws import ObsWebSocket


HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parents[2]
OBSERVER = HERE / "observer.py"
PYTHON = HERE / ".venv" / "Scripts" / "python.exe"
CONFIG = Path(os.environ.get("APPDATA", str(Path.home()))) / "DMGhostClipperObserver" / "config.json"
RECENT_CLIPS_FILE = CONFIG.with_name("recent-clips.json")
EVENT_ICON_FILE = HERE / "assets" / "event-skull.png"

BG = "#05070B"
SIDEBAR = "#080B12"
PANEL = "#0C111A"
PANEL_ALT = "#111925"
BORDER = "#263244"
TEXT = "#F4F6FA"
MUTED = "#8996A8"
GREEN = "#58F56B"
RED = "#FF263D"
RED_DARK = "#641421"
AMBER = "#F5B942"

CATEGORY_STYLE = {
    "enemy_downed": ("DOWNED", "#2A2117", "#F5B942"),
    "enemy_killed": ("ELIMINATION", "#32121D", "#FF5878"),
    "elimination": ("ELIMINATION", "#32121D", "#FF5878"),
    "double_kill": ("DOUBLE KILL", "#2B1740", "#C29BFF"),
    "triple_kill": ("TRIPLE KILL", "#3A2615", "#FFD166"),
    "squad_wipe": ("SQUAD WIPE", "#123B37", "#54E0C0"),
    "victory": ("VICTORY", "#153D2B", "#65E59A"),
    "headshot_elimination": ("HEADSHOT", "#16374A", "#68C8FF"),
    "headshot": ("HEADSHOT", "#16374A", "#68C8FF"),
    "combat_highlight": ("COMBAT", "#172E45", "#78B9FF"),
    "other_highlight": ("HIGHLIGHT", "#202B3A", "#B6C7DB"),
    "unknown": ("MOMENT", "#24202A", "#B6C7DB"),
}

EVENT_PRESENTATION = {
    "enemy_downed": ("DOWNED", "☠", "DOWN", "#2A2117", "#F5B942"),
    "enemy_killed": ("ELIMINATION", "☠", "KILL", "#32121D", "#FF5878"),
    "elimination": ("ELIMINATION", "☠", "KILL", "#32121D", "#FF5878"),
    "double_kill": ("DOUBLE KILL", "☠×2", "2 KILLS", "#2B1740", "#C29BFF"),
    "triple_kill": ("TRIPLE KILL", "☠×3", "3 KILLS", "#3A2615", "#FFD166"),
    "squad_wipe": ("SQUAD WIPE", "☠×4", "SQUAD", "#123B37", "#54E0C0"),
    "victory": ("VICTORY", "♛", "WIN", "#153D2B", "#65E59A"),
    "headshot_elimination": ("HEADSHOT", "☠", "HEADSHOT", "#16374A", "#68C8FF"),
    "headshot": ("HEADSHOT", "☠", "HEADSHOT", "#16374A", "#68C8FF"),
    "combat_highlight": ("COMBAT", "✦", "COMBAT", "#172E45", "#78B9FF"),
    "other_highlight": ("HIGHLIGHT", "✦", "MOMENT", "#202B3A", "#B6C7DB"),
    "unknown": ("MOMENT", "?", "AI", "#24202A", "#B6C7DB"),
}

CLIP_CATEGORY_LABELS = {
    "squad_wipe": "SQUAD WIPE",
    "triple_kill": "TRIPLE KILL",
    "double_kill": "DOUBLE KILL",
    "elimination": "ELIMINATION",
    "headshot": "HEADSHOT",
    "victory": "VICTORY",
    "intense_combat": "COMBAT",
    "enemy_downed": "DOWNED",
    "other": "HIGHLIGHT",
    "unknown": "HIGHLIGHT",
}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".m4v", ".ts", ".avi"}
MAX_RECENT_CLIPS = 12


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


def event_display_label(category: str) -> str:
    """Return only the short event name shown in the recent-events panel."""
    return EVENT_PRESENTATION.get(str(category or "unknown").lower(), EVENT_PRESENTATION["unknown"])[0]


def clip_display_label(value: str | Path) -> str:
    """Read the highlight category from the generated filename, not its AI explanation."""
    stem = Path(str(value)).stem.lower()
    wrapped = f"_{stem}_"
    for category in sorted(CLIP_CATEGORY_LABELS, key=len, reverse=True):
        if f"_{category}_" in wrapped:
            return CLIP_CATEGORY_LABELS[category]
    return "HIGHLIGHT"


def merge_recent_clip_paths(
    existing: list[str] | None,
    incoming: list[str] | None,
    limit: int = MAX_RECENT_CLIPS,
) -> list[str]:
    """Put new existing video files first, remove duplicates and cap the shelf."""
    merged: list[str] = []
    seen: set[str] = set()
    for raw in [*(incoming or []), *(existing or [])]:
        value = str(raw or "").strip()
        if not value:
            continue
        path = Path(os.path.expandvars(value)).expanduser()
        if path.suffix.lower() not in VIDEO_EXTENSIONS or not path.is_file():
            continue
        try:
            resolved = str(path.resolve())
        except OSError:
            resolved = str(path)
        key = os.path.normcase(resolved)
        if key in seen:
            continue
        seen.add(key)
        merged.append(resolved)
        if len(merged) >= max(1, int(limit)):
            break
    return merged


def load_recent_clip_paths(path: Path, limit: int = MAX_RECENT_CLIPS) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    return merge_recent_clip_paths(None, [str(item) for item in payload], limit)


def save_recent_clip_paths(path: Path, clip_paths: list[str]) -> None:
    paths = merge_recent_clip_paths(None, clip_paths)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(
            json.dumps(paths, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def next_recording_mode(current: str, clicked: str) -> str:
    """Toggle one mode on/off; selecting the other mode switches exclusively."""
    if clicked not in {"backtrack", "full"}:
        raise ValueError(f"Modo de gravação inválido: {clicked}")
    if current not in {"off", "backtrack", "full"}:
        raise ValueError(f"Modo atual inválido: {current}")
    return "off" if current == clicked else clicked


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


def save_recording_directory(config_path: Path, directory: str | Path) -> None:
    """Persist only the Aitum recording directory without replacing other settings."""
    selected = Path(directory).expanduser().resolve(strict=True)
    if not selected.is_dir():
        raise ValueError(f"A pasta de gravação não existe: {selected}")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    recording = config.setdefault("recording", {})
    if not isinstance(recording, dict):
        raise ValueError("A configuração não contém a secção recording esperada.")
    recording["directory"] = str(selected)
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
        "DASHBOARD_MATCH",
        "DASHBOARD_MATCH_ANALYSIS",
        "DASHBOARD_SOURCE",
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
        self.event_icon_image: ImageTk.PhotoImage | None = None
        try:
            with Image.open(EVENT_ICON_FILE) as icon_source:
                icon_image = icon_source.convert("RGBA").resize(
                    (52, 52), Image.Resampling.LANCZOS
                )
                self.event_icon_image = ImageTk.PhotoImage(
                    icon_image, master=self.root
                )
        except (OSError, tk.TclError):
            self.event_icon_image = None
        self.root.geometry("1480x930")
        self.root.minsize(1180, 820)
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
        self.active_source_combo: ttk.Combobox | None = None
        self.active_source_apply_button: tk.Button | None = None
        self.active_source_options: dict[str, dict[str, str]] = {}
        self.current_source_name = ""
        self.pending_source_name: str | None = None
        self.ready = False
        self.close_requested = False
        self.last_start_error = ""
        self.stop_file: Path | None = None
        self.clip_count = 0
        self.timer_deadline: float | None = None
        self.timer_waiting_for_finish = False
        self.last_log = tk.StringVar(value="À espera de ligação ao OBS.")
        self.status_widgets: dict[str, tuple[tk.Label, tk.Label, tk.Label]] = {}
        self.detection_counts = {
            "kills": 0, "double_kills": 0, "triple_kills": 0,
            "squad_wipes": 0, "intense": 0,
        }
        self.detection_count_labels: dict[str, tk.Label] = {}
        self.detection_bars: dict[str, tuple[tk.Canvas, int]] = {}
        self.recent_clips = load_recent_clip_paths(RECENT_CLIPS_FILE)
        self.clip_canvas: tk.Canvas | None = None
        self.clip_inner: tk.Frame | None = None
        self.clip_window: int | None = None
        self.clip_count_label: tk.Label | None = None
        self.recording_mode = "backtrack"
        self.backtrack_auto_start: bool | None = None
        self.backtrack_auto_start_source = ""
        self.mode_buttons: dict[str, tk.Button] = {}
        self.mode_caption: tk.Label | None = None
        self.center_status: tk.Label | None = None
        self.timer_title: tk.Label | None = None
        self.mode_file: Path | None = None
        self.recording_directory = ""
        self.recording_directory_source = ""
        self.pending_recording_mode: str | None = None
        self.recording_folder_label: tk.Label | None = None

        self._build_dashboard()
        self._refresh_recent_clips()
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
        root_shell = tk.Frame(self.root, bg=BG)
        root_shell.pack(fill="both", expand=True)

        # Left rail: restrained branding and current module.
        sidebar = tk.Frame(root_shell, bg=SIDEBAR, width=194, padx=17, pady=22)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = tk.Frame(sidebar, bg=SIDEBAR)
        brand.pack(fill="x", pady=(2, 28))
        self._label(brand, "DMGHOST", 19, TEXT, "bold", bg=SIDEBAR).pack(anchor="w")
        self._label(brand, "PT  /  CLIPPER", 11, RED, "bold", bg=SIDEBAR).pack(anchor="w", pady=(0, 5))
        self._label(brand, "THE HUNTER", 8, MUTED, "bold", bg=SIDEBAR).pack(anchor="w")
        accent = tk.Frame(sidebar, bg=RED, height=2)
        accent.pack(fill="x", pady=(0, 22))

        self._label(sidebar, "PAINEL ATIVO", 8, MUTED, "bold", bg=SIDEBAR).pack(anchor="w", pady=(0, 10))
        active = tk.Frame(
            sidebar, bg="#351019", highlightthickness=1,
            highlightbackground=RED, padx=10, pady=12,
        )
        active.pack(fill="x")
        self._label(active, "⌂   DASHBOARD", 10, TEXT, "bold", bg="#351019").pack(anchor="w")
        self._label(
            sidebar,
            "Deteção de eventos, controlo Aitum e clips gerados.",
            8, MUTED, bg=SIDEBAR, wraplength=155, justify="left",
        ).pack(anchor="w", pady=(12, 0))

        spacer = tk.Frame(sidebar, bg=SIDEBAR)
        spacer.pack(fill="both", expand=True)
        self._label(sidebar, "DMGHOST CLIPPER", 8, MUTED, "bold", bg=SIDEBAR).pack(anchor="w")
        self._label(sidebar, "OBSERVER  •  LOCAL AI", 7, RED, "bold", bg=SIDEBAR).pack(anchor="w", pady=(4, 0))

        content = tk.Frame(root_shell, bg=BG, padx=22, pady=18)
        content.pack(side="left", fill="both", expand=True)

        header = tk.Frame(content, bg=BG)
        header.pack(fill="x", pady=(0, 16))
        head_left = tk.Frame(header, bg=BG)
        head_left.pack(side="left", fill="x", expand=True)
        self._label(head_left, "O B S E R V E R", 21, TEXT, "bold", bg=BG).pack(anchor="w")
        self._label(
            head_left, "DMGHOSTPT  •  MONITORIZAÇÃO  •  DETEÇÃO  •  CLIPES AUTOMÁTICOS",
            8, MUTED, "bold", bg=BG
        ).pack(anchor="w", pady=(4, 0))
        tk.Frame(head_left, bg=RED, height=2, width=220).pack(anchor="w", pady=(8, 0))

        self.stop_button = tk.Button(
            header,
            text="PARAR OBSERVER",
            command=self.stop_observer,
            bg=RED_DARK,
            fg="#FFE9EC",
            activebackground=RED,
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

        self.source_caption = self._label(header, "FONTE OBS: —", 8, MUTED, bg=BG)
        self.source_caption.pack(side="right", padx=(0, 16), pady=(16, 0))

        source_controls = tk.Frame(header, bg=BG)
        source_controls.pack(side="right", padx=(0, 12), pady=(7, 0))
        source_style = ttk.Style(self.root)
        try:
            source_style.theme_use("clam")
        except tk.TclError:
            pass
        source_style.configure(
            "ActiveSource.TCombobox",
            fieldbackground="#0A1423",
            background="#0A1423",
            foreground=TEXT,
            arrowcolor=TEXT,
        )
        self.active_source_combo = ttk.Combobox(
            source_controls,
            state="readonly",
            style="ActiveSource.TCombobox",
            width=28,
            font=("Segoe UI", 9),
        )
        self.active_source_combo.pack(side="left", ipady=3)
        self.active_source_apply_button = tk.Button(
            source_controls,
            text="APLICAR FONTE",
            command=self._apply_source_to_running_observer,
            bg="#243B59",
            fg="white",
            activebackground="#345477",
            activeforeground="white",
            relief="flat",
            bd=0,
            padx=10,
            pady=7,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
            state="disabled",
        )
        self.active_source_apply_button.pack(side="left", padx=(6, 0))

        # Top status strip.
        status_row = tk.Frame(content, bg=BG)
        status_row.pack(fill="x", pady=(0, 14))
        status_specs = (
            ("observer", "OBSERVER", "Motor de análise"),
            ("backtrack", "BACKTRACK", "Buffer Aitum"),
            ("recording", "GRAVAÇÃO", "Canvas vertical"),
            ("clips", "CLIPES", "Pedidos aceites"),
        )
        for index, (key, title, subtitle) in enumerate(status_specs):
            status_row.grid_columnconfigure(index, weight=1, uniform="status")
            card = tk.Frame(
                status_row, bg="#0B1019", padx=14, pady=12,
                highlightthickness=1, highlightbackground="#47202A",
            )
            card.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))
            self._label(card, title, 8, MUTED, "bold", bg="#0B1019").pack(anchor="w")
            value = tk.Frame(card, bg="#0B1019")
            value.pack(fill="x", pady=(7, 2))
            if key == "clips":
                main = self._label(value, "0", 22, TEXT, "bold", bg="#0B1019")
                main.pack(side="left")
                dot = self._label(value, "●", 12, MUTED, "bold", bg="#0B1019")
                dot.pack(side="right", pady=(5, 0))
                detail = self._label(card, subtitle, 8, MUTED, bg="#0B1019")
            else:
                dot = self._label(value, "●", 13, "#596579", "bold", bg="#0B1019")
                dot.pack(side="left", padx=(0, 8))
                main = self._label(value, "A AGUARDAR", 12, MUTED, "bold", bg="#0B1019")
                main.pack(side="left")
                detail = self._label(card, subtitle, 8, MUTED, bg="#0B1019")
            detail.pack(anchor="w", pady=(3, 0))
            self.status_widgets[key] = (dot, main, detail)

        # Main work area: detection, Observer core, recent events.
        middle = tk.Frame(content, bg=BG)
        middle.pack(fill="both", expand=True)

        detection = tk.Frame(
            middle, bg=PANEL, width=250, padx=15, pady=14,
            highlightthickness=1, highlightbackground=BORDER,
        )
        detection.pack(side="left", fill="y", padx=(0, 10))
        detection.pack_propagate(False)
        self._label(detection, "⌖  DETEÇÃO EM TEMPO REAL", 10, TEXT, "bold", bg=PANEL).pack(anchor="w")
        tk.Frame(detection, bg=RED, height=2).pack(fill="x", pady=(10, 14))

        detection_specs = (
            ("kills", "Kills"),
            ("double_kills", "Double Kills"),
            ("triple_kills", "Triple Kills"),
            ("squad_wipes", "Squad Wipes"),
            ("intense", "Ação intensa"),
        )
        for key, label in detection_specs:
            row = tk.Frame(detection, bg=PANEL)
            row.pack(fill="x", pady=(0, 11))
            top = tk.Frame(row, bg=PANEL)
            top.pack(fill="x")
            self._label(top, label, 9, TEXT, "bold", bg=PANEL).pack(side="left")
            count = self._label(top, "0", 10, TEXT, "bold", bg=PANEL)
            count.pack(side="right")
            self.detection_count_labels[key] = count
            bar = tk.Canvas(row, height=7, bg="#202936", highlightthickness=0, bd=0)
            bar.pack(fill="x", pady=(6, 0))
            rect = bar.create_rectangle(0, 0, 0, 7, fill=GREEN, outline="")
            self.detection_bars[key] = (bar, rect)

        detection_note = self._label(
            detection,
            "CONTAGEM DESTA SESSÃO",
            7, RED, "bold", bg=PANEL,
        )
        detection_note.pack(anchor="w", side="bottom", pady=(12, 0))

        center = tk.Frame(
            middle, bg=PANEL, padx=16, pady=12,
            highlightthickness=1, highlightbackground=BORDER,
        )
        center.pack(side="left", fill="both", expand=True, padx=(0, 10))
        self._label(center, "NÚCLEO DE MONITORIZAÇÃO", 9, MUTED, "bold", bg=PANEL).pack(anchor="n")

        orb = tk.Canvas(center, height=205, bg=PANEL, highlightthickness=0, bd=0)
        orb.pack(fill="x", pady=(4, 0))
        self.center_status = tk.Label(
            orb, text="À AGUARDAR", bg=PANEL, fg=AMBER,
            font=("Segoe UI", 12, "bold"),
        )
        orb.bind("<Configure>", self._draw_observer_orb)

        # Backtrack and Full Match remain directly controllable from this panel.
        mode_box = tk.Frame(center, bg="#111722", padx=12, pady=10, highlightthickness=1, highlightbackground="#6A2331")
        mode_box.pack(fill="x", pady=(0, 10))
        self._label(mode_box, "MODO DE GRAVAÇÃO", 8, MUTED, "bold", bg="#111722").pack(anchor="w")
        mode_row = tk.Frame(mode_box, bg=PANEL_ALT)
        mode_row.pack(fill="x", pady=(8, 5))
        backtrack_mode = tk.Frame(mode_row, bg="#351019", highlightthickness=1, highlightbackground=RED, padx=10, pady=8)
        backtrack_mode.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.mode_buttons["backtrack"] = tk.Button(
            backtrack_mode, text="●  BACKTRACK  |  ATIVO",
            command=lambda: self._select_recording_mode("backtrack"),
            bg="#351019", fg=TEXT, activebackground="#4A1420",
            activeforeground="white", relief="flat", bd=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2",
        )
        self.mode_buttons["backtrack"].pack(fill="x")
        full_mode = tk.Frame(mode_row, bg="#171D27", highlightthickness=1, highlightbackground="#344052", padx=10, pady=8)
        full_mode.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.mode_buttons["full"] = tk.Button(
            full_mode, text="◷  JOGO COMPLETO",
            command=lambda: self._select_recording_mode("full"),
            bg="#171D27", fg=MUTED, activebackground="#202A38",
            activeforeground=TEXT, relief="flat", bd=0,
            font=("Segoe UI", 9, "bold"), cursor="hand2",
        )
        self.mode_buttons["full"].pack(fill="x")
        self.mode_caption = self._label(
            mode_box,
            "Backtrack selecionado. Os clips são guardados após eventos HUD confirmados.",
            8, MUTED, bg=PANEL_ALT, wraplength=500, justify="left",
        )
        self.mode_caption.pack(anchor="w", pady=(4, 0))

        folder_row = tk.Frame(mode_box, bg=PANEL_ALT)
        folder_row.pack(fill="x", pady=(8, 0))
        self.recording_folder_label = self._label(
            folder_row, "PASTA AITUM: a detetar automaticamente...", 7, MUTED,
            bg=PANEL_ALT, wraplength=390, justify="left",
        )
        self.recording_folder_label.pack(side="left", fill="x", expand=True)
        self.recording_folder_button = tk.Button(
            folder_row, text="ESCOLHER PASTA", command=self._choose_recording_folder,
            bg="#202B3A", fg=TEXT, activebackground="#34445B",
            activeforeground="white", relief="flat", bd=0, padx=10, pady=5,
            font=("Segoe UI", 7, "bold"), cursor="hand2",
        )
        self.recording_folder_button.pack(side="right", padx=(8, 0))

        manual_row = tk.Frame(mode_box, bg=PANEL_ALT)
        manual_row.pack(fill="x", pady=(8, 0))
        tk.Button(
            manual_row, text="FORÇAR INÍCIO", command=lambda: self._send_match_action("force_start"),
            bg="#243A2B", fg="#BFFFC5", activebackground="#31563D",
            activeforeground="white", relief="flat", bd=0, padx=10, pady=6,
            font=("Segoe UI", 8, "bold"), cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=(0, 5))
        tk.Button(
            manual_row, text="FORÇAR FIM", command=lambda: self._send_match_action("force_end"),
            bg="#48202A", fg="#FFE5E8", activebackground="#642B38",
            activeforeground="white", relief="flat", bd=0, padx=10, pady=6,
            font=("Segoe UI", 8, "bold"), cursor="hand2",
        ).pack(side="left", fill="x", expand=True, padx=(5, 0))

        timer_card = tk.Frame(
            center, bg="#111722", padx=13, pady=9,
            highlightthickness=1, highlightbackground="#3B2730",
        )
        timer_card.pack(fill="x")
        timer_top = tk.Frame(timer_card, bg="#111722")
        timer_top.pack(fill="x")
        timer_left = tk.Frame(timer_top, bg="#111722")
        timer_left.pack(side="left", fill="x", expand=True)
        self.timer_title = self._label(
            timer_left, "PRÓXIMO CLIP  /  JANELA DE SILÊNCIO",
            8, MUTED, "bold", bg="#111722",
        )
        self.timer_title.pack(anchor="w")
        self.timer_caption = self._label(timer_left, "À espera do primeiro evento", 9, TEXT, bg="#111722")
        self.timer_caption.pack(anchor="w", pady=(4, 0))
        self.timer_value = self._label(timer_top, "—", 25, TEXT, "bold", bg="#111722")
        self.timer_value.pack(side="right", padx=(10, 2))
        self._label(
            timer_card,
            "Cada novo evento confirmado reinicia a janela antes do pedido único ao Aitum.",
            7, MUTED, bg="#111722",
        ).pack(anchor="w", pady=(7, 0))

        recent = tk.Frame(
            middle, bg=PANEL, width=320, padx=12, pady=12,
            highlightthickness=1, highlightbackground=BORDER,
        )
        recent.pack(side="right", fill="y")
        recent.pack_propagate(False)
        recent_header = tk.Frame(recent, bg=PANEL)
        recent_header.pack(fill="x", pady=(0, 8))
        self._label(recent_header, "◎  EVENTOS RECENTES", 10, TEXT, "bold", bg=PANEL).pack(side="left")
        self.event_total = self._label(recent_header, "0", 8, MUTED, bg=PANEL)
        self.event_total.pack(side="right")
        tk.Frame(recent, bg=RED, height=2).pack(fill="x", pady=(0, 8))

        feed_shell = tk.Frame(recent, bg=PANEL, padx=2, pady=2)
        feed_shell.pack(fill="both", expand=True)
        self.feed_canvas = tk.Canvas(feed_shell, bg=PANEL, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(feed_shell, orient="vertical", command=self.feed_canvas.yview)
        self.feed_canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.feed_canvas.pack(side="left", fill="both", expand=True)
        self.feed_inner = tk.Frame(self.feed_canvas, bg=PANEL)
        self.feed_window = self.feed_canvas.create_window((0, 0), window=self.feed_inner, anchor="nw")
        self.feed_inner.bind(
            "<Configure>",
            lambda _event: self.feed_canvas.configure(scrollregion=self.feed_canvas.bbox("all")),
        )
        self.feed_canvas.bind(
            "<Configure>",
            lambda event: self.feed_canvas.itemconfigure(self.feed_window, width=event.width),
        )
        self.feed_canvas.bind_all("<MouseWheel>", self._mousewheel)

        # Generated clips shelf. Only real paths returned by the local analyser are shown.
        clips_panel = tk.Frame(
            content, bg="#0B1019", padx=13, pady=10,
            highlightthickness=1, highlightbackground="#5B202E",
        )
        clips_panel.pack(fill="x", pady=(12, 0))
        clips_header = tk.Frame(clips_panel, bg="#0B1019")
        clips_header.pack(fill="x", pady=(0, 7))
        self._label(
            clips_header, "▣  CLIPES GERADOS RECENTEMENTE",
            9, TEXT, "bold", bg="#0B1019",
        ).pack(side="left")
        self.clip_count_label = self._label(
            clips_header, "0 vídeos", 8, MUTED, bg="#0B1019",
        )
        self.clip_count_label.pack(side="right")
        tk.Frame(clips_panel, bg=RED, height=2).pack(fill="x", pady=(0, 7))
        self.clip_canvas = tk.Canvas(
            clips_panel, height=88, bg="#0B1019", highlightthickness=0, bd=0,
        )
        clip_scroll = tk.Scrollbar(
            clips_panel, orient="horizontal", command=self.clip_canvas.xview,
        )
        self.clip_canvas.configure(xscrollcommand=clip_scroll.set)
        self.clip_canvas.pack(fill="x", expand=False)
        clip_scroll.pack(fill="x", pady=(3, 0))
        self.clip_inner = tk.Frame(self.clip_canvas, bg="#0B1019")
        self.clip_window = self.clip_canvas.create_window(
            (0, 0), window=self.clip_inner, anchor="nw",
        )
        self.clip_inner.bind(
            "<Configure>",
            lambda _event: self.clip_canvas.configure(
                scrollregion=self.clip_canvas.bbox("all")
            ),
        )

        footer = tk.Frame(content, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        tk.Frame(footer, bg="#1E2938", height=1).pack(fill="x", pady=(0, 8))
        self._label(footer, "●", 12, GREEN, "bold", bg=BG).pack(side="left")
        self._label(footer, "OBSERVER LOCAL  •  PROCESSAMENTO OFFLINE", 7, MUTED, "bold", bg=BG).pack(side="left", padx=(6, 18))
        self.log_label = self._label(footer, "À espera de ligação ao OBS.", 8, MUTED, bg=BG)
        self.log_label.pack(side="left", fill="x", expand=True)

    def _draw_observer_orb(self, event) -> None:
        canvas = event.widget
        canvas.delete("all")
        cx, cy = max(115, event.width / 2), 100
        for radius, color, width in (
            (88, "#4D1722", 2), (80, RED, 3), (68, "#8E1B2B", 1),
            (55, "#44202A", 2), (41, "#263244", 1),
        ):
            canvas.create_oval(
                cx-radius, cy-radius, cx+radius, cy+radius,
                outline=color, width=width,
            )
        for angle in range(0, 360, 15):
            radians = math.radians(angle)
            outer = 101 if angle % 45 == 0 else 96
            x1, y1 = cx + 93 * math.cos(radians), cy + 93 * math.sin(radians)
            x2, y2 = cx + outer * math.cos(radians), cy + outer * math.sin(radians)
            canvas.create_line(
                x1, y1, x2, y2,
                fill=RED if angle % 45 == 0 else "#79303D",
                width=2 if angle % 45 == 0 else 1,
            )
        canvas.create_text(cx, cy-12, text="☠", fill=TEXT, font=("Segoe UI Symbol", 39, "bold"))
        canvas.create_text(cx, cy+42, text="OBSERVER", fill=TEXT, font=("Segoe UI", 17, "bold"))
        canvas.create_window(cx, cy+70, window=self.center_status)

    def _write_recording_control(
        self,
        action: str = "none",
        source_name: str | None = None,
    ) -> bool:
        if self.mode_file is None:
            self._set_log("O canal de controlo do modo ainda não está disponível.", AMBER)
            return False
        payload = {
            "mode": self.pending_recording_mode if self.pending_recording_mode is not None else self.recording_mode,
            "action": action,
            "command_id": uuid.uuid4().hex,
            "recording_directory": self.recording_directory,
            "source_name": (
                source_name
                if source_name is not None
                else self.pending_source_name or self.current_source_name
            ),
        }
        temporary = self.mode_file.with_name(self.mode_file.name + ".tmp")
        try:
            self.mode_file.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self.mode_file)
            return True
        except OSError as exc:
            self._set_log(f"Não foi possível enviar comando ao Observer: {exc}", RED)
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def _refresh_mode_buttons(self, pending_mode: str | None = None) -> None:
        selected = pending_mode if pending_mode is not None else self.recording_mode
        backtrack_active = selected == "backtrack"
        full_active = selected == "full"
        self.mode_buttons["backtrack"].configure(
            text=("●  BACKTRACK  |  PARAR" if backtrack_active else "BACKTRACK  |  INICIAR"),
            bg=("#351019" if backtrack_active else "#171D27"),
            fg=(TEXT if backtrack_active else MUTED),
            activebackground=("#4A1420" if backtrack_active else "#202A38"),
        )
        self.mode_buttons["full"].configure(
            text=("●  JOGO COMPLETO  |  PARAR" if full_active else "JOGO COMPLETO  |  INICIAR"),
            bg=("#351019" if full_active else "#171D27"),
            fg=(TEXT if full_active else MUTED),
            activebackground=("#4A1420" if full_active else "#202A38"),
        )
        if pending_mode is not None:
            self.mode_caption.configure(
                text=f"Modo {pending_mode.upper()} pedido. A terminar o modo anterior em segurança.",
                fg=AMBER,
            )
        elif selected == "full":
            directory_text = self.recording_directory or (
                self.recording_directory_source
                or "seleciona a pasta que coincide com Aitum Recording Path"
            )
            self.mode_caption.configure(
                text=(
                    "Jogo completo ativo: clica novamente para desligar este modo e, "
                    "se estiver a gravar, fechar a gravação atual. Pasta: " + directory_text
                ),
                fg=TEXT,
            )
        elif selected == "backtrack":
            self.mode_caption.configure(
                text="Backtrack ativo: clica novamente para parar o buffer Aitum e desligar este modo.",
                fg=TEXT,
            )
        else:
            self.mode_caption.configure(
                text="Modos desligados. Clica em BACKTRACK ou JOGO COMPLETO para iniciar.",
                fg=MUTED,
            )

        if self.backtrack_auto_start is True:
            warning = (
                "AVISO: O Aitum tem o arranque automático de Backtrack ativo. "
                "Pode reativar o buffer depois de PARAR enquanto o OBS transmite/grava. "
                "Desativa 'Backtrack runs while streaming/recording' em Aitum Vertical → "
                "Settings → General → Backtrack e desliga também Always On no dock."
            )
            self.mode_caption.configure(
                text=self.mode_caption.cget("text") + "\n" + warning,
                fg=AMBER,
            )

        if self.timer_title is not None:
            if self.recording_mode == "full":
                self.timer_title.configure(text="JOGO COMPLETO  /  ESTADO DA PARTIDA")
                if self.timer_deadline is None:
                    self.timer_caption.configure(text="À espera de detetar o início da partida")
                    self.timer_value.configure(text="READY", fg=TEXT)
            elif self.recording_mode == "backtrack":
                self.timer_title.configure(text="PRÓXIMO CLIP  /  JANELA DE SILÊNCIO")
                if self.timer_deadline is None:
                    self.timer_caption.configure(text="À espera do primeiro evento")
                    self.timer_value.configure(text="—", fg=TEXT)
            else:
                self.timer_title.configure(text="CAPTURA DESLIGADA")
                if self.timer_deadline is None:
                    self.timer_caption.configure(text="Backtrack e Jogo Completo estão parados.")
                    self.timer_value.configure(text="OFF", fg=MUTED)

    def _select_recording_mode(self, mode: str) -> None:
        if mode not in {"backtrack", "full"}:
            return
        target = next_recording_mode(self.recording_mode, mode)
        self.recording_mode = target
        self.pending_recording_mode = None
        self._refresh_mode_buttons()
        self._write_recording_control()
        if target == "off":
            message = f"Paragem do modo {mode.upper()} solicitada."
            color = AMBER
        else:
            message = f"Arranque do modo {target.upper()} solicitado."
            color = GREEN
        self._set_log(message, color)

    def _choose_recording_folder(self) -> None:
        initial = self.recording_directory or str(Path.home())
        selected = filedialog.askdirectory(
            parent=self.root,
            title="Selecionar pasta de gravação do Aitum Vertical",
            initialdir=initial,
            mustexist=True,
        )
        if not selected:
            return
        try:
            save_recording_directory(CONFIG, selected)
        except Exception as exc:
            self._set_log(f"Não foi possível guardar a pasta no config: {exc}", RED)
            return
        self.recording_directory = str(Path(selected).resolve())
        if self.recording_folder_label is not None:
            self.recording_folder_label.configure(
                text=f"PASTA AITUM / PASTA A ANALISAR: {self.recording_directory}", fg=GREEN
            )
        self._write_recording_control()
        self.mode_caption.configure(
            text=(
                "Pasta selecionada para localizar o ficheiro terminado. "
                "Tem de coincidir com Aitum Vertical → Settings → Recording → Recording Path; "
                "este seletor não altera a definição interna do plugin."
            ),
            fg=AMBER,
        )
        self._refresh_mode_buttons()
        self._set_log("Pasta de gravação do Aitum enviada ao Observer; confirma que coincide com o Aitum.", AMBER)

    def _send_match_action(self, action: str) -> None:
        if action not in {"force_start", "force_end"}:
            return
        if self.recording_mode != "full":
            self._set_log("Seleciona primeiro o modo Jogo completo.", AMBER)
            return
        self._write_recording_control(action)
        self._set_log(
            "Comando de início manual enviado." if action == "force_start"
            else "Comando de fim manual enviado.",
            AMBER,
        )

    def _update_detection_metrics(self) -> None:
        maximum = max(5, max(self.detection_counts.values(), default=0))
        for key, value in self.detection_counts.items():
            label = self.detection_count_labels.get(key)
            if label is not None:
                label.configure(text=str(value))
            bar_info = self.detection_bars.get(key)
            if bar_info is not None:
                canvas, item = bar_info
                width = max(1, canvas.winfo_width())
                fill = int((width - 1) * min(1.0, value / maximum))
                canvas.coords(item, 0, 0, fill, 7)

    def _mousewheel(self, event) -> None:
        try:
            self.feed_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except tk.TclError:
            pass

    def _refresh_recent_clips(self) -> None:
        if self.clip_inner is None:
            return
        for child in self.clip_inner.winfo_children():
            child.destroy()

        self.recent_clips = merge_recent_clip_paths(self.recent_clips, [])
        if self.clip_count_label is not None:
            count = len(self.recent_clips)
            self.clip_count_label.configure(
                text=f"{count} vídeo(s)" if count != 1 else "1 vídeo"
            )

        if not self.recent_clips:
            placeholder = tk.Frame(
                self.clip_inner, bg="#111722", padx=16, pady=12,
                highlightthickness=1, highlightbackground="#263244",
            )
            placeholder.pack(side="left", fill="y", padx=(0, 8))
            self._label(
                placeholder,
                "À espera dos primeiros clips individuais gerados pela análise IA.",
                8, MUTED, bg="#111722",
            ).pack(anchor="w")
            return

        for clip_path in self.recent_clips:
            path = Path(clip_path)
            title = clip_display_label(path)
            tile = tk.Frame(
                self.clip_inner, bg="#151B27", width=236, height=76,
                padx=8, pady=7, highlightthickness=1,
                highlightbackground="#572231",
            )
            tile.pack(side="left", padx=(0, 8), pady=1)
            tile.pack_propagate(False)

            emblem = tk.Canvas(
                tile, width=56, height=58, bg="#25101A",
                highlightthickness=1, highlightbackground=RED, bd=0,
            )
            emblem.pack(side="left", padx=(0, 9))
            if self.event_icon_image is not None:
                emblem.create_image(28, 27, image=self.event_icon_image)
            else:
                emblem.create_text(
                    28, 23, text="☠", fill="#FFE8ED",
                    font=("Segoe UI Symbol", 22, "bold"),
                )
            emblem.create_text(
                28, 46, text="MP4", fill=RED,
                font=("Segoe UI", 8, "bold"),
            )

            details = tk.Frame(tile, bg="#151B27")
            details.pack(side="left", fill="both", expand=True)
            self._label(
                details, title, 9, "#FF7188", "bold", bg="#151B27",
            ).pack(anchor="w")
            filename = path.name
            self._label(
                details, filename, 7, MUTED, bg="#151B27",
                wraplength=145, justify="left",
            ).pack(anchor="w", pady=(2, 4))
            tk.Button(
                details,
                text="▶  ABRIR VÍDEO",
                command=lambda selected=clip_path: self._open_recent_clip(selected),
                bg="#641421", fg="#FFE9EC",
                activebackground=RED, activeforeground="white",
                relief="flat", bd=0, padx=8, pady=3,
                font=("Segoe UI", 7, "bold"), cursor="hand2",
            ).pack(anchor="w")

        if self.clip_canvas is not None:
            self.clip_canvas.update_idletasks()
            self.clip_canvas.configure(scrollregion=self.clip_canvas.bbox("all"))

    def _add_recent_clips(self, clip_paths: list[str] | None) -> list[str]:
        previous = set(self.recent_clips)
        self.recent_clips = merge_recent_clip_paths(self.recent_clips, clip_paths or [])
        added = [path for path in self.recent_clips if path not in previous]
        try:
            save_recent_clip_paths(RECENT_CLIPS_FILE, self.recent_clips)
        except OSError as exc:
            self._set_log(f"Os vídeos foram gerados, mas não foi possível guardar a lista: {exc}", AMBER)
        self._refresh_recent_clips()
        return added

    def _open_recent_clip(self, clip_path: str) -> None:
        path = Path(clip_path)
        if not path.is_file():
            self.recent_clips = [item for item in self.recent_clips if item != clip_path]
            try:
                save_recent_clip_paths(RECENT_CLIPS_FILE, self.recent_clips)
            except OSError:
                pass
            self._refresh_recent_clips()
            self._set_log("Este vídeo já não está na localização guardada.", RED)
            return
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
            self._set_log(f"A abrir vídeo: {path.name}", GREEN)
        except OSError as exc:
            self._set_log(f"Não foi possível abrir '{path.name}': {exc}", RED)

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
            bg=RED_DARK,
            fg="white",
            activebackground=RED,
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

    def _set_current_source_name(self, source_name: str) -> None:
        self.current_source_name = str(source_name or "").strip()
        selected_label = next(
            (
                label for label, item in self.active_source_options.items()
                if item.get("name") == self.current_source_name
            ),
            "",
        )
        if self.active_source_combo is not None:
            self.active_source_combo.set(selected_label or self.current_source_name)
        if self.source_caption is not None:
            self.source_caption.configure(
                text=f"FONTE OBS: {self.current_source_name or '—'}"
            )

    def _apply_live_source_options(self, inputs: list[dict], current_source: str) -> None:
        options = format_source_options(inputs if isinstance(inputs, list) else [])
        self.active_source_options = {
            str(item["label"]): item
            for item in options
            if item.get("label") and item.get("name")
        }
        labels = list(self.active_source_options)
        if self.active_source_combo is not None:
            self.active_source_combo.configure(values=labels)
        self.pending_source_name = None
        self._set_current_source_name(current_source)
        if self.active_source_apply_button is not None:
            self.active_source_apply_button.configure(
                state="normal" if labels else "disabled",
                text="APLICAR FONTE",
            )

    def _apply_source_to_running_observer(self) -> None:
        if self.process is None or self.process.poll() is not None:
            self._set_log("O Observer não está em execução.", AMBER)
            return
        if self.active_source_combo is None:
            self._set_log("O seletor de fonte ainda não está disponível.", AMBER)
            return
        selected = self.active_source_options.get(self.active_source_combo.get())
        if not selected:
            self._set_log("Escolhe uma fonte de imagem da lista do OBS.", AMBER)
            return
        source_name = str(selected.get("name") or "").strip()
        if not source_name:
            self._set_log("A fonte selecionada não tem um nome válido.", RED)
            return
        if source_name == self.current_source_name:
            self._set_log(f"O Observer já está a analisar '{source_name}'.", MUTED)
            return

        self.pending_source_name = source_name
        if self.active_source_apply_button is not None:
            self.active_source_apply_button.configure(
                state="disabled",
                text="A APLICAR...",
            )
        if self._write_recording_control(source_name=source_name):
            self._set_log(
                f"A validar e a mudar a análise para '{source_name}'...",
                AMBER,
            )
        else:
            self.pending_source_name = None
            self._set_current_source_name(self.current_source_name)
            if self.active_source_apply_button is not None:
                self.active_source_apply_button.configure(
                    state="normal",
                    text="APLICAR FONTE",
                )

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
                self.mode_file = Path(payload["mode_file"]) if payload.get("mode_file") else None
                self.recording_mode = str(payload.get("recording_mode") or "backtrack")
                auto_start = payload.get("backtrack_auto_start")
                self.backtrack_auto_start = auto_start if isinstance(auto_start, bool) else None
                self.backtrack_auto_start_source = str(payload.get("backtrack_auto_start_source") or "")
                self.recording_directory = str(payload.get("recording_directory") or "")
                self.recording_directory_source = str(payload.get("recording_directory_source") or "")
                if self.recording_folder_label is not None:
                    folder_text = (
                        f"PASTA AITUM: {self.recording_directory}"
                        if self.recording_directory else
                        f"PASTA AITUM: {self.recording_directory_source or 'não encontrada — confirma as definições Aitum'}"
                    )
                    self.recording_folder_label.configure(
                        text=folder_text,
                        fg=GREEN if self.recording_directory else AMBER,
                    )
                self._apply_status(payload)
                self._refresh_mode_buttons()
                source_name = str(payload.get("source_name") or "")
                self._apply_live_source_options(
                    payload.get("source_inputs") or [],
                    source_name,
                )
                if self.dialog is not None and self.dialog.winfo_exists():
                    self.dialog.grab_release()
                    self.dialog.destroy()
                    self.dialog = None
                self.root.deiconify()
                self.stop_button.configure(state="normal")
                self._set_log("Observer iniciado e ligado ao OBS.", GREEN)
            elif event == "DASHBOARD_STATUS":
                self._apply_status(payload)
            elif event == "DASHBOARD_SOURCE":
                source_status = str(payload.get("status") or "")
                if source_status == "changed":
                    source_name = str(payload.get("source_name") or "")
                    self.pending_source_name = None
                    self._set_current_source_name(source_name)
                    try:
                        save_selected_source(CONFIG, source_name)
                    except Exception as exc:
                        self._set_log(
                            f"Fonte alterada para '{source_name}', mas não foi possível guardar a preferência: {exc}",
                            AMBER,
                        )
                    else:
                        self._set_log(
                            f"Observer agora analisa '{source_name}'. Backtrack e gravação mantidos.",
                            GREEN,
                        )
                    if self.active_source_apply_button is not None:
                        self.active_source_apply_button.configure(
                            state="normal",
                            text="APLICAR FONTE",
                        )
                else:
                    self.pending_source_name = None
                    self._set_current_source_name(self.current_source_name)
                    if self.active_source_apply_button is not None:
                        self.active_source_apply_button.configure(
                            state="normal",
                            text="APLICAR FONTE",
                        )
                    self._set_log(
                        str(payload.get("error") or "Não foi possível mudar a fonte OBS."),
                        RED,
                    )
            elif event == "DASHBOARD_EVENT":
                self._add_event(payload)
            elif event == "DASHBOARD_BATCH":
                if payload.get("clear") is True:
                    self._clear_batch()
                else:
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
            elif event == "DASHBOARD_MATCH":
                status = str(payload.get("status") or "")
                match_id = str(payload.get("match_id") or "")
                if status == "match_started":
                    self._set_status("recording", False, "INÍCIO DETETADO")
                    self._set_log(
                        f"Início da partida detetado: {payload.get('signal', 'sinal confirmado')}. "
                        "A confirmar o arranque da gravação Aitum.",
                        AMBER,
                    )
                elif status == "recording":
                    self._set_status("recording", True, "A GRAVAR JOGO")
                    self.timer_caption.configure(text="Aitum Vertical está a gravar a cena completa.")
                    self.timer_value.configure(text="REC", fg=GREEN)
                    self._set_log(
                        f"Partida {match_id}: Aitum Vertical está a gravar.",
                        GREEN,
                    )
                elif status in {"closing", "analysing", "match_ended"}:
                    self._set_status("recording", False, "A FECHAR / ANALISAR")
                    self.timer_caption.configure(text="A fechar a gravação e a preparar a análise local.")
                    self.timer_value.configure(text="AI", fg=AMBER)
                    self._set_log(
                        f"Partida terminada {match_id}. A preparar análise local.",
                        AMBER,
                    )
                elif status == "folder_ready":
                    self.recording_directory = str(payload.get("recording_directory") or "")
                    if self.recording_folder_label is not None:
                        self.recording_folder_label.configure(
                            text=f"PASTA AITUM: {self.recording_directory}", fg=GREEN
                        )
                    self._refresh_mode_buttons()
                elif status == "error":
                    error_event = str(payload.get("event") or "")
                    if error_event in {"start_failed", "file_not_found", "invalid_recording_directory", "aitum_path_not_configured"}:
                        self._set_status("recording", False, "FALHA GRAVAÇÃO")
                    elif error_event == "stop_failed":
                        self._set_status("recording", True, "PARAGEM PENDENTE")
                    detected_directory = str(payload.get("recording_directory") or "")
                    if detected_directory:
                        self.recording_directory = detected_directory
                        if self.recording_folder_label is not None:
                            self.recording_folder_label.configure(
                                text=f"PASTA AITUM DETETADA: {detected_directory}",
                                fg=GREEN,
                            )
                    self._set_log(
                        str(payload.get("error") or payload.get("message") or "Erro na gravação da partida."),
                        RED,
                    )
                elif status == "external_recording":
                    self._set_log(
                        str(payload.get("message") or "O Aitum já estava a gravar; não foi assumido controlo."),
                        AMBER,
                    )
            elif event == "DASHBOARD_MATCH_ANALYSIS":
                status = str(payload.get("status") or "")
                if status == "started":
                    self.timer_title.configure(text="ANÁLISE IA  /  PARTIDA COMPLETA")
                    self.timer_caption.configure(text="Windows OCR e Qwen local a procurar os melhores momentos.")
                    self.timer_value.configure(text="AI", fg=AMBER)
                    self._set_log(
                        f"A analisar partida {payload.get('match_id')} com Windows OCR e Qwen local...",
                        AMBER,
                    )
                elif status == "completed":
                    self.timer_title.configure(text="ANÁLISE CONCLUÍDA")
                    self.timer_caption.configure(
                        text=f"{len(payload.get('clip_files') or [])} clip(s) individual(is) gerado(s)."
                    )
                    self.timer_value.configure(text="OK", fg=GREEN)
                    clip_files = payload.get("clip_files") or []
                    added_clips = self._add_recent_clips(
                        [str(path) for path in clip_files if isinstance(path, str)]
                    )
                    created = len(clip_files)
                    self.clip_count += created
                    self._set_clip_count()
                    self._set_log(
                        f"Análise concluída: {created} clips individuais criados "
                        f"({len(added_clips)} atalhos novos no painel).",
                        GREEN,
                    )
                elif status == "failed":
                    self._set_log(
                        f"Falha na análise da partida: {payload.get('error') or payload.get('log') or 'ver log'}",
                        RED,
                    )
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
        if "backtrack_auto_start" in payload:
            auto_start = payload.get("backtrack_auto_start")
            self.backtrack_auto_start = auto_start if isinstance(auto_start, bool) else None
            self.backtrack_auto_start_source = str(payload.get("backtrack_auto_start_source") or "")
        reported_source = str(payload.get("source_name") or "").strip()
        if reported_source and self.pending_source_name is None and reported_source != self.current_source_name:
            self._set_current_source_name(reported_source)
        mode = payload.get("recording_mode")
        pending_mode = payload.get("pending_recording_mode")
        if mode in {"off", "backtrack", "full"}:
            self.recording_mode = str(mode)
            self.pending_recording_mode = (
                str(pending_mode) if pending_mode in {"off", "backtrack", "full"} else None
            )
            self._refresh_mode_buttons(self.pending_recording_mode)
        directory = str(payload.get("recording_directory") or "")
        if directory and directory != self.recording_directory:
            self.recording_directory = directory
            if self.recording_folder_label is not None:
                self.recording_folder_label.configure(text=f"PASTA AITUM: {directory}", fg=GREEN)
        if self.center_status is not None:
            self.center_status.configure(
                text="ATIVO" if payload.get("observer") is True else "OFFLINE",
                fg=GREEN if payload.get("observer") is True else RED,
            )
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
        detail.configure(text="Pedidos Aitum + clips IA")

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
        if category in {"elimination", "enemy_killed", "headshot", "headshot_elimination"}:
            self.detection_counts["kills"] += 1
        elif category == "double_kill":
            self.detection_counts["double_kills"] += 1
        elif category == "triple_kill":
            self.detection_counts["triple_kills"] += 1
        elif category == "squad_wipe":
            self.detection_counts["squad_wipes"] += 1
        elif category in {"combat_highlight", "other_highlight"}:
            self.detection_counts["intense"] += 1
        self._update_detection_metrics()

        title, glyph, stamp, card_bg, accent = EVENT_PRESENTATION.get(
            category, EVENT_PRESENTATION["unknown"]
        )
        decision = str(payload.get("decision", "uncertain")).lower()
        if decision == "ignore":
            state_text, state_color = "DESCARTADO", MUTED
        elif decision == "uncertain":
            state_text, state_color = "A REVER", AMBER
        else:
            state_text, state_color = "CONFIRMADO", GREEN

        timestamp = datetime.now().strftime("%H:%M:%S")
        observed_at = str(payload.get("observed_at") or "")
        if observed_at:
            try:
                timestamp = datetime.fromisoformat(
                    observed_at.replace("Z", "+00:00")
                ).astimezone().strftime("%H:%M:%S")
            except ValueError:
                pass

        card = tk.Frame(
            self.feed_inner, bg="#111722", padx=8, pady=8,
            highlightthickness=1, highlightbackground=accent,
        )
        card.pack(fill="x", pady=(0, 8))

        icon_tile = tk.Canvas(
            card, width=64, height=62, bg=card_bg,
            highlightthickness=1, highlightbackground=accent, bd=0,
        )
        icon_tile.pack(side="left", padx=(0, 10))
        if self.event_icon_image is not None:
            icon_tile.create_image(32, 25, image=self.event_icon_image)
        else:
            icon_tile.create_text(
                32, 23, text=glyph, fill="#F6F7FB",
                font=("Segoe UI Symbol", 20, "bold"),
            )
        icon_tile.create_text(
            32, 48, text=stamp, fill=accent,
            font=("Segoe UI", 7, "bold"),
        )

        details = tk.Frame(card, bg="#111722")
        details.pack(side="left", fill="both", expand=True)
        self._label(
            details, title, 10, accent, "bold", bg="#111722",
        ).pack(anchor="w")
        self._label(
            details, timestamp, 8, MUTED, bg="#111722",
        ).pack(anchor="w", pady=(3, 1))
        self._label(
            details, state_text, 7, state_color, "bold", bg="#111722",
        ).pack(anchor="w")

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
