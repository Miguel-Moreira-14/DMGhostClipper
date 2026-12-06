from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

EXP = Path(__file__).resolve().parent
OUT_OVERRIDE = __import__("os").environ.get("DMGHOST_QWEN_OUT", "").strip()
OUT = Path(OUT_OVERRIDE).expanduser().resolve() if OUT_OVERRIDE else EXP / "output"

COUNTER_RE = re.compile(r"\b(\d{1,2})(ST|ND|RD|TH)\s*KILL\b", re.IGNORECASE)
ELIMINATION_RE = re.compile(
    r"\b(?:ELIMINAT(?:ED|ION|IONS)|\+\s*100\s+ELIMINATION)\b",
    re.IGNORECASE,
)
DOWNED_RE = re.compile(r"\b(?:ENEMY\s+DOWNED|DOWNED)\b", re.IGNORECASE)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().upper()


def ordinal_is_valid(value: int, suffix: str) -> bool:
    suffix = suffix.upper()
    if 10 <= value % 100 <= 20:
        expected = "TH"
    else:
        expected = {1: "ST", 2: "ND", 3: "RD"}.get(value % 10, "TH")
    return suffix == expected


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def source_clip_offset(window_id: str) -> dict[str, Any]:
    manifest_path = OUT / "manifest.json"
    frames_path = OUT / "frames.json"
    if manifest_path.is_file() and frames_path.is_file():
        manifest = load_json(manifest_path)
        frames = load_json(frames_path)
        window = next((item for item in frames if item.get("window_id") == window_id), None)
        if window:
            source = next((item for item in manifest.get("sources", [])
                           if item.get("id") == window.get("source_id")), None)
            if source:
                duration = float(source["duration_seconds"])
                span = min(12.0, max(0.1, duration - 0.1))
                start = max(0.0, min(duration - span, float(window["center"]) - span / 2))
                return {
                    "source_id": source["id"],
                    "source_filename": source.get("filename"),
                    "source_path": source.get("path"),
                    "source_clip_offset_seconds": round(start, 3),
                }

    # For a full, standalone clip scan, OCR timestamps already use the source
    # clip's own clock: its offset is zero.
    scan_summary = OUT / "hud-scan" / "summary.json"
    if scan_summary.is_file():
        summary = load_json(scan_summary)
        source_path = summary.get("source_video")
        if source_path:
            return {
                "source_id": "standalone_input",
                "source_filename": Path(source_path).name,
                "source_path": source_path,
                "source_clip_offset_seconds": 0.0,
            }
    return {}


