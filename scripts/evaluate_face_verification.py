"""Evaluate production face verification against the local foto/<NIM>/ and foto/unknown folders.

Run with: .venv/bin/python -m scripts.evaluate_face_verification
The evaluator reads Supabase only; it never enrolls, updates, or deletes data.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 14,
        "axes.labelsize": 11,
        "legend.fontsize": 9,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
    }
)

from app.core.config import get_settings
from app.db.repositories.foto_wajah_repository import FotoWajahRepository
from app.db.repositories.mahasiswa_repository import MahasiswaRepository
from app.db.session import get_supabase_client
from app.services.face_recognition.face_service import (
    ALLOWED_IMAGE_EXTENSIONS,
    MAX_IMAGE_BYTES,
)
from ml.inference.face_embedder import (
    FaceDetectionError,
    FaceRecognitionEngine,
    get_face_engine,
)

ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = ROOT / "foto"
REPORT_DIR = ROOT / "qa" / "reports" / "face_verification"
FOLDER_NIM_OVERRIDES = {"123": "1234"}
EXPECTED_PHOTOS_PER_FOLDER = 10
EMBEDDING_DIMENSION = 512
TRIAL_FIELDS = (
    "identity",
    "target_nim",
    "attempt",
    "file",
    "registration_status",
    "registered",
    "active_embedding_count",
    "similarity",
    "threshold",
    "expected_result",
    "actual_result",
    "detection",
    "processing_ms",
    "inference_ms",
    "db_access_ms",
    "total_ms",
    "error",
)


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percent / 100
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def timing_summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {
            "count": 0,
            "mean_ms": None,
            "min_ms": None,
            "max_ms": None,
            "median_ms": None,
            "p95_ms": None,
        }
    return {
        "count": len(values),
        "mean_ms": round(statistics.fmean(values), 3),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
        "median_ms": round(statistics.median(values), 3),
        "p95_ms": round(percentile(values, 95) or 0, 3),
    }


def calculate_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    genuine = [row for row in rows if row["expected_result"] == "accept"]
    impostor = [row for row in rows if row["expected_result"] == "reject"]
    tp = sum(row["actual_result"] == "accept" for row in genuine)
    fp = sum(row["actual_result"] == "accept" for row in impostor)
    fn = len(genuine) - tp
    tn = len(impostor) - fp
    total = len(rows)
    return {
        "attempts": total,
        "genuine_attempts": len(genuine),
        "impostor_attempts": len(impostor),
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "far": fp / len(impostor) if impostor else None,
        "frr": fn / len(genuine) if genuine else None,
        "accuracy": (tp + tn) / total if total else None,
        "tar": tp / len(genuine) if genuine else None,
        "trr": tn / len(impostor) if impostor else None,
    }


def eer_sweep(rows: list[dict[str, Any]]) -> dict[str, Any]:
    valid_genuine = [
        row["similarity"]
        for row in rows
        if row["expected_result"] == "accept" and row["similarity"] is not None
    ]
    valid_impostor = [
        row["similarity"]
        for row in rows
        if row["expected_result"] == "reject" and row["similarity"] is not None
    ]
    genuine_count = sum(row["expected_result"] == "accept" for row in rows)
    impostor_count = sum(row["expected_result"] == "reject" for row in rows)
    excluded_genuine = genuine_count - len(valid_genuine)
    excluded_impostor = impostor_count - len(valid_impostor)
    valid_scores = valid_genuine + valid_impostor
    score_range = (
        {"min": min(valid_scores), "max": max(valid_scores)}
        if valid_scores
        else {"min": None, "max": None}
    )
    if not valid_genuine and not valid_impostor:
        return {
            "eer": None,
            "threshold": None,
            "far": None,
            "frr": None,
            "valid_genuine_scores": len(valid_genuine),
            "valid_impostor_scores": len(valid_impostor),
            "excluded_genuine_scores": excluded_genuine,
            "excluded_impostor_scores": excluded_impostor,
            "score_range": score_range,
            "threshold_sweep": [],
            "reason": "EER memerlukan setidaknya satu skor valid genuine dan impostor.",
        }

    candidates = sorted(
        {-1.0, 1.0, math.nextafter(max(valid_scores), math.inf)}
        | set(valid_genuine)
        | set(valid_impostor)
    )
    sweep = []
    for threshold in candidates:
        far = (
            sum(score >= threshold for score in valid_impostor) / len(valid_impostor)
            if valid_impostor
            else None
        )
        frr = (
            sum(score < threshold for score in valid_genuine) / len(valid_genuine)
            if valid_genuine
            else None
        )
        sweep.append({"threshold": threshold, "far": far, "frr": frr})
    if not valid_genuine or not valid_impostor:
        return {
            "eer": None,
            "threshold": None,
            "far": None,
            "frr": None,
            "valid_genuine_scores": len(valid_genuine),
            "valid_impostor_scores": len(valid_impostor),
            "excluded_genuine_scores": excluded_genuine,
            "excluded_impostor_scores": excluded_impostor,
            "score_range": score_range,
            "threshold_sweep": sweep,
            "reason": "EER memerlukan setidaknya satu skor valid genuine dan impostor.",
        }
    best = min(sweep, key=lambda row: (abs(row["far"] - row["frr"]), row["far"] + row["frr"], -row["threshold"]))
    return {
        "eer": (best["far"] + best["frr"]) / 2,
        "threshold": best["threshold"],
        "far": best["far"],
        "frr": best["frr"],
        "valid_genuine_scores": len(valid_genuine),
        "valid_impostor_scores": len(valid_impostor),
        "excluded_genuine_scores": excluded_genuine,
        "excluded_impostor_scores": excluded_impostor,
        "score_range": score_range,
        "threshold_sweep": sweep,
        "reason": None,
    }


def validate_folders(dataset_dir: Path) -> tuple[list[Path], list[Path]]:
    if not dataset_dir.is_dir():
        raise FileNotFoundError(f"Folder dataset tidak ditemukan: {dataset_dir}")
    folders = sorted(path for path in dataset_dir.iterdir() if path.is_dir())
    identities = [path for path in folders if not path.name.lower().startswith("unknown")]
    unknown = [path for path in folders if path.name.lower().startswith("unknown")]
    if not identities or not unknown:
        raise ValueError("Dataset harus berisi folder NIM dan setidaknya satu folder unknown.")
    for folder in identities:
        files = sorted(path for path in folder.iterdir() if path.is_file())
        if len(files) != EXPECTED_PHOTOS_PER_FOLDER:
            raise ValueError(
                f"Folder {folder.name} harus berisi tepat {EXPECTED_PHOTOS_PER_FOLDER} foto; "
                f"ditemukan {len(files)}."
            )
    if not any(path.is_file() for folder in unknown for path in folder.iterdir()):
        raise ValueError("Folder unknown harus berisi setidaknya satu foto.")
    target_nims = [FOLDER_NIM_OVERRIDES.get(folder.name, folder.name) for folder in identities]
    if len(set(target_nims)) != len(target_nims):
        raise ValueError("Pemetaan folder ke NIM target menghasilkan NIM duplikat.")
    return identities, unknown


def target_nim_for(folder: Path) -> str:
    return FOLDER_NIM_OVERRIDES.get(folder.name, folder.name)


def load_reference(
    nim: str,
    mahasiswa_repo: MahasiswaRepository,
    foto_repo: FotoWajahRepository,
) -> tuple[dict[str, Any], list[list[float]]]:
    db_started = time.perf_counter()
    student = mahasiswa_repo.get_by_nim(nim)
    rows = foto_repo.list_by_nim(nim, active_only=True) if student else []
    db_access_ms = (time.perf_counter() - db_started) * 1000

    if not student:
        return {
            "nim": nim,
            "registration_status": "invalid_nim",
            "registered": False,
            "active_embedding_count": 0,
            "db_access_ms": round(db_access_ms, 3),
        }, []
    if not rows:
        return {
            "nim": nim,
            "registration_status": "not_registered",
            "registered": False,
            "active_embedding_count": 0,
            "db_access_ms": round(db_access_ms, 3),
        }, []

    embeddings = [row.get("embedding") for row in rows]
    valid = all(
        isinstance(embedding, list)
        and len(embedding) == EMBEDDING_DIMENSION
        and all(math.isfinite(value) for value in embedding)
        and math.sqrt(sum(value * value for value in embedding)) > 0
        for embedding in embeddings
    )
    if not valid:
        return {
            "nim": nim,
            "registration_status": "invalid_embedding",
            "registered": False,
            "active_embedding_count": len(rows),
            "db_access_ms": round(db_access_ms, 3),
        }, []
    return {
        "nim": nim,
        "registration_status": "registered",
        "registered": True,
        "active_embedding_count": len(embeddings),
        "db_access_ms": round(db_access_ms, 3),
    }, embeddings


def assign_unknown_targets(
    unknown_files: list[Path], identity_folders: list[Path]
) -> dict[Path, Path]:
    if not identity_folders:
        raise ValueError("Setidaknya satu folder identitas diperlukan untuk alokasi unknown.")
    return {
        image: identity_folders[index % len(identity_folders)]
        for index, image in enumerate(unknown_files)
    }


def run_trial(
    identity: str,
    target_nim: str,
    attempt: int,
    image_path: Path,
    expected_result: str,
    settings: Any,
    engine: FaceRecognitionEngine,
    mahasiswa_repo: MahasiswaRepository,
    foto_repo: FotoWajahRepository,
) -> dict[str, Any]:
    total_started = time.perf_counter()
    reference_status, references = load_reference(target_nim, mahasiswa_repo, foto_repo)
    db_access_ms = reference_status["db_access_ms"]
    row: dict[str, Any] = {
        "identity": identity,
        "target_nim": target_nim,
        "attempt": attempt,
        "file": image_path.relative_to(ROOT).as_posix(),
        "registration_status": reference_status["registration_status"],
        "registered": reference_status["registered"],
        "active_embedding_count": reference_status["active_embedding_count"],
        "similarity": None,
        "threshold": settings.face_similarity_threshold,
        "expected_result": expected_result,
        "actual_result": "reject",
        "detection": "not_attempted",
        "processing_ms": None,
        "inference_ms": None,
        "db_access_ms": db_access_ms,
        "total_ms": None,
        "error": None,
    }
    if reference_status["registration_status"] != "registered":
        row["error"] = reference_status["registration_status"]
        row["total_ms"] = round((time.perf_counter() - total_started) * 1000, 3)
        return row

    processing_started = time.perf_counter()
    try:
        if image_path.suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
            raise ValueError(
                f"Format {image_path.suffix or '(tanpa ekstensi)'} tidak didukung pipeline produksi."
            )
        image_bytes = image_path.read_bytes()
        if not image_bytes:
            raise ValueError("File gambar kosong.")
        if len(image_bytes) > MAX_IMAGE_BYTES:
            raise ValueError("Ukuran gambar melebihi batas produksi 8 MB.")
        inference_started = time.perf_counter()
        try:
            result = engine.verify_from_bytes(
                image_bytes=image_bytes,
                reference_embeddings=references,
                threshold=settings.face_similarity_threshold,
                strategy=settings.face_match_strategy,
            )
        finally:
            row["inference_ms"] = round((time.perf_counter() - inference_started) * 1000, 3)
        row["similarity"] = result.similarity
        row["actual_result"] = "accept" if result.matched else "reject"
        row["detection"] = "detected"
    except FaceDetectionError as exc:
        row["detection"] = "not_detected"
        row["error"] = str(exc)
    except ValueError as exc:
        row["error"] = str(exc)
    row["processing_ms"] = round((time.perf_counter() - processing_started) * 1000, 3)
    row["total_ms"] = round((time.perf_counter() - total_started) * 1000, 3)
    return row


def group_metrics(rows: list[dict[str, Any]], field: str) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row[field])].append(row)
    return {
        key: {
            "metrics": calculate_metrics(group_rows),
            "eer": eer_sweep(group_rows),
            "attempts": len(group_rows),
        }
        for key, group_rows in sorted(grouped.items())
    }


def build_limitations(
    rows: list[dict[str, Any]],
    eer: dict[str, Any],
    registrations: dict[str, dict[str, Any]],
) -> list[str]:
    limitations = [
        f"Sampel hanya {len(registrations)} identitas dan {EXPECTED_PHOTOS_PER_FOLDER} foto per folder; "
        "hasil tidak mewakili populasi atau kondisi lapangan."
    ]
    unsupported_rows = [
        row
        for row in rows
        if row["error"] is not None and "tidak didukung pipeline produksi" in row["error"]
    ]
    if unsupported_rows:
        formats = sorted({Path(row["file"]).suffix.upper() or "(tanpa ekstensi)" for row in unsupported_rows})
        limitations.append(
            f"{len(unsupported_rows)} foto ditolak sebelum matching karena format "
            f"{', '.join(formats)} tidak didukung; tidak menghasilkan similarity."
        )
    detection_failures = [
        row for row in rows if row["detection"] == "not_detected"
    ]
    if detection_failures:
        limitations.append(
            f"{len(detection_failures)} foto gagal deteksi wajah; penolakan tetap dihitung "
            "dalam metrik operasional, tetapi skornya dikecualikan dari threshold sweep/EER."
        )
    unregistered_nims = [
        nim for nim, info in registrations.items() if not info["registered"]
    ]
    if unregistered_nims:
        limitations.append(
            "NIM tanpa registrasi/embedding aktif: "
            + ", ".join(sorted(unregistered_nims))
            + "; probe genuine untuk target tersebut ditolak sebelum matching."
        )
    if eer["eer"] is None:
        limitations.append(
            "EER tidak dapat dihitung karena tidak tersedia skor valid dari kedua kelas; "
            "lihat threshold sweep untuk kelas yang skornya tersedia."
        )
    else:
        limitations.append(
            f"EER dihitung dari {eer['valid_genuine_scores']} skor genuine dan "
            f"{eer['valid_impostor_scores']} skor impostor valid; jumlah sampel kecil "
            "membatasi generalisasi."
        )
    return limitations


def new_academic_plot(title: str) -> tuple[Any, Any]:
    figure, axis = plt.subplots(figsize=(10, 6), dpi=300, layout="constrained")
    axis.set_title(title, pad=12)
    axis.grid(True, linestyle="--", linewidth=0.5, alpha=0.35)
    return figure, axis


def save_academic_plot(figure: Any, path: Path) -> None:
    figure.savefig(path, dpi=300, facecolor="white")
    plt.close(figure)


def draw_confusion_matrix(path: Path, metrics: dict[str, Any]) -> None:
    figure, axis = new_academic_plot("Face Verification Confusion Matrix")
    values = np.array([[metrics["tn"], metrics["fp"]], [metrics["fn"], metrics["tp"]]])
    maximum = max(1, int(values.max()))
    heatmap = axis.imshow(values, cmap="Blues", vmin=0, vmax=maximum, interpolation="nearest")
    axis.set_xticks((0, 1), labels=("Negative", "Positive"))
    axis.set_yticks((0, 1), labels=("Negative", "Positive"))
    axis.set_xlabel("Predicted class")
    axis.set_ylabel("Actual class")
    axis.grid(False, which="major")
    axis.set_xticks(np.arange(-0.5, 2, 1), minor=True)
    axis.set_yticks(np.arange(-0.5, 2, 1), minor=True)
    axis.grid(which="minor", color="white", linewidth=1.5)
    axis.tick_params(which="minor", bottom=False, left=False)
    for row in range(2):
        for column in range(2):
            value = int(values[row, column])
            color = "white" if value > maximum * 0.55 else "#111827"
            axis.text(column, row, f"{value:d}", ha="center", va="center", color=color, fontsize=12)
    colorbar = figure.colorbar(heatmap, ax=axis, shrink=0.86)
    colorbar.set_label("Count")
    save_academic_plot(figure, path)


def draw_far_frr(
    path: Path,
    eer: dict[str, Any],
    production_threshold: float,
) -> None:
    figure, axis = new_academic_plot("FAR and FRR by Decision Threshold")
    sweep = eer["threshold_sweep"]
    score_range = eer["score_range"]
    if sweep:
        thresholds = np.array([point["threshold"] for point in sweep], dtype=float)
        for key, label, color in (
            ("far", "False Accept Rate (FAR)", "#c0392b"),
            ("frr", "False Reject Rate (FRR)", "#2166ac"),
        ):
            rates = np.array(
                [np.nan if point[key] is None else point[key] * 100 for point in sweep],
                dtype=float,
            )
            if not np.all(np.isnan(rates)):
                axis.step(thresholds, rates, where="post", label=label, color=color, linewidth=1.8)

        score_min = score_range["min"]
        score_max = score_range["max"]
        score_padding = max(0.02, (score_max - score_min) * 0.05)
        relevant = [score_min, score_max, production_threshold]
        if eer["threshold"] is not None:
            relevant.append(eer["threshold"])
        axis.set_xlim(
            max(-1.0, min(relevant) - score_padding),
            min(1.0, max(relevant) + score_padding),
        )
        if eer["threshold"] is not None:
            axis.axvline(
                eer["threshold"],
                color="#111827",
                linestyle=":",
                linewidth=1.5,
                label=f"EER = {eer['eer'] * 100:.2f}% (threshold {eer['threshold']:.3f})",
            )
            axis.scatter(
                [eer["threshold"]],
                [eer["eer"] * 100],
                color="#111827",
                s=28,
                zorder=5,
            )
        elif eer["valid_impostor_scores"] == 0:
            axis.text(
                0.02,
                0.96,
                "EER unavailable: no valid impostor scores",
                transform=axis.transAxes,
                ha="left",
                va="top",
                color="#991b1b",
            )
    else:
        axis.text(
            0.5,
            0.5,
            eer["reason"],
            transform=axis.transAxes,
            ha="center",
            va="center",
        )
    axis.axvline(
        production_threshold,
        color="#238b45",
        linestyle="--",
        linewidth=1.5,
        label=f"Production threshold = {production_threshold:.2f}",
    )
    axis.set_xlabel("Cosine similarity decision threshold")
    axis.set_ylabel("Error rate (%)")
    axis.set_ylim(0, 100)
    axis.set_yticks(np.arange(0, 101, 20))
    axis.grid(True, axis="both", linestyle="--", linewidth=0.5, alpha=0.35)
    axis.legend(frameon=False, loc="best")
    save_academic_plot(figure, path)


def draw_processing(path: Path, per_respondent: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    names = sorted(per_respondent)
    summaries = {
        name: timing_summary(
            [
                row["processing_ms"]
                for row in rows
                if row["identity"] == name and row["processing_ms"] is not None
            ]
        )
        for name in names
    }
    positions = np.arange(len(names))
    bar_width = 0.24
    figure, axis = new_academic_plot("Face Verification Processing Time by Respondent")
    for index, (key, label, color) in enumerate(
        (
            ("mean_ms", "Mean", "#2166ac"),
            ("median_ms", "Median", "#4d9221"),
            ("p95_ms", "P95", "#c51b7d"),
        )
    ):
        values = [summaries[name][key] or 0 for name in names]
        axis.bar(
            positions + (index - 1) * bar_width,
            values,
            width=bar_width,
            label=label,
            color=color,
        )
    axis.set_xticks(positions, labels=names, rotation=20, ha="right")
    axis.set_xlabel("Respondent")
    axis.set_ylabel("Processing time (ms)")
    axis.grid(True, axis="y", linestyle="--", linewidth=0.5, alpha=0.35)
    axis.set_axisbelow(True)
    axis.legend(frameon=False)
    save_academic_plot(figure, path)


def draw_similarity_distribution(
    path: Path,
    rows: list[dict[str, Any]],
    production_threshold: float,
    eer: dict[str, Any],
) -> None:
    scores = {
        "genuine": [
            row["similarity"]
            for row in rows
            if row["expected_result"] == "accept" and row["similarity"] is not None
        ],
        "impostor": [
            row["similarity"]
            for row in rows
            if row["expected_result"] == "reject" and row["similarity"] is not None
        ],
    }
    figure, axis = new_academic_plot("Genuine and Impostor Similarity Distribution")
    bin_edges = np.linspace(-1.0, 1.0, 21)
    if scores["genuine"] or scores["impostor"]:
        axis.hist(
            scores["genuine"],
            bins=bin_edges,
            alpha=0.55,
            color="#2166ac",
            edgecolor="white",
            linewidth=0.6,
            label=f"Genuine (n={len(scores['genuine'])})",
        )
        axis.hist(
            scores["impostor"],
            bins=bin_edges,
            alpha=0.55,
            color="#c0392b",
            edgecolor="white",
            linewidth=0.6,
            label=f"Impostor (n={len(scores['impostor'])})",
        )
        axis.axvline(
            production_threshold,
            color="#238b45",
            linestyle="--",
            linewidth=1.5,
            label=f"Production threshold = {production_threshold:.2f}",
        )
        if eer["threshold"] is not None:
            axis.axvline(
                eer["threshold"],
                color="#111827",
                linestyle=":",
                linewidth=1.5,
                label=f"EER = {eer['eer'] * 100:.2f}% (threshold {eer['threshold']:.3f})",
            )
        else:
            axis.text(
                0.02,
                0.96,
                "EER unavailable",
                transform=axis.transAxes,
                ha="left",
                va="top",
                color="#991b1b",
            )
    else:
        axis.text(0.5, 0.5, "No valid similarity scores", transform=axis.transAxes, ha="center", va="center")
    axis.set_xlim(-1, 1)
    axis.set_xticks(np.linspace(-1, 1, 9))
    axis.set_xlabel("Cosine similarity")
    axis.set_ylabel("Frequency")
    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
    axis.grid(True, axis="y", linestyle="--", linewidth=0.5, alpha=0.35)
    axis.set_axisbelow(True)
    axis.legend(frameon=False, loc="best")
    save_academic_plot(figure, path)


def render_markdown(report: dict[str, Any]) -> str:
    overall = report["overall"]
    processing = report["timing"]["processing"]
    lines = [
        "# Evaluasi Face Verification Hadir.in",
        "",
        f"- Waktu evaluasi: {report['generated_at']}",
        f"- Strategi produksi: `{report['production']['strategy']}`; threshold: `{report['production']['threshold']}`",
        f"- Foto: {report['dataset']['photo_count']} total; {report['dataset']['folder_count']} folder",
        f"- Inisialisasi engine: {report['timing']['engine_initialization_ms']:.3f} ms",
        f"- Inisialisasi Supabase client: {report['timing']['supabase_client_initialization_ms']:.3f} ms",
        f"- Akses DB total: {report['timing']['db_access']['total_ms']:.3f} ms "
        f"({report['timing']['db_access']['queries']} query)",
        "",
        "## Hasil keseluruhan",
        "",
        "| Percobaan | TP | FN | FP | TN | FAR | FRR | Accuracy | TAR | TRR |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        (
            f"| {overall['attempts']} | {overall['tp']} | {overall['fn']} | {overall['fp']} | {overall['tn']} "
            f"| {format_metric(overall['far'])} | {format_metric(overall['frr'])} "
            f"| {format_metric(overall['accuracy'])} | {format_metric(overall['tar'])} "
            f"| {format_metric(overall['trr'])} |"
        ),
        "",
        "### EER dan validitas skor",
        "",
    ]
    eer = report["eer"]
    if eer["eer"] is None:
        lines.append(f"- EER tidak dapat dihitung: {eer['reason']}")
    else:
        lines.append(
            f"- EER {format_metric(eer['eer'])} pada threshold {eer['threshold']:.6f}; "
            f"FAR {format_metric(eer['far'])}, FRR {format_metric(eer['frr'])}."
        )
    lines += [
        f"- Skor valid genuine/impostor: {eer['valid_genuine_scores']}/{eer['valid_impostor_scores']}.",
        f"- Skor dikecualikan: {eer['excluded_genuine_scores']} genuine dan "
        f"{eer['excluded_impostor_scores']} impostor.",
    ]
    if eer["eer"] is None and eer["threshold_sweep"]:
        lines.append(
            f"- Sweep FRR tersedia untuk {len(eer['threshold_sweep'])} threshold; "
            "FAR tidak tersedia tanpa skor impostor valid."
        )
    lines += [
        "",
        "- Kurva FAR/FRR memakai step plot; grafik menandai threshold produksi dan threshold EER.",
        "- Seluruh grafik dibuat dengan Matplotlib pada ukuran 10x6 inci, 300 DPI; histogram similarity memakai bin yang sama untuk kedua kelas.",
        "",
        "### Per responden (identitas foto)",
        "",
        "| Responden | Percobaan | TP | FN | FP | TN | FAR | FRR | Accuracy | TAR | TRR |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, result in report["per_respondent"].items():
        metrics = result["metrics"]
        lines.append(
            f"| {name} | {metrics['attempts']} | {metrics['tp']} | {metrics['fn']} | {metrics['fp']} "
            f"| {metrics['tn']} | {format_metric(metrics['far'])} | {format_metric(metrics['frr'])} "
            f"| {format_metric(metrics['accuracy'])} | {format_metric(metrics['tar'])} "
            f"| {format_metric(metrics['trr'])} |"
        )
    lines += [
        "",
        "### Status registrasi per NIM target",
        "",
        "| NIM target | Status | Embedding aktif | Akses DB mean (ms) | Akses DB total (ms) |",
        "|---|---|---:|---:|---:|",
    ]
    for nim, info in report["registrations"].items():
        lines.append(
            f"| {nim} | {info['registration_status']} | {info['active_embedding_count']} "
            f"| {info['db_access_mean_ms']:.3f} | {info['db_access_total_ms']:.3f} |"
        )
    lines += [
        "",
        "### Waktu pemrosesan per percobaan (ms; inisialisasi dan DB dilaporkan terpisah)",
        "",
        "Mencakup validasi input dan pipeline; penolakan format yang terlalu cepat untuk inference tetap dihitung.",
        "",
        "",
        "| Jumlah | Mean | Min | Max | Median | P95 |",
        "|---:|---:|---:|---:|---:|---:|",
        (
            f"| {processing['count']} | {format_metric(processing['mean_ms'])} "
            f"| {format_metric(processing['min_ms'])} | {format_metric(processing['max_ms'])} "
            f"| {format_metric(processing['median_ms'])} | {format_metric(processing['p95_ms'])} |"
        ),
        "",
        "Waktu inference saja (foto yang mencapai `verify_from_bytes`): "
        + " | ".join(
            format_metric(report["timing"]["inference"][key])
            for key in ("mean_ms", "min_ms", "max_ms", "median_ms", "p95_ms")
        )
        + " ms (mean | min | max | median | P95).",
        "",
        "## Analisis dan keterbatasan",
        "",
    ]
    lines.extend(f"- {item}" for item in report["limitations"])
    lines += [
        "",
        "### Folder responden dan NIM target",
        "",
        "| Folder responden | NIM target verifikasi |",
        "|---|---|",
    ]
    for folder, nim in report["dataset"]["folder_to_target_nim"].items():
        lines.append(f"| {folder} | {nim} |")
    lines += [
        "",
        "Grafik: `confusion_matrix.png`, `far_frr.png`, `processing_time.png`, "
        "`similarity_distribution.png`. Rincian seluruh percobaan dan threshold sweep ada di JSON/CSV.",
    ]
    return "\n".join(lines) + "\n"


def format_metric(value: Any) -> str:
    return "N/A" if value is None else f"{value:.4f}"


def main() -> None:
    identity_folders, unknown_folders = validate_folders(DATASET_DIR)
    unknown_files = sorted(
        path
        for folder in unknown_folders
        for path in folder.iterdir()
        if path.is_file()
    )
    unknown_targets = assign_unknown_targets(unknown_files, identity_folders)
    unknown_target_allocation = {
        target_nim_for(folder): sum(target_folder == folder for target_folder in unknown_targets.values())
        for folder in identity_folders
    }

    settings_started = time.perf_counter()
    settings = get_settings()
    client = get_supabase_client(settings)
    client_initialization_ms = (time.perf_counter() - settings_started) * 1000
    mahasiswa_repo = MahasiswaRepository(client, settings)
    foto_repo = FotoWajahRepository(client, settings)

    engine_started = time.perf_counter()
    engine = get_face_engine(
        weights_dir=str(settings.ml_weights_dir),
        min_face_size=settings.mtcnn_min_face_size,
    )
    engine_initialization_ms = (time.perf_counter() - engine_started) * 1000

    started_at = time.perf_counter()
    rows: list[dict[str, Any]] = []
    db_access_total = 0.0
    db_query_count = 0
    registrations: dict[str, dict[str, Any]] = {}
    attempt_counts: dict[str, int] = defaultdict(int)

    trials = [
        (folder.name, target_nim_for(folder), path, "accept")
        for folder in identity_folders
        for path in sorted(folder.iterdir())
        if path.is_file()
    ]
    trials.extend(
        ("unknown", target_nim_for(unknown_targets[path]), path, "reject")
        for path in unknown_files
    )
    for identity, target_nim, image_path, expected_result in trials:
        attempt_counts[f"{identity}:{target_nim}"] += 1
        row = run_trial(
            identity=identity,
            target_nim=target_nim,
            attempt=attempt_counts[f"{identity}:{target_nim}"],
            image_path=image_path,
            expected_result=expected_result,
            settings=settings,
            engine=engine,
            mahasiswa_repo=mahasiswa_repo,
            foto_repo=foto_repo,
        )
        rows.append(row)
        db_access_total += row["db_access_ms"]
        db_query_count += 2 if row["registration_status"] != "invalid_nim" else 1
        registration = registrations.setdefault(
            target_nim,
            {
                "registration_status": row["registration_status"],
                "registered": row["registered"],
                "active_embedding_count": row["active_embedding_count"],
                "db_access_total_ms": 0.0,
                "db_access_queries": 0,
            },
        )
        registration["db_access_total_ms"] += row["db_access_ms"]
        registration["db_access_queries"] += 1
    for registration in registrations.values():
        registration["db_access_total_ms"] = round(registration["db_access_total_ms"], 3)
        registration["db_access_mean_ms"] = round(
            registration["db_access_total_ms"] / registration["db_access_queries"], 3
        )

    processing_values = [row["processing_ms"] for row in rows if row["processing_ms"] is not None]
    inference_values = [row["inference_ms"] for row in rows if row["inference_ms"] is not None]
    overall = calculate_metrics(rows)
    eer = eer_sweep(rows)
    per_respondent = group_metrics(rows, "identity")
    per_target = group_metrics(rows, "target_nim")
    unsupported = sum(
        row["error"] is not None and "tidak didukung pipeline produksi" in row["error"]
        for row in rows
    )
    invalid_scores = [
        {
            "identity": row["identity"],
            "target_nim": row["target_nim"],
            "file": row["file"],
            "expected_result": row["expected_result"],
            "reason": row["error"] or row["detection"],
        }
        for row in rows
        if row["similarity"] is None
    ]
    limitations = build_limitations(rows, eer, registrations)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "production": {
            "threshold": settings.face_similarity_threshold,
            "strategy": settings.face_match_strategy,
            "embedding_dimension": EMBEDDING_DIMENSION,
            "matching": "FaceRecognitionEngine.verify_from_bytes against active Supabase foto_wajah embeddings",
        },
        "dataset": {
            "root": DATASET_DIR.relative_to(ROOT).as_posix(),
            "folder_count": len(identity_folders) + len(unknown_folders),
            "photo_count": len(rows),
            "photo_count_per_identity_folder": EXPECTED_PHOTOS_PER_FOLDER,
            "unknown_folder_count": len(unknown_folders),
            "unknown_target_allocation": unknown_target_allocation,
            "folder_to_target_nim": {
                folder.name: target_nim_for(folder) for folder in identity_folders
            },
            "unsupported_format_attempts": unsupported,
        },
        "registrations": registrations,
        "overall": overall,
        "per_respondent": per_respondent,
        "per_target": per_target,
        "eer": eer,
        "invalid_scores_excluded_from_eer": invalid_scores,
        "timing": {
            "evaluation_elapsed_ms": round((time.perf_counter() - started_at) * 1000, 3),
            "supabase_client_initialization_ms": round(client_initialization_ms, 3),
            "engine_initialization_ms": round(engine_initialization_ms, 3),
            "db_access": {
                "queries": db_query_count,
                "total_ms": round(db_access_total, 3),
                "mean_ms_per_trial": round(db_access_total / len(rows), 3) if rows else None,
            },
            "processing": timing_summary(processing_values),
            "inference": timing_summary(inference_values),
            "per_respondent_processing": {
                name: timing_summary(
                    [
                        row["processing_ms"]
                        for row in rows
                        if row["identity"] == name and row["processing_ms"] is not None
                    ]
                )
                for name in sorted(per_respondent)
            },
        },
        "trials": rows,
        "limitations": limitations,
    }

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    with (REPORT_DIR / "trials.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=TRIAL_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    (REPORT_DIR / "results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    (REPORT_DIR / "report.md").write_text(render_markdown(report), encoding="utf-8")
    draw_confusion_matrix(REPORT_DIR / "confusion_matrix.png", overall)
    draw_far_frr(
        REPORT_DIR / "far_frr.png",
        eer,
        production_threshold=settings.face_similarity_threshold,
    )
    draw_processing(REPORT_DIR / "processing_time.png", per_respondent, rows)
    draw_similarity_distribution(
        REPORT_DIR / "similarity_distribution.png",
        rows,
        production_threshold=settings.face_similarity_threshold,
        eer=eer,
    )
    print(
        f"Evaluasi selesai: {len(rows)} percobaan; "
        f"TP={overall['tp']} FN={overall['fn']} FP={overall['fp']} TN={overall['tn']}; "
        f"EER={'N/A' if eer['eer'] is None else f'{eer['eer']:.4f}'}; "
        f"laporan: {REPORT_DIR.relative_to(ROOT)}"
    )


if __name__ == "__main__":
    main()
