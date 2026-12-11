from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.services import common
from app.services.dosen_service import DosenService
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
}


@pytest.mark.parametrize(
    ("session_date", "now", "expected_status"),
    [
        ("2026-12-14", datetime(2026, 12, 14, 8, 0), "belum_absen"),
        ("2026-12-14", datetime(2026, 12, 14, 9, 30), "belum_absen"),
        ("2026-12-14", datetime(2026, 12, 14, 11, 0), "belum_absen"),
        ("2026-12-14", datetime(2026, 12, 14, 11, 0, 1), "alfa"),
        ("2026-12-21", datetime(2026, 12, 14, 12, 0), "belum_absen"),
        ("2026-12-07", datetime(2026, 12, 14, 12, 0), "alfa"),
    ],
)
def test_missing_attendance_uses_the_exact_session_date_and_deadline(
    monkeypatch: pytest.MonkeyPatch,
    session_date: str,
    now: datetime,
    expected_status: str,
) -> None:
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = JADWAL
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Mahasiswa"}
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = []
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: now.replace(tzinfo=common.WIB),
    )

    response = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    ).get_jadwal_kehadiran(
        "jadwal-1",
        "nip-1",
        tanggal_iso=session_date,
    )

    assert response.date == session_date
    assert response.students[0].status == expected_status
    assert response.summary.belum_absen == int(expected_status == "belum_absen")
    assert response.summary.alfa == int(expected_status == "alfa")


def test_existing_leave_status_is_preserved_after_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = JADWAL
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Mahasiswa"}
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = [
        {
            "nim": "001",
            "tanggal": "2026-12-07",
            "status": "izin",
            "jam_masuk": None,
            "pengajuan_ketidakhadiran": {"status_pengajuan": "pending"},
        }
    ]
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: datetime(2026, 12, 14, 12, 0, tzinfo=common.WIB),
    )

    response = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    ).get_jadwal_kehadiran(
        "jadwal-1",
        "nip-1",
        tanggal_iso="2026-12-07",
    )

    assert response.students[0].status == "izin"
    assert response.summary.izin == 1
    assert response.summary.alfa == 0


def test_stored_alfa_is_recomputed_while_the_session_is_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = JADWAL
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Mahasiswa"}
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = [
        {
            "nim": "001",
            "tanggal": "2026-12-14",
            "status": "alfa",
            "jam_masuk": None,
        }
    ]
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: datetime(2026, 12, 14, 9, 30, tzinfo=common.WIB),
    )

    response = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    ).get_jadwal_kehadiran(
        "jadwal-1",
        "nip-1",
        tanggal_iso="2026-12-14",
    )

    assert response.students[0].status == "belum_absen"
    assert response.summary.alfa == 0
    assert response.summary.belum_absen == 1


@pytest.mark.parametrize(
    ("now", "expected_status"),
    [
        (datetime(2026, 12, 14, 8, 0), "belum_absen"),
        (datetime(2026, 12, 14, 11, 0, 1), "alfa"),
    ],
)
def test_dashboard_recap_uses_the_current_session_window(
    monkeypatch: pytest.MonkeyPatch,
    now: datetime,
    expected_status: str,
) -> None:
    dosen_repo = MagicMock()
    dosen_repo.list_active_jadwal.return_value = [JADWAL]
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "kelas_id": "kelas-1"}
    ]
    dosen_repo.list_sesi_by_jadwal_ids.return_value = [
        {"id": "sesi-1", "jadwal_id": "jadwal-1"}
    ]
    dosen_repo.list_rekap_by_jadwal_ids.return_value = []
    monkeypatch.setattr(
        common,
        "now_wib",
        lambda: now.replace(tzinfo=common.WIB),
    )

    dashboard = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    ).get_dashboard({"nip": "nip-1"})

    summary = dashboard.jadwal[0].ringkasan_kehadiran
    assert summary.total == 1
    assert summary.belum_absen == int(expected_status == "belum_absen")
    assert summary.alfa == int(expected_status == "alfa")


def test_schedule_created_today_does_not_mark_past_dates_as_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Friday 11 Dec 14:00 WIB: schedule created today for Monday (7 Dec passed).
    now = datetime(2026, 12, 11, 14, 0, tzinfo=common.WIB)
    jadwal = {**JADWAL, "created_at": "2026-12-11T07:00:00+00:00"}
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = jadwal
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Mahasiswa 1", "created_at": "2026-10-01T00:00:00+00:00"},
        {"nim": "002", "nama_lengkap": "Mahasiswa 2", "created_at": "2026-10-01T00:00:00+00:00"},
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = []
    monkeypatch.setattr(common, "now_wib", lambda: now)

    response = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    ).get_jadwal_kehadiran("jadwal-1", "nip-1", tanggal_iso="2026-12-07")

    assert response.summary.alfa == 0
    assert response.summary.belum_absen == 2
    assert [student.status for student in response.students] == ["belum_absen", "belum_absen"]


