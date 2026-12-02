"""nexus CLI: scan, impact, graph."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import typer
import yaml

from . import report as rpt
from .graph import DependencyGraph
from .impact import analyze
from .openapi_diff import diff_specs, load_spec
from .traces import build_graph, load_spans

app = typer.Typer(no_args_is_help=True, add_completion=False,
                  help="NEXUS: what breaks, and who owns it, before a change ships.")
DEFAULT_GRAPH = Path(".nexus/graph.json")


@app.command()
def scan(
    traces: Path = typer.Option(..., "--traces", "-t", help="OTLP JSON/JSONL or simple span list"),
    owners: Optional[Path] = typer.Option(None, "--owners", help="YAML: service -> team"),
    out: Path = typer.Option(DEFAULT_GRAPH, "--out", help="where to save the graph"),
):
    """Build the dependency graph from runtime traces."""
    own = yaml.safe_load(owners.read_text()) if owners else {}
    g = build_graph(load_spans(traces), own)
    g.save(out)
    typer.echo(f"Graph saved to {out}: {len(g.services())} services, "
               f"{len(g.edges)} edges, {g.window_days()} days of evidence.")


@app.command()
def impact(
    old: Path = typer.Option(..., "--old", help="OpenAPI spec before the change"),
    new: Path = typer.Option(..., "--new", help="OpenAPI spec after the change"),
    service: Optional[str] = typer.Option(None, "--service", "-s",
                                          help="service name in the graph (or info.x-nexus-service)"),
    graph_path: Path = typer.Option(DEFAULT_GRAPH, "--graph"),
    fmt: str = typer.Option("text", "--format", "-f", help="text | markdown | json"),
    fail_on_breaking: bool = typer.Option(False, "--fail-on-breaking",
                                          help="exit 1 if live consumers are affected (for CI)"),
):
    """Show the blast radius of an API contract change."""
    if not graph_path.exists():
        typer.echo(f"No graph at {graph_path}. Run `nexus scan` first.", err=True)
        raise typer.Exit(2)
    old_spec, new_spec = load_spec(old), load_spec(new)
    service = service or new_spec.get("info", {}).get("x-nexus-service")
    if not service:
        typer.echo("Pass --service or set info.x-nexus-service in the spec.", err=True)
        raise typer.Exit(2)
    g = DependencyGraph.load(graph_path)
    if service not in g.services():
        typer.echo(f"Warning: '{service}' not in graph. Known: {', '.join(sorted(g.services()))}",
                   err=True)
    report = analyze(g, service, diff_specs(old_spec, new_spec), now=time.time())
    render = {"text": rpt.as_text, "markdown": rpt.as_markdown, "json": rpt.as_json}[fmt]
    typer.echo(render(report))
    if fail_on_breaking and report.verdict == "BREAKING":
        raise typer.Exit(1)


@app.command("graph")
def show_graph(graph_path: Path = typer.Option(DEFAULT_GRAPH, "--graph")):
    """List every discovered dependency with its confidence."""
    from .graph import edge_confidence
    g = DependencyGraph.load(graph_path)
    for (c, p, m, r), e in sorted(g.edges.items()):
        conf = edge_confidence(e["calls"], e["last_seen"])
        typer.echo(f"{c:<16} -> {p:<10} {m:<6} {r:<14} {e['calls']:>5} calls  conf {conf:.2f}")
