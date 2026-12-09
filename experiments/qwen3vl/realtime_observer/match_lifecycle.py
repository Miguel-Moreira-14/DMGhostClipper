from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass


START_PATTERNS = (
    re.compile(r"\bWARM(?:ING)?\s*[- ]?UP\b", re.IGNORECASE),
    re.compile(r"\bPRE\s*[- ]?GAME\b", re.IGNORECASE),
    re.compile(r"\bMATCH\s+START(?:ING)?\b", re.IGNORECASE),
    re.compile(r"\bDEPLOYMENT\s+IN\s+PROGRESS\b", re.IGNORECASE),
    re.compile(r"\bDEPLOYING\b", re.IGNORECASE),
    re.compile(r"\bINSERTION\s+IN\s+PROGRESS\b", re.IGNORECASE),
    re.compile(r"\bSQUAD\s+DEPLOYED\b", re.IGNORECASE),
)

ACTIVE_PATTERNS = (
    re.compile(r"\bGULAG\b", re.IGNORECASE),
    re.compile(r"\bCIRCLE\s+(?:CLOSING|COLLAPSING)\b", re.IGNORECASE),
    re.compile(r"\bGAS\s+IS\s+MOVING\b", re.IGNORECASE),
    re.compile(r"\bLOADOUT\s+DROP\b", re.IGNORECASE),
    re.compile(r"\bBUY\s+STATION\b", re.IGNORECASE),
    re.compile(r"\bSAFE\s+ZONE\b", re.IGNORECASE),
    re.compile(r"\bREDEPLOY(?:MENT)?\b", re.IGNORECASE),
    re.compile(r"\bCONTRACT\s+(?:STARTED|ACCEPTED|COMPLETE)\b", re.IGNORECASE),
    re.compile(r"\bRESURGENCE\s+(?:COUNTDOWN|DISABLED)\b", re.IGNORECASE),
)

MENU_MAP_PATTERNS = (
    re.compile(r"\bMATCH\s*STATUS\b", re.IGNORECASE),
    re.compile(r"\bSCOREBOARD\b", re.IGNORECASE),
    re.compile(r"\bGULAG\s+TIMER\b", re.IGNORECASE),
    re.compile(r"\bCIRCLE\s+TIMER\b", re.IGNORECASE),
    re.compile(r"\bLEGEND\b", re.IGNORECASE),
    re.compile(r"\bSQUAD\s+PING\b", re.IGNORECASE),
)


def is_map_or_scoreboard(text: str) -> bool:
    matches = {
        index for index, pattern in enumerate(MENU_MAP_PATTERNS)
        if pattern.search(text or "")
    }
    if 1 in matches and matches.intersection({0, 2, 3, 4, 5}):
        return True
    if 0 in matches and matches.intersection({2, 3, 4, 5}):
        return True
    return len(matches) >= 3


END_PATTERNS = (
    re.compile(r"\bWARZONE\s+VICTORY\b", re.IGNORECASE),
    re.compile(r"\bMATCH\s+(?:SUMMARY|COMPLETE|COMPLETED|ENDED|RESULTS)\b", re.IGNORECASE),
    re.compile(r"\b(?:YOUR|FINAL)\s+PLACEMENT\b", re.IGNORECASE),
    re.compile(r"\bYOUR\s+SQUAD\s+(?:WAS\s+)?ELIMINATED\b", re.IGNORECASE),
    re.compile(r"\bGAME\s+OVER\b", re.IGNORECASE),
)

WARZONE_HOME_PATTERNS = {
    "warzone": re.compile(r"\bWARZONE\b", re.IGNORECASE),
    "daily_challenges": re.compile(r"\bDAILY\s+CHALLENGES\b", re.IGNORECASE),
    "all_challenges": re.compile(r"\bALL\s+CHALLENGES\b", re.IGNORECASE),
    "view_all_friends": re.compile(r"\bVIEW\s+ALL\s+FRIENDS\b", re.IGNORECASE),
    "online": re.compile(r"\b\d{1,3}\s+ONLINE\b", re.IGNORECASE),
    "party": re.compile(r"\bPARTY\b", re.IGNORECASE),
}


def is_warzone_home_menu(text: str) -> bool:
    """Identify the Warzone home menu from its challenge and social panels."""
    if not isinstance(text, str) or not text.strip():
        return False
    matches = {
        name for name, pattern in WARZONE_HOME_PATTERNS.items()
        if pattern.search(text)
    }
    has_challenge_panel = (
        "daily_challenges" in matches and "all_challenges" in matches
    )
    has_social_panel = (
        "view_all_friends" in matches
        or ("party" in matches and "online" in matches)
    )
    return "warzone" in matches and has_challenge_panel and has_social_panel


@dataclass(frozen=True)
class MatchTransition:
    event: str
    signal: str
    confirmations: int


def match_signal(text: str) -> tuple[str | None, str | None]:
    """Classify a single OCR sample; conservative patterns avoid generic menu terms."""
    if not isinstance(text, str) or not text.strip():
        return None, None
    normalized = re.sub(r"\s+", " ", text).strip()
    for pattern in END_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return "end", match.group(0).upper()
    if is_warzone_home_menu(normalized):
        return "end", "WARZONE MAIN MENU"
    if is_map_or_scoreboard(normalized):
        return None, None
    for pattern in START_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return "start", match.group(0).upper()
    for pattern in ACTIVE_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return "active", match.group(0).upper()
    return None, None


class MatchLifecycleDetector:
    """Require repeated OCR evidence before changing the current match state."""

    def __init__(self, window_size: int = 5, start_confirmations: int = 3,
                 end_confirmations: int = 3) -> None:
        if window_size < 1:
            raise ValueError("window_size tem de ser positivo.")
        if not 1 <= start_confirmations <= window_size:
            raise ValueError("start_confirmations fora da janela.")
        if not 1 <= end_confirmations <= window_size:
            raise ValueError("end_confirmations fora da janela.")
        self.window_size = int(window_size)
        self.start_confirmations = int(start_confirmations)
        self.end_confirmations = int(end_confirmations)
        self._start_samples: deque[str] = deque(maxlen=self.window_size)
        self._end_samples: deque[str] = deque(maxlen=self.window_size)
        self.in_match = False
        self.last_signal = ""

    def observe(self, text: str) -> MatchTransition | None:
        kind, signal = match_signal(text)
        if not self.in_match:
            if kind in {"start", "active"}:
                self._start_samples.append(signal or kind)
            else:
                self._start_samples.append("")
            self._end_samples.clear()
            hits = [item for item in self._start_samples if item]
            if len(hits) >= self.start_confirmations:
                self.in_match = True
                self.last_signal = hits[-1]
                self._start_samples.clear()
                return MatchTransition("started", self.last_signal, len(hits))
            return None

        if kind == "end":
            self._end_samples.append(signal or kind)
        else:
            self._end_samples.append("")
        hits = [item for item in self._end_samples if item]
        if len(hits) >= self.end_confirmations:
            self.in_match = False
            self.last_signal = hits[-1]
            self._end_samples.clear()
            self._start_samples.clear()
            return MatchTransition("ended", self.last_signal, len(hits))
        return None

    def force_start(self, signal: str = "MANUAL") -> MatchTransition:
        self.in_match = True
        self.last_signal = signal
        self._start_samples.clear()
        self._end_samples.clear()
        return MatchTransition("started", signal, self.start_confirmations)

    def force_end(self, signal: str = "MANUAL") -> MatchTransition:
        self.in_match = False
        self.last_signal = signal
        self._start_samples.clear()
        self._end_samples.clear()
        return MatchTransition("ended", signal, self.end_confirmations)
