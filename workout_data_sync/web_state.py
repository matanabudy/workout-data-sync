from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

from workout_data_sync.mf_to_hevy_api import ImportOptions

Row = dict[str, str]
Payload = dict[str, Any]
TemplateIds = dict[str, str]


@dataclass
class SessionData:
    rows: list[Row]
    options: ImportOptions
    exercise_map: dict[str, str]
    template_ids: TemplateIds
    payloads: list[Payload]
    api_key: str
    base_url: str
    resolution_map: dict[str, str] = field(default_factory=dict)
    missing_titles: list[str] = field(default_factory=list)
    resolve_candidates: dict[str, list[str]] = field(default_factory=dict)
    skipped_exercises: list[dict[str, str]] = field(default_factory=list)
    created_count: int = 0
    applying: bool = False
    timestamp: float = field(default_factory=time.time)

    @property
    def pre_mapped(self) -> list[tuple[str, str]]:
        return sorted(
            [(src, tgt) for src, tgt in self.exercise_map.items() if tgt in self.template_ids],
            key=lambda p: p[0],
        )

    def touch(self) -> None:
        self.timestamp = time.time()


class SessionStore:
    def __init__(
        self,
        session_ttl: int = 1800,
        max_sessions: int = 200,
        rate_limit_window: int = 60,
        rate_limit_max: int = 10,
    ) -> None:
        self.sessions: dict[str, SessionData] = {}
        self.session_ttl = session_ttl
        self.max_sessions = max_sessions
        self.rate_limit_window = rate_limit_window
        self.rate_limit_max = rate_limit_max
        self.rate_limiter: dict[str, list[float]] = {}

    def create_session_id(self) -> str:
        return uuid.uuid4().hex

    def get(self, session_id: str | None) -> SessionData | None:
        if not session_id:
            return None
        session = self.sessions.get(session_id)
        if not session:
            return None
        if time.time() - session.timestamp > self.session_ttl:
            self.sessions.pop(session_id, None)
            return None
        session.touch()
        return session

    def get_for_request(self, request: Request) -> SessionData | None:
        return self.get(request.cookies.get("session_id"))

    def save(self, session_id: str, session: SessionData) -> None:
        self.evict_stale()
        session.touch()
        self.sessions[session_id] = session

    def pop(self, session_id: str | None) -> None:
        if session_id:
            self.sessions.pop(session_id, None)

    def clear(self) -> None:
        self.sessions.clear()
        self.rate_limiter.clear()

    def is_rate_limited(self, request: Request) -> bool:
        ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        now = time.time()
        cutoff = now - self.rate_limit_window
        stale_ips = [
            stored_ip
            for stored_ip, stamps in self.rate_limiter.items()
            if not any(stamp > cutoff for stamp in stamps)
        ]
        for stale_ip in stale_ips:
            self.rate_limiter.pop(stale_ip, None)
        timestamps = [stamp for stamp in self.rate_limiter.get(ip, []) if stamp > cutoff]
        if len(timestamps) >= self.rate_limit_max:
            self.rate_limiter[ip] = timestamps
            return True
        timestamps.append(now)
        self.rate_limiter[ip] = timestamps
        return False

    def evict_stale(self) -> None:
        now = time.time()
        stale_sessions = [
            session_id
            for session_id, session in self.sessions.items()
            if now - session.timestamp > self.session_ttl
        ]
        for session_id in stale_sessions:
            self.sessions.pop(session_id, None)

        if len(self.sessions) > self.max_sessions:
            oldest = sorted(
                self.sessions,
                key=lambda session_id: self.sessions[session_id].timestamp,
            )
            for session_id in oldest[: len(self.sessions) - self.max_sessions]:
                self.sessions.pop(session_id, None)

        cutoff = now - self.rate_limit_window
        stale_ips = [
            ip
            for ip, timestamps in self.rate_limiter.items()
            if not any(stamp > cutoff for stamp in timestamps)
        ]
        for ip in stale_ips:
            self.rate_limiter.pop(ip, None)
