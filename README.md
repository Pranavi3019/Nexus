# NEXUS: change impact for APIs

Answers one question before a change ships: **"If I merge this, what breaks, and who owns it?"**

```
nexus scan   --traces traces.json --owners owners.yaml     # build dependency graph from runtime traces
nexus impact --old v1.yaml --new v2.yaml --service orders   # blast radius of a contract change
nexus graph                                                 # list discovered dependencies + confidence
```

## Try the demo (2 minutes)
```bash
pip install -e ".[dev]"
python examples/gen_traces.py
nexus scan --traces examples/traces.json --owners examples/owners.yaml
nexus impact --old examples/orders.v1.yaml --new examples/orders.v2.yaml
nexus impact --old examples/orders.v1.yaml --new examples/orders.v2.yaml -f markdown   # PR comment
pytest
```

## How it works
1. **Scan**: spans whose parent is in another service become `consumer -> provider (METHOD route)` edges,
   with call count, first/last seen and confidence (volume x recency decay).
2. **Diff**: OpenAPI v1 vs v2 -> removed endpoints, removed/retyped response fields, newly required request fields.
3. **Match**: each breaking change is joined to the consumers of that exact endpoint. For field changes,
   a consumer is `affected` if it reads the field, `unlikely` if it reads other fields, `possible` if unknown.
4. **Propagate**: services that depend on affected consumers are listed as second-order.
All detection is deterministic. An LLM layer (summaries, mitigation plans) belongs on top, not in the core.

## Known limits (be honest with users)
- **Field-level precision needs `nexus.fields_read`** span attributes. Without them, field changes show `possible`.
  Next step: infer field usage by static analysis of consumer client code / generated SDKs.
- Evidence is only as good as the trace window and sampling. Rare callers (monthly jobs, partners) can be missed.
- HTTP/OpenAPI only for now. Not yet: gRPC/protobuf, DB schemas, message queues, Terraform.

## Roadmap
1. DB schema diff (migrations) + query-log consumers
2. protobuf/gRPC + Kafka topics (AsyncAPI)
3. Static-analysis consumer field usage
4. LLM summaries + mitigation plans (grounded on the report JSON)
5. Web graph view (Cytoscape.js), ITSM/Slack integrations
6. Learning loop: record outcomes after merge, calibrate a risk model

## Live demo with real OpenTelemetry traces (no Docker)
```bash
pip install -r demo_live/requirements.txt
python demo_live/run_demo.py          # starts 5 real services, sends traffic, saves demo_live/traces.jsonl
nexus scan   --traces demo_live/traces.jsonl --owners demo_live/owners.yaml
nexus impact --old demo_live/orders.v1.yaml --new demo_live/orders.v2.yaml
```
Expected: billing + loyalty `affected` (they read `customer_tier`), frontend `unlikely`.
`demo_live/traces.sample.jsonl` is a pre-recorded copy if the services can't start.

## PR bot (GitHub Actions)
Put this project in a GitHub repo. The workflow `.github/workflows/nexus.yml` runs on any pull request
that edits `api/openapi.yaml`: it posts (and updates) one NEXUS comment and fails the check if a breaking
change hits live consumers. The dependency graph is read from `.nexus/graph.json`; refresh it with
`nexus scan` whenever you have newer traces.
