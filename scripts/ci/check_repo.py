import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAX_BYTES = 1_000_000
FORBIDDEN = [
    (re.compile(r"^data/"), "raw data directory"),
    (re.compile(r"(^|/)\.env$"), "environment file"),
    (re.compile(r"(^|/)\.env\.(?!example$)[^/]+$"), "environment file"),
    (re.compile(r"\.(pem|key|p12|pfx)$"), "private key"),
    (re.compile(r"(^|/)id_(rsa|ed25519)$"), "private key"),
    (re.compile(r"\.csv$"), "CSV file (fixtures are generated in CI)"),
    (re.compile(r"(^|/)node_modules/"), "dependency directory"),
    (re.compile(r"(^|/)\.venv/"), "virtual environment"),
    (re.compile(r"(^|/)__pycache__/|\.pyc$"), "Python bytecode"),
]
C_STYLE = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def python_comments(text):
    found = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            found.append(tok.start[0])
    return found


def scan(text, line_markers, block, quotes):
    found = []
    i, line, n = 0, 1, len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch in quotes:
            i += 1
            while i < n and text[i] != ch:
                if text[i] == "\\" and quotes[ch]:
                    i += 1
                if i < n and text[i] == "\n":
                    line += 1
                i += 1
            i += 1
            continue
        if block and text.startswith(block[0], i):
            found.append(line)
            end = text.find(block[1], i + len(block[0]))
            end = n if end < 0 else end + len(block[1])
            line += text.count("\n", i, end)
            i = end
            continue
        if any(text.startswith(m, i) for m in line_markers):
            found.append(line)
            while i < n and text[i] != "\n":
                i += 1
            continue
        i += 1
    return found


def comments_in(path, text):
    suffix = path.suffix
    if suffix == ".py":
        return python_comments(text)
    if suffix in C_STYLE:
        return scan(text, ["//"], ("/*", "*/"), {"'": True, '"': True, "`": True})
    if suffix == ".css":
        return scan(text, [], ("/*", "*/"), {"'": True, '"': True})
    if suffix == ".sql":
        return scan(text, ["--"], ("/*", "*/"), {"'": False})
    if suffix == ".ps1":
        return scan(text, ["#"], ("<#", "#>"), {"'": False, '"': False})
    return []


def main():
    problems = []
    for rel in tracked_files():
        for pattern, reason in FORBIDDEN:
            if pattern.search(rel):
                problems.append(f"{rel}: {reason} must not be committed")
        path = ROOT / rel
        if not path.is_file():
            continue
        if path.stat().st_size > MAX_BYTES:
            problems.append(f"{rel}: larger than {MAX_BYTES} bytes")
        if path.suffix in C_STYLE | {".py", ".css", ".sql", ".ps1"}:
            text = path.read_text(encoding="utf-8")
            for line in comments_in(path, text):
                problems.append(f"{rel}:{line}: code comment")
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
