from __future__ import annotations

import asyncio
import inspect
import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from .sanitize import terminal_line
from .state import RequestToken

_MAX_ERROR_MESSAGE_LENGTH = 800
_MAX_CAUSE_DEPTH = 3
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|passphrase|token|secret|credential|authorization)\b"
    r"(\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_AUTHORIZATION_HEADER = re.compile(r"(?i)(\bauthorization\s*:\s*)(?:basic|bearer)\s+[^\s,;]+")
_CREDENTIAL_URL = re.compile(r"(?i)(://[^:/@\s]+:)[^@/\s]+(@)")


def safe_exception_message(exc: BaseException) -> str:
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    for depth in range(_MAX_CAUSE_DEPTH):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))
        try:
            message = str(current)
        except Exception:
            message = ""
        message = _AUTHORIZATION_HEADER.sub(r"\1[redacted]", message)
        message = _SECRET_ASSIGNMENT.sub(r"\1\2[redacted]", message)
        message = _CREDENTIAL_URL.sub(r"\1[redacted]\2", message)
        message = terminal_line(message)
        if message:
            parts.append(message if depth == 0 else f"caused by {type(current).__name__}: {message}")
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    return "; ".join(parts)[:_MAX_ERROR_MESSAGE_LENGTH]


_MAILBOX_WRITES = frozenset(
    {
        "mail.apply",
        "mail.create_folder",
        "mail.rename_folder",
        "mail.delete_folder",
        "jobs.rule-run.execute",
    }
)
_RULE_WRITES = frozenset(
    {
        "rules.mutate",
        "rules.migration.apply",
        "rules.learn.save",
        "rules.clear-suppression",
        "rules.discovery.accept",
        "rules.discovery.reject",
    }
)
_CONFIG_WRITES = frozenset({"config.ledger.push", "config.ledger.pull.apply"})


def _lane(kind: str) -> str | None:
    if kind in _MAILBOX_WRITES or kind in _CONFIG_WRITES or (kind.startswith("system.") and kind != "system.doctor"):
        return "mailbox-session"
    if kind in _RULE_WRITES:
        return "rules"
    return None


@asynccontextmanager
async def _unlocked():
    yield


@dataclass(frozen=True, slots=True)
class Effect:
    kind: str
    payload: object = field(default=None, repr=False)
    token: RequestToken = field(default_factory=lambda: RequestToken(0))
    threaded: bool = True


@dataclass(frozen=True, slots=True)
class EffectEvent:
    kind: str
    payload: object = field(default=None, repr=False)
    token: RequestToken = field(default_factory=lambda: RequestToken(0))
    result: Any = field(default=None, repr=False)
    error_type: str | None = None
    error_message: str | None = None


class EffectRunner:
    def __init__(
        self,
        execute: Callable[[Effect], Any],
        dispatch: Callable[[EffectEvent], None],
        *,
        concurrency: int = 4,
    ) -> None:
        self._execute = execute
        self._dispatch = dispatch
        self._semaphore = asyncio.Semaphore(concurrency)
        self._lane_locks = {name: asyncio.Lock() for name in ("mailbox-session", "rules")}
        self._tasks: set[asyncio.Task[None]] = set()
        self._closed = False

    def start(self, effect: Effect) -> None:
        if self._closed:
            raise RuntimeError("effect runner is closed")
        task = asyncio.create_task(self._run(effect))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, effect: Effect) -> None:
        lane = _lane(effect.kind)
        async with self._lane_locks[lane] if lane is not None else _unlocked(), self._semaphore:
            try:
                if effect.threaded and not inspect.iscoroutinefunction(self._execute):
                    result = await asyncio.to_thread(self._execute, effect)
                else:
                    result = self._execute(effect)
                    if inspect.isawaitable(result):
                        result = await result
            except Exception as exc:
                event = EffectEvent(
                    effect.kind,
                    effect.payload,
                    effect.token,
                    error_type=type(exc).__name__,
                    error_message=safe_exception_message(exc),
                )
            else:
                event = EffectEvent(effect.kind, effect.payload, effect.token, result=result)
            self._dispatch(event)

    async def close(self) -> None:
        self._closed = True
        tasks = tuple(self._tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
