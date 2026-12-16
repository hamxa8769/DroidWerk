"""Diagnostics: rule-based findings, recommendations and report generation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum


class Severity(IntEnum):
    """Ordered so that ``max()`` gives the worst finding."""

    OK = 0
    INFO = 1
    WARNING = 2
    CRITICAL = 3

    @property
    def label(self) -> str:
        """Lowercase name for display."""
        return self.name.lower()


class Category(StrEnum):
    """Where the fault most likely lies."""

    SOFTWARE = "software"
    HARDWARE = "possible hardware"
    CONNECTION = "connection"
    CONFIGURATION = "configuration"
    INFORMATION = "information"


@dataclass(frozen=True)
class Finding:
    """One diagnostic observation with a recommended next step."""

    code: str
    title: str
    severity: Severity
    category: Category
    detail: str
    recommendation: str = ""

    def to_dict(self) -> dict[str, str]:
        """Serializable form for reports."""
        return {
            "code": self.code,
            "title": self.title,
            "severity": self.severity.label,
            "category": self.category.value,
            "detail": self.detail,
            "recommendation": self.recommendation,
        }


def recommendations(findings: list[Finding]) -> list[str]:
    """Unique recommendations, worst findings first."""
    seen: list[str] = []
    for finding in sorted(findings, key=lambda f: -f.severity):
        if finding.recommendation and finding.recommendation not in seen:
            seen.append(finding.recommendation)
    return seen
