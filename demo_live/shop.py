"""One tiny service of the live demo shop. Usage: python shop.py <service-name>

Five real HTTP services call each other; OpenTelemetry records real distributed traces
to out/<service>.jsonl in OTLP JSON. Consumers also record which response fields they read
(attribute `nexus.fields_read`) using the `call()` helper below.
"""
import json, logging, sys
from contextlib import contextmanager
from pathlib import Path

import requests
from flask import Flask, jsonify
from google.protobuf.json_format import MessageToDict
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from ports import PORTS

NAME = sys.argv[1]
OUT = Path(__file__).parent / "out"
OUT.mkdir(exist_ok=True)


class FileExporter(SpanExporter):
    def __init__(self, path):
        self.path = path

    def export(self, spans):
        with open(self.path, "a") as f:
            f.write(json.dumps(MessageToDict(encode_spans(spans))) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass


provider = TracerProvider(resource=Resource.create({"service.name": NAME}))
provider.add_span_processor(SimpleSpanProcessor(FileExporter(OUT / f"{NAME}.jsonl")))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer("shop")
RequestsInstrumentor().instrument()

app = Flask(NAME)
FlaskInstrumentor().instrument_app(app)
logging.getLogger("werkzeug").setLevel(logging.ERROR)


# ---- tracks which response fields the caller actually reads -------------------
class Tracked:
    def __init__(self, data, used, prefix=""):
        self._d, self._u, self._p = data, used, prefix

    def _wrap(self, key, v):
        self._u.add(self._p + key)
        return wrap(v, self._u, self._p + key + ".")

    def __getitem__(self, key):
        return self._wrap(key, self._d[key])

    def get(self, key, default=None):
        return self._wrap(key, self._d.get(key, default))


def wrap(v, used, prefix=""):
    if isinstance(v, dict):
        return Tracked(v, used, prefix)
    if isinstance(v, list):
        return [wrap(i, used, prefix + "[].") for i in v]
    return v


@contextmanager
def call(provider_name, path):
    span = tracer.start_span(f"call {provider_name}")
    used: set = set()
    with trace.use_span(span, end_on_exit=False):
        r = requests.get(f"http://127.0.0.1:{PORTS[provider_name]}{path}", timeout=5)
        try:
            yield wrap(r.json(), used)
        finally:
            span.set_attribute("nexus.fields_read", ",".join(sorted(used)))
            span.end()


# ---- the services ----------------------------------------------------------------
@app.get("/health")
def health():
    return "ok"


if NAME == "inventory":
    @app.get("/stock/<sku>")
    def stock(sku):
        return jsonify(sku=sku, available=42, warehouse="HYD-1")

elif NAME == "orders":
    @app.get("/orders/<id>")
    def get_order(id):
        n = int(id)
        sku = f"SKU-{n % 5}"
        with call("inventory", f"/stock/{sku}") as st:
            in_stock = st["available"] > 0
        return jsonify(id=n, status="paid", total=10.0 + n, currency="USD",
                       customer_tier="gold" if n % 2 else "silver", in_stock=in_stock)

elif NAME == "billing":
    @app.get("/invoices/<id>")
    def invoice(id):
        with call("orders", f"/orders/{id}") as o:
            return jsonify(invoice=o["id"], amount=o["total"], currency=o["currency"],
                           tier=o["customer_tier"])

elif NAME == "loyalty":
    @app.get("/points/<id>")
    def points(id):
        with call("orders", f"/orders/{id}") as o:
            tier = o["customer_tier"]
            return jsonify(order=o["id"], tier=tier, points=100 if tier == "gold" else 10)

elif NAME == "frontend":
    @app.get("/checkout/<id>")
    def checkout(id):
        with call("orders", f"/orders/{id}") as o:
            summary = {"id": o["id"], "status": o["status"], "total": o["total"]}
        with call("billing", f"/invoices/{id}") as b:
            summary["invoice"] = b["invoice"]
        return jsonify(summary)

if __name__ == "__main__":
    app.run(port=PORTS[NAME], threaded=True)
