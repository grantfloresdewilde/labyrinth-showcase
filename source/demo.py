"""Build a tiny fictional engineering archive, then run the Labyrinth portal locally."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from contextlib import closing

import collections_index as C
import feedback_memory as F
import labyrinth as L
import pilot as P

# All content below is newly written for this fictional demonstration.
FIXTURES = {
    "REV1/Mechanical/Structures/frame_notes.txt": "Synthetic beam design notes. Review a fictional mounting frame.",
    "REV1/Mechanical/Structures/Analysis/beam_model.csv": "length_mm,load_n,deflection_mm\n100,25,0.2\n200,50,1.1\n",
    "REV2/Mechanical/PowerModule/Manufacturing/fixture_plan.txt": "Fictional fixture plan; these dimensions are illustrative only.",
    "REV2/Mechanical/Enclosures/housing_summary.txt": "Fictional housing design and material options.",
    "REV1/Electrical/Distribution/panel_test.csv": "channel,synthetic_voltage_v\n1,12\n2,5\n",
    "REV2/Electrical/Wiring/harness_notes.txt": "Fictional cable-routing discussion.",
    "REV2/Electrical/Software/logger_notes.txt": "Fictional data logger requirements.",
    "REV1/Operations/Documentation/design_report.txt": "Fictional design report; no real project data.",
    "REV2/Operations/Finance/budget_notes.csv": "item,fictional_cost\nprototype,20\n",
    "REV2/Unknown/Module Layout/layout_notes.txt": "Fictional module proposal; human review required.",
    "REV1/Misc/Module Reference/reference_notes.txt": "Fictional module reference, approved in demo for feedback.",
    "canonical/photos/summary.txt": "Synthetic duplicate record for demonstration.",
    "backup/duplicates/summary.txt": "Synthetic duplicate record for demonstration.",
    "REV2/Unknown/Unsorted/unknown.dat": "No ownership evidence; deliberately uncertain."
}

def build_demo(base):
    base.mkdir(parents=True, exist_ok=False)
    root = base / "archive"
    root.mkdir()
    catalog = base / "catalog.sqlite3"
    index = base / "collections.sqlite3"
    with closing(sqlite3.connect(catalog)) as d, d:
        d.executescript("""
        CREATE TABLE roots(id INTEGER PRIMARY KEY,label TEXT,path TEXT,complete INTEGER,
                           generation TEXT,scanned TEXT);
        CREATE TABLE files(id INTEGER PRIMARY KEY,root_id INTEGER,rel TEXT,size INTEGER,
                           mtime INTEGER,sha TEXT,active INTEGER,seen TEXT);
        """)
        d.execute("INSERT INTO roots VALUES(1,?,?,?,?,?)",
                  ("SAMPLE_ARCHIVE", str(root.resolve()), 1, "synthetic-1", "2026-01-01"))
        for i, (rel, content) in enumerate(sorted(FIXTURES.items()), start=1):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            raw = content.encode()
            p.write_bytes(raw)
            d.execute("INSERT INTO files VALUES(?,1,?,?,?,?,1,?)",
                      (i, rel, len(raw), p.stat().st_mtime_ns, hashlib.sha256(raw).hexdigest(), "synthetic-1"))
    C.build(catalog, root.resolve(), "SAMPLE_ARCHIVE", index)
    # A deliberately fixture-approved label, not a real human or model result.
    folder = "REV1/Misc/Module Reference"
    with closing(L.rodb(index)) as d:
        n, sample = d.execute("SELECT n,sample FROM folders WHERE folder=?", (folder,)).fetchone()
        sig = C.signature(folder, json.loads(sample), n)
    C.review_folder(index, folder, sig, ["power-module"], "approved")
    C.build(catalog, root.resolve(), "SAMPLE_ARCHIVE", index)
    return root, catalog, index

def preview(index):
    with closing(L.rodb(index)) as d:
        rows = P.select(d, mode="Balanced", limit=8, seed=2026)
        m = F.load(d, C.signature, C.RULES)
        examples = m.select("REV2/Unknown/Module Layout", ["layout_notes.txt", "Module Layout"])
    print("Balanced review preview (read-only; no Ollama):")
    for x in rows:
        print(f"  {x.team:20} {x.folder}")
    print("Approved-feedback examples for the fictional layout:", len(examples))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prepare-only", action="store_true")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    base = Path(__file__).resolve().parents[1] / ".demo"
    if base.exists():
        root = base/"archive"; catalog = base/"catalog.sqlite3"; index = base/"collections.sqlite3"
        if not(root.is_dir() and catalog.is_file() and index.is_file()):
            p.error("Existing .demo is incomplete; move it to a safe location and retry.")
    else:
        root, catalog, index = build_demo(base)
    preview(index)
    if not args.prepare_only:
        print(f"Open http://127.0.0.1:{args.port} (Ctrl+C to stop).", flush=True)
        with L.Server(root, catalog, "SAMPLE_ARCHIVE", args.port, index) as server:
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass

if __name__ == "__main__":
    main()
