"""Generate realistic sample traces (7 days of traffic) for the demo."""
import json, random, time
from pathlib import Path

rng = random.Random(42)
now = time.time()
spans, n = [], 0

def emit(caller, provider, method, route, count, fields="", age_days=0.0, window=7.0):
    global n
    for _ in range(count):
        n += 1
        tid = f"{n:032x}"
        ts = now - age_days * 86400 - rng.uniform(0, window * 86400)
        spans.append({"trace_id": tid, "span_id": f"{n:016x}a", "parent_id": None,
                      "service": caller, "start": ts, "attributes": {}})
        attrs = {"http.request.method": method, "http.route": route}
        if fields:
            attrs["nexus.fields_read"] = fields
        spans.append({"trace_id": tid, "span_id": f"{n:016x}b", "parent_id": f"{n:016x}a",
                      "service": provider, "start": ts, "attributes": attrs})

emit("frontend",  "orders", "GET",  "/orders/{id}", 400, "id,status,total,currency")
emit("checkout",  "orders", "POST", "/orders", 150)
emit("checkout",  "orders", "GET",  "/orders/{id}", 80, "id,status")
emit("billing",   "orders", "GET",  "/orders/{id}", 300, "id,total,currency,customer_tier")
emit("loyalty",   "orders", "GET",  "/orders/{id}", 120, "id,customer_tier")
emit("reports-batch", "orders", "GET", "/orders", 210, "[].id,[].total,[].customer_tier")
emit("admin-tool", "orders", "GET", "/orders/{id}", 4, "", age_days=2, window=1)        # rarely seen, no field info
emit("legacy-exporter", "orders", "GET", "/orders", 5, "[].id", age_days=40, window=3)   # stale edge
emit("orders",    "inventory", "GET", "/stock/{sku}", 150)
emit("frontend",  "checkout", "POST", "/checkout", 150)
emit("checkout",  "loyalty", "POST", "/points", 150)
emit("notifications", "loyalty", "GET", "/points/{user}", 60)

Path(__file__).with_name("traces.json").write_text(json.dumps({"spans": spans}))
print(f"wrote {len(spans)} spans")
