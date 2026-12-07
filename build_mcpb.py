"""
build_mcpb.py
-------------
Packages the JAMES Claude Desktop Extension into `james-memory.mcpb`.
"""

import json
import os
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_FILE = os.path.join(ROOT, "james-memory.mcpb")

INCLUDE_DIRS = ("core", "llm", "storage", "skills")
INCLUDE_FILES = (
    "manifest.json",
    "pyproject.toml",
    "mcp_server.py",
    "config.py",
    ".mcpbignore",
)
SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv"}


def build():
    # Validate manifest.json JSON syntax before packing
    with open(os.path.join(ROOT, "manifest.json"), "r", encoding="utf-8") as f:
        manifest = json.load(f)

    added = 0
    with zipfile.ZipFile(OUT_FILE, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in INCLUDE_FILES:
            full = os.path.join(ROOT, rel)
            if os.path.isfile(full):
                zf.write(full, rel)
                added += 1

        for folder in INCLUDE_DIRS:
            base = os.path.join(ROOT, folder)
            if not os.path.isdir(base):
                continue
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                for fname in filenames:
                    if fname.endswith((".pyc", ".pyo")):
                        continue
                    full = os.path.join(dirpath, fname)
                    rel = os.path.relpath(full, ROOT).replace("\\", "/")
                    zf.write(full, rel)
                    added += 1

    size_kb = os.path.getsize(OUT_FILE) / 1024.0
    print(f"Built {os.path.basename(OUT_FILE)} ({manifest['version']}) -> {added} files, {size_kb:.1f} KB")


if __name__ == "__main__":
    build()
