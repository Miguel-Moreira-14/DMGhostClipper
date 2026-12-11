"""Deterministic kill-event grouping for the realtime Observer.

A kill remains an individual event. Only two or more confirmed eliminations
within the configured gap become a sequence and may request one Aitum clip.
HUD DOUBLE/TRIPLE KILL banners are modifiers, never additional eliminations.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def sequence_category(count: int) -> str:
    if count == 2:
        return "double_kill"
    if count == 3:
        return "triple_kill"
    if count == 4:
        return "quad_kill"
    if count >= 5:
        return "multi_kill"
    raise ValueError("Uma sequência necessita de pelo menos duas eliminações.")


def is_individual_elimination(result: dict[str, Any] | None) -> bool:
    if not isinstance(result, dict) or result.get("decision") != "save_clip":
        return False
    return str(result.get("category", "")).casefold() in {
        "elimination", "kill", "headshot_elimination"
    }


def has_individual_kill_signal(candidate: dict[str, Any]) -> bool:
    signals = set(candidate.get("signals", []))
    return bool(signals.intersection({
        "enemy_killed", "elimination", "ordinal_kill", "one_shot_one_kill"
    }))


def is_sequence_modifier(result: dict[str, Any] | None) -> bool:
    if not isinstance(result, dict):
        return False
    return str(result.get("category", "")).casefold() in {
        "double_kill", "triple_kill", "quad_kill", "multi_kill"
    }


def _event_detail(candidate: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(candidate["event_id"]),
        "observed_at": candidate.get("observed_at"),
        "elapsed_seconds": round(float(candidate.get("elapsed_seconds", 0.0)), 3),
        "notification_duration_seconds": round(
            float(candidate.get("notification_duration_seconds", 0.0)), 3
        ),
        "first_seen_monotonic": float(
            candidate.get("first_seen_monotonic", candidate.get("last_seen_monotonic", 0.0))
        ),
        "last_seen_monotonic": float(
            candidate.get("last_seen_monotonic", candidate.get("first_seen_monotonic", 0.0))
        ),
        "signals": list(candidate.get("signals", [])),
        "decision_source": candidate.get("decision_source", "qwen"),
        "category": str(result.get("category", "elimination")),
        "event_summary": str(result.get("event_summary", "")),
        "visible_evidence": result.get("visible_evidence", []),
    }


class KillSequenceTracker:
    """Track one active chain; gaps are measured between individual kill starts."""

    def __init__(self, gap_seconds: float = 5.0) -> None:
        self.gap_seconds = float(gap_seconds)
        if not (0.1 <= self.gap_seconds <= 30.0):
            raise ValueError("gap_seconds tem de estar entre 0,1 e 30 segundos.")
        self._active: dict[str, Any] | None = None
        self._pending_modifiers: list[dict[str, Any]] = []
        self._seen_event_ids: set[str] = set()

    @property
    def active_event_count(self) -> int:
        return len(self._active["events"]) if self._active else 0

    @property
    def due_at(self) -> float | None:
        return self._active.get("due_at") if self._active else None

    @property
    def active_event_ids(self) -> list[str]:
        if not self._active:
            return []
        return [item["event_id"] for item in self._active["events"]]

    def reset(self) -> None:
        """Drop pending state when source/mode changes; never join unrelated contexts."""
        self._active = None
        self._pending_modifiers.clear()
        self._seen_event_ids.clear()

    def add_modifier(
        self, candidate: dict[str, Any], result: dict[str, Any]
    ) -> bool:
        """Remember the HUD banner as supporting metadata, not as a kill event."""
        modifier_time = float(
            candidate.get("first_seen_monotonic", candidate.get("last_seen_monotonic", 0.0))
        )
        detail = {
            "event_id": str(candidate.get("event_id", "")),
            "category": str(result.get("category", "")),
            "observed_at": candidate.get("observed_at"),
            "elapsed_seconds": round(float(candidate.get("elapsed_seconds", 0.0)), 3),
            "first_seen_monotonic": modifier_time,
            "event_summary": str(result.get("event_summary", "")),
        }
        if self._active:
            last_kill = float(self._active["events"][-1]["first_seen_monotonic"])
            first_kill = float(self._active["events"][0]["first_seen_monotonic"])
            if first_kill - self.gap_seconds <= modifier_time <= last_kill + self.gap_seconds:
                self._active["modifiers"].append(detail)
                return True
        self._pending_modifiers.append(detail)
        cutoff = modifier_time - self.gap_seconds
        self._pending_modifiers = [
            item for item in self._pending_modifiers
            if float(item["first_seen_monotonic"]) >= cutoff
        ]
        return False

    def add_kill(
        self, candidate: dict[str, Any], result: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Add one individually confirmed elimination, returning a closed prior sequence."""
        if not is_individual_elimination(result):
            raise ValueError("add_kill só aceita eliminações individuais confirmadas.")

        detail = _event_detail(candidate, result)
        event_id = detail["event_id"]
        if event_id in self._seen_event_ids:
            return None
        self._seen_event_ids.add(event_id)
        event_time = float(detail["first_seen_monotonic"])
        last_seen = max(event_time, float(detail["last_seen_monotonic"]))
        if self._active and any(item["event_id"] == event_id for item in self._active["events"]):
            self._active["due_at"] = max(self._active["due_at"], last_seen + self.gap_seconds)
            return None

        closed = None
        if self._active:
            previous_time = float(self._active["events"][-1]["first_seen_monotonic"])
            gap = event_time - previous_time
            if gap < 0 or gap > self.gap_seconds:
                closed = self._close_active()

        if self._active is None:
            first_pending = [
                modifier for modifier in self._pending_modifiers
                if event_time - self.gap_seconds <= modifier["first_seen_monotonic"] <= event_time + self.gap_seconds
            ]
            self._active = {"events": [], "modifiers": first_pending, "due_at": 0.0}
            self._pending_modifiers = [
                modifier for modifier in self._pending_modifiers if modifier not in first_pending
            ]

        if not any(item["event_id"] == event_id for item in self._active["events"]):
            self._active["events"].append(detail)
            self._active["due_at"] = last_seen + self.gap_seconds
        return closed

    def flush(self, now: float, blocked: bool = False) -> dict[str, Any] | None:
        """Close only after strictly more than five quiet seconds; exact 5s is inclusive."""
        if not self._active or blocked:
            return None
        if float(now) <= float(self._active["due_at"]):
            return None
        return self._close_active()

    def close_now(self) -> dict[str, Any] | None:
        """Close the current chain on orderly shutdown."""
        return self._close_active()

    def _close_active(self) -> dict[str, Any] | None:
        active = self._active
        self._active = None
        if not active or not active["events"]:
            return None

        events = active["events"]
        event_ids = [item["event_id"] for item in events]
        digest = hashlib.sha256("|".join(event_ids).encode("utf-8")).hexdigest()[:12].upper()
        first = events[0]
        last = events[-1]
        is_sequence = len(events) >= 2
        category = sequence_category(len(events)) if is_sequence else "elimination"
        sequence_id = f"SEQ-{digest}" if is_sequence else None
        return {
            "record_type": "sequence" if is_sequence else "elimination_clip",
            "sequence_id": sequence_id,
            "event_id": sequence_id or event_ids[0],
            "category": category,
            "event_count": len(events),
            "event_ids": event_ids,
            "event_details": events,
            "modifiers": active["modifiers"],
            "start_observed_at": first.get("observed_at"),
            "end_observed_at": last.get("observed_at"),
            "start_seconds": first["elapsed_seconds"],
            "end_seconds": last["elapsed_seconds"],
            "first_seen_monotonic": first["first_seen_monotonic"],
            "last_seen_monotonic": last["last_seen_monotonic"],
            "gap_seconds": self.gap_seconds,
            "clip_id": f"CLIP-{digest}",
            "clip_category": category,
        }
