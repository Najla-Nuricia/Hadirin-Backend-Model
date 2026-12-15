# QA tests

The API prototype is intentionally backed by dummy data. for now...

## Face verification evaluation

Run `.venv/bin/python -m scripts.evaluate_face_verification` from the repository root.
The runner reads `foto/<NIM>/` and `foto/unknown/` automatically, compares probes against
the active Supabase `foto_wajah` embeddings using the configured production threshold,
strategy, and MobileFaceNet pipeline, and only performs database reads. It does not enroll
faces, modify configuration, or write attendance data.

The expected local dataset has one or more NIM folders with 10 photos each, and one or more
folders named `unknown` or `Unknown <label>`. Unknown photos from all such folders are
combined and assigned round-robin to the sorted NIM folders, keeping impostor probes
balanced across targets. Unsupported photos and detection failures are logged as rejections;
missing registration or invalid embeddings are reported without creating enrollment data.
The folder `foto/123/` is treated as respondent label `123` but verified against target NIM
`1234`, which must exist in Supabase and have valid active embeddings.

Reports are written to the gitignored `qa/reports/face_verification/` directory:
`trials.csv`, `results.json`, `report.md`, and PNG graphs for the confusion matrix,
FAR/FRR step threshold sweep, processing time, and similarity distribution. The FAR/FRR
graph marks the production threshold and EER threshold. Similarity histograms share bins
and show both thresholds. Graphs use Matplotlib at 10x6 inches and 300 DPI. EER is left
unavailable when either class has no valid similarity scores; excluded scores and reasons
are listed in the JSON report.