"""Render an ImpactReport as terminal text, GitHub-flavoured markdown or JSON."""
from __future__ import annotations

import json
from dataclasses import asdict

from .impact import ImpactReport

VERDICT = {
    "BREAKING": "BREAKING",
    "BREAKING_NO_KNOWN_CONSUMERS": "BREAKING (no known consumers)",
    "SAFE": "SAFE",
}
ICON = {"affected": "x", "possible": "?", "unlikely": "-"}


def _suggest(r: ImpactReport) -> list[str]:
    if r.verdict == "SAFE":
        return []
    if r.verdict == "BREAKING_NO_KNOWN_CONSUMERS":
        return [f"No consumer seen in {r.window_days} days of traces. Confirm that window covers "
                "rare callers (monthly jobs, partners) before removing."]
    owners = sorted({c.owner for x in r.breaking for c in x.consumers
                     if c.status in ("affected", "possible")})
    return ["Deprecate first: keep the old contract working alongside the new one.",
            f"Notify owners: {', '.join(owners)}.",
            "Remove only after consumers have migrated and traffic on the old path is zero."]


def _rollup(r: ImpactReport):
    """consumer -> (owner, calls, worst status, number of breaking changes hitting it)."""
    rank = {"affected": 2, "possible": 1}
    agg: dict = {}
    for x in r.breaking:
        for c in x.consumers:
            if c.status not in rank:
                continue
            o, calls, worst, n = agg.get(c.service, (c.owner, c.calls, "possible", 0))
            agg[c.service] = (o, calls, c.status if rank[c.status] > rank[worst] else worst, n + 1)
    return sorted(agg.items(), key=lambda kv: (-rank[kv[1][2]], -kv[1][1]))


def as_text(r: ImpactReport) -> str:
    out = [f"NEXUS impact report: {r.service}",
           f"Verdict: {VERDICT[r.verdict]}"
           + (f"  ({len(r.affected_services)} consumer service(s))" if r.affected_services else ""),
           f"Evidence window: {r.window_days} days of traces", ""]
    roll = _rollup(r)
    if roll:
        out.append("Who is hit:")
        for svc, (owner, calls, status, n) in roll:
            out.append(f"  {svc:<16} {owner:<10} {calls:>5} calls  {status:<9} {n} breaking change(s)")
        out.append("")
    out.append("Details:")
    for x in r.breaking:
        ch = x.change
        out.append(f"[BREAKING] {ch.method} {ch.path}: {ch.detail}")
        if not x.consumers:
            out.append("    no consumers observed")
        for c in x.consumers:
            out.append(f"    [{ICON[c.status]}] {c.service:<16} {c.owner:<10} "
                       f"{c.calls:>5} calls  conf {c.confidence:.2f}  {c.status}: {c.reason}")
        out.append("")
    safe = [x for x in r.results if not x.change.breaking]
    if safe:
        out.append(f"Non-breaking changes: {len(safe)} ({', '.join(x.change.detail for x in safe)})\n")
    if r.indirect:
        out.append("Second-order (may propagate if the above fail):")
        for s, via in sorted(r.indirect.items()):
            out.append(f"    {s}  via {', '.join(sorted(via))}")
        out.append("")
    steps = _suggest(r)
    if steps:
        out.append("Suggested:")
        out += [f"  - {s}" for s in steps]
    out.append("\nKey: [x] affected  [?] possible, field usage unknown  [-] unlikely")
    return "\n".join(out)


def as_markdown(r: ImpactReport) -> str:
    emoji = {"BREAKING": "🚨", "BREAKING_NO_KNOWN_CONSUMERS": "⚠️", "SAFE": "✅"}[r.verdict]
    out = ["<!-- nexus-impact -->",
           f"## {emoji} NEXUS: {VERDICT[r.verdict]} for `{r.service}`",
           f"_Evidence: {r.window_days} days of runtime traces._", ""]
    for x in r.breaking:
        ch = x.change
        out.append(f"**{ch.method} `{ch.path}`**: {ch.detail}")
        if x.consumers:
            out += ["", "| Consumer | Owner | Calls | Confidence | Status | Why |",
                    "|---|---|---:|---:|---|---|"]
            for c in x.consumers:
                out.append(f"| {c.service} | {c.owner} | {c.calls} | {c.confidence:.2f} "
                           f"| {c.status} | {c.reason} |")
        else:
            out.append("\nNo consumers observed.")
        out.append("")
    if r.indirect:
        out.append("**Second-order:** " + ", ".join(
            f"{s} (via {', '.join(sorted(v))})" for s, v in sorted(r.indirect.items())) + "\n")
    steps = _suggest(r)
    if steps:
        out.append("**Suggested**\n" + "\n".join(f"- {s}" for s in steps))
    return "\n".join(out)


def as_json(r: ImpactReport) -> str:
    d = asdict(r)
    d["verdict"] = r.verdict
    d["affected_services"] = sorted(r.affected_services)
    return json.dumps(d, indent=2, default=str)
