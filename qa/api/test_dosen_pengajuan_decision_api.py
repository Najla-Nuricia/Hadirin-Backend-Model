"""API tests for the lecturer decision endpoint using in-memory repositories."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_dosen_repository, get_pengajuan_service
from app.services.pengajuan_service import PengajuanService

DOSEN_NIP = "999999999001"
JADWAL = {"id": "jadwal-1", "dosen_nip": DOSEN_NIP}


class FakeDosenRepo:
    def get_by_nip(self, nip: str) -> dict[str, Any] | None:
        if nip != DOSEN_NIP:
            return None
        return {"nip": nip, "nama": "Dosen Testing", "email": "dosen@hadirin.test"}


class FakeJadwalRepo:
    def __init__(self, dosen_nip: str = DOSEN_NIP) -> None:
        self.dosen_nip = dosen_nip

    def get_by_id(self, jadwal_id: str) -> dict[str, Any] | None:
        if jadwal_id != JADWAL["id"]:
            return None
        return {**JADWAL, "dosen_nip": self.dosen_nip}


class FakePengajuanRepo:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row

    def get_by_id(self, pengajuan_id: str) -> dict[str, Any] | None:
        if not self.row or self.row["id"] != pengajuan_id:
            return None
        return self.row

    def update_by_id(
        self, pengajuan_id: str, fields: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not self.row or self.row["id"] != pengajuan_id:
            return None
        self.row = {**self.row, **fields}
        return self.row


class FakeKehadiranRepo:
    def __init__(self) -> None:
        self.updates: list[tuple[str, dict[str, Any]]] = []

    def update_kehadiran_by_id(
        self, kehadiran_id: str, fields: dict[str, Any]
    ) -> dict[str, Any]:
        self.updates.append((kehadiran_id, fields))
        return {"id": kehadiran_id, **fields}


def _row(
    status: str = "pending",
    jenis: str = "izin",
    kehadiran_status: str | None = None,
) -> dict[str, Any]:
    return {
        "id": "11111111-1111-1111-1111-111111111111",
        "kehadiran_id": "22222222-2222-2222-2222-222222222222",
        "jenis": jenis,
        "status_pengajuan": status,
        "diputus_oleh": None,
        "catatan_dosen": None,
        "kehadiran": {
            "nim": "001",
            "status": kehadiran_status or jenis,
            "sesi_presensi": {"jadwal_id": "jadwal-1"},
        },
    }


def _install(override, *, row: dict[str, Any] | None = None):
    pengajuan_repo = FakePengajuanRepo(row or _row())
    kehadiran_repo = FakeKehadiranRepo()
    service = PengajuanService(
        mahasiswa_repo=object(),
        jadwal_repo=FakeJadwalRepo(),
        kehadiran_repo=kehadiran_repo,
        pengajuan_repo=pengajuan_repo,
    )
    override(get_dosen_repository, lambda: FakeDosenRepo())
    override(get_pengajuan_service, lambda: service)
    return pengajuan_repo, kehadiran_repo


def test_lecturer_rejection_persists_ditolak_and_alfa(
    client: TestClient,
    dosen_headers: dict[str, str],
    override,
) -> None:
    pengajuan_repo, kehadiran_repo = _install(override)

    response = client.post(
        f"/dosen/pengajuan/{pengajuan_repo.row['id']}/keputusan",
        headers=dosen_headers,
        json={"keputusan": "ditolak", "catatan": "Surat tidak sesuai"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status_pengajuan"] == "ditolak"
    assert body["status_kehadiran"] == "alfa"
    assert body["catatan_dosen"] == "Surat tidak sesuai"
    assert pengajuan_repo.row["status_pengajuan"] == "ditolak"
    assert kehadiran_repo.updates == [
        ("22222222-2222-2222-2222-222222222222", {"status": "alfa"})
    ]


def test_lecturer_acceptance_keeps_the_leave_type(
    client: TestClient,
    dosen_headers: dict[str, str],
    override,
) -> None:
    pengajuan_repo, kehadiran_repo = _install(
        override, row=_row(jenis="sakit", kehadiran_status="izin")
    )

    response = client.post(
        f"/dosen/pengajuan/{pengajuan_repo.row['id']}/keputusan",
        headers=dosen_headers,
        json={"keputusan": "diterima"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["status_kehadiran"] == "sakit"
    assert kehadiran_repo.updates == [
        ("22222222-2222-2222-2222-222222222222", {"status": "sakit"})
    ]


def test_student_token_cannot_decide(
    client: TestClient,
    student_headers: dict[str, str],
    override,
) -> None:
    pengajuan_repo, kehadiran_repo = _install(override)

    response = client.post(
        f"/dosen/pengajuan/{pengajuan_repo.row['id']}/keputusan",
        headers=student_headers,
        json={"keputusan": "diterima"},
    )

    assert response.status_code == 403
    assert kehadiran_repo.updates == []


def test_invalid_decision_value_is_rejected(
    client: TestClient,
    dosen_headers: dict[str, str],
    override,
) -> None:
    pengajuan_repo, kehadiran_repo = _install(override)

    response = client.post(
        f"/dosen/pengajuan/{pengajuan_repo.row['id']}/keputusan",
        headers=dosen_headers,
        json={"keputusan": "mungkin"},
    )

    assert response.status_code == 422
    assert kehadiran_repo.updates == []


def test_unknown_request_returns_not_found(
    client: TestClient,
    dosen_headers: dict[str, str],
    override,
) -> None:
    _install(override)

    response = client.post(
        f"/dosen/pengajuan/{uuid4()}/keputusan",
        headers=dosen_headers,
        json={"keputusan": "diterima"},
    )

    assert response.status_code == 404


@pytest.mark.parametrize("keputusan", ["diterima", "ditolak"])
def test_other_lecturer_cannot_decide(
    client: TestClient,
    dosen_headers: dict[str, str],
    override,
    keputusan: str,
) -> None:
    pengajuan_repo = FakePengajuanRepo(_row(status="pending"))
    kehadiran_repo = FakeKehadiranRepo()
    service = PengajuanService(
        mahasiswa_repo=object(),
        jadwal_repo=FakeJadwalRepo(dosen_nip="nip-lain"),
        kehadiran_repo=kehadiran_repo,
        pengajuan_repo=pengajuan_repo,
    )
    override(get_dosen_repository, lambda: FakeDosenRepo())
    override(get_pengajuan_service, lambda: service)

    response = client.post(
        f"/dosen/pengajuan/{pengajuan_repo.row['id']}/keputusan",
        headers=dosen_headers,
        json={"keputusan": keputusan},
    )

    assert response.status_code == 403
    assert kehadiran_repo.updates == []
