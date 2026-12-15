from datetime import date, datetime
from unittest.mock import MagicMock, patch

from app.services.common import WIB
from app.services.jadwal_service import JadwalService
from app.db.repositories.jadwal_repository import JadwalRepository


def test_schedule_uses_class_id_and_returns_semester_bounds():
    students = MagicMock()
    students.get_by_nim.return_value = {"kelas_id": "kelas-1", "kelas": {"nama": "TI-1A"}}
    schedules = MagicMock()
    schedules.list_by_kelas_id.return_value = [{
        "id": "j1", "kelas_id": "kelas-1", "hari": "senin", "semester": "ganjil",
        "tahun_ajaran": "2026/2027", "kelas_nama": "TI-1A",
        "jam_mulai": "09:00", "jam_selesai": "10:00",
        "tahun_ajaran_data": {
            "tanggal_mulai": "2026-09-01", "tanggal_selesai": "2027-08-31",
            "semester_ganjil": True, "semester_genap": True,
        },
    }]
    attendance = MagicMock()
    attendance.list_sesi_by_jadwal_ids.return_value = []
    service = JadwalService(students, schedules, attendance)

    result = service.get_student_jadwal("001")

    schedules.list_by_kelas_id.assert_called_once_with("kelas-1", hari=None)
    assert result.data[0].tanggal_mulai == date(2026, 9, 1)
    assert result.data[0].tanggal_selesai == date(2027, 3, 1)
    with patch("app.services.jadwal_service.now_wib", return_value=datetime(2028, 3, 6, tzinfo=WIB)):
        assert service.get_student_pengingat("001").data is None


def test_schedule_repository_filters_by_class_id():
    client = MagicMock()
    query = client.table.return_value.select.return_value
    query.eq.return_value.execute.return_value.data = [
        {"id": "j1", "kelas_id": "kelas-1", "tahun_ajaran": {"semester_ganjil": True}}
    ]
    repo = JadwalRepository(client, settings=MagicMock())
    repo.fetch_rows_in = MagicMock(return_value=[{"id": "j1"}])

    result = repo.list_by_kelas_id("kelas-1")

    query.eq.assert_called_once_with("kelas_id", "kelas-1")
    assert result[0]["tahun_ajaran_data"]["semester_ganjil"] is True


def test_invalid_or_disabled_period_is_not_returned():
    students = MagicMock()
    students.get_by_nim.return_value = {"kelas_id": "kelas-1", "kelas": {"nama": "TI-1A"}}
    schedules = MagicMock()
    schedules.list_by_kelas_id.return_value = [
        {"id": "j1", "semester": "ganjil", "tahun_ajaran_data": {
            "tanggal_mulai": "2026-09-01", "tanggal_selesai": "2027-08-31",
            "semester_ganjil": False, "semester_genap": True,
        }},
        {"id": "j2", "semester": "genap", "tahun_ajaran_data": None},
    ]
    result = JadwalService(students, schedules, MagicMock()).get_student_jadwal("001")
    assert result.data == []
