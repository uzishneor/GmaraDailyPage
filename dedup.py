from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable


@dataclass
class Candidate:
    sugya_id: str
    ref: str
    concept_slug: str
    summary_text: str
    embedding: list[float] | None = None


def normalize_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "general-issue"


def cosine_similarity(a: Iterable[float], b: Iterable[float]) -> float:
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


class SugyaLedger:
    def __init__(self, path: Path, cooldown_days: int = 120, sim_threshold: float = 0.84):
        self.path = path
        self.cooldown_days = cooldown_days
        self.sim_threshold = sim_threshold
        self.entries: list[dict] = self._load()

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []

    def _is_within_cooldown(self, entry: dict, today: date) -> bool:
        sent_raw = entry.get("sent_at")
        if not sent_raw:
            return True
        sent_date = date.fromisoformat(sent_raw)
        return (today - sent_date) < timedelta(days=self.cooldown_days)

    def _max_similarity(self, candidate: Candidate) -> float:
        if not candidate.embedding:
            return 0.0
        best = 0.0
        for entry in self.entries[-200:]:
            emb = entry.get("embedding")
            if not emb:
                continue
            sim = cosine_similarity(candidate.embedding, emb)
            if sim > best:
                best = sim
        return best

    def select_candidate(self, candidates: list[Candidate], today: date | None = None) -> Candidate:
        today = today or date.today()
        recent_ids = {e.get("id") for e in self.entries if self._is_within_cooldown(e, today)}
        recent_slugs = {
            normalize_slug(e.get("concept_slug", ""))
            for e in self.entries
            if self._is_within_cooldown(e, today)
        }

        tier1: list[tuple[float, Candidate]] = []
        tier2: list[tuple[float, Candidate]] = []

        for c in candidates:
            slug = normalize_slug(c.concept_slug)
            sim = self._max_similarity(c)
            if c.sugya_id in recent_ids or slug in recent_slugs:
                continue
            if sim < self.sim_threshold:
                tier1.append((sim, c))
            else:
                tier2.append((sim, c))

        if tier1:
            tier1.sort(key=lambda item: item[0])
            return tier1[0][1]
        if tier2:
            tier2.sort(key=lambda item: item[0])
            return tier2[0][1]

        last_sent = {e.get("id"): e.get("sent_at", "1970-01-01") for e in self.entries}
        return min(candidates, key=lambda c: last_sent.get(c.sugya_id, "1970-01-01"))

    def record_sent(self, candidate: Candidate, today: date | None = None) -> None:
        today = today or date.today()
        self.entries.append(
            {
                "id": candidate.sugya_id,
                "ref": candidate.ref,
                "concept_slug": normalize_slug(candidate.concept_slug),
                "sent_at": today.isoformat(),
                "embedding": candidate.embedding,
            }
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self.entries, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
