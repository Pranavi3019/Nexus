"""Contract diff for OpenAPI 3 specs: what changed, and is it breaking?"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import yaml

from .graph import norm_route

METHODS = {"get", "put", "post", "delete", "patch", "head", "options"}


@dataclass
class Change:
    kind: str
    method: str
    path: str
    detail: str
    breaking: bool
    field: str | None = None


def load_spec(path: Path) -> dict:
    text = Path(path).read_text()
    return json.loads(text) if str(path).endswith(".json") else yaml.safe_load(text)


def _resolve(spec: dict, node, seen: tuple = ()):
    if isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if ref in seen:
            return {}
        target = spec
        for part in ref.lstrip("#/").split("/"):
            target = target[part]
        return _resolve(spec, target, seen + (ref,))
    return node


def _flatten(spec: dict, schema, prefix: str = "", out: dict | None = None, depth: int = 0) -> dict:
    """Flatten a JSON schema to {'a.b[].c': {'type':..., 'required':...}}."""
    out = {} if out is None else out
    schema = _resolve(spec, schema) or {}
    if depth > 6:
        return out
    for sub in schema.get("allOf", []):
        _flatten(spec, sub, prefix, out, depth + 1)
    if schema.get("type") == "array":
        _flatten(spec, schema.get("items", {}), prefix + "[]", out, depth + 1)
    required = set(schema.get("required", []))
    for name, sub in (schema.get("properties") or {}).items():
        path = f"{prefix}.{name}" if prefix else name
        rs = _resolve(spec, sub) or {}
        out[path] = {"type": rs.get("type", "object"), "required": name in required}
        _flatten(spec, rs, path, out, depth + 1)
    return out


def _json_schema(spec: dict, content: dict | None):
    if not content:
        return {}
    media = content.get("application/json") or next(iter(content.values()), {})
    return media.get("schema", {})


def _operations(spec: dict) -> dict:
    ops = {}
    for path, item in (spec.get("paths") or {}).items():
        item = _resolve(spec, item)
        shared = item.get("parameters", [])
        for method, op in item.items():
            if method.lower() not in METHODS:
                continue
            response: dict = {}
            for code, resp in (op.get("responses") or {}).items():
                if str(code).startswith("2"):
                    resp = _resolve(spec, resp)
                    response.update(_flatten(spec, _json_schema(spec, resp.get("content"))))
            body = _resolve(spec, op.get("requestBody", {}))
            request = _flatten(spec, _json_schema(spec, body.get("content")))
            params = {}
            for p in shared + op.get("parameters", []):
                p = _resolve(spec, p)
                params[(p.get("in"), p.get("name"))] = bool(p.get("required"))
            ops[(method.upper(), norm_route(path))] = {
                "response": response, "request": request, "params": params}
    return ops


def diff_specs(old: dict, new: dict) -> list[Change]:
    a, b = _operations(old), _operations(new)
    changes: list[Change] = []
    for (method, path), oa in a.items():
        if (method, path) not in b:
            changes.append(Change("endpoint_removed", method, path,
                                  f"{method} {path} was removed", True))
            continue
        ob = b[(method, path)]
        for f, meta in oa["response"].items():
            if f not in ob["response"]:
                changes.append(Change("response_field_removed", method, path,
                                      f"response field `{f}` was removed", True, f))
            elif meta["type"] != ob["response"][f]["type"]:
                changes.append(Change(
                    "response_field_type_changed", method, path,
                    f"response field `{f}` changed type {meta['type']} -> "
                    f"{ob['response'][f]['type']}", True, f))
        for f, meta in ob["response"].items():
            if f not in oa["response"]:
                changes.append(Change("response_field_added", method, path,
                                      f"response field `{f}` was added", False, f))
        for f, meta in ob["request"].items():
            old_meta = oa["request"].get(f)
            parent_new = "." in f and f.rsplit(".", 1)[0] not in oa["request"]
            if old_meta is None and meta["required"] and not parent_new:
                changes.append(Change("request_field_required_added", method, path,
                                      f"request field `{f}` is now required", True, f))
            elif old_meta and not old_meta["required"] and meta["required"]:
                changes.append(Change("request_field_made_required", method, path,
                                      f"request field `{f}` changed optional -> required", True, f))
            elif old_meta and old_meta["type"] != meta["type"]:
                changes.append(Change("request_field_type_changed", method, path,
                                      f"request field `{f}` changed type {old_meta['type']} -> "
                                      f"{meta['type']}", True, f))
        for (loc, name), req in ob["params"].items():
            if req and (loc, name) not in oa["params"]:
                changes.append(Change("request_param_required_added", method, path,
                                      f"new required {loc} parameter `{name}`", True, name))
    for (method, path) in b:
        if (method, path) not in a:
            changes.append(Change("endpoint_added", method, path,
                                  f"{method} {path} was added", False))
    return changes
