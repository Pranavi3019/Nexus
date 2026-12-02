"""Dependency graph built from observed runtime calls.

Every edge is: consumer service --calls--> (provider service, METHOD route),
with evidence attached: call count, first/last seen, fields the consumer reads.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import networkx as nx


def norm_route(route: str) -> str:
    """'/orders/:id/' or '/orders/<int:id>' -> '/orders/{id}' so traces and OpenAPI specs line up."""
    route = re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", route.strip())   # Flask style
    route = re.sub(r"(?<=/):(\w+)", r"{\1}", route)               # Express style
    if len(route) > 1:
        route = route.rstrip("/")
    return route or "/"


def edge_confidence(calls: int, last_seen: float, now: float | None = None,
                    half_life_days: float = 7.0) -> float:
    """More observations -> higher. Older last observation -> lower."""
    now = time.time() if now is None else now
    volume = 1 - math.exp(-calls / 25)
    age_days = max(0.0, (now - last_seen) / 86400)
    return round(volume * 0.5 ** (age_days / half_life_days), 2)


class DependencyGraph:
    def __init__(self) -> None:
        # (consumer, provider, METHOD, route) -> evidence dict
        self.edges: dict[tuple[str, str, str, str], dict] = {}
        self.owners: dict[str, str] = {}
        self.built_at: float = time.time()

    # ---- building -------------------------------------------------
    def add_call(self, consumer: str, provider: str, method: str, route: str,
                 ts: float, fields=()) -> None:
        key = (consumer, provider, method.upper(), norm_route(route))
        e = self.edges.setdefault(
            key, {"calls": 0, "first_seen": ts, "last_seen": ts, "fields": set()})
        e["calls"] += 1
        e["first_seen"] = min(e["first_seen"], ts)
        e["last_seen"] = max(e["last_seen"], ts)
        e["fields"].update(f.strip() for f in fields if f and f.strip())

    # ---- querying -------------------------------------------------
    def consumers_of(self, provider: str, method: str, route: str,
                     now: float | None = None) -> list[dict]:
        method, route = method.upper(), norm_route(route)
        out = []
        for (c, p, m, r), e in self.edges.items():
            if p == provider and m == method and r == route:
                out.append({
                    "service": c,
                    "owner": self.owners.get(c, "unknown"),
                    "calls": e["calls"],
                    "first_seen": e["first_seen"],
                    "last_seen": e["last_seen"],
                    "fields": sorted(e["fields"]),
                    "confidence": edge_confidence(e["calls"], e["last_seen"], now),
                })
        return sorted(out, key=lambda d: -d["calls"])

    def service_graph(self) -> nx.DiGraph:
        g = nx.DiGraph()
        for (c, p, _, _) in self.edges:
            g.add_edge(c, p)  # c depends on p
        return g

    def dependents(self, service: str) -> set[str]:
        """Everything that transitively depends on `service`."""
        g = self.service_graph()
        return set(nx.ancestors(g, service)) if service in g else set()

    def services(self) -> set[str]:
        return {s for (c, p, _, _) in self.edges for s in (c, p)}

    def window_days(self) -> float:
        if not self.edges:
            return 0.0
        lo = min(e["first_seen"] for e in self.edges.values())
        hi = max(e["last_seen"] for e in self.edges.values())
        return round((hi - lo) / 86400, 1)

    # ---- persistence ----------------------------------------------
    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "built_at": self.built_at,
            "owners": self.owners,
            "edges": [
                {"consumer": c, "provider": p, "method": m, "route": r,
                 **{**e, "fields": sorted(e["fields"])}}
                for (c, p, m, r), e in self.edges.items()
            ],
        }
        path.write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, path: Path) -> "DependencyGraph":
        data = json.loads(Path(path).read_text())
        g = cls()
        g.built_at = data.get("built_at", time.time())
        g.owners = data.get("owners", {})
        for e in data["edges"]:
            key = (e["consumer"], e["provider"], e["method"], e["route"])
            g.edges[key] = {"calls": e["calls"], "first_seen": e["first_seen"],
                            "last_seen": e["last_seen"], "fields": set(e["fields"])}
        return g