def test_schedule_created_today_after_deadline_does_not_mark_today_as_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Friday 11 Dec 14:00 WIB: schedule created today for Friday 09:00-10:00.
    now = datetime(2026, 12, 11, 14, 0, tzinfo=common.WIB)
    jadwal = {
        **JADWAL,
        "hari": "jumat",
        "created_at": "2026-12-11T07:00:00+00:00",
    }
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = jadwal
    dosen_repo.list_active_jadwal.return_value = [jadwal]
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_sesi_by_jadwal_ids.return_value = [{"id": "sesi-1", "jadwal_id": "jadwal-1"}]
    dosen_repo.list_rekap_by_jadwal_ids.return_value = []
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Mahasiswa 1", "kelas_id": "kelas-1"},
        {"nim": "002", "nama_lengkap": "Mahasiswa 2", "kelas_id": "kelas-1"},
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = []
    monkeypatch.setattr(common, "now_wib", lambda: now)

    service = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    )
    kehadiran = service.get_jadwal_kehadiran("jadwal-1", "nip-1", tanggal_iso="2026-12-11")
    dashboard = service.get_dashboard({"nip": "nip-1"})

    assert kehadiran.summary.alfa == 0
    assert kehadiran.summary.belum_absen == 2
    assert dashboard.ringkasan_kehadiran.alfa == 0


def test_student_registered_after_past_session_is_not_alfa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=common.WIB)
    jadwal = {**JADWAL, "created_at": "2026-11-01T00:00:00+00:00"}
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = jadwal
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "001", "nama_lengkap": "Lama", "created_at": "2026-11-01T00:00:00+00:00"},
        {"nim": "002", "nama_lengkap": "Baru", "created_at": "2026-12-10T00:00:00+00:00"},
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = []
    monkeypatch.setattr(common, "now_wib", lambda: now)

    response = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        settings=MagicMock(),
    ).get_jadwal_kehadiran("jadwal-1", "nip-1", tanggal_iso="2026-12-07")

    statuses = {s.nim: s.status for s in response.students}
    assert statuses == {"001": "alfa", "002": "belum_absen"}
    assert response.summary.alfa == 1
    assert response.summary.belum_absen == 1


@pytest.mark.parametrize(
    ("created_at", "recorded", "expected_alfa"),
    [
        ("2026-12-07T05:00:00+00:00", False, 0),
        ("2026-12-07T00:00:00+00:00", False, 1),
        ("2026-12-07T05:00:00+00:00", True, 1),
    ],
)
def test_lecturer_and_student_agree_on_same_session(
    monkeypatch: pytest.MonkeyPatch,
    created_at: str,
    recorded: bool,
    expected_alfa: int,
) -> None:
    monkeypatch.setattr(
        common, "now_wib", lambda: datetime(2026, 12, 7, 12, 0, tzinfo=common.WIB)
    )
    jadwal = {**JADWAL, "created_at": created_at}
    student = {"nim": "001", "nama_lengkap": "Mahasiswa", "kelas_id": "kelas-1",
               "kelas": {"nama": "TI-3A"}, "created_at": "2026-11-01T00:00:00+00:00"}
    records = [{"nim": "002", "tanggal": "2026-12-07", "status": "hadir",
                "sesi_presensi_id": "sesi-1", "jadwal_id": "jadwal-1"}] if recorded else []

    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = jadwal
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [student]
    dosen_repo.list_kehadiran_for_sesi.return_value = records
    lecturer = DosenService(dosen_repo=dosen_repo, auth_repo=MagicMock(), settings=MagicMock())

    mahasiswa_repo = MagicMock()
    mahasiswa_repo.get_by_nim.return_value = student
    jadwal_repo = MagicMock()
    jadwal_repo.list_by_kelas_nama.return_value = [jadwal]
    kehadiran_repo = MagicMock()
    kehadiran_repo.list_rekap_by_nim.return_value = []
    kehadiran_repo.list_rekap_by_jadwal_ids.return_value = records
    kehadiran_repo.list_sesi_by_jadwal_ids.return_value = [{"id": "sesi-1", "jadwal_id": "jadwal-1"}]
    student_service = PresensiService(mahasiswa_repo, jadwal_repo, kehadiran_repo, MagicMock(), MagicMock())

    roster = lecturer.get_jadwal_kehadiran("jadwal-1", "nip-1", tanggal_iso="2026-12-07")
    assert roster.summary.alfa == expected_alfa
    assert student_service.get_summary("001").alfa == expected_alfa
