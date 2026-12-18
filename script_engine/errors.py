"""Stable, sanitized engine errors and cooperative cancellation."""
from __future__ import annotations
from enum import StrEnum
from threading import Event


class ErrorCode(StrEnum):
    CONFIGURATION = 'configuration'
    UNAUTHORIZED = 'unauthorized'
    CANCELLED = 'cancelled'
    TIMEOUT = 'timeout'
    CONNECTION = 'connection'
    AUTHENTICATION = 'authentication'
    RATE_LIMIT = 'rate_limit'
    QUOTA = 'quota'
    UNAVAILABLE = 'unavailable'
    UNSUPPORTED = 'unsupported'
    INVALID_RESPONSE = 'invalid_response'
    INVALID_SUBTITLE = 'invalid_subtitle'
    INCOMPATIBLE = 'incompatible_subtitles'
    DISCREPANCY = 'source_discrepancy'
    BUDGET = 'budget'
    REQUEST_LIMIT = 'request_limit'
    DUPLICATE = 'duplicate'
    OUTPUT = 'output'


class EngineError(Exception):
    """Only engine-authored messages are permitted; never include remote bodies or secrets."""
    def __init__(self, code: ErrorCode, message: str, *, retryable: bool = False,
                 retry_after: float | None = None, uncertain_charge: bool = False,
                 usage=None, reported_cost=None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after
        self.uncertain_charge = uncertain_charge
        self.usage = usage
        self.reported_cost = reported_cost


class Cancellation:
    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise EngineError(ErrorCode.CANCELLED, 'Processing cancelled.')

    def wait(self, seconds: float) -> None:
        self._event.wait(seconds)
        self.check()
