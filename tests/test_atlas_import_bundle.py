"""Bundle-format tests for the Atlas import.

Verifies the wire-format parsers (_open_bundle, _read_manifest, _iter_jsonl,
_blob_path) without requiring the DB. These are the parts most likely to
break silently when Atlas's export format evolves.

Real DB integration test lives in tests/test_atlas_import_db.py and runs in CI.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tarfile
import tempfile
from pathlib import Path

# stub SQLAlchemy etc so we can import omni.migrations_data.atlas_import.
# Reuses the same trick as run_real_engine.py.
HERE = os.path.dirname(__file__)
sys.path.insert(0, HERE)
exec(open(os.path.join(HERE, "run_real_engine.py")).read().split("# ============================================================ #\n# Now we can import the REAL omni source.")[0])

PROJ_ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, PROJ_ROOT)

from omni.migrations_data.atlas_import import (   # noqa: E402
    _open_bundle, _read_manifest, _iter_jsonl, _blob_path,
)


# ----- bundle generator (also useful for manual testing) ----------------- #
def make_fake_bundle(out_path: Path, *, n_files: int = 3) -> Path:
    """Build a minimal Atlas v0.2 export bundle.

    Returns the tarball path. Layout matches what `atlas export` produces.
    """
    tmp = Path(tempfile.mkdtemp(prefix="fake-atlas-"))
    (tmp / "original").mkdir()

    files = []
    for i in range(n_files):
        body = f"this is fake file #{i}\n" * 5
        sha = hashlib.sha256(body.encode()).hexdigest()
        sub = tmp / "original" / sha[:2]
        sub.mkdir(exist_ok=True)
        ext = ".txt"
        (sub / (sha + ext)).write_text(body)
        files.append({
            "sha256": sha,
            "filename": f"note-{i}.txt",
            "size_bytes": len(body),
            "mime": "text/plain",
            "title": f"Note {i}",
            "summary": f"summary of note {i}",
            "tags": ["personal", "imported"],
            "entities": [],
        })

    (tmp / "manifest.json").write_text(json.dumps({
        "schema": "atlas-v0.2",
        "exported_at": "2026-04-30T12:00:00Z",
        "file_count": n_files,
    }))
    (tmp / "files.jsonl").write_text("\n".join(json.dumps(r) for r in files))
    (tmp / "tags.jsonl").write_text(json.dumps({"name": "personal"}) + "\n" +
                                    json.dumps({"name": "imported"}))
    (tmp / "decisions.jsonl").write_text(
        json.dumps({"action": "rename_tag", "from": "p", "to": "personal", "at": "2026-01-01"}) + "\n" +
        json.dumps({"action": "merge_tags", "into": "imported", "from": ["new"]})
    )
    (tmp / "llm_calls.jsonl").write_text(
        json.dumps({"model": "claude-sonnet", "tokens": 1234, "usd": 0.012})
    )

    out_path = Path(out_path)
    with tarfile.open(out_path, "w:gz") as tf:
        for p in tmp.iterdir():
            tf.add(p, arcname=p.name)
    return out_path


# ----- test cases -------------------------------------------------------- #
CASES = []
def case(d):
    def deco(fn): CASES.append((d, fn)); return fn
    return deco


@case("[BUNDLE] tar.gz extraction works")
def t1():
    with tempfile.TemporaryDirectory() as td:
        tar = make_fake_bundle(Path(td) / "atlas-export.tar.gz", n_files=2)
        root = _open_bundle(str(tar))
        assert (root / "manifest.json").exists()
        assert (root / "files.jsonl").exists()


@case("[BUNDLE] dir input passes through")
def t2():
    with tempfile.TemporaryDirectory() as td:
        tar = make_fake_bundle(Path(td) / "x.tar.gz", n_files=1)
        unpacked = _open_bundle(str(tar))   # already unpacks
        # second open on the dir
        again = _open_bundle(str(unpacked))
        assert again == unpacked


@case("[MANIFEST] reads schema field")
def t3():
    with tempfile.TemporaryDirectory() as td:
        tar = make_fake_bundle(Path(td) / "x.tar.gz", n_files=1)
        root = _open_bundle(str(tar))
        m = _read_manifest(root)
        assert m["schema"] == "atlas-v0.2"
        assert m["file_count"] == 1


@case("[MANIFEST] missing manifest raises")
def t4():
    with tempfile.TemporaryDirectory() as td:
        try:
            _read_manifest(Path(td))
            assert False, "should have raised"
        except ValueError as e:
            assert "manifest.json" in str(e)


@case("[JSONL] iter handles empty + malformed lines")
def t5():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.jsonl"
        p.write_text('{"a":1}\n\nnot-json\n{"b":2}\n')
        rows = list(_iter_jsonl(Path(td), "x.jsonl"))
        assert rows == [{"a": 1}, {"b": 2}]


@case("[JSONL] missing file returns empty")
def t6():
    with tempfile.TemporaryDirectory() as td:
        rows = list(_iter_jsonl(Path(td), "absent.jsonl"))
        assert rows == []


@case("[BLOB] resolves sha256 → file path")
def t7():
    with tempfile.TemporaryDirectory() as td:
        tar = make_fake_bundle(Path(td) / "x.tar.gz", n_files=2)
        root = _open_bundle(str(tar))
        files = list(_iter_jsonl(root, "files.jsonl"))
        for f in files:
            blob = _blob_path(root, f["sha256"])
            assert blob is not None
            assert blob.exists()
            assert hashlib.sha256(blob.read_bytes()).hexdigest() == f["sha256"]


@case("[BLOB] missing sha returns None")
def t8():
    with tempfile.TemporaryDirectory() as td:
        tar = make_fake_bundle(Path(td) / "x.tar.gz", n_files=1)
        root = _open_bundle(str(tar))
        assert _blob_path(root, "0" * 64) is None


@case("[INTEGRITY] file_count in manifest matches files.jsonl length")
def t9():
    with tempfile.TemporaryDirectory() as td:
        tar = make_fake_bundle(Path(td) / "x.tar.gz", n_files=5)
        root = _open_bundle(str(tar))
        m = _read_manifest(root)
        rows = list(_iter_jsonl(root, "files.jsonl"))
        assert m["file_count"] == len(rows) == 5


# ----- runner ------------------------------------------------------------ #
def main() -> int:
    p, fails = 0, []
    for d, fn in CASES:
        try:
            fn(); p += 1
            print(f"  PASS  {d}")
        except AssertionError as e:
            fails.append(d); print(f"  FAIL  {d}  -- {e}")
        except Exception as e:
            import traceback
            fails.append(d); print(f"  ERR   {d}  -- {type(e).__name__}: {e}")
            traceback.print_exc()
    print(f"\n{p}/{len(CASES)} bundle-format checks passed")
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main())
