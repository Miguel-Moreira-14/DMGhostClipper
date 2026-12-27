"""Native settings form shared by connection and dashboard views."""
import json
import os
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog

from observer import default_config, load_config

BG, FIELD, TEXT, MUTED = "#0B1018", "#17202F", "#F5F7FB", "#A9B7C9"
RED, GREEN = "#B32036", "#4CDE9A"

# Only declared parameters are shown. Unknown settings stay untouched.
GROUPS = (
    ("GERAL", (
        ("obs.source_name", "Fonte do OBS"),
        ("analysis.clip_quiet_seconds", "Agrupar kills até (s)", 1, 30),
        ("storage.directory", "Pasta das sessões"),
        ("recording.directory", "Pasta Aitum (vazia para deteção automática)"),
        ("aitum.canvas_width", "Largura da saída Aitum (px)", 320, 4096),
        ("aitum.canvas_height", "Altura da saída Aitum (px)", 240, 4096),
    ), "Indica a pasta e a resolução já configuradas no Aitum. O Clipper não altera o OBS."),
    ("JOGO COMPLETO", (
        ("recording.before_seconds", "Antes do evento (s)", 0, 3600),
        ("recording.after_seconds", "Depois do evento (s)", 0, 3600),
        ("recording.maximum_highlights", "Máximo de clips por partida", 1, 100),
        ("recording.analysis_interval_seconds", "Intervalo do OCR (s)", .5, 5),
        ("recording.qwen_interval_seconds", "Intervalo do Qwen (s)", 1, 120),
        ("recording.file_wait_seconds", "Espera pelo vídeo (s)", 5, 180),
    ), "A janela precisa de pelo menos 2 s. O intervalo do Qwen deve ser múltiplo do intervalo do OCR."),
    ("CAPTURA", (
        ("capture.image_width", "Largura (px)", 320, 4096),
        ("capture.image_height", "Altura (px)", 240, 4096),
        ("capture.image_quality", "Qualidade JPEG (%)", 40, 100),
        ("capture.interval_seconds", "Intervalo de observação (s)", .25, 5),
        ("analysis.candidate_group_gap_seconds", "Intervalo entre candidatos (s)", .1, 60),
    ), "A captura dedicada do HUD em Backtrack usa 1920 × 1080 e um alvo de 4 FPS em fontes 16∶9. Estes ajustes destinam-se à captura geral."),
    ("IA LOCAL", (
        ("ollama.model", "Modelo de visão instalado"),
        ("ollama.timeout_seconds", "Tempo de espera (s)", 5, 120),
        ("analysis.num_ctx", "Contexto (tokens)", 1, 8192),
        ("analysis.num_predict", "Limite de resposta (tokens)", 1, 4096),
        ("analysis.max_pending_qwen", "Pedidos pendentes", 1, 16),
        ("analysis.qwen_image_max_width", "Largura máxima (px)", 1, 4096),
        ("analysis.qwen_image_max_height", "Altura máxima (px)", 1, 4096),
        ("analysis.qwen_image_quality", "Qualidade JPEG (%)", 1, 100),
    ), "Usa o nome exato de um modelo local. A análise geral limita o contexto inicial a 4096 e a resposta inicial a 256 tokens."),
)

def read_values(path):
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ValueError("Versão de configuração inválida.")
    defaults = default_config()
    for section, values in raw.items():
        if section in defaults and isinstance(defaults[section], dict):
            if not isinstance(values, dict):
                raise ValueError("Secção inválida — " + section)
            defaults[section].update(values)
    return defaults


