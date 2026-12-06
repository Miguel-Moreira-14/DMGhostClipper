from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps

EXP = Path(__file__).resolve().parent
OUT_OVERRIDE = __import__("os").environ.get("DMGHOST_QWEN_OUT", "").strip()
OUT = Path(OUT_OVERRIDE).expanduser().resolve() if OUT_OVERRIDE else EXP / "output"
WORKER = EXP / "windows_ocr_worker.ps1"
FPS = 4

# Modern Warzone HUD regions. The feed is sampled at 4 Hz and enlarged 2x,
# following the public WZ Defender changelog's documented approach.
REGIONS = {
    "killfeed_top_right": (0.55, 0.02, 1.00, 0.43),
    "center_kill_card": (0.20, 0.22, 0.80, 0.92),
}
FULL_FRAME_EVERY = 4  # one full-frame OCR every second for context only
EVENT_HINT = re.compile(
    r"\b(?:ENEMY\s+DOWNED|DOWNED|KILL|ELIMINAT\w*|KILLED\s+BY|"
    r"DOUBLE|TRIPLE|SQUAD|TEAM\s+WIPE|ASSIST|SPECTATING|RESPAWN)\b",
    re.IGNORECASE,
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().upper()


def crop_box(width: int, height: int, coords: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = coords
    left = max(0, min(width - 1, round(width * x0)))
    top = max(0, min(height - 1, round(height * y0)))
    right = max(left + 1, min(width, round(width * x1)))
    bottom = max(top + 1, min(height, round(height * y1)))
    return left, top, right, bottom


class WindowsOCR:
    def __init__(self, language: str) -> None:
        if not WORKER.is_file():
            raise FileNotFoundError(f"Worker OCR em falta: {WORKER}")
        self.process = subprocess.Popen(
            [
                "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(WORKER), "-LanguageTag", language,
            ],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            errors="replace", bufsize=1, shell=False,
        )

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.process.poll() is not None:
            raise RuntimeError(f"Worker OCR terminou com código {self.process.returncode}.")
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("Worker OCR não devolveu resposta.")
        result = json.loads(line)
        if "error" in result:
            raise RuntimeError(result["error"])
        return result

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        for stream in (self.process.stdin, self.process.stdout):
            if stream:
                stream.close()


def extract_frames(video: Path, folder: Path, fps: int) -> list[Path]:
    import imageio_ffmpeg

    frame_folder = folder / "frames"
    frame_folder.mkdir(parents=True, exist_ok=True)
    pattern = frame_folder / "frame-%04d.jpg"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
        "-nostdin", "-y", "-i", str(video),
        "-vf", f"fps={fps},scale=min(1920\\,iw):-2",
        "-an", "-q:v", "3", "-start_number", "0", str(pattern),
    ]
    completed = subprocess.run(
        command, capture_output=True, text=True, timeout=600, shell=False
    )
    if completed.returncode:
        raise RuntimeError(f"FFmpeg falhou: {completed.stderr[-2000:]}")
    paths = sorted(frame_folder.glob("frame-*.jpg"))
    if not paths:
        raise RuntimeError("FFmpeg não extraiu frames.")
    return paths


def prepare_crop(source: Path, destination: Path, region: str) -> None:
    with Image.open(source) as image:
        image = image.convert("RGB")
        if region == "full_frame":
            crop = image.copy()
            scale = 1
        else:
            crop = image.crop(crop_box(*image.size, REGIONS[region]))
            scale = 2
        if scale > 1:
            crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
        crop = ImageEnhance.Contrast(crop).enhance(1.18)
        crop = ImageEnhance.Sharpness(crop).enhance(1.35)
        destination.parent.mkdir(parents=True, exist_ok=True)
        crop.save(destination, format="PNG", optimize=True)


def choose_english_language() -> str:
    worker = WindowsOCR("en-US")
    try:
        probe = worker.request({"probe": True})
    finally:
        worker.close()
    if not probe.get("available"):
        raise RuntimeError("O Windows OCR não está disponível neste computador.")
    available = probe.get("available_languages", [])
    english = next((tag for tag in available if tag.lower() == "en-us"), None)
    if english is None:
        english = next((tag for tag in available if tag.lower().startswith("en-")), None)
    if english is None:
        raise RuntimeError(
            "Não encontrei um motor OCR inglês. Idiomas disponíveis: "
            + ", ".join(available)
        )
    return english


def save_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def scan(video: Path, fps: int = FPS) -> Path:
    video = video.expanduser().resolve(strict=True)
    if not video.is_file():
        raise ValueError(f"Não é ficheiro: {video}")
    if fps != 4:
        raise ValueError("Este ensaio está fixado em 4 FPS para reproduzir a frequência do killfeed documentada.")
    if not OUT.exists():
        raise FileNotFoundError(f"Pasta de resultados não existe: {OUT}")
    folder = OUT / "hud-scan"
    if folder.exists():
        raise FileExistsError(f"A pasta já existe e não será sobrescrita: {folder}")
    folder.mkdir(parents=True)

    source_hash = sha256(video)
    frames = extract_frames(video, folder, fps)
    language = choose_english_language()
    worker = WindowsOCR(language)
    records: list[dict[str, Any]] = []
    timeline: list[str] = []
    last_text: dict[str, str] = {}
    calls = 0
    started = time.perf_counter()
    try:
        for index, frame in enumerate(frames):
            timestamp = index / fps
            frame_hash = sha256(frame)
            tasks = list(REGIONS)
            if index % FULL_FRAME_EVERY == 0:
                tasks.append("full_frame")
            for region in tasks:
                crop_path = folder / "crops" / f"{index:04d}-{region}.png"
                prepare_crop(frame, crop_path, region)
                response = worker.request({
                    "path": str(crop_path.resolve()),
                    "regions": [{"name": "all", "x": 0, "y": 0, "w": 1, "h": 1}],
                    "details": True,
                })
                calls += 1
                text = "\n".join(
                    item.get("text", "") for item in response.get("regions", [])
                ).strip()
                item = {
                    "frame_index": index,
                    "time_seconds": round(timestamp, 3),
                    "region": region,
                    "text": text,
                    "normalized_text": normalize(text),
                    "event_hint": bool(EVENT_HINT.search(text)),
                    "crop_file": str(crop_path.relative_to(folder)).replace("\\", "/"),
                    "crop_sha256": sha256(crop_path),
                    "source_frame": frame.name,
                    "source_frame_sha256": frame_hash,
                    "ocr_language": response.get("language"),
                    "word_boxes": (
                        response.get("regions", [{}])[0].get("words", [])
                        if response.get("regions") else []
                    ),
                }
                records.append(item)
                current = normalize(text)
                previous = last_text.get(region)
                if text and current != previous:
                    marker = " [SINAL HUD]" if item["event_hint"] else ""
                    timeline.append(
                        f"{timestamp:7.3f}s | {region:20s} | {text.replace(chr(10), ' / ')}{marker}"
                    )
                    last_text[region] = current
            if (index + 1) % 8 == 0 or index + 1 == len(frames):
                print(f"OCR {index + 1}/{len(frames)} frames; {calls} leituras", flush=True)
    finally:
        worker.close()

    jsonl = folder / "ocr.jsonl"
    with jsonl.open("w", encoding="utf-8") as stream:
        for item in records:
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")
    (folder / "timeline.txt").write_text("\n".join(timeline) + "\n", encoding="utf-8")
    summary = {
        "source_video": str(video),
        "source_sha256": source_hash,
        "duration_sampled_seconds": round(len(frames) / fps, 3),
        "fps": fps,
        "frame_count": len(frames),
        "ocr_calls": calls,
        "ocr_language": language,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "region_calls": {
            region: sum(item["region"] == region for item in records)
            for region in [*REGIONS, "full_frame"]
        },
        "event_hint_records": sum(item["event_hint"] for item in records),
        "timeline_entries": len(timeline),
        "interpretation": (
            "Leituras OCR brutas e sinais textuais candidatos; não são kills confirmadas. "
            "Rever timeline.txt e crops para validar cada evento."
        ),
    }
    save_json(folder / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\nTimeline: {folder / 'timeline.txt'}")
    print(f"OCR JSONL: {jsonl}")
    return folder


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan local do HUD de Warzone a 4 FPS usando Windows OCR, sem modelos generativos."
    )
    parser.add_argument(
        "--video",
        default=str(OUT / "review-clips" / "W07.mp4"),
        help="Vídeo local a analisar (por defeito, W07.mp4).",
    )
    parser.add_argument("--fps", type=int, default=FPS)
    args = parser.parse_args()
    folder = scan(Path(args.video), args.fps)
    return 0 if folder.is_dir() else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        raise SystemExit(1)
