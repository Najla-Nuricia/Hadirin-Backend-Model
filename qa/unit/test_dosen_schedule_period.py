from unittest.mock import MagicMock

from app.services.dosen_service import DosenService


def test_dashboard_returns_schedule_semester_period_without_removing_recap():
    repo = MagicMock()
    repo.list_active_jadwal.return_value = [{
        "id": "j1", "kelas_id": "k1", "hari": "senin", "semester": "ganjil",
        "kelas": {"nama": "TI-1A"}, "mata_kuliah": {"nama": "Matkul"},
        "tahun_ajaran": {
            "tanggal_mulai": "2026-09-01", "tanggal_selesai": "2027-08-31",
            "semester_ganjil": True, "semester_genap": True,
        },
    }]
    repo.list_students_by_kelas_ids.return_value = []
    repo.list_sesi_by_jadwal_ids.return_value = []
    repo.list_rekap_by_jadwal_ids.return_value = []
    repo.list_jadwal_kalender.return_value = repo.list_active_jadwal.return_value
    result = DosenService(repo, settings=MagicMock()).get_dashboard({"nip": "123"})

    schedule = result.model_dump(mode="json")["jadwal"][0]
    assert schedule["tanggal_mulai"] == "2026-09-01"
    assert schedule["tanggal_selesai"] == "2027-03-01"
    assert "ringkasan_kehadiran" in schedule


def test_calendar_includes_old_year_without_changing_dashboard_totals():
    repo = MagicMock()
    repo.list_active_jadwal.return_value = []
    repo.list_jadwal_kalender.return_value = [{
        "id": "old", "kelas_id": "k1", "hari": "senin", "semester": "ganjil",
        "kelas": {"nama": "TI-1A"}, "mata_kuliah": {"nama": "Matkul Lama"},
        "tahun_ajaran": {
            "tanggal_mulai": "2025-09-01", "tanggal_selesai": "2026-08-31",
            "semester_ganjil": True, "semester_genap": True,
        },
    }]
    repo.list_students_by_kelas_ids.return_value = []
    repo.list_sesi_by_jadwal_ids.return_value = []
    repo.list_rekap_by_jadwal_ids.return_value = []
    result = DosenService(repo, settings=MagicMock()).get_dashboard({"nip": "123"})

    assert result.total_jadwal == 0
    assert result.jadwal == []
    assert result.jadwal_kalender[0].jadwal_id == "old"
    assert result.jadwal_kalender[0].tanggal_mulai.isoformat() == "2025-09-01"
