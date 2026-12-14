# TC4D7 Marker v3 | Source split guard

A pre-training check for binary marker detection. Derived from the Marker v3
true-source CI split script: the file hashing, class counts and cross-split
checks are retained. A portable CSV replaces fixed capture IDs and the
project-specific audit loader. No training, model conversion or board runtime.

## Run (Python 3.10+, standard library only)

    python -B -m unittest -v
    python marker_split.py reviewed.csv manifest.csv

Tests create tiny synthetic images in a temporary directory. For real use,
prepare a UTF-8 CSV with this exact header and one row per reviewed frame:

    split,session_id,frame_id,image,label,x,y,hard_negative
    train,runA,001,frames/a.pgm,0,0,0,1
    train,runA,002,frames/b.pgm,1,15,10,0

These two rows illustrate the format, not a complete dataset. Assign each
independent capture to train, val or test before running. Use its original
source ID even after copying or renaming frames. Each split needs both labels
(1 marker, 0 background); training needs a reviewed hard negative (last field
1, otherwise 0). Frame IDs must be unique per source. Coordinates pass through
as finite numbers; use your trainer's convention. Image paths resolve relative
to the CSV. Use only trusted local inputs.

Assign a separate derived batch to review to check labels without training on
it. All byte-identical files with contradictory binary labels are excluded,
and their SHA-256 digests appear in stdout JSON on success. Remaining exact
matches across splits fail the run. Same-split duplicates remain. The tool
does not infer provenance, decode images, detect near duplicates, check
coordinate disagreements or prove independence. Inspect source IDs manually.

The output CSV uses the same fields and absolute image paths. Keep it private.
Existing outputs are never overwritten. Use a new path after each review.

## Scope

No vendor code, data, weights or bundled dependencies. For unrelated downstream
deployment tooling see [Infineon AURIX resources](https://github.com/Infineon/deepcraft-model-zoo-for-aurix).
No vendor utility is required here. This standalone tool is distributed under the [MIT License](LICENSE).
It is an independent project, not a vendor or university release.
