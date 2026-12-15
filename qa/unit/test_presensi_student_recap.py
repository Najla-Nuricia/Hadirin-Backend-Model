"""Unit tests for the student attendance recap, including missed sessions."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.services import common
from app.services.presensi_service import PresensiService

JADWAL = {
    "id": "jadwal-1",
    "kelas_id": "kelas-1",
    "semester": "ganjil",
    "tahun_ajaran_data": {
        "tanggal_mulai": "2026-09-01", "tanggal_selesai": "2027-08-31",
        "semester_ganjil": True, "semester_genap": True,
    },
    "hari": "senin",
    "jam_mulai": "09:00:00",
    "jam_selesai": "10:00:00",
    "matkul_nama": "Basis Data",
    "kelas_nama": "TI-3A",
    "dosen_nama": "Dosen Pengampu",
}

STUDENT = {
    "nim": "001",
    "nama_lengkap": "Mahasiswa",
    "kelas_id": "kelas-1",
    "kelas": {"nama": "TI-3A"},
}

SESI = {"id": "sesi-1", "jadwal_id": "jadwal-1"}


def _service(
    monkeypatch: pytest.MonkeyPatch,
    now: datetime,
    *,
    student_rows: list[dict] | None = None,
    class_rows: list[dict] | None = None,
) -> PresensiService:
    mahasiswa_repo = MagicMock()
    mahasiswa_repo.get_by_nim.return_value = STUDENT
    jadwal_repo = MagicMock()
    jadwal_repo.list_by_kelas_nama.return_value = [JADWAL]
    kehadiran_repo = MagicMock()
    kehadiran_repo.list_rekap_by_nim.return_value = student_rows or []
    kehadiran_repo.list_sesi_by_jadwal_ids.return_value = [SESI]
    kehadiran_repo.list_rekap_by_jadwal_ids.return_value = class_rows or []
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: now.replace(tzinfo=common.WIB),
    )
    return PresensiService(
        mahasiswa_repo=mahasiswa_repo,
        jadwal_repo=jadwal_repo,
        kehadiran_repo=kehadiran_repo,
        face_service=MagicMock(),
        settings=MagicMock(),
    )


def test_ended_session_without_student_record_counts_as_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(monkeypatch, datetime(2026, 12, 14, 11, 0, 1))

    summary = service.get_summary("001")
    history = service.get_history("001")

    assert summary.alfa == 1
    assert summary.total_pertemuan == 1
    assert history.total == 1
    assert history.data[0].status == "alfa"
    assert history.data[0].kehadiran_id is None


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 12, 14, 8, 0),
        datetime(2026, 12, 14, 9, 30),
        datetime(2026, 12, 14, 11, 0),
    ],
)
def test_ongoing_or_upcoming_session_is_not_alfa(
    monkeypatch: pytest.MonkeyPatch,
    now: datetime,
) -> None:
    service = _service(monkeypatch, now)

    summary = service.get_summary("001")

    assert summary.alfa == 0
    assert summary.total_pertemuan == 0


def test_future_schedule_is_not_alfa(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sunday: Monday's schedule has not happened yet and has no attendance rows.
    service = _service(monkeypatch, datetime(2026, 12, 13, 12, 0))

    summary = service.get_summary("001")

    assert summary.alfa == 0
    assert summary.total_pertemuan == 0


def test_schedule_for_another_class_with_the_same_name_is_not_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(monkeypatch, datetime(2026, 12, 14, 12))
    service.jadwal_repo.list_by_kelas_nama.return_value = [
        {**JADWAL, "kelas_id": "another-class"}
    ]
    assert service.get_summary("001").alfa == 0


def test_stored_alfa_is_not_counted_while_the_session_is_ongoing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(
        monkeypatch,
        datetime(2026, 12, 14, 9, 30),
        student_rows=[
            {
                "kehadiran_id": "kehadiran-1",
                "sesi_presensi_id": "sesi-1",
                "jadwal_id": "jadwal-1",
                "nim": "001",
                "tanggal": "2026-12-14",
                "status": "alfa",
            }
        ],
    )

    summary = service.get_summary("001")
    history = service.get_history("001")

    assert summary.alfa == 0
    assert summary.total_pertemuan == 0
    assert history.data[0].status == "belum_absen"


def test_missed_recorded_class_date_becomes_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Another student attended the Monday class on 7 December; this student did not.
    service = _service(
        monkeypatch,
        datetime(2026, 12, 15, 12, 0),
        class_rows=[
            {
                "kehadiran_id": "kehadiran-2",
                "sesi_presensi_id": "sesi-1",
                "jadwal_id": "jadwal-1",
                "nim": "002",
                "tanggal": "2026-12-07",
                "status": "hadir",
            }
        ],
    )

    summary = service.get_summary("001")

    assert summary.alfa == 1
    assert summary.total_pertemuan == 1


def test_every_past_scheduled_occurrence_counts_as_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No attendance row exists for this class on any date, so only the weekly
    # schedule proves the sessions happened.
    service = _service(monkeypatch, datetime(2026, 12, 7, 11, 0, 1))
    service.jadwal_repo.list_by_kelas_nama.return_value = [
        {**JADWAL, "created_at": "2026-11-14T11:03:53.976917+00:00"}
    ]

    summary = service.get_summary("001")
    history = service.get_history("001")

    # Mondays 16, 23, 30 November and 7 December.
    assert summary.alfa == 4
    assert summary.total_pertemuan == 4
    assert [item.tanggal for item in history.data] == [
        "2026-12-07",
        "2026-11-30",
        "2026-11-23",
        "2026-11-16",
    ]


def test_schedule_creation_date_bounds_missed_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Schedule created on a Monday after class time; that same Monday is not counted.
    service = _service(monkeypatch, datetime(2026, 12, 7, 11, 0, 1))
    service.jadwal_repo.list_by_kelas_nama.return_value = [
        {**JADWAL, "created_at": "2026-11-16T05:00:00+00:00"}
    ]

    summary = service.get_summary("001")

    # 23 and 30 November, 7 December. 16 November predates the schedule.
    assert summary.alfa == 3


def test_valid_leave_on_an_ended_session_is_not_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(
        monkeypatch,
        datetime(2026, 12, 15, 12, 0),
        student_rows=[
            {
                "kehadiran_id": "kehadiran-1",
                "sesi_presensi_id": "sesi-1",
                "jadwal_id": "jadwal-1",
                "nim": "001",
                "tanggal": "2026-12-07",
                "status": "izin",
            }
        ],
        class_rows=[
            {
                "kehadiran_id": "kehadiran-1",
                "sesi_presensi_id": "sesi-1",
                "jadwal_id": "jadwal-1",
                "nim": "001",
                "tanggal": "2026-12-07",
                "status": "izin",
            }
        ],
    )

    summary = service.get_summary("001")

    assert summary.izin == 1
    assert summary.alfa == 0
