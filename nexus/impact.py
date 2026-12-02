"""Match contract changes to the consumers in the dependency graph."""
from __future__ import annotations

from dataclasses import dataclass, field

from .graph import DependencyGraph
from .openapi_diff import Change

FIELD_CHANGES = {"response_field_removed", "response_field_type_changed"}


@dataclass
class ConsumerImpact:
    service: str
    owner: str
    calls: int
    confidence: float
    status: str          # affected | possible | unlikely
    reason: str


@dataclass
class ChangeImpact:
    change: Change
    consumers: list[ConsumerImpact] = field(default_factory=list)


@dataclass
class ImpactReport:
    service: str
    results: list[ChangeImpact]
    indirect: dict[str, list[str]]   # service -> via which affected consumers
    window_days: float

    @property
    def breaking(self) -> list[ChangeImpact]:
        return [r for r in self.results if r.change.breaking]

    @property
    def affected_services(self) -> set[str]:
        return {c.service for r in self.breaking for c in r.consumers
                if c.status in ("affected", "possible")}

    @property
    def verdict(self) -> str:
        if not self.breaking:
            return "SAFE"
        return "BREAKING" if self.affected_services else "BREAKING_NO_KNOWN_CONSUMERS"


def _field_hit(changed: str, observed: list[str]) -> bool:
    return any(o == changed or o.startswith((changed + ".", changed + "["))
               or changed.startswith((o + ".", o + "[")) for o in observed)


def _classify(change: Change, c: dict) -> tuple[str, str]:
    if change.kind in FIELD_CHANGES:
        if not c["fields"]:
            return "possible", "no field-level usage recorded for this consumer"
        if _field_hit(change.field, c["fields"]):
            return "affected", f"reads `{change.field}`"
        return "unlikely", f"observed reads ({', '.join(c['fields'])}) don't include it"
    return "affected", f"calls {change.method} {change.path}"


def analyze(graph: DependencyGraph, service: str, changes: list[Change],
            now: float | None = None) -> ImpactReport:
    results = []
    for ch in changes:
        ci = ChangeImpact(ch)
        if ch.breaking:
            for c in graph.consumers_of(service, ch.method, ch.path, now):
                status, reason = _classify(ch, c)
                ci.consumers.append(ConsumerImpact(
                    c["service"], c["owner"], c["calls"], c["confidence"], status, reason))
        results.append(ci)
    report = ImpactReport(service, results, {}, graph.window_days())
    direct = report.affected_services
    for d in direct:
        for dep in graph.dependents(d):
            if dep != service and dep not in direct:
                report.indirect.setdefault(dep, []).append(d)
    return report
