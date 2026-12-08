from __future__ import annotations

import argparse
import base64
import json
import math
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont

OLLAMA = "http://127.0.0.1:11434"
MODEL = "qwen3-vl:4b-instruct"
TW, TH, LABEL = 288, 512, 32
COLS, ROWS = 4, 3
PER_SHEET = COLS * ROWS
CATEGORIES = {
    "victory": 100, "squad_wipe": 95, "triple_kill": 90,
    "double_kill": 85, "elimination": 70, "headshot": 65,
    "intense_combat": 55, "enemy_downed": 40, "other": 20, "unknown": 0,
}
SCHEMA = {
    "type": "object",
    "properties": {"highlights": {
        "type": "array", "maxItems": 8,
        "items": {"type": "object", "properties": {
            "frame_id": {"type": "string", "maxLength": 12},
            "category": {"type": "string", "enum": list(CATEGORIES)},
            "score": {"type": "integer", "minimum": 1, "maximum": 5},
            "reason": {"type": "string", "maxLength": 240},
            "visible_evidence": {"type": "string", "maxLength": 240},
        }, "required": ["frame_id", "category", "score", "reason", "visible_evidence"],
            "additionalProperties": False},
    }},
    "required": ["highlights"], "additionalProperties": False,
}
PROMPT = """És um analista conservador de highlights de Call of Duty Warzone.
A imagem é uma folha de contacto do mesmo vídeo. Lê as células por linhas, da esquerda para a direita. Cada célula contém um ID e o tempo relativo; o mapa abaixo confirma a correspondência.
Escolhe no máximo 3 momentos realmente interessantes: eliminação visível no HUD, Double Kill, Triple Kill, Squad Wipe, Victory, headshot ou combate excepcionalmente intenso.
Não escolhas apenas corrida, mira, loot, explosões genéricas ou tiros sem evidência de resultado.
ENEMY DOWN/DOWNED significa apenas derrube, nunca eliminação confirmada. Não inventes kills, nomes, contadores, texto HUD ou resultados.
Devolve o ID exato da melhor célula como âncora. Score 5 = extraordinário e claro; 4 = muito bom; 3 = interessante; 1-2 = não incluir. Se não houver evidência clara, devolve lista vazia.
Não repitas o mesmo momento. Escreve reason e visible_evidence em português de Portugal. Responde apenas com o JSON exigido."""

@dataclass(frozen=True)
class Frame:
    id: str
    seconds: float
    path: Path

@dataclass
class Pick:
    source: Path
    frame_id: str
    seconds: float
    category: str
    score: int
    reason: str
    evidence: str
    start: float
    end: float
    audio: bool

def run(command: list[str], timeout: int = 600, log: Path | None = None) -> str:
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=timeout,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    output = (result.stdout or "") + (result.stderr or "")
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(output, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"Falhou ({result.returncode}): {command[0]}\n{output[-4000:]}")
    return result.stdout or ""

def tools() -> tuple[str, str]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise FileNotFoundError("FFmpeg e FFprobe têm de estar no PATH.")
    return ffmpeg, ffprobe

def probe(ffprobe: str, path: Path) -> dict[str, Any]:
    raw = run([ffprobe, "-v", "error", "-show_entries",
               "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
               "-of", "json", str(path)], 60)
    data = json.loads(raw)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration", 0))
    if not video or not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"Vídeo ou duração inválida: {path.name}")
    return {"duration": duration, "size_bytes": int(data.get("format", {}).get("size", path.stat().st_size)),
            "video": video, "audio": audio}

def check_model(model: str, timeout: int) -> str:
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
        response = client.get(OLLAMA + "/api/tags")
        response.raise_for_status()
        installed = [x.get("name") for x in response.json().get("models", [])]
        exact = next((x for x in installed if x == model), None)
        if exact is None:
            exact = next((x for x in installed if str(x).startswith(model + ":")), None)
        if not exact:
            raise RuntimeError(f"Modelo local {model} não encontrado. Não serão descarregados modelos.")
        details = client.post(OLLAMA + "/api/show", json={"model": exact})
        details.raise_for_status()
        if "vision" not in details.json().get("capabilities", []):
            raise RuntimeError(f"O modelo {exact} não declara capacidade de visão.")
    return str(exact)

