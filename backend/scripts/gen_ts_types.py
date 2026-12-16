import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app

TARGET = Path(__file__).resolve().parents[2] / "frontend" / "src" / "api-schema.ts"
SKIPPED = {"HTTPValidationError", "ValidationError"}
PRIMITIVES = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}


def ts_type(schema: dict) -> str:
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if "anyOf" in schema:
        return " | ".join(ts_type(s) for s in schema["anyOf"])
    if "enum" in schema:
        return " | ".join(f'"{v}"' for v in schema["enum"])
    if "const" in schema:
        return f'"{schema["const"]}"'
    kind = schema.get("type")
    if kind == "array":
        inner = ts_type(schema["items"])
        return f"({inner})[]" if " | " in inner else f"{inner}[]"
    return PRIMITIVES.get(str(kind), "unknown")


def render() -> str:
    schemas = app.openapi()["components"]["schemas"]
    blocks = []
    for name in sorted(schemas):
        if name in SKIPPED:
            continue
        schema = schemas[name]
        required = set(schema.get("required", []))
        lines = [f"export interface {name} {{"]
        for prop, prop_schema in schema.get("properties", {}).items():
            optional = "" if prop in required else "?"
            lines.append(f"  {prop}{optional}: {ts_type(prop_schema)};")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def main() -> None:
    TARGET.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {TARGET}")


if __name__ == "__main__":
    main()
