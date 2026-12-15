from unittest.mock import Mock

import pytest

from app.core.exceptions import BadRequestError
from app.services.mahasiswa_service import MahasiswaService
from app.schemas.mahasiswa import MahasiswaUpdateRequest


def test_student_class_assignment_rejects_inactive_academic_year():
    repo = Mock()
    repo.get_kelas_by_id.return_value = {
        "id": "old", "tahun_ajaran": {"status": "non_aktif"}
    }
    service = MahasiswaService(repo, Mock())

    with pytest.raises(BadRequestError, match="tahun ajaran aktif"):
        service._resolve_kelas_id("old", None)


def test_student_class_assignment_accepts_active_academic_year():
    repo = Mock()
    repo.get_kelas_by_id.return_value = {
        "id": "new", "tahun_ajaran": {"status": "aktif"}
    }
    service = MahasiswaService(repo, Mock())

    assert service._resolve_kelas_id("new", None) == "new"


def test_move_updates_only_class_and_preserves_student_identity():
    repo = Mock()
    student = {"nim": "123", "nama_lengkap": "Mahasiswa", "kelas_id": "old", "auth_user_id": "account"}
    repo.get_by_nim.return_value = student
    repo.get_kelas_by_id.return_value = {"id": "new", "tahun_ajaran": {"status": "aktif"}}
    repo.update_by_nim.return_value = {**student, "kelas_id": "new"}
    faces = Mock()
    faces.list_by_nim.return_value = []

    result = MahasiswaService(repo, faces).update_profile(
        "123", MahasiswaUpdateRequest(kelas_id="new")
    )

    repo.update_by_nim.assert_called_once_with("123", {"kelas_id": "new"})
    assert result.data.nim == "123"
    repo.delete_by_nim.assert_not_called()
