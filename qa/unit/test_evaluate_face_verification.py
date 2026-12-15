from pathlib import Path

import pytest

from scripts.evaluate_face_verification import (
    assign_unknown_targets,
    build_limitations,
    validate_folders,
)


def test_validate_folders_accepts_multiple_unknown_groups(tmp_path: Path) -> None:
    for nim in ("111", "222"):
        folder = tmp_path / nim
        folder.mkdir()
        for index in range(10):
            (folder / f"{index}.jpg").touch()
    for name, count in (("Unknown 1", 2), ("Unknown 2", 3)):
        folder = tmp_path / name
        folder.mkdir()
        for index in range(count):
            (folder / f"{index}.jpg").touch()

    identities, unknown = validate_folders(tmp_path)

    assert [folder.name for folder in identities] == ["111", "222"]
    assert [folder.name for folder in unknown] == ["Unknown 1", "Unknown 2"]


def test_assign_unknown_targets_balances_probes_across_identities(tmp_path: Path) -> None:
    identities = [tmp_path / name for name in ("111", "222", "333")]
    unknown_files = [tmp_path / f"unknown-{index}.jpg" for index in range(8)]

    assigned = assign_unknown_targets(unknown_files, identities)

    assert [assigned[image] for image in unknown_files] == [
        identities[0],
        identities[1],
        identities[2],
        identities[0],
        identities[1],
        identities[2],
        identities[0],
        identities[1],
    ]
    assert max(map(list(assigned.values()).count, identities)) - min(
        map(list(assigned.values()).count, identities)
    ) <= 1


def test_assign_unknown_targets_requires_identity(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Setidaknya satu folder identitas"):
        assign_unknown_targets([tmp_path / "unknown.jpg"], [])


def test_limitations_reflect_current_identity_count() -> None:
    limitations = build_limitations(
        [],
        {"eer": 0.0, "valid_genuine_scores": 1, "valid_impostor_scores": 1},
        {"111": {"registered": True}, "222": {"registered": True}},
    )

    assert limitations[0].startswith("Sampel hanya 2 identitas")
