"""What a run did, printed when it ends."""

from collections import Counter
from dataclasses import dataclass, field

STATUS_ORDER = ("created", "overwritten", "skipped")


@dataclass
class Report:
    counts: Counter[tuple[str, str]] = field(default_factory=Counter)
    omitted: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def sent(self, kind: str, status: str) -> None:
        self.counts[(status, kind)] += 1

    def left_out(self, kind: str, ref: str, reason: str) -> None:
        self.omitted.append(f"  {kind} {ref}: {reason}")

    def failed_on(self, kind: str, ref: str, error: str) -> None:
        self.failures.append(f"  {kind} {ref}: {error}")

    @property
    def failed(self) -> bool:
        return bool(self.failures)

    def summary(self) -> str:
        lines = [self.status_line(status) for status in STATUS_ORDER]
        lines = [line for line in lines if line]
        if self.omitted:
            lines += ["left out:", *self.omitted]
        if self.failures:
            lines += ["failed:", *self.failures]
        return "\n".join(lines) or "Nothing imported."

    def status_line(self, status: str) -> str:
        kinds = sorted((kind, n) for (s, kind), n in self.counts.items() if s == status)
        if not kinds:
            return ""
        total = sum(n for _, n in kinds)
        return f"{status}: {total} ({', '.join(f'{kind} {n}' for kind, n in kinds)})"
