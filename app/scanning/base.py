"""Provider-neutral observations. Persistence/release belongs to protected SQL."""
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import BinaryIO, Protocol


class ScanOutcome(str, Enum):
    CLEAN = "CLEAN"
    PROHIBITED = "PROHIBITED"
    INCONCLUSIVE = "INCONCLUSIVE"
    TECHNICAL_ERROR = "TECHNICAL_ERROR"


@dataclass(frozen=True)
class ScanResult:
    outcome: ScanOutcome
    code: str
    provider: str = "CLAMAV"
    engine_version: str | None = None
    definition_version: str | None = None
    definition_time: datetime | None = None


class DocumentScanner(Protocol):
    def scan(self, source: BinaryIO) -> ScanResult: ...