def extract(ffmpeg: str, source: Path, duration: float, interval: float, folder: Path) -> list[Frame]:
    folder.mkdir(parents=True, exist_ok=False)
    vf = (f"fps={1 / interval:.8f},scale={TW}:{TH}:force_original_aspect_ratio=decrease,"
          f"pad={TW}:{TH}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")
    pattern = folder / "frame_%05d.jpg"
    run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source),
         "-vf", vf, "-q:v", "3", "-frames:v", str(max(1, math.ceil(duration / interval))),
         str(pattern)], 600, folder.parent / "extract.log")
    frames = []
    for i, path in enumerate(sorted(folder.glob("frame_*.jpg"))):
        frames.append(Frame(f"F{i + 1:04d}", round(min(i * interval, duration - 0.05), 3), path))
    if not frames:
        raise RuntimeError(f"Não foram extraídos fotogramas de {source.name}")
    return frames

def make_sheets(frames: list[Frame], folder: Path) -> list[tuple[Path, list[Frame]]]:
    folder.mkdir(parents=True, exist_ok=False)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 16)
    except OSError:
        font = ImageFont.load_default()
    output = []
    for n, offset in enumerate(range(0, len(frames), PER_SHEET), 1):
        group = frames[offset:offset + PER_SHEET]
        sheet = Image.new("RGB", (COLS * TW, ROWS * (TH + LABEL)), "#101722")
        draw = ImageDraw.Draw(sheet)
        for i, frame in enumerate(group):
            x, y = (i % COLS) * TW, (i // COLS) * (TH + LABEL)
            with Image.open(frame.path) as image:
                sheet.paste(image.convert("RGB"), (x, y + LABEL))
            draw.rectangle((x, y, x + TW - 1, y + LABEL - 1), fill="#26364B")
            draw.text((x + 8, y + 7), f"{frame.id}   {frame.seconds:05.1f}s", font=font, fill="white")
        path = folder / f"contact_{n:03d}.jpg"
        sheet.save(path, "JPEG", quality=88, optimize=True)
        output.append((path, group))
    return output

def ask_qwen(model: str, sheet: Path, frames: list[Frame], timeout: int) -> dict[str, Any]:
    mapping = "\n".join(f"{f.id} = {f.seconds:.3f}s" for f in frames)
    prompt = PROMPT + "\n\nMAPA EXATO:\n" + mapping
    payload = {"model": model, "stream": False, "format": SCHEMA, "keep_alive": "5m",
               "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 350},
               "messages": [{"role": "user", "content": prompt,
                             "images": [base64.b64encode(sheet.read_bytes()).decode("ascii")]}]}
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
        response = client.post(OLLAMA + "/api/chat", json=payload)
    if not response.is_success:
        try:
            detail = response.json().get("error", response.text)
        except ValueError:
            detail = response.text
        raise RuntimeError(f"Ollama HTTP {response.status_code}: {str(detail)[:2000]}")
    raw = response.json()
    if raw.get("done_reason") == "length":
        raise RuntimeError("Resposta Qwen truncada; folha não aceite.")
    content = raw.get("message", {}).get("content")
    data = json.loads(content) if isinstance(content, str) else None
    if not isinstance(data, dict) or set(data) != {"highlights"} or not isinstance(data["highlights"], list):
        raise ValueError("JSON Qwen inválido.")
    return data

def validate(data: dict[str, Any], frames: list[Frame], source: Path, duration: float,
             before: float, after: float, minimum: int, audio: bool) -> list[Pick]:
    lookup = {f.id: f for f in frames}
    result, seen = [], set()
    for item in data["highlights"]:
        if not isinstance(item, dict):
            continue
        fid, category, score = item.get("frame_id"), item.get("category"), item.get("score")
        reason, evidence = item.get("reason"), item.get("visible_evidence")
        if not isinstance(fid, str) or fid not in lookup or fid in seen:
            continue
        if not isinstance(category, str) or category not in CATEGORIES or category == "unknown":
            continue
        if type(score) is not int or score < minimum or score > 5:
            continue
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 240:
            continue
        if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 240:
            continue
        seen.add(fid)
        f = lookup[fid]
        start, end = max(0.0, f.seconds - before), min(duration, f.seconds + after)
        if end - start >= 2:
            result.append(Pick(source, fid, f.seconds, category, score, reason.strip(),
                               evidence.strip(), round(start, 3), round(end, 3), audio))
    return result

def merge_overlaps(items: list[Pick]) -> list[Pick]:
    grouped: dict[Path, list[Pick]] = {}
    for item in items:
        grouped.setdefault(item.source, []).append(item)
    merged = []
    for source, picks in grouped.items():
        picks.sort(key=lambda x: x.start)
        current = None
        for item in picks:
            if current is None:
                current = item
            elif item.start <= current.end + 1:
                current.end = max(current.end, item.end)
                if (CATEGORIES[item.category], item.score) > (CATEGORIES[current.category], current.score):
                    current.category, current.score = item.category, item.score
                if item.reason not in current.reason:
                    current.reason += " / " + item.reason
                if item.evidence not in current.evidence:
                    current.evidence += " / " + item.evidence
            else:
                merged.append(current)
                current = item
        if current is not None:
            merged.append(current)
    return merged

def make_montage(ffmpeg: str, picks: list[Pick], output: Path, log: Path) -> None:
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    for pick in picks:
        command += ["-i", str(pick.source)]
    filters, streams = [], []
    for i, pick in enumerate(picks):
        start, end = pick.start, pick.end
        filters.append(f"[{i}:v:0]trim=start={start}:end={end},setpts=PTS-STARTPTS,"
                       f"scale=1080:1920:force_original_aspect_ratio=decrease,"
                       f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=60[v{i}]")
        if pick.audio:
            filters.append(f"[{i}:a:0]atrim=start={start}:end={end},asetpts=PTS-STARTPTS,"
                           f"aresample=48000[a{i}]")
        else:
            filters.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,"
                           f"atrim=duration={end-start},asetpts=PTS-STARTPTS[a{i}]")
        streams += [f"[v{i}]", f"[a{i}]"]
    filters.append("".join(streams) + f"concat=n={len(picks)}:v=1:a=1[outv][outa]")
    command += ["-filter_complex", ";".join(filters), "-map", "[outv]", "-map", "[outa]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                "-pix_fmt", "yuv420p", "-r", "60", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(output)]
    run(command, 3600, log)

def serialize(p: Pick) -> dict[str, Any]:
    return {"source": str(p.source), "frame_id": p.frame_id, "time_seconds": p.seconds,
            "category": p.category, "score": p.score, "reason": p.reason,
            "visible_evidence": p.evidence, "start_seconds": p.start,
            "end_seconds": p.end, "has_audio": p.audio}

def analyze(input_dir: Path, output_dir: Path, model: str, interval: float, before: float,
            after: float, minimum: int, maximum: int, timeout: int,
            names: list[str] | None = None) -> dict[str, Any]:
    ffmpeg, ffprobe = tools()
    model = check_model(model, timeout)
    input_dir = input_dir.expanduser().resolve(strict=True)
    output_dir = output_dir.expanduser().resolve()
    if not input_dir.is_dir():
        raise NotADirectoryError(input_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(input_dir.glob("Backtrack*.mp4"), key=lambda p: (p.stat().st_mtime_ns, p.name.lower()))
    if names:
        wanted = {x.casefold() for x in names}
        files = [p for p in files if p.name.casefold() in wanted]
    if not files:
        raise FileNotFoundError(f"Não encontrei Backtrack*.mp4 em {input_dir}")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = output_dir / f"analysis-{stamp}"
    run_dir.mkdir()
    all_picks, video_reports = [], []
    for number, source in enumerate(files, 1):
        stat = source.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        metadata = probe(ffprobe, source)
        video_dir = run_dir / f"video-{number:03d}"
        video_dir.mkdir()
        frames = extract(ffmpeg, source, metadata["duration"], interval, video_dir / "frames")
        sheets = make_sheets(frames, video_dir / "sheets")
        picks, sheet_reports = [], []
        print(f"[{number}/{len(files)}] {source.name}: {metadata['duration']:.1f}s, {len(frames)} amostras", flush=True)
        for n, (sheet, group) in enumerate(sheets, 1):
            data = ask_qwen(model, sheet, group, timeout)
            found = validate(data, group, source, metadata["duration"], before, after, minimum,
                             bool(metadata["audio"]))
            picks.extend(found)
            sheet_reports.append({"sheet": sheet.name, "frame_ids": [f.id for f in group],
                                  "response": data, "accepted": [p.frame_id for p in found]})
            print(f"  Qwen {n}/{len(sheets)}: {len(found)} candidato(s)", flush=True)
        final_stat = source.stat()
        if (final_stat.st_size, final_stat.st_mtime_ns) != signature:
            raise RuntimeError(f"O ficheiro mudou durante a análise; ignorado: {source.name}")
        picks = merge_overlaps(picks)
        all_picks.extend(picks)
        video_reports.append({"file": str(source), "metadata": metadata, "samples": len(frames),
                              "sheets": sheet_reports, "merged_candidates": [serialize(p) for p in picks]})
    ranked = sorted(all_picks, key=lambda p: (CATEGORIES[p.category], p.score), reverse=True)
    chosen = sorted(ranked[:maximum], key=lambda p: (p.source.name.lower(), p.start))
    montage = None
    if chosen:
        montage_path = output_dir / f"DMGhostPT_Highlights_{stamp}.mp4"
        make_montage(ffmpeg, chosen, montage_path, run_dir / "montage.log")
        montage = str(montage_path)
    report_path = run_dir / "report.json"
    report = {"schema_version": 1, "created_at": datetime.now().astimezone().isoformat(),
              "model": model, "ollama": OLLAMA,
              "policy": "Ollama local; sem cloud/fallback/downloads; originais só de leitura.",
              "input_dir": str(input_dir), "output_dir": str(output_dir),
              "settings": {"interval_seconds": interval, "before_seconds": before,
                           "after_seconds": after, "minimum_score": minimum,
                           "maximum_highlights": maximum},
              "videos": video_reports, "selected_highlights": [serialize(p) for p in chosen],
              "montage": montage, "report": str(report_path)}
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report

def main() -> int:
    parser = argparse.ArgumentParser(description="Cria uma montagem a partir dos Backtracks do Aitum usando Qwen local.")
    parser.add_argument("--input-dir", type=Path, default=Path(r"D:\OBS"))
    parser.add_argument("--output-dir", type=Path, default=Path(r"D:\OBS\DMGhostHighlights"))
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--before", type=float, default=6.0)
    parser.add_argument("--after", type=float, default=6.0)
    parser.add_argument("--minimum-score", type=int, default=3, choices=(3, 4, 5))
    parser.add_argument("--maximum-highlights", type=int, default=10)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--file", action="append")
    args = parser.parse_args()
    if not 0.5 <= args.interval <= 10 or args.before < 0 or args.after < 0 or args.before + args.after < 2:
        parser.error("Intervalo 0.5–10s; before/after não negativos e total >=2s.")
    if not 1 <= args.maximum_highlights <= 100:
        parser.error("--maximum-highlights tem de estar entre 1 e 100.")
    try:
        report = analyze(args.input_dir, args.output_dir, args.model, args.interval,
                         args.before, args.after, args.minimum_score,
                         args.maximum_highlights, args.timeout, args.file)
        print(json.dumps({"model": report["model"], "videos": len(report["videos"]),
                          "highlights": len(report["selected_highlights"]),
                          "montage": report["montage"], "report": report["report"]},
                         ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERRO: {exc}", file=sys.stderr, flush=True)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