def interpret_records(records: list[dict[str, Any]], window_id: str = "W07") -> dict[str, Any]:
    normalized_rows = []
    counter_reads: dict[int, list[dict[str, Any]]] = {}
    elimination_reads: list[dict[str, Any]] = []
    downed_reads: list[dict[str, Any]] = []

    for row in records:
        text = str(row.get("text", ""))
        normalized = normalize(text)
        try:
            timestamp = float(row["time_seconds"])
        except (KeyError, TypeError, ValueError):
            continue
        item = {
            "time_seconds": round(timestamp, 3),
            "region": str(row.get("region", "")),
            "text": text,
            "normalized_text": normalized,
            "crop_file": row.get("crop_file"),
            "frame_index": row.get("frame_index"),
        }
        normalized_rows.append(item)

        for match in COUNTER_RE.finditer(normalized):
            value = int(match.group(1))
            suffix = match.group(2).upper()
            if ordinal_is_valid(value, suffix):
                counter_reads.setdefault(value, []).append(item)

        if ELIMINATION_RE.search(normalized):
            elimination_reads.append(item)
        if DOWNED_RE.search(normalized):
            downed_reads.append(item)

    counter_groups = []
    for value, reads in sorted(counter_reads.items()):
        # A kill counter is persistent HUD state, not a transient notification.
        # Group every read of the same ordinal in this short clip so a long-lived
        # overlay cannot be counted again merely because more than 2 s elapsed.
        reads.sort(key=lambda item: (item["time_seconds"], item["region"]))
        counter_groups.append({
            "counter_value": value,
            "cluster": 1,
            "first_seen_seconds": reads[0]["time_seconds"],
            "last_seen_seconds": reads[-1]["time_seconds"],
            "read_count": len(reads),
            "reads": reads,
        })

    counter_groups.sort(key=lambda item: (item["first_seen_seconds"], item["counter_value"]))

    events = []
    for index, group in enumerate(counter_groups):
        first_seen = group["first_seen_seconds"]
        supporting = [
            row for row in elimination_reads
            if abs(row["time_seconds"] - first_seen) <= 1.5
        ]
        previous = counter_groups[index - 1] if index > 0 else None
        progression = None
        if previous and previous["first_seen_seconds"] < first_seen:
            delta = group["counter_value"] - previous["counter_value"]
            progression = {
                "from": previous["counter_value"],
                "to": group["counter_value"],
                "increment": delta,
                "consecutive": delta == 1,
            }

        if supporting:
            status = "strong_candidate"
            rationale = (
                "Contador ordinal de kill acompanhado por leitura OCR explícita "
                "de ELIMINATED/ELIMINATION num intervalo de 1,5 s."
            )
        else:
            status = "counter_only_review_required"
            rationale = (
                "Foi lido um contador ordinal de kill, mas não apareceu texto "
                "ELIMINATED/ELIMINATION suficientemente próximo."
            )

        events.append({
            "event_id": f"{window_id}-K{group['counter_value']}-{group['cluster']}",
            "category": "kill",
            "counter_value": group["counter_value"],
            "status": status,
            "rationale": rationale,
            "first_seen_seconds_in_excerpt": first_seen,
            "counter_last_seen_seconds_in_excerpt": group["last_seen_seconds"],
            "source_time_seconds_interval": None,
            "counter_read_count": group["read_count"],
            "counter_evidence": group["reads"],
            "elimination_support": supporting,
            "counter_progression": progression,
        })

    offset = source_clip_offset(window_id)
    for event in events:
        if offset:
            first = event["first_seen_seconds_in_excerpt"]
            event["first_seen_seconds_in_source_clip"] = round(
                offset["source_clip_offset_seconds"] + first, 3
            )
            event["source_time_seconds_interval"] = [
                round(offset["source_clip_offset_seconds"] +
                      min([first] + [r["time_seconds"] for r in event["elimination_support"]]), 3),
                round(offset["source_clip_offset_seconds"] +
                      max([first] + [r["time_seconds"] for r in event["elimination_support"]]), 3),
            ]

    downed_summary = [
        {
            "time_seconds_in_excerpt": row["time_seconds"],
            "region": row["region"],
            "text": row["text"],
            "crop_file": row["crop_file"],
            "classification": "downed_not_kill",
        }
        for row in downed_reads
    ]

    distinct_values = sorted(counter_reads)
    return {
        "window_id": window_id,
        "interpretation": (
            "Candidatos derivados de contadores ordinais do HUD e texto de eliminação. "
            "Repetições do mesmo contador foram agrupadas. Não são uma garantia universal "
            "de precisão; rever as imagens associadas antes de marcar como confirmados."
        ),
        "source": offset,
        "distinct_kill_counters": distinct_values,
        "distinct_counter_groups": len(counter_groups),
        "candidate_kills": events,
        "downed_signals_excluded_from_kill_count": downed_summary,
        "summary": {
            "candidate_kills": len(events),
            "strong_candidates": sum(e["status"] == "strong_candidate" for e in events),
            "counter_only_candidates": sum(
                e["status"] == "counter_only_review_required" for e in events
            ),
            "downed_signals_not_counted": len(downed_summary),
        },
    }


def write_report(result: dict[str, Any]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    json_path = OUT / "hud-scan" / "event-report.json"
    csv_path = OUT / "hud-scan" / "event-report.csv"
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "event_id", "category", "counter_value", "status",
            "first_seen_seconds_in_excerpt", "first_seen_seconds_in_source_clip",
            "counter_read_count", "supporting_elimination_reads",
        ])
        writer.writeheader()
        for event in result["candidate_kills"]:
            writer.writerow({
                "event_id": event["event_id"],
                "category": event["category"],
                "counter_value": event["counter_value"],
                "status": event["status"],
                "first_seen_seconds_in_excerpt": event["first_seen_seconds_in_excerpt"],
                "first_seen_seconds_in_source_clip": event.get("first_seen_seconds_in_source_clip"),
                "counter_read_count": event["counter_read_count"],
                "supporting_elimination_reads": len(event["elimination_support"]),
            })


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(
        description="Interpreta contadores do HUD e separa derrubos de kills, sem IA."
    )
    parser.add_argument("--window", default="W07")
    args = parser.parse_args()
    scan_file = OUT / "hud-scan" / "ocr.jsonl"
    if not scan_file.is_file():
        raise FileNotFoundError(f"Ficheiro OCR em falta: {scan_file}")
    records = [
        json.loads(line)
        for line in scan_file.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    result = interpret_records(records, args.window)
    write_report(result)
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    for event in result["candidate_kills"]:
        print(
            f"{event['event_id']}: contador {event['counter_value']} — "
            f"{event['status']} — {event['first_seen_seconds_in_excerpt']:.2f}s"
        )
    print(f"Relatório JSON: {OUT / 'hud-scan' / 'event-report.json'}")
    print(f"Relatório CSV: {OUT / 'hud-scan' / 'event-report.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
