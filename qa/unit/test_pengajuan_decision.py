"""Unit tests for lecturer decisions on absence requests and derived attendance."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import (
    ConflictError,
    ExternalServiceError,
    ForbiddenError,
    NotFoundError,
)
from app.services import common
from app.services.dosen_service import DosenService
from app.services.pengajuan_service import PengajuanService
from app.services.presensi_service import PresensiService

JADWAL = {
    "id": "jadwal-1",
    "dosen_nip": "nip-1",
    "kelas_id": "kelas-1",
    "kelas": {"nama": "TI-3A"},
    "mata_kuliah": {"nama": "Basis Data", "kode": "TI301", "sks": 3},
    "ruangan": {"nama": "Lab 1"},
    "hari": "senin",
    "jam_mulai": "09:00",
    "jam_selesai": "10:00",
    "created_at": "2026-11-01T00:00:00+00:00",
}


def _pengajuan_row(
    *,
    status: str = "pending",
    jenis: str = "izin",
    kehadiran_status: str = "izin",
    catatan_dosen: str | None = None,
) -> dict:
    return {
        "id": "pengajuan-1",
        "kehadiran_id": "kehadiran-1",
        "jenis": jenis,
        "alasan": "Keperluan keluarga",
        "status_pengajuan": status,
        "diputus_oleh": None,
        "catatan_dosen": catatan_dosen,
        "kehadiran": {
            "id": "kehadiran-1",
            "nim": "001",
            "status": kehadiran_status,
            "tanggal": "2026-12-07",
            "sesi_presensi_id": "sesi-1",
            "sesi_presensi": {"id": "sesi-1", "jadwal_id": "jadwal-1"},
        },
    }


def _service(row: dict | None = None):
    pengajuan_repo = MagicMock()
    pengajuan_repo.get_by_id.return_value = row or _pengajuan_row()
    pengajuan_repo.update_by_id.side_effect = lambda _id, fields: {
        **(row or _pengajuan_row()),
        **fields,
    }
    jadwal_repo = MagicMock()
    jadwal_repo.get_by_id.return_value = JADWAL
    kehadiran_repo = MagicMock()
    kehadiran_repo.update_kehadiran_by_id.return_value = {"id": "kehadiran-1"}
    service = PengajuanService(
        mahasiswa_repo=MagicMock(),
        jadwal_repo=jadwal_repo,
        kehadiran_repo=kehadiran_repo,
        pengajuan_repo=pengajuan_repo,
    )
    return service, pengajuan_repo, kehadiran_repo


@pytest.mark.parametrize(
    ("jenis", "keputusan", "stored_status", "expected_attendance", "write_status"),
    [
        ("izin", "diterima", "izin", "izin", False),
        ("sakit", "diterima", "izin", "sakit", True),
        ("izin", "ditolak", "izin", "alfa", True),
        ("sakit", "ditolak", "sakit", "alfa", True),
    ],
)
def test_decision_stores_status_and_derives_attendance(
    jenis: str,
    keputusan: str,
    stored_status: str,
    expected_attendance: str,
    write_status: bool,
) -> None:
    service, pengajuan_repo, kehadiran_repo = _service(
        _pengajuan_row(jenis=jenis, kehadiran_status=stored_status)
    )

    response = service.decide_pengajuan(
        pengajuan_id="pengajuan-1",
        nip="nip-1",
        keputusan=keputusan,
        catatan="  Sudah diverifikasi  ",
    )

    assert response.status_pengajuan == keputusan
    assert response.status_kehadiran == expected_attendance
    assert response.catatan_dosen == "Sudah diverifikasi"
    assert response.diputus_oleh == "nip-1"
    pengajuan_repo.update_by_id.assert_called_once_with(
        "pengajuan-1",
        {
            "status_pengajuan": keputusan,
            "diputus_oleh": "nip-1",
            "catatan_dosen": "Sudah diverifikasi",
        },
    )
    if write_status:
        kehadiran_repo.update_kehadiran_by_id.assert_called_once_with(
            "kehadiran-1",
            {"status": expected_attendance},
        )
    else:
        kehadiran_repo.update_kehadiran_by_id.assert_not_called()


def test_rejection_never_erases_a_recorded_attendance() -> None:
    service, _, kehadiran_repo = _service(
        _pengajuan_row(kehadiran_status="hadir")
    )

    response = service.decide_pengajuan(
        pengajuan_id="pengajuan-1",
        nip="nip-1",
        keputusan="ditolak",
    )

    assert response.status_pengajuan == "ditolak"
    assert response.status_kehadiran == "hadir"
    kehadiran_repo.update_kehadiran_by_id.assert_not_called()


def test_repeating_the_same_decision_is_a_no_op() -> None:
    service, pengajuan_repo, kehadiran_repo = _service(
        _pengajuan_row(status="ditolak", kehadiran_status="alfa")
    )

    response = service.decide_pengajuan(
        pengajuan_id="pengajuan-1",
        nip="nip-1",
        keputusan="ditolak",
    )

    assert response.status_pengajuan == "ditolak"
    assert response.status_kehadiran == "alfa"
    pengajuan_repo.update_by_id.assert_not_called()
    kehadiran_repo.update_kehadiran_by_id.assert_not_called()


def test_changing_an_already_decided_request_is_rejected() -> None:
    service, pengajuan_repo, kehadiran_repo = _service(
        _pengajuan_row(status="diterima", kehadiran_status="izin")
    )

    with pytest.raises(ConflictError):
        service.decide_pengajuan(
            pengajuan_id="pengajuan-1",
            nip="nip-1",
            keputusan="ditolak",
        )

    pengajuan_repo.update_by_id.assert_not_called()
    kehadiran_repo.update_kehadiran_by_id.assert_not_called()


def test_other_lecturer_cannot_decide_the_request() -> None:
    service, pengajuan_repo, kehadiran_repo = _service()

    with pytest.raises(ForbiddenError):
        service.decide_pengajuan(
            pengajuan_id="pengajuan-1",
            nip="nip-lain",
            keputusan="diterima",
        )

    pengajuan_repo.update_by_id.assert_not_called()
    kehadiran_repo.update_kehadiran_by_id.assert_not_called()


def test_missing_request_is_not_found() -> None:
    service, pengajuan_repo, kehadiran_repo = _service()
    pengajuan_repo.get_by_id.return_value = None

    with pytest.raises(NotFoundError):
        service.decide_pengajuan(
            pengajuan_id="pengajuan-hilang",
            nip="nip-1",
            keputusan="diterima",
        )

    kehadiran_repo.update_kehadiran_by_id.assert_not_called()


def test_failed_attendance_write_rolls_the_decision_back() -> None:
    service, pengajuan_repo, kehadiran_repo = _service()
    kehadiran_repo.update_kehadiran_by_id.side_effect = RuntimeError("db down")

    with pytest.raises(ExternalServiceError):
        service.decide_pengajuan(
            pengajuan_id="pengajuan-1",
            nip="nip-1",
            keputusan="ditolak",
        )

    assert pengajuan_repo.update_by_id.call_args_list[-1].args == (
        "pengajuan-1",
        {
            "status_pengajuan": "pending",
            "diputus_oleh": None,
            "catatan_dosen": None,
        },
    )


def _roster(
    monkeypatch: pytest.MonkeyPatch,
    row: dict,
) -> DosenService:
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: datetime(2026, 12, 7, 9, 30, tzinfo=common.WIB),
    )
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = JADWAL
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Mahasiswa", "kelas_id": "kelas-1"}
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = [row]
    return DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    )


@pytest.mark.parametrize(
    ("pengajuan_status", "jenis", "stored_status", "expected"),
    [
        ("ditolak", "izin", "alfa", "alfa"),
        ("ditolak", "sakit", "izin", "alfa"),
        ("ditolak", "izin", "hadir", "hadir"),
        ("diterima", "sakit", "izin", "sakit"),
        ("pending", "izin", "izin", "izin"),
    ],
)
def test_lecturer_roster_derives_status_from_pengajuan(
    monkeypatch: pytest.MonkeyPatch,
    pengajuan_status: str,
    jenis: str,
    stored_status: str,
    expected: str,
) -> None:
    service = _roster(
        monkeypatch,
        {
            "nim": "001",
            "tanggal": "2026-12-07",
            "status": stored_status,
            "jam_masuk": None,
            "pengajuan_ketidakhadiran": {
                "id": "pengajuan-1",
                "jenis": jenis,
                "alasan": "Keperluan keluarga",
                "status_pengajuan": pengajuan_status,
            },
        },
    )

    response = service.get_jadwal_kehadiran(
        "jadwal-1",
        "nip-1",
        tanggal_iso="2026-12-07",
    )

    assert response.students[0].status == expected
    assert response.students[0].pengajuan_id == "pengajuan-1"
    assert getattr(response.summary, expected) == 1
    assert response.summary.belum_absen == 0


@pytest.mark.parametrize(
    ("stored_status", "expected"),
    [("alfa", "alfa"), ("hadir", "hadir")],
)
def test_dashboard_counts_rejected_requests_before_deadline(
    monkeypatch: pytest.MonkeyPatch, stored_status: str, expected: str
) -> None:
    monkeypatch.setattr(
        common, "now_wib", lambda: datetime(2026, 12, 7, 9, 30, tzinfo=common.WIB)
    )
    repo = MagicMock()
    repo.list_active_jadwal.return_value = [JADWAL]
    repo.list_students_by_kelas_ids.return_value = [{"nim": "001", "kelas_id": "kelas-1"}]
    repo.list_sesi_by_jadwal_ids.return_value = [{"id": "sesi-1", "jadwal_id": "jadwal-1"}]
    repo.list_rekap_by_jadwal_ids.return_value = [{
        "nim": "001", "sesi_presensi_id": "sesi-1", "tanggal": "2026-12-07",
        "status": stored_status, "status_pengajuan": "ditolak", "jenis_pengajuan": "izin",
    }]
    dashboard = DosenService(dosen_repo=repo, settings=MagicMock()).get_dashboard({"nip": "nip-1"})
    for summary in (dashboard.ringkasan_kehadiran, dashboard.kelas[0].ringkasan_kehadiran,
                    dashboard.jadwal[0].ringkasan_kehadiran):
        assert getattr(summary, expected) == 1
        assert summary.belum_absen == 0


@pytest.mark.parametrize(
    ("pengajuan_status", "jenis", "stored_status", "expected"),
    [
        ("ditolak", "izin", "alfa", "alfa"),
        ("ditolak", "izin", "hadir", "hadir"),
        ("diterima", "sakit", "sakit", "sakit"),
        ("pending", "izin", "izin", "izin"),
    ],
)
def test_student_history_derives_status_from_pengajuan(
    monkeypatch: pytest.MonkeyPatch,
    pengajuan_status: str,
    jenis: str,
    stored_status: str,
    expected: str,
) -> None:
    row = {
        "kehadiran_id": "kehadiran-1",
        "sesi_presensi_id": "sesi-1",
        "jadwal_id": "jadwal-1",
        "nim": "001",
        "tanggal": "2026-12-07",
        "status": stored_status,
        "status_pengajuan": pengajuan_status,
        "jenis_pengajuan": jenis,
    }
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: datetime(2026, 12, 7, 9, 30, tzinfo=common.WIB),
    )
    mahasiswa_repo = MagicMock()
    mahasiswa_repo.get_by_nim.return_value = {
        "nim": "001",
        "nama_lengkap": "Mahasiswa",
        "kelas_id": "kelas-1",
        "kelas": {"nama": "TI-3A"},
        "created_at": "2026-11-01T00:00:00+00:00",
    }
    jadwal_repo = MagicMock()
    jadwal_repo.list_by_kelas_nama.return_value = [JADWAL]
    kehadiran_repo = MagicMock()
    kehadiran_repo.list_rekap_by_nim.return_value = [row]
    kehadiran_repo.list_rekap_by_jadwal_ids.return_value = [row]
    kehadiran_repo.list_sesi_by_jadwal_ids.return_value = [
        {"id": "sesi-1", "jadwal_id": "jadwal-1"}
    ]

    history = PresensiService(
        mahasiswa_repo=mahasiswa_repo,
        jadwal_repo=jadwal_repo,
        kehadiran_repo=kehadiran_repo,
        face_service=MagicMock(),
        settings=MagicMock(),
    ).get_history("001")

    stored_item = next(item for item in history.data if item.kehadiran_id)
    assert stored_item.status == expected
