from datetime import datetime
from unittest.mock import MagicMock

import pytest

from app.services import common
from app.db.repositories.jadwal_repository import JadwalRepository
from app.services.dosen_service import DosenService
from app.services.presensi_service import PresensiService


@pytest.mark.parametrize(
    ("semester", "expected"),
    [
        ("ganjil", ["2026-01-05", "2026-01-12"]),
        ("genap", ["2026-01-19", "2026-01-26"]),
    ],
)
def test_alfa_is_limited_to_schedule_semester(monkeypatch, semester, expected):
    monkeypatch.setattr(common, "now_wib", lambda: datetime(2026, 2, 9, 12, tzinfo=common.WIB))
    mahasiswa = MagicMock()
    mahasiswa.get_by_nim.return_value = {
        "nim": "001", "kelas_id": "kelas-1", "kelas": {"nama": "TI-1A"},
        "created_at": "2025-12-01T00:00:00+07:00",
    }
    jadwal = MagicMock()
    jadwal.list_by_kelas_nama.return_value = [{
        "id": "j1", "kelas_id": "kelas-1", "semester": semester,
        "hari": "senin", "jam_selesai": "10:00", "created_at": "2025-12-01T00:00:00+07:00",
        "tahun_ajaran_data": {"tanggal_mulai": "2026-01-05", "tanggal_selesai": "2026-02-01",
                              "semester_ganjil": True, "semester_genap": True},
    }]
    kehadiran = MagicMock()
    kehadiran.list_rekap_by_nim.return_value = []
    kehadiran.list_rekap_by_jadwal_ids.return_value = [
        {"sesi_presensi_id": "s1", "tanggal": "2026-02-02"},
    ]
    kehadiran.list_sesi_by_jadwal_ids.return_value = [{"id": "s1", "jadwal_id": "j1"}]
    service = PresensiService(mahasiswa, jadwal, kehadiran, MagicMock(), settings=MagicMock())

    history = service.get_history("001")

    assert sorted(item.tanggal for item in history.data) == expected
    assert service.get_summary("001").alfa == len(expected)


@pytest.mark.parametrize(
    ("semester", "year", "expected"),
    [
        ("ganjil", {"tanggal_mulai": "2026-01-01", "tanggal_selesai": "2026-01-05",
                    "semester_ganjil": True, "semester_genap": True}, ("2026-01-01", "2026-01-02")),
        ("genap", {"tanggal_mulai": "2026-01-01", "tanggal_selesai": "2026-01-05",
                   "semester_ganjil": True, "semester_genap": True}, ("2026-01-03", "2026-01-05")),
        ("genap", {"tanggal_mulai": "2026-01-01", "tanggal_selesai": "2026-01-05",
                   "semester_ganjil": True, "semester_genap": False}, None),
        ("ganjil", {"tanggal_mulai": None, "tanggal_selesai": "2026-01-05",
                    "semester_ganjil": True}, None),
        ("ganjil", {"tanggal_mulai": "2026-02-01", "tanggal_selesai": "2026-01-05",
                    "semester_ganjil": True}, None),
    ],
)
def test_period_boundaries_and_incomplete_data(semester, year, expected):
    period = common.academic_period({"semester": semester, "tahun_ajaran_data": year})
    assert (tuple(value.isoformat() for value in period) if period else None) == expected


def test_lecturer_does_not_mark_wrong_semester_alfa(monkeypatch):
    monkeypatch.setattr(common, "now_wib", lambda: datetime(2026, 1, 26, 12, tzinfo=common.WIB))
    repo = MagicMock()
    repo.get_jadwal_by_id.return_value = {
        "id": "j1", "dosen_nip": "nip", "kelas_id": "k1",
        "kelas": {"nama": "TI-1A"}, "mata_kuliah": {"nama": "Matkul"},
        "semester": "ganjil", "hari": "senin", "jam_selesai": "10:00",
        "tahun_ajaran": {"tanggal_mulai": "2026-01-05", "tanggal_selesai": "2026-02-01",
                          "semester_ganjil": True, "semester_genap": True},
    }
    repo.get_sesi_by_jadwal_id.return_value = {"id": "s1"}
    repo.list_students_by_kelas_ids.return_value = [{"nim": "001", "nama_lengkap": "Mahasiswa"}]
    repo.list_kehadiran_for_sesi.return_value = []
    response = DosenService(repo, settings=MagicMock()).get_jadwal_kehadiran("j1", "nip", "2026-01-26")
    assert response.summary.alfa == 0
    assert response.students[0].status == "belum_absen"


def test_schedule_repository_attaches_academic_year_and_class():
    client = MagicMock()
    query = client.table.return_value.select.return_value.ilike.return_value
    query.order.return_value.order.return_value.execute.return_value.data = [
        {"id": "j1", "tahun_ajaran": "2026/2027"}
    ]
    repo = JadwalRepository(client, settings=MagicMock())
    year = {"tanggal_mulai": "2026-09-01", "tanggal_selesai": "2027-08-31",
            "semester_ganjil": True, "semester_genap": True}
    repo.fetch_rows_in = MagicMock(return_value=[
        {"id": "j1", "kelas_id": "k1", "tahun_ajaran": year}
    ])

    result = repo.list_by_kelas_nama("TI-1A")

    assert result[0]["tahun_ajaran_data"] == year
    assert result[0]["kelas_id"] == "k1"
