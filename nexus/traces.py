"""Turn distributed traces into dependency-graph edges.

Accepted inputs:
  * OTLP JSON (what the OpenTelemetry Collector `file` exporter writes, incl. JSONL)
  * a simple list of spans: {trace_id, span_id, parent_id, service, start, attributes}

An edge is created whenever a span's parent belongs to a *different* service:
the parent's service is the consumer, the span's service is the provider.
Field-level usage is read from the optional span attribute `nexus.fields_read`
(comma-separated, e.g. "id,total,customer_tier").
"""
from __future__ import annotations

import json
from pathlib import Path

from .graph import DependencyGraph


def _val(v: dict):
    for k in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if k in v:
            return v[k]
    return None


def _otlp_spans(doc: dict) -> list[dict]:
    out = []
    for rs in doc.get("resourceSpans", []):
        res = {a["key"]: _val(a["value"]) for a in rs.get("resource", {}).get("attributes", [])}
        svc = res.get("service.name", "unknown")
        for scope in rs.get("scopeSpans", rs.get("instrumentationLibrarySpans", [])):
            for s in scope.get("spans", []):
                attrs = {a["key"]: _val(a["value"]) for a in s.get("attributes", [])}
                out.append({
                    "trace_id": s["traceId"], "span_id": s["spanId"],
                    "parent_id": s.get("parentSpanId") or None,
                    "service": svc,
                    "start": int(s.get("startTimeUnixNano", 0)) / 1e9,
                    "attributes": attrs,
                })
    return out


def load_spans(path: Path) -> list[dict]:
    text = Path(path).read_text()
    try:
        docs = [json.loads(text)]
    except json.JSONDecodeError:  # JSONL from the collector file exporter
        docs = [json.loads(line) for line in text.splitlines() if line.strip()]
    spans: list[dict] = []
    for d in docs:
        if isinstance(d, list):
            spans += d
        elif "resourceSpans" in d:
            spans += _otlp_spans(d)
        elif "spans" in d:
            spans += d["spans"]
    return spans


def _fields_read(span: dict, parent: dict, by_id: dict) -> list[str]:
    """Look for `nexus.fields_read` on the provider span, the consumer's client span,
    or the consumer-side spans just above it (same service)."""
    candidates, cur = [span, parent], parent
    for _ in range(3):
        cur = by_id.get((cur["trace_id"], cur.get("parent_id")))
        if not cur or cur["service"] != parent["service"]:
            break
        candidates.append(cur)
    for c in candidates:
        v = c.get("attributes", {}).get("nexus.fields_read")
        if v:
            return str(v).split(",")
    return []


def build_graph(spans: list[dict], owners: dict[str, str] | None = None) -> DependencyGraph:
    g = DependencyGraph()
    g.owners = owners or {}
    by_id = {(s["trace_id"], s["span_id"]): s for s in spans}
    for s in spans:
        parent = by_id.get((s["trace_id"], s.get("parent_id")))
        if not parent or parent["service"] == s["service"]:
            continue
        a = s.get("attributes", {})
        method = a.get("http.request.method") or a.get("http.method")
        route = a.get("http.route") or a.get("url.path")
        if not method or not route:
            continue
        g.add_call(parent["service"], s["service"], method, route, s.get("start", 0),
                   _fields_read(s, parent, by_id))
    return g
