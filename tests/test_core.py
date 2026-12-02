import time
from nexus.graph import DependencyGraph, edge_confidence, norm_route
from nexus.impact import analyze
from nexus.openapi_diff import diff_specs
from nexus.traces import build_graph

OLD = {"paths": {"/orders/{id}": {"get": {"responses": {"200": {"content": {"application/json": {
    "schema": {"type": "object", "properties": {
        "id": {"type": "string"}, "customer_tier": {"type": "string"},
        "total": {"type": "number"}}}}}}}}},
    "/legacy": {"get": {"responses": {"200": {}}}}}}
NEW = {"paths": {"/orders/{id}": {"get": {"responses": {"200": {"content": {"application/json": {
    "schema": {"type": "object", "properties": {
        "id": {"type": "string"}, "total": {"type": "string"}}}}}}}}}}}


def span(tid, sid, parent, svc, attrs=None, ts=None):
    return {"trace_id": tid, "span_id": sid, "parent_id": parent, "service": svc,
            "start": ts or time.time(), "attributes": attrs or {}}


def make_graph():
    spans = []
    for i in range(30):
        spans += [span(f"t{i}", "a", None, "billing"),
                  span(f"t{i}", "b", "a", "orders",
                       {"http.method": "GET", "http.route": "/orders/:id",
                        "nexus.fields_read": "id,customer_tier"})]
        spans += [span(f"u{i}", "a", None, "frontend"),
                  span(f"u{i}", "b", "a", "orders",
                       {"http.method": "GET", "http.route": "/orders/{id}",
                        "nexus.fields_read": "id"})]
        spans += [span(f"v{i}", "a", None, "gateway"),
                  span(f"v{i}", "b", "a", "billing",
                       {"http.method": "POST", "http.route": "/pay"})]
    return build_graph(spans, {"billing": "Finance"})


def test_norm_route():
    assert norm_route("/orders/:id/") == "/orders/{id}"
    assert norm_route("/orders/<id>") == "/orders/{id}"
    assert norm_route("/orders/<int:id>/items") == "/orders/{id}/items"


def test_fields_read_from_consumer_side_span():
    spans = [span("t", "root", None, "billing"),
             span("t", "call", "root", "billing", {"nexus.fields_read": "id,total"}),
             span("t", "client", "call", "billing"),
             span("t", "srv", "client", "orders", {"http.method": "GET", "http.route": "/o/<id>"})]
    g = build_graph(spans)
    assert g.consumers_of("orders", "GET", "/o/{id}")[0]["fields"] == ["id", "total"]


def test_confidence_decays_and_grows():
    now = time.time()
    assert edge_confidence(100, now, now) > edge_confidence(3, now, now)
    assert edge_confidence(100, now - 14 * 86400, now) < edge_confidence(100, now, now)


def test_diff_finds_breaking_changes():
    kinds = {(c.kind, c.field or c.path) for c in diff_specs(OLD, NEW)}
    assert ("response_field_removed", "customer_tier") in kinds
    assert ("response_field_type_changed", "total") in kinds
    assert ("endpoint_removed", "/legacy") in kinds


def test_graph_edges_from_traces():
    g = make_graph()
    c = g.consumers_of("orders", "GET", "/orders/{id}")
    assert {x["service"] for x in c} == {"billing", "frontend"}
    assert g.owners["billing"] == "Finance"


def test_field_level_precision():
    r = analyze(make_graph(), "orders", diff_specs(OLD, NEW))
    removed = next(x for x in r.breaking if x.change.kind == "response_field_removed")
    status = {c.service: c.status for c in removed.consumers}
    assert status == {"billing": "affected", "frontend": "unlikely"}
    assert r.verdict == "BREAKING"


def test_second_order_dependents():
    r = analyze(make_graph(), "orders", diff_specs(OLD, NEW))
    assert "gateway" in r.indirect and r.indirect["gateway"] == ["billing"]


def test_safe_change():
    r = analyze(make_graph(), "orders", diff_specs(OLD, OLD))
    assert r.verdict == "SAFE"


def test_roundtrip(tmp_path):
    g = make_graph(); g.save(tmp_path / "g.json")
    g2 = DependencyGraph.load(tmp_path / "g.json")
    assert g2.edges.keys() == g.edges.keys()


def test_markdown_has_sticky_marker():
    from nexus.report import as_markdown
    r = analyze(make_graph(), "orders", diff_specs(OLD, NEW))
    assert as_markdown(r).startswith("<!-- nexus-impact -->")
