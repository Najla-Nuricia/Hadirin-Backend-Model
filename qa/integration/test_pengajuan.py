"""Integration tests for `Surat Izin`/`Sakit`/`Kompensasi` and Storage uploads."""

from uuid import uuid4

from fastapi.testclient import TestClient

JADWAL_TI3A = "33333333-0000-0000-0000-000000000001"

MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\xf8\x0f\x00"
    b"\x01\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_submit_izin_sakit_kompensasi_with_and_without_documents(
    client: TestClient,
    temp_student: dict[str, object],
) -> None:
    headers = temp_student["headers"]
    created_ids: list[str] = []

    try:
        # 1. Multipart upload with PDF for `sakit`
        sakit_resp = client.post(
            "/mahasiswa/pengajuan/upload",
            headers=headers,  # type: ignore[arg-type]
            data={
                "jenis": "sakit",
                "alasan": f"Demam test {uuid4().hex[:6]}",
                "matakuliah": "Pemrograman Web Lanjut",
                "tanggal": "2099-02-10",
            },
            files={"file": ("surat_dokter.pdf", MINIMAL_PDF, "application/pdf")},
        )
        assert sakit_resp.status_code == 201, sakit_resp.text
        sakit_data = sakit_resp.json()["data"]
        created_ids.append(sakit_data["id"])
        assert sakit_data["jenis"] == "sakit"
        assert sakit_data["dokumen_path"]
        assert sakit_data["dokumen_url"]

        # 2. Multipart upload WITHOUT extension & octet-stream MIME (byte-sniffed PNG for `kompensasi`)
        kompen_resp = client.post(
            "/mahasiswa/pengajuan/upload",
            headers=headers,  # type: ignore[arg-type]
            data={
                "jenis": "kompensasi",
                "alasan": "Surat kompensasi lab jaringan",
                "matakuliah": "Basis Data Lanjut",
                "tanggal": "2099-02-11",
            },
            files={"file": ("document_android_uri", MINIMAL_PNG, "application/octet-stream")},
        )
        assert kompen_resp.status_code == 201, kompen_resp.text
        kompen_data = kompen_resp.json()["data"]
        created_ids.append(kompen_data["id"])
        assert kompen_data["jenis"] == "kompensasi"
        assert kompen_data["dokumen_path"].endswith(".png")

        # 3. JSON request without document for `izin`
        izin_resp = client.post(
            "/mahasiswa/pengajuan",
            headers=headers,  # type: ignore[arg-type]
            json={
                "jenis": "izin",
                "alasan": "Acara keluarga resmi",
                "matakuliah": "Kecerdasan Buatan",
                "tanggal": "2099-02-12",
            },
        )
        assert izin_resp.status_code == 201, izin_resp.text
        created_ids.append(izin_resp.json()["data"]["id"])

        listed = client.get("/mahasiswa/pengajuan", headers=headers)  # type: ignore[arg-type]
        assert listed.status_code == 200
        assert listed.json()["total"] == 3
    finally:
        for pid in created_ids:
            client.delete(f"/mahasiswa/pengajuan/{pid}", headers=headers)  # type: ignore[arg-type]


def test_lecturer_decision_persists_for_lecturer_and_student(
    client: TestClient,
    temp_student: dict[str, object],
    dosen_headers: dict[str, str],
) -> None:
    """Rejection becomes Alfa and approval keeps the leave type in every read path."""
    headers = temp_student["headers"]
    nim = str(temp_student["nim"])
    cases = [
        ("2099-03-10", "izin", "ditolak", "alfa"),
        ("2099-03-11", "sakit", "diterima", "sakit"),
    ]

    for tanggal, jenis, keputusan, expected_status in cases:
        submit = client.post(
            "/mahasiswa/pengajuan",
            headers=headers,  # type: ignore[arg-type]
            json={
                "jenis": jenis,
                "alasan": f"Pengajuan uji keputusan {tanggal}",
                "jadwal_id": JADWAL_TI3A,
                "tanggal": tanggal,
            },
        )
        assert submit.status_code == 201, submit.text
        pengajuan_id = submit.json()["data"]["id"]

        decision = client.post(
            f"/dosen/pengajuan/{pengajuan_id}/keputusan",
            headers=dosen_headers,
            json={"keputusan": keputusan, "catatan": "Hasil verifikasi dosen"},
        )
        assert decision.status_code == 200, decision.text
        decision_body = decision.json()
        assert decision_body["status_pengajuan"] == keputusan
        assert decision_body["status_kehadiran"] == expected_status
        assert decision_body["catatan_dosen"] == "Hasil verifikasi dosen"

        roster = client.get(
            f"/dosen/jadwal/{JADWAL_TI3A}/kehadiran",
            params={"tanggal": tanggal},
            headers=dosen_headers,
        )
        assert roster.status_code == 200, roster.text
        student_row = next(
            row for row in roster.json()["students"] if row["nim"] == nim
        )
        assert student_row["status"] == expected_status
        assert student_row["pengajuan_id"] == pengajuan_id
        assert student_row["pengajuan_status"] == keputusan

        history = client.get(
            "/mahasiswa/presensi/riwayat",
            headers=headers,  # type: ignore[arg-type]
        )
        assert history.status_code == 200, history.text
        history_row = next(
            row for row in history.json()["data"] if row["tanggal"] == tanggal
        )
        assert history_row["status"] == expected_status
        assert history_row["status_pengajuan"] == keputusan

        repeat = client.post(
            f"/dosen/pengajuan/{pengajuan_id}/keputusan",
            headers=dosen_headers,
            json={"keputusan": keputusan},
        )
        assert repeat.status_code == 200
        assert repeat.json()["status_pengajuan"] == keputusan

        flip = client.post(
            f"/dosen/pengajuan/{pengajuan_id}/keputusan",
            headers=dosen_headers,
            json={"keputusan": "diterima" if keputusan == "ditolak" else "ditolak"},
        )
        assert flip.status_code == 409
