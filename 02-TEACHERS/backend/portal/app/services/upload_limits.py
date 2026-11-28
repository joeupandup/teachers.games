"""Shared game-package limits for Portal metadata and upload validation.

The package boundary is intentionally immutable at runtime.  Both standalone
HTML and compressed packages use the same exact binary 50 MiB ceiling; archive
extraction has a separate 250 MiB ceiling.
"""

from __future__ import annotations
from ..i18n import t

import os
from dataclasses import dataclass
from typing import Mapping


GAME_PACKAGE_MAX_BYTES = 50 * 1024 * 1024
EXTRACTED_GAME_MAX_BYTES = 250 * 1024 * 1024
EXTRACTED_GAME_MAX_FILES = 5_000
INDIVIDUAL_FILE_MAX_BYTES = 25 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
GAME_PACKAGE_MAX_LABEL = "50 MB"


class UploadLimitConfigurationError(ValueError):
    """The configured boundary differs from the reviewed shared policy."""


class GamePackageTooLarge(ValueError):
    """A game package exceeds the reviewed 50 MiB boundary."""

    def __init__(self, *, actual_bytes: int) -> None:
        self.actual_bytes = actual_bytes
        self.max_bytes = GAME_PACKAGE_MAX_BYTES
        super().__init__(t('val.packageMax50'))


@dataclass(frozen=True)
class GamePackageUploadLimit:
    """One source of truth shared by config, Flask, templates, and JavaScript."""

    max_bytes: int = GAME_PACKAGE_MAX_BYTES

    def __post_init__(self) -> None:
        if type(self.max_bytes) is not int or self.max_bytes != GAME_PACKAGE_MAX_BYTES:
            raise UploadLimitConfigurationError(
                f"MAX_GAME_PACKAGE_BYTES must equal {GAME_PACKAGE_MAX_BYTES}"
            )

    @classmethod
    def from_environ(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> "GamePackageUploadLimit":
        source = os.environ if environ is None else environ
        raw = str(source.get("MAX_GAME_PACKAGE_BYTES", GAME_PACKAGE_MAX_BYTES)).strip()
        try:
            configured = int(raw, 10)
        except (TypeError, ValueError) as exc:
            raise UploadLimitConfigurationError(
                "MAX_GAME_PACKAGE_BYTES must be a base-10 byte count"
            ) from exc
        return cls(configured)

    @property
    def display_label(self) -> str:
        return GAME_PACKAGE_MAX_LABEL

    def byte_size(self, package: str | bytes | bytearray | memoryview) -> int:
        if isinstance(package, str):
            return len(package.encode("utf-8"))
        if isinstance(package, (bytes, bytearray, memoryview)):
            return len(package)
        raise TypeError("game package must be text or a bytes-like value")

    def validate(self, package: str | bytes | bytearray | memoryview) -> int:
        actual = self.byte_size(package)
        if actual > self.max_bytes:
            raise GamePackageTooLarge(actual_bytes=actual)
        return actual

    def template_context(self) -> dict[str, object]:
        return {
            "max_game_package_bytes": self.max_bytes,
            "max_game_package_label": self.display_label,
        }
