import csv
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from marker_split import FIELDS, build


class ExampleTests(unittest.TestCase):
    examples = Path(__file__).resolve().parent / "examples"

    def test_reviewed_example_and_portable_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            examples = Path(temp) / "examples"
            examples.mkdir()
            shutil.copyfile(self.examples / "reviewed.csv", examples / "reviewed.csv")
            (examples / "frames").mkdir()
            for name in ("ambiguous", "train-0", "train-1", "val-0", "val-1", "test-0", "test-1"):
                filename = f"{name}.pgm"
                shutil.copyfile(self.examples / "frames" / filename, examples / "frames" / filename)
            manifest = Path(temp) / "demo.csv"
            result = build(examples / "reviewed.csv", manifest, relative_paths=True)
            self.assertEqual(result["input_frames"], 9)
            self.assertEqual(result["quarantined_frames"], 2)
            self.assertEqual(result["review_only_frames"], 1)
            self.assertEqual(result["unique_output_images"], 6)
            self.assertEqual(build(manifest)["counts"], result["counts"])

    def test_leak_example_identifies_the_documented_rows(self):
        with self.assertRaisesRegex(RuntimeError, "train line 3, val line 8"):
            build(self.examples / "leak.csv")


class SplitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.src, self.dest = root / "input.csv", root / "out.csv"
        self.rows = []
        for split in ("train", "val", "test"):
            for label in ("0", "1"):
                name = split + label + ".pgm"
                (root / name).write_bytes(b"P5\n1 1\n255\n" + bytes([len(self.rows)]))
                self.rows.append([split, split + "-run", label, name, label,
                                  "0", "0", str(int(label == "0"))])

    def run_build(self):
        with self.src.open("w", newline="") as f:
            csv.writer(f).writerows([FIELDS, *self.rows])
        return build(self.src, self.dest)

    def test_valid(self):
        self.assertEqual(self.run_build()["counts"]["train"]["frames"], 2)
        with self.dest.open(encoding="utf-8") as f:
            self.assertEqual(len(list(csv.DictReader(f))), 6)
        with self.assertRaises(FileExistsError):
            self.run_build()

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", Path(__file__).with_name("marker_split.py"),
             self.src, *args], capture_output=True, text=True, cwd=self.src.parent
        )

    def test_preflight_matches_build(self):
        self.rows.append(["train", "other", "0", "train0.pgm", "0", "0", "0", "1"])
        self.rows.append(["review", "review", "1", "val1.pgm", "1", "0", "0", "0"])
        self.rows.append(["review", "review", "2", "copy.pgm", "1", "0", "0", "0"])
        self.rows.append(["review", "review", "3", "copy.pgm", "0", "0", "0", "0"])
        (self.src.parent / "copy.pgm").write_bytes(b"conflict")
        with self.src.open("w", newline="") as f:
            csv.writer(f).writerows([FIELDS, *self.rows])
        before = set(self.src.parent.iterdir())
        result = self.cli("--check-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, set(self.src.parent.iterdir()))
        summary = json.loads(result.stdout)
        self.assertEqual(summary, self.run_build())
        self.assertEqual(summary["input_frames"], 10)
        self.assertEqual(summary["quarantined_frames"], 2)
        self.assertEqual(summary["review_only_frames"], 1)
        self.assertEqual(summary["output_frames"], 7)
        self.assertEqual(summary["unique_output_images"], 6)
        self.assertEqual(summary["same_split_repeats"], 1)

    def test_preflight_rejects_ambiguous_or_invalid_input(self):
        self.src.write_text("bad header", encoding="utf-8")
        for args in [(), (self.dest, "--check-only"), ("--check-only",)]:
            result = self.cli(*args)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(self.dest.exists())
        self.assertIn("expected:", result.stderr)

    def test_manifest_preserves_frame_order_across_review_and_repeats(self):
        # A review copy appears before the first training copy of frame 1.
        self.rows.insert(0, ["review", "audit", "a", "train1.pgm", "1", "0", "0", "0"])
        self.rows.insert(3, ["train", "train-run", "2", "train0.pgm", "0", "0", "0", "1"])
        self.rows.insert(4, ["train", "train-run", "3", "bad.pgm", "0", "0", "0", "0"])
        self.rows.append(["review", "audit", "b", "bad.pgm", "1", "0", "0", "0"])
        (self.src.parent / "bad.pgm").write_bytes(b"conflicting sample")
        result = self.run_build()
        self.assertEqual(result["same_split_repeats"], 1)
        self.assertEqual(result["quarantined_frames"], 2)
        with self.dest.open(encoding="utf-8", newline="") as f:
            actual = [(r["split"], r["frame_id"]) for r in csv.DictReader(f)]
        self.assertEqual(actual, [
            ("train", "0"), ("train", "1"), ("train", "2"),
            ("val", "0"), ("val", "1"), ("test", "0"), ("test", "1"),
        ])

    def test_unclosed_final_quote_cannot_pass_as_a_valid_annotation(self):
        with self.src.open("w", newline="") as f:
            csv.writer(f).writerows([FIELDS, *self.rows[:-1]])
            f.write(",".join(self.rows[-1][:-1]) + ',"0')
        result = self.cli(self.dest)
        self.assertEqual(result.returncode, 2)
        self.assertIn("line 7", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_relative_manifest_survives_moving_the_dataset(self):
        root = self.src.parent
        images = root / "frames, reviewed"
        images.mkdir()
        for row in self.rows:
            image = images / row[3]
            (root / row[3]).rename(image)
            row[3] = str(image.relative_to(root))
        summary = self.run_build()
        with self.dest.open(encoding="utf-8", newline="") as f:
            self.assertTrue(all(Path(r["image"]).is_absolute() for r in csv.DictReader(f)))
        folder = root / "manifests"
        folder.mkdir()
        portable = folder / "split.csv"
        result = self.cli(portable, "--relative-paths")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), summary)
        with portable.open(encoding="utf-8", newline="") as f:
            paths = [r["image"] for r in csv.DictReader(f)]
        self.assertEqual(paths, ["../" + Path(r[3]).as_posix() for r in self.rows])
        before = portable.read_bytes()
        self.assertNotEqual(self.cli(portable, "--relative-paths").returncode, 0)
        self.assertEqual(portable.read_bytes(), before)
        with tempfile.TemporaryDirectory() as other:
            moved = Path(other) / "dataset"
            shutil.copytree(root, moved)
            images.rename(root / "originals")
            self.assertEqual(build(moved / "manifests" / "split.csv"), summary)

    def test_relative_paths_require_an_output_location(self):
        with self.assertRaisesRegex(ValueError, "destination"):
            build(self.src, relative_paths=True)
        result = self.cli("--check-only", "--relative-paths")
        self.assertEqual(result.returncode, 2)
        self.assertIn("destination", result.stderr)
        self.assertFalse(self.dest.exists())

    def test_overlap(self):
        (self.src.parent / "val0.pgm").write_bytes((self.src.parent / "train0.pgm").read_bytes())
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            self.run_build()
        self.assertFalse(self.dest.exists())

    def test_duplicate_frame_with_padding(self):
        self.rows[1][2] = " 0 "
        with self.assertRaisesRegex(ValueError, "duplicate frame ID.*line 3.*line 2"):
            self.run_build()
        self.assertFalse(self.dest.exists())

    def test_overlap_identifies_both_splits_after_blank_lines(self):
        self.rows.append(["val", "extra", "2", "train0.pgm", "0", "0", "0", "1"])
        with self.src.open("w", newline="") as f:
            csv.writer(f).writerows([FIELDS, [], *self.rows])
        result = self.cli("--check-only")
        self.assertEqual(result.returncode, 2)
        self.assertIn("train line 3", result.stderr)
        self.assertIn("val line 9", result.stderr)
        self.assertNotIn("train0.pgm", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_coordinate_error_points_to_column_and_physical_line(self):
        self.rows[0][2] = "frame\nzero"
        for value in ("unknown", "NaN", "inf"):
            self.rows[2][6] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "invalid y.*line 5"):
                self.run_build()
            self.assertFalse(self.dest.exists())

    def test_source(self):
        self.rows[2][1] = "train-run"
        with self.assertRaisesRegex(ValueError, "source spans.*val line 4.*train line 2"):
            self.run_build()

    def test_quarantine(self):
        self.rows.append(["review", "copy", "0", "train0.pgm", "1", "0", "0", "0"])
        with self.assertRaisesRegex(ValueError, "both classes"):
            self.run_build()
        self.rows.append(["train", "extra", "0", "extra.pgm", "0", "0", "0", "1"])
        (self.src.parent / "extra.pgm").write_bytes(b"P5\n1 1\n255\nZ")
        self.assertEqual(len(self.run_build()["quarantined_sha256"]), 1)
        with self.dest.open(encoding="utf-8") as f:
            self.assertNotIn("train0.pgm", f.read())

    def test_explain_quarantine_even_when_a_class_is_lost(self):
        self.rows.append(["review", "private-run", "9", "train0.pgm", "1", "0", "0", "0"])
        with self.src.open("w", newline="") as f:
            csv.writer(f).writerows([FIELDS, [], *self.rows])
        result = self.cli(self.dest, "--explain-quarantine")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertFalse(self.dest.exists())
        self.assertIn("train requires both classes", result.stderr)
        self.assertIn("train line 3 label 0", result.stderr)
        self.assertIn("review line 9 label 1", result.stderr)
        self.assertNotIn("private-run", result.stderr)
        self.assertNotIn("train0.pgm", result.stderr)

    def test_explanation_does_not_change_json_or_create_files(self):
        self.rows.extend([
            ["review", "audit", "1", "copy.pgm", "0", "0", "0", "0"],
            ["review", "audit", "2", "copy.pgm", "1", "0", "0", "0"],
        ])
        (self.src.parent / "copy.pgm").write_bytes(b"contradiction")
        with self.src.open("w", newline="") as f:
            csv.writer(f).writerows([FIELDS, *self.rows])
        before = set(self.src.parent.iterdir())
        plain = self.cli("--check-only")
        detailed = self.cli("--check-only", "--explain-quarantine")
        self.assertEqual(detailed.returncode, 0, detailed.stderr)
        self.assertEqual(plain.stdout, detailed.stdout)
        self.assertEqual(plain.stderr, "")
        self.assertEqual(before, set(self.src.parent.iterdir()))
        digest, = json.loads(plain.stdout)["quarantined_sha256"]
        self.assertIn(digest, detailed.stderr)
        self.assertIn("review line 8 label 0", detailed.stderr)
        self.assertIn("review line 9 label 1", detailed.stderr)
        self.assertNotIn("train line", detailed.stderr)

    def test_hard_negative(self):
        self.rows[0][-1] = "0"
        with self.assertRaisesRegex(ValueError, "hard negative"):
            self.run_build()
