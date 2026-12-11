"""Unit tests for permanent public URLs of absence documents (no live DB)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.db.repositories.base import BaseRepository
from app.services.dosen_service import DosenService


def test_get_public_url_makes_bucket_public_and_returns_permanent_url() -> None:
    client = MagicMock()
    client.storage.get_bucket.return_value = SimpleNamespace(public=False)
    client.storage.from_.return_value.get_public_url.return_value = (
        "https://proj.supabase.co/storage/v1/object/public/dokumen-pengajuan/2211003/a.png"
    )
    repo = BaseRepository(client=client, settings=MagicMock())
    bucket = "bucket-unit-test-public"

    url = repo.get_public_url(bucket, "2211003/a.png")

    client.storage.update_bucket.assert_called_once_with(bucket, {"public": True})
    assert url == (
        "https://proj.supabase.co/storage/v1/object/public/dokumen-pengajuan/2211003/a.png"
    )


def test_lecturer_roster_includes_public_document_url_for_existing_document() -> None:
    dosen_repo = MagicMock()
    dosen_repo.get_jadwal_by_id.return_value = {
        "id": "jadwal-1",
        "dosen_nip": "nip-1",
        "kelas_id": "kelas-1",
        "kelas": {"nama": "TI-3A"},
        "mata_kuliah": {"nama": "Pemrograman Web Lanjut", "kode": "TI301", "sks": 3},
        "ruangan": {"nama": "Lab 1"},
        "hari": "senin",
        "jam_mulai": "07:50",
        "jam_selesai": "09:30",
        "semester": "3",
    }
    dosen_repo.get_sesi_by_jadwal_id.return_value = {"id": "sesi-1"}
    dosen_repo.list_students_by_kelas_ids.return_value = [
        {"nim": "2211003", "nama_lengkap": "Citra Lestari"}
    ]
    dosen_repo.list_kehadiran_for_sesi.return_value = [
        {
            "nim": "2211003",
            "tanggal": "2026-10-06",
            "status": "izin",
            "jam_masuk": None,
            "pengajuan_ketidakhadiran": {
                "alasan": "Ada keperluan keluarga.",
                "dokumen_path": "2211003/ab12_surat.png",
                "status_pengajuan": "pending",
            },
        }
    ]
    public_url = (
        "https://proj.supabase.co/storage/v1/object/public/dokumen-pengajuan/"
        "2211003/ab12_surat.png"
    )
    pengajuan_repo = MagicMock()
    pengajuan_repo.get_document_public_url.return_value = public_url

    service = DosenService(
        dosen_repo=dosen_repo,
        auth_repo=MagicMock(),
        pengajuan_repo=pengajuan_repo,
    )
    body = service.get_jadwal_kehadiran("jadwal-1", "nip-1", tanggal_iso="2026-10-06")

    document = body.students[0].document
    assert document is not None
    assert document.fileName == "ab12_surat.png"
    assert document.dokumen_url == public_url
    pengajuan_repo.get_document_public_url.assert_called_once_with("2211003/ab12_surat.png")
