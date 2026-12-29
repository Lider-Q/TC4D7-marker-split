"""Build a Marker v3 manifest from reviewed frames and independent source IDs."""
import argparse
import csv
import hashlib
import json
import math
import os
import sys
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


def check_overlap(digest_members, lines=None):
    label_conflicts = 0
    conflicts = 0
    examples = []
    for members in digest_members.values():
        if len({row["label"] for row in members}) > 1:
            label_conflicts += 1
        first = {}
        for row in members:
            line = lines[row["session_id"], row["frame_id"]] if lines is not None else None
            first.setdefault(row["split"], line)
        if len(first) > 1:
            conflicts += 1
            if lines is not None and len(examples) < 5:
                examples.append(", ".join(f"{split} line {line}" for split, line in first.items()))
    if conflicts:
        raise RuntimeError(
            f"true-source split has {conflicts} exact duplicate hashes across splits"
            + "".join(f"\n{example}" for example in examples)
        )
    if label_conflicts:
        raise RuntimeError(
            f"true-source split has {label_conflicts} identical-image label conflicts after quarantine"
        )


FIELDS = "split session_id frame_id image label x y hard_negative".split()


def read_rows(stream):
    reader = csv.reader(stream, strict=True)
    try:
        if next(reader, None) != FIELDS:
            raise ValueError("expected: " + ",".join(FIELDS))
        for fields in reader:
            if not fields:
                continue
            if len(fields) != len(FIELDS) or any(not value.strip() for value in fields):
                raise ValueError(f"invalid columns: line {reader.line_num}")
            yield reader.line_num, dict(zip(FIELDS, fields))
    except csv.Error as exc:
        raise ValueError(f"invalid CSV at line {reader.line_num}: {exc}") from exc


def build(source, destination=None, *, quarantine_log=None, relative_paths=False):
    """Validate rows and optionally report conflicting labels to a text stream."""
    if relative_paths and destination is None:
        raise ValueError("--relative-paths requires a manifest destination")
    assignments = {}
    seen = {}
    groups = defaultdict(list)
    with source.open(encoding="utf-8-sig", newline="") as f:
        for i, row in read_rows(f):
            sid, split = row["session_id"].strip(), row["split"]
            row["session_id"] = sid
            if split not in ("train", "val", "test", "review"):
                raise ValueError(f"invalid split: line {i}")
            previous, line = assignments.setdefault(sid, (split, i))
            if previous != split:
                raise ValueError(f"source spans splits: {split} line {i}, {previous} line {line}")
            row["frame_id"] = row["frame_id"].strip()
            key = sid, row["frame_id"]
            if key in seen:
                raise ValueError(f"duplicate frame ID: line {i}, first seen on line {seen[key]}")
            seen[key] = i
            if (row["label"], row["hard_negative"]) not in {
                ("0", "0"), ("0", "1"), ("1", "0")
            }:
                raise ValueError(f"invalid annotation: line {i}")
            for axis in ("x", "y"):
                try:
                    valid = math.isfinite(float(row[axis]))
                except ValueError:
                    valid = False
                if not valid:
                    raise ValueError(f"invalid {axis} coordinate: line {i}")
            path = (source.parent / row["image"]).resolve(strict=True)
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"empty or invalid file: line {i}")
            row["image"] = str(path)
            groups[sha256(path)].append(row)

    kept = {}
    quarantine = []
    review_only = 0
    for digest, rows in groups.items():
        if len({r["label"] for r in rows}) > 1:
            quarantine.append(digest)
            if quarantine_log is not None:
                print(f"quarantined SHA-256 {digest}", file=quarantine_log)
                for row in rows:
                    line = seen[row["session_id"], row["frame_id"]]
                    print(f"  {row['split']} line {line} label {row['label']}",
                          file=quarantine_log)
            continue
        active = [r for r in rows if r["split"] != "review"]
        review_only += len(rows) - len(active)
        if active:
            kept[digest] = active
    check_overlap(kept, seen)
    output = [r for rows in kept.values() for r in rows]
    counts = {}
    for split in ("train", "val", "test"):
        counts[split] = st = stats([r for r in output if r["split"] == split])
        if not st["positive"] or not st["negative"]:
            raise ValueError(f"{split} requires both classes")
    if not counts["train"]["hard_negative"]:
        raise ValueError("train requires a hard negative")
    if destination is not None:
        # Restore input order after grouping duplicates and dropping review copies.
        output.sort(key=lambda row: seen[row["session_id"], row["frame_id"]])
        if relative_paths:
            base = destination.parent.resolve()
            for row in output:
                try:
                    relative = os.path.relpath(row["image"], base)
                except ValueError as exc:
                    line = seen[row["session_id"], row["frame_id"]]
                    raise ValueError(f"cannot make image path relative to destination at line {line}") from exc
                row["image"] = Path(relative).as_posix()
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
    cli.add_argument("--explain-quarantine", action="store_true",
                     help="list conflicting labels and CSV lines on standard error")
    cli.add_argument("--relative-paths", action="store_true",
                     help="write image paths relative to the destination CSV directory")
    args = cli.parse_args()
    if args.check_only == (args.destination is not None):
        cli.error("provide either a destination or --check-only")
    try:
        summary = build(args.source, args.destination, relative_paths=args.relative_paths,
                        quarantine_log=sys.stderr if args.explain_quarantine else None)
        print(json.dumps(summary, indent=2))
    except (OSError, ValueError, RuntimeError, csv.Error) as exc:
        cli.error(str(exc))
