"""Build and run the Swift helper that analyzes previews on this Mac."""
import json
import subprocess
from pathlib import Path

SOURCE = Path(__file__).with_name("vision.swift")


def load(cfg):
    """Results so far, by asset id. Lines cut short by an interrupted run are skipped."""
    out = {}
    file = cfg.workdir / "features.jsonl"
    if file.exists():
        with file.open(encoding="utf-8") as lines:
            for line in lines:
                try:
                    d = json.loads(line)
                    out[d["uuid"]] = d
                except (ValueError, KeyError):
                    continue
    return out


def build(cfg):
    binary = cfg.path("vision")
    if not binary.exists() or binary.stat().st_mtime < SOURCE.stat().st_mtime:
        try:
            subprocess.run(["swiftc", "-O", str(SOURCE), "-o", str(binary)], check=True)
        except FileNotFoundError:
            raise SystemExit("swiftc not found. Install it with: xcode-select --install")
    return binary


def analyze(cfg, limit=None):
    done = load(cfg)
    todo = [d for d in cfg.read("assets.json") if d["previews"] and d["uuid"] not in done][:limit]
    if todo:
        listing = cfg.path("vision-input.tsv")
        listing.write_text("".join(f"{d['uuid']}\t{d['previews'][0]}\t{int(d['screenshot'])}\n" for d in todo),
                           encoding="utf-8")
        subprocess.run([str(build(cfg).resolve()), str(listing), str(cfg.path("features.jsonl")),
                        ",".join(cfg["ocr_languages"])], check=True)
    return len(todo)
