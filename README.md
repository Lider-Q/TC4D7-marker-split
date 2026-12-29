# TC4D7 Marker v3 | Source split guard

A pre-training check for binary marker detection. Derived from the Marker v3
true-source CI split script: the file hashing, class counts and cross-split
checks are retained. A portable CSV replaces fixed capture IDs and the
project-specific audit loader. No training, model conversion or board runtime.

## Why the split check changed

A capture can be copied into several folders or reviewed twice under different
names. Splitting by filename alone could put frames from one recording in both
training and evaluation, or give identical images contradictory labels.

The guard now rejects a session ID assigned to multiple splits. It also groups
files by SHA-256 before writing the manifest. If binary labels disagree, every
copy is quarantined, including matches found through review rows. If labels
agree but the same bytes remain in different train, val or test sets, the run
fails instead. Copies within one split are retained.

Extracting these checks from a capture-specific workflow makes them testable
without the original recordings or a training environment. Run
`python -B -m unittest -v test_marker_split` to reproduce the checks with
synthetic frames. They do not detect near duplicates or validate model quality.

## Run (Python 3.10+, standard library only)

Try both checks directly from the repository root. The examples contain
seven synthetic 7×7 grayscale PGM files. A complete square outline plays
the role of a marker. These fixtures illustrate the split rules only.

    python marker_split.py examples/reviewed.csv --check-only --explain-quarantine

Of nine input rows, lines 8 and 9 label the same image differently and
are quarantined together. Line 10 is a review copy with a matching label.
Six frames remain, one positive and one negative in each split.
To save those six rows with portable paths, run

    python marker_split.py examples/reviewed.csv demo-manifest.csv --relative-paths

The second example deliberately fails with exit code 2. Lines 3 and 8
use the same image in train and val under different source IDs.

    python marker_split.py examples/leak.csv --check-only

### Check your own files

    python -B -m unittest -v
    python marker_split.py reviewed.csv --check-only
    python marker_split.py reviewed.csv manifest.csv

Use `--check-only` without a destination for a read-only preflight. Both
commands apply the same validation and print the same JSON for unchanged
inputs. Input frames are partitioned into quarantined frames (including any
conflicting review copies), remaining review frames (`review_only_frames`)
and output frames. `same_split_repeats` counts retained copies beyond the
first for each digest. Subtract it from `output_frames` to get
`unique_output_images`. A validation error exits nonzero.

Tests create tiny synthetic images in a temporary directory. For real use,
prepare a UTF-8 CSV with this exact header and one row per reviewed frame:

    split,session_id,frame_id,image,label,x,y,hard_negative
    train,runA,001,frames/a.pgm,0,0,0,1
    train,runA,002,frames/b.pgm,1,15,10,0

These two rows illustrate the format, not a complete dataset. Assign each
independent capture to train, val or test before running. Use its original
source ID even after copying or renaming frames. Each split needs both labels
(1 marker, 0 background); training needs a reviewed hard negative (last field
1, otherwise 0). Session and frame IDs are trimmed before
comparison and export. Frame IDs must be unique per source. Coordinates pass through
as finite numbers; use your trainer's convention. Image paths resolve relative
to the CSV. Use only trusted local inputs.

Assign a separate derived batch to review to check labels without training on
it. All byte-identical files with contradictory binary labels are excluded,
and their SHA-256 digests appear in stdout JSON on success. Remaining exact
matches across splits fail the run. Same-split duplicates remain. The tool
does not infer provenance, decode images, detect near duplicates, check
coordinate disagreements or prove independence. Inspect source IDs manually.

To locate contradictory labels, run

    python marker_split.py reviewed.csv --check-only --explain-quarantine

For each quarantined image, standard error lists its SHA-256 digest and
the split, CSV line and label of every copy. This also works when removing
those frames leaves a split without both classes and the run fails. The
diagnostic omits image paths and session IDs. Review the conflicting lines
against the source before changing any labels. The same flag works when
writing a manifest and leaves the JSON summary on standard output unchanged.

When a source spans splits or a frame ID repeats, the error identifies
both CSV lines. For exact image matches across splits, the error includes
the total number of conflicting hashes and shows the first line in each
affected split for up to five groups. Line numbers count blank lines and
refer to the final physical line of a quoted multiline record. Correct the
source assignments or annotations and run `--check-only` again.

The output CSV keeps surviving frames in input order, including repeated
frames within a split. A matching review copy never changes that order.
An unterminated quoted field fails validation even at the end of the file.
The output uses the same fields and defaults to absolute image paths. Keep it private.
Existing outputs are never overwritten. Use a new path after each review.

## Move a manifest with its images

    python marker_split.py reviewed.csv manifests/split.csv --relative-paths

Create the `manifests` directory first. With this option, an image originally
at `frames/a.pgm` is written as `../frames/a.pgm` relative to the **output**
CSV. Paths use forward slashes. Move the images and manifest together with
their directory layout intact. From the new dataset directory, verify with
`python marker_split.py manifests/split.csv --check-only`.

The option requires a destination and does not copy any images. On Windows,
keep the output and images on the same drive. Paths refer to resolved image
files, so check links to folders outside your dataset before moving it.
Session IDs and filenames remain in the manifest.

## Scope

No vendor code, capture data, weights or bundled dependencies. For unrelated downstream
deployment tooling see [Infineon AURIX resources](https://github.com/Infineon/deepcraft-model-zoo-for-aurix).
No vendor utility is required here. This standalone tool is distributed under the [MIT License](LICENSE).
It is an independent project, not a vendor or university release.
