"""Build a Marker v3 manifest from reviewed frames and independent source IDs."""
import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stats(rows: list[dict]) -> dict:
    return {
        "frames": len(rows),
        "positive": sum(int(r["label"]) == 1 for r in rows),
        "negative": sum(int(r["label"]) == 0 for r in rows),
        "hard_negative": sum(int(r.get("hard_negative", 0)) == 1 for r in rows),
    }



def check_overlap(digest_members):
    cross_split_duplicates = []
    label_conflicts = []
    for digest, members in digest_members.items():
        splits = sorted({m["split"] for m in members})
        if len(splits) > 1:
            cross_split_duplicates.append({"sha256": digest, "members": members})
        labels = sorted({m["label"] for m in members})
        if len(labels) > 1:
            label_conflicts.append({"sha256": digest, "members": members, "labels": labels})

    if cross_split_duplicates:
        raise RuntimeError(
            f"true-source split has {len(cross_split_duplicates)} exact duplicate hashes across splits"
        )
    if label_conflicts:
        raise RuntimeError(
            f"true-source split has {len(label_conflicts)} identical-image label conflicts after quarantine"
        )



FIELDS = "split session_id frame_id image label x y hard_negative".split()


def build(source, destination=None):
    """Validate and summarize rows. Only write when given a destination."""
    assignments = {}
    seen = set()
    groups = defaultdict(list)
    with source.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != FIELDS:
            raise ValueError("expected: " + ",".join(FIELDS))
        for i, row in enumerate(reader, 2):
            if None in row or any(not (v or "").strip() for v in row.values()):
                raise ValueError(f"invalid columns: row {i}")
            sid, split = row["session_id"].strip(), row["split"]
            row["session_id"] = sid
            if split not in ("train", "val", "test", "review"):
                raise ValueError(f"invalid split: row {i}")
            if assignments.setdefault(sid, split) != split:
                raise ValueError(f"source spans splits: row {i}")
            row["frame_id"] = row["frame_id"].strip()
            key = sid, row["frame_id"]
            if key in seen:
                raise ValueError(f"duplicate frame ID: row {i}")
            seen.add(key)
            if (row["label"], row["hard_negative"]) not in {
                ("0", "0"), ("0", "1"), ("1", "0")
            } or not all(math.isfinite(float(row[k])) for k in ("x", "y")):
                raise ValueError(f"invalid annotation: row {i}")
            path = (source.parent / row["image"]).resolve(strict=True)
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"empty or invalid file: row {i}")
            row["image"] = str(path)
            groups[sha256(path)].append(row)

    kept = {}
    quarantine = []
    review_only = 0
    for digest, rows in groups.items():
        if len({r["label"] for r in rows}) > 1:
            quarantine.append(digest)
            continue
        active = [r for r in rows if r["split"] != "review"]
        review_only += len(rows) - len(active)
        if active:
            kept[digest] = active
    check_overlap(kept)
    output = [r for rows in kept.values() for r in rows]
    counts = {}
    for split in ("train", "val", "test"):
        counts[split] = st = stats([r for r in output if r["split"] == split])
        if not st["positive"] or not st["negative"]:
            raise ValueError(f"{split} requires both classes")
    if not counts["train"]["hard_negative"]:
        raise ValueError("train requires a hard negative")
    if destination is not None:
        with destination.open("x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(output)
    return {
        "counts": counts,
        "input_frames": len(seen),
        "quarantined_frames": sum(len(groups[digest]) for digest in quarantine),
        "review_only_frames": review_only,
        "output_frames": len(output),
        "unique_output_images": len(kept),
        "same_split_repeats": len(output) - len(kept),
        "quarantined_sha256": sorted(quarantine),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", nargs="?", type=Path)
    cli.add_argument("--check-only", action="store_true",
                     help="validate and print the summary without creating a manifest")
    args = cli.parse_args()
    if args.check_only == (args.destination is not None):
        cli.error("provide either a destination or --check-only")
    try:
        print(json.dumps(build(args.source, args.destination), indent=2))
    except (OSError, ValueError, RuntimeError, csv.Error) as exc:
        cli.error(str(exc))