def save_values(path, original, changes):
    """Validate a staged copy with the runtime parser before replacing the file."""
    snapshot = path.read_bytes()
    current = read_values(path)
    raw = json.loads(snapshot.decode("utf-8-sig"))
    defaults = default_config()
    for _, fields, _ in GROUPS:
        for key, label, *limits in fields:
            section, name = key.split(".")
            text = changes[key].strip()
            old = original[section][name]
            if text == str(old):
                continue
            if current[section][name] != old:
                raise ValueError(f"{label} mudou noutra janela. Cancela e volta a editar.")
            value = text
            if limits:
                kind = type(defaults[section][name])
                try:
                    value = kind(text.replace(",", "."))
                except (ValueError, OverflowError):
                    raise ValueError(f"{label} requer um número" + (" inteiro." if kind is int else ".")) from None
                if not limits[0] <= value <= limits[1]:
                    raise ValueError(f"{label} deve ficar entre {limits[0]} e {limits[1]}.")
            elif not text and key != "recording.directory":
                raise ValueError(f"Preenche o campo {label}.")
            elif name == "directory" and text and not Path(os.path.expandvars(text)).expanduser().is_dir():
                raise ValueError(f"Escolhe uma pasta existente em {label}.")
            raw.setdefault(section, {})[name] = value
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".clipper-", suffix=".tmp", delete=False) as f:
            tmp = Path(f.name)
            json.dump(raw, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        load_config(tmp)
        if path.read_bytes() != snapshot:
            raise ValueError("As definições mudaram. Cancela e volta a editar.")
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class SettingsEditor(tk.Frame):
    def __init__(self, parent, path):
        super().__init__(parent, bg=BG, padx=14, pady=14)
        self.path = path
        self.values = {}
        self.tabs = []
        self.pages = []
        self.notice = tk.Label(self, bg=BG, fg=MUTED, anchor="w", justify="left",
                               font=("Segoe UI", 9), wraplength=670)
        self.notice.pack(fill="x", pady=(0,12))
        try:
            self.original = read_values(path)
        except (ValueError, OSError):
            self.notice.configure(text="Não foi possível ler as definições. O ficheiro foi preservado.", fg="#FF8799")
            return
        tabs = tk.Frame(self,bg=BG)
        tabs.pack(fill="x",pady=(0,12))
        pane = tk.Frame(self,bg=BG)
        pane.pack(fill="x")
        pane.columnconfigure(0,weight=1)
        for index,(title,fields,note) in enumerate(GROUPS):
            self.tabs.append(self.button(tabs,title,lambda i=index:self.select(i)))
            page = tk.Frame(pane,bg=BG)
            page.grid(row=0,column=0,sticky="nsew")
            self.pages.append(page)
            page.columnconfigure(1,weight=1)
            for i,(key,label,*limits) in enumerate(fields):
                section,name = key.split(".")
                var = self.values[key] = tk.StringVar(self, value=str(self.original[section][name]))
                tk.Label(page,text=label,fg=TEXT,bg=BG,font=("Segoe UI",10),anchor="w").grid(
                    row=i,column=0,sticky="w",padx=(0,16))
                entry=tk.Entry(page,textvariable=var,bg=FIELD,fg=TEXT,insertbackground=TEXT,
                               font=("Segoe UI",10),relief="flat",highlightthickness=1,
                               highlightbackground="#303E52",highlightcolor=RED)
                folder = name == "directory"
                entry.grid(row=i,column=1,columnspan=1 if folder else 2,sticky="ew",pady=4,ipady=6)
                if folder:
                    tk.Button(page,text="Escolher…",bg=FIELD,fg=TEXT,relief="flat",cursor="hand2",
                              command=lambda v=var:self.browse(v)).grid(row=i,column=2,padx=(6,0))
            tk.Label(page,text=note,font=("Segoe UI",9),fg=MUTED,bg=BG,wraplength=730,
                     justify="left").grid(row=len(fields),column=0,columnspan=3,sticky="w",pady=10)
        actions = tk.Frame(self,bg=BG)
        actions.pack(fill="x",pady=(12,0))
        self.save_button=self.button(actions,"GUARDAR ALTERAÇÕES",self.save,RED)
        self.button(actions,"CANCELAR",self.reload)
        self.select(0)
        self.notice.configure(text="As alterações entram em vigor no próximo arranque do Observer.")
        tk.Label(self,text="OBS   127.0.0.1:4455      •      Ollama   127.0.0.1:11434",
                 fg=MUTED,bg=BG,font=("Segoe UI",9)).pack(anchor="w",pady=(14,0))

    def button(self, row, text, action, color=FIELD):
        btn=tk.Button(row,text=text,command=action,bg=color,fg=TEXT,activebackground=RED,
                      activeforeground="white",font=("Segoe UI",9,"bold"),relief="flat",
                      cursor="hand2",padx=13,pady=7,bd=0)
        btn.pack(side="left",padx=(0,6))
        return btn

    def select(self,index):
        self.pages[index].tkraise()
        for i,button in enumerate(self.tabs):
            button.configure(bg=RED if i==index else FIELD)

    def browse(self,var):
        folder=filedialog.askdirectory(parent=self,initialdir=var.get() or str(Path.home()),mustexist=True)
        if folder:
            var.set(str(Path(folder)))

    def reload(self):
        try:
            self.original=read_values(self.path)
        except (ValueError,OSError):
            self.notice.configure(text="Não foi possível recarregar as definições.",fg="#FF8799")
            return
        for key,var in self.values.items():
            section,name=key.split(".")
            var.set(str(self.original[section][name]))
        self.notice.configure(text="Alterações canceladas.",fg=MUTED)

    def save(self):
        try:
            save_values(self.path,self.original,{k:v.get() for k,v in self.values.items()})
        except (ValueError,OSError,KeyError,TypeError) as exc:
            self.notice.configure(text=str(exc) if isinstance(exc,ValueError) else "Não foi possível guardar as definições.",fg="#FF8799")
            return
        self.reload()
        self.notice.configure(text="Guardado. As alterações serão aplicadas no próximo arranque do Observer.",fg=GREEN)

