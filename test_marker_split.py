import csv
import tempfile
import unittest
from pathlib import Path

from marker_split import FIELDS, build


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

    def test_overlap(self):
        (self.src.parent / "val0.pgm").write_bytes((self.src.parent / "train0.pgm").read_bytes())
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            self.run_build()
        self.assertFalse(self.dest.exists())

    def test_duplicate_frame_with_padding(self):
        self.rows[1][2] = " 0 "
        with self.assertRaisesRegex(ValueError, "duplicate frame ID"):
            self.run_build()
        self.assertFalse(self.dest.exists())

    def test_source(self):
        self.rows[2][1] = "train-run"
        with self.assertRaisesRegex(ValueError, "source spans"):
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

    def test_hard_negative(self):
        self.rows[0][-1] = "0"
        with self.assertRaisesRegex(ValueError, "hard negative"):
            self.run_build()
