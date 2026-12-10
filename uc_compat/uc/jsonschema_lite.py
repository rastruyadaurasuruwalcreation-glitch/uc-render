"""Minimal stdlib JSON-Schema subset validator (draft 2020-12 keywords used by uc schemas):
type, const, enum, required, properties, additionalProperties, items, minItems, maxItems,
minimum, maximum, exclusiveMinimum, pattern, minLength, $ref (local #/$defs/...), anyOf, oneOf.
Unknown keywords are ignored (they are documentation)."""
import json, re
from pathlib import Path

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}
SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"


def _is_type(v, t):
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, _TYPES[t])


def validate(obj, schema, root=None, path="$"):
    root = root or schema
    errs = []
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/"):
            return [f"{path}: unsupported $ref {ref}"]
        node = root
        for part in ref[2:].split("/"):
            node = node[part]
        return validate(obj, node, root, path)
    t = schema.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_is_type(obj, x) for x in ts):
            return [f"{path}: expected type {t}, got {type(obj).__name__}"]
    if "const" in schema and obj != schema["const"]:
        errs.append(f"{path}: must equal {schema['const']!r}")
    if "enum" in schema and obj not in schema["enum"]:
        errs.append(f"{path}: {obj!r} not in {schema['enum']}")
    if isinstance(obj, str):
        if "pattern" in schema and not re.search(schema["pattern"], obj):
            errs.append(f"{path}: {obj!r} does not match {schema['pattern']}")
        if "minLength" in schema and len(obj) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if "minimum" in schema and obj < schema["minimum"]:
            errs.append(f"{path}: {obj} < minimum {schema['minimum']}")
        if "maximum" in schema and obj > schema["maximum"]:
            errs.append(f"{path}: {obj} > maximum {schema['maximum']}")
        if "exclusiveMinimum" in schema and obj <= schema["exclusiveMinimum"]:
            errs.append(f"{path}: {obj} <= exclusiveMinimum {schema['exclusiveMinimum']}")
    if isinstance(obj, dict):
        for k in schema.get("required", []):
            if k not in obj:
                errs.append(f"{path}: '{k}' is required")
        props = schema.get("properties", {})
        for k, v in obj.items():
            if k in props:
                errs += validate(v, props[k], root, f"{path}.{k}")
            else:
                ap = schema.get("additionalProperties", True)
                if ap is False:
                    errs.append(f"{path}: unexpected key '{k}'")
                elif isinstance(ap, dict):
                    errs += validate(v, ap, root, f"{path}.{k}")
    if isinstance(obj, list):
        if "minItems" in schema and len(obj) < schema["minItems"]:
            errs.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(obj) > schema["maxItems"]:
            errs.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for i, v in enumerate(obj):
                errs += validate(v, schema["items"], root, f"{path}[{i}]")
    if "anyOf" in schema:
        if not any(not validate(obj, s, root, path) for s in schema["anyOf"]):
            errs.append(f"{path}: matches none of anyOf")
    if "oneOf" in schema:
        n = sum(1 for s in schema["oneOf"] if not validate(obj, s, root, path))
        if n != 1:
            errs.append(f"{path}: matches {n} of oneOf (exactly 1 required)")
    return errs


_CACHE = {}

def load_schema(name):
    if name not in _CACHE:
        _CACHE[name] = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    return _CACHE[name]


def check(obj, schema_file):
    """schema_file: a file name in schemas/ or an inline schema dict."""
    return validate(obj, schema_file if isinstance(schema_file, dict) else load_schema(schema_file))
