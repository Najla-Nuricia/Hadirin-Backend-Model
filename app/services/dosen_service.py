"""Lecturer service: authentication, dashboard analytics, and session roster."""

from datetime import date, datetime
from typing import Any

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import create_access_token, hash_password
from app.db.repositories import AuthRepository, DosenRepository, PengajuanRepository
from app.schemas.auth import MessageResponse
from app.schemas.dosen import (
    AttendanceCountsSummary,
    DosenCheckEmailResponse,
    DosenChangePasswordRequest,
    DosenDashboardResponse,
    DosenJadwalSummaryItem,
    DosenKehadiranListResponse,
    DosenKelasSummaryItem,
    DosenLoginRequest,
    DosenLoginResponse,
    DosenMatkulItem,
    DosenMatkulListResponse,
    DosenProfileResponse,
    DosenRegisterRequest,
    DosenRegisterResponse,
    DosenStudentAttendanceItem,
    DosenStudentDocument,
)
from app.services import common

STATUS_KEYS: tuple[str, ...] = (
    "hadir",
    "izin",
    "sakit",
    "belum_absen",
    "alfa",
)


def build_dosen_profile(row: dict[str, Any]) -> DosenProfileResponse:
    """Build normalized lecturer profile response from a `dosen` table row."""
    nip = str(row["nip"])
    return DosenProfileResponse(
        nip=nip,
        staffId=nip,
        fullName=str(row.get("nama") or ""),
        email=str(row.get("email") or ""),
        phoneNumber=str(row.get("no_hp") or ""),
        role="Dosen",
    )


def _new_counts() -> dict[str, int]:
    return {status_name: 0 for status_name in STATUS_KEYS}


def _effective_start(
    schedule_start: datetime | None,
    student_start: datetime | None = None,
) -> datetime | None:
    """Return the latest creation timestamp between schedule and student."""
    return max(
        (value for value in (schedule_start, student_start) if value is not None),
        default=None,
    )


def _attendance_status_for_student(
    pengajuan: dict[str, Any],
    stored_status: str,
    missing_status: str,
) -> str:
    """Derive the visible status from the decision, then fall back to stored data."""
    normalized = str(stored_status or "").lower()
    if normalized == "hadir":
        return "hadir"
    pengajuan_status = str(pengajuan.get("status_pengajuan") or "").lower()
    jenis = str(pengajuan.get("jenis") or "").lower()
    if pengajuan_status == "ditolak":
        return "alfa"
    if pengajuan_status == "diterima" and jenis in ("izin", "sakit"):
        return jenis
    if normalized in ("izin", "sakit"):
        return normalized
    return missing_status


def _count_session_attendance(
    student_nims: list[str],
    status_by_nim: dict[str, str],
    missing_status: str = "belum_absen",
    missing_status_by_nim: dict[str, str] | None = None,
) -> dict[str, int]:
    """Count status across a roster, without treating a missing row as an absence."""
    counts = _new_counts()
    for nim in student_nims:
        st = status_by_nim.get(nim, "")
        if st not in STATUS_KEYS:
            st = (
                missing_status_by_nim.get(nim, missing_status)
                if missing_status_by_nim is not None
                else missing_status
            )
        counts[st] += 1
    return counts


def _add_counts(target: dict[str, int], source: dict[str, int]) -> None:
    for status_name in STATUS_KEYS:
        target[status_name] += source[status_name]


def _build_summary(counts: dict[str, int]) -> AttendanceCountsSummary:
    total = sum(counts.values())
    finalized = total - counts["belum_absen"]
    pct = round(counts["hadir"] / finalized * 100) if finalized else 0
    return AttendanceCountsSummary(**counts, total=total, persentase_kehadiran=pct)


def _normalize_jadwal_row(row: dict[str, Any]) -> dict[str, Any]:
    kelas = row.get("kelas") or {}
    mata_kuliah = row.get("mata_kuliah") or {}
    ruangan = row.get("ruangan") or {}
    hari = str(row.get("hari") or "").lower()
    return {
        "jadwal_id": str(row["id"]),
        "course_code": mata_kuliah.get("kode"),
        "course_name": mata_kuliah.get("nama"),
        "sks": mata_kuliah.get("sks"),
        "kelas_id": str(row["kelas_id"]),
        "kelas": kelas.get("nama"),
        "prodi": kelas.get("program_studi_kode"),
        "hari": hari,
        "day_of_week": common.HARI_TO_ISO_DAY.get(hari),
        "start_time": str(row.get("jam_mulai") or (row.get("mulai") or {}).get("jam_mulai") or "")[:5],
        "end_time": str(row.get("jam_selesai") or (row.get("selesai") or {}).get("jam_selesai") or "")[:5],
        "room": ruangan.get("nama") or ruangan.get("kode"),
        "semester": row.get("semester"),
        "tahun_ajaran_data": row.get("tahun_ajaran"),
        "created_at": str(row["created_at"]) if row.get("created_at") else None,
    }


class DosenService:
    """Domain service for lecturer login, dashboard stats, and live QR attendance sessions."""

    def __init__(
        self,
        dosen_repo: DosenRepository,
        auth_repo: AuthRepository | None = None,
        pengajuan_repo: PengajuanRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.dosen_repo = dosen_repo
        self.auth_repo = auth_repo
        self.pengajuan_repo = pengajuan_repo
        self.settings = settings or get_settings()

    def check_email_registered(self, email: str) -> DosenCheckEmailResponse:
        """Check whether a lecturer email is already registered in `dosen`."""
        cleaned = email.strip().lower()
        return DosenCheckEmailResponse(
            email=cleaned,
            registered=bool(cleaned and self.dosen_repo.get_by_email(cleaned)),
        )

    def register(self, payload: DosenRegisterRequest) -> DosenRegisterResponse:
        """Register a new lecturer in Supabase Auth and `dosen` table atomically."""
        if self.auth_repo is None:
            raise ExternalServiceError("Layanan autentikasi belum dikonfigurasi.")
        if self.dosen_repo.get_by_nip(payload.nip):
            raise ConflictError(
                f"Dosen dengan NIP '{payload.nip}' sudah terdaftar.",
                code="nip_already_registered",
            )
        if self.dosen_repo.get_by_email(payload.email):
            raise ConflictError(
                f"Email '{payload.email}' sudah terdaftar.",
                code="email_already_registered",
            )

        # Ensure password passes security length/format checks before creating auth user.
        hash_password(payload.password)

        auth_user_id = self.auth_repo.create_auth_user(
            email=payload.email,
            password=payload.password,
            user_metadata={"nip": payload.nip, "nama": payload.nama, "peran": "dosen"},
        )

        try:
            created = self.dosen_repo.create(
                {
                    "nip": payload.nip,
                    "nama": payload.nama,
                    "email": payload.email,
                    "no_hp": payload.no_hp,
                    "auth_user_id": auth_user_id,
                }
            )
            self.auth_repo.link_dosen_auth_user(auth_user_id, payload.nip)
        except Exception:
            try:
                self.auth_repo.delete_auth_user(auth_user_id)
            except Exception:
                pass
            raise

        profile = build_dosen_profile(created)
        return DosenRegisterResponse(
            **profile.model_dump(),
            message="Registrasi dosen berhasil.",
        )

    def change_password(
        self,
        dosen: dict[str, Any],
        payload: DosenChangePasswordRequest,
    ) -> MessageResponse:
        """Verify the current password, then update the lecturer password in Supabase Auth."""
        if self.auth_repo is None:
            raise ExternalServiceError("Layanan autentikasi tidak tersedia.")
        if payload.confirm_password is not None and (
            payload.new_password != payload.confirm_password
        ):
            raise BadRequestError("Konfirmasi password baru tidak cocok.")
        if payload.new_password == payload.current_password:
            raise BadRequestError(
                "Password baru tidak boleh sama dengan password saat ini."
            )

        email = str(dosen.get("email") or "")
        auth_user_id = str(dosen.get("auth_user_id") or "")
        if not email or not auth_user_id:
            raise NotFoundError("Akun dosen tidak terhubung ke Supabase Auth.")
        if not self.auth_repo.verify_credentials(email, payload.current_password):
            raise BadRequestError("Password saat ini tidak sesuai.")

        self.auth_repo.update_auth_password(auth_user_id, payload.new_password)
        return MessageResponse(message="Password berhasil diubah.")

    def login(self, payload: DosenLoginRequest) -> DosenLoginResponse:
        """Authenticate lecturer exclusively via Supabase Auth and issue JWT."""
        dosen = self.dosen_repo.get_by_email(payload.email)
        auth_user_id = str(dosen.get("auth_user_id") or "") if dosen else ""

        if not dosen or not auth_user_id or self.auth_repo is None:
            raise UnauthorizedError("Email atau password salah.")

        verified_id = self.auth_repo.verify_credentials(
            str(dosen.get("email") or payload.email),
            payload.password,
        )
        if not verified_id or verified_id != auth_user_id:
            raise UnauthorizedError("Email atau password salah.")

        token = create_access_token(
            subject=str(dosen["nip"]),
            role="dosen",
            extra_claims={"email": dosen.get("email") or "", "auth_user_id": auth_user_id},
            settings=self.settings,
        )
        profile = build_dosen_profile(dosen)
        return DosenLoginResponse(
            token=token,
            access_token=token,
            token_type="bearer",
            **profile.model_dump(),
        )

    def list_matkul_options(
        self,
        nip: str,
        kelas_id: str,
        tanggal_iso: str,
    ) -> DosenMatkulListResponse:
        """Return only courses this lecturer teaches for `kelas_id` on `tanggal`.

        The date is mapped to a weekday (`hari`) because schedules are recurring.
        """
        tanggal = date.fromisoformat(tanggal_iso)
        hari = common.WEEKDAY_TO_HARI[tanggal.weekday()]
        rows = self.dosen_repo.list_matkul_options(nip, kelas_id, hari)

        items: list[DosenMatkulItem] = []
        seen: set[tuple[str, str, str]] = set()
        kelas_nama: str | None = None
        for row in rows:
            matkul = row.get("mata_kuliah") or {}
            ruangan = row.get("ruangan") or {}
            kode = str(matkul.get("kode") or "").strip()
            nama = str(matkul.get("nama") or "").strip()
            key = (kode, nama, str(row.get("id")))
            if not kode or not nama or key in seen:
                continue
            seen.add(key)
            if kelas_nama is None:
                kelas_nama = (row.get("kelas") or {}).get("nama")
            items.append(
                DosenMatkulItem(
                    jadwal_id=str(row["id"]),
                    kode=kode,
                    nama=nama,
                    course_code=kode,
                    course_name=nama,
                    sks=matkul.get("sks"),
                    jam_mulai=common.format_hhmm(row.get("jam_mulai")),
                    jam_selesai=common.format_hhmm(row.get("jam_selesai")),
                    ruangan_kode=ruangan.get("kode"),
                    ruangan_nama=ruangan.get("nama"),
                )
            )

        return DosenMatkulListResponse(
            kelas_id=kelas_id,
            kelas_nama=kelas_nama,
            tanggal=tanggal.isoformat(),
            hari=hari,
            data=items,
            total=len(items),
        )

    def get_dashboard(self, current_dosen: dict[str, Any]) -> DosenDashboardResponse:
        """Return lecturer's active-term classes, schedules, open sessions, and attendance stats."""
        nip = str(current_dosen["nip"])
        jadwal_rows = self.dosen_repo.list_active_jadwal(nip)
        jadwal_ids = [str(row["id"]) for row in jadwal_rows]
        kelas_ids = sorted({str(row["kelas_id"]) for row in jadwal_rows})

        mahasiswa_rows = self.dosen_repo.list_students_by_kelas_ids(
            kelas_ids,
            columns="nim, kelas_id, created_at",
        )
        sesi_rows = self.dosen_repo.list_sesi_by_jadwal_ids(jadwal_ids)
        kehadiran_rows = self.dosen_repo.list_rekap_by_jadwal_ids(jadwal_ids)

        nims_by_kelas: dict[str, list[str]] = {cid: [] for cid in kelas_ids}
        student_created_by_nim: dict[str, datetime | None] = {}
        for m in mahasiswa_rows:
            nim = str(m["nim"])
            nims_by_kelas.setdefault(str(m["kelas_id"]), []).append(nim)
            student_created_by_nim[nim] = common.parse_wib(m.get("created_at"))

        sesi_by_jadwal: dict[str, list[dict[str, Any]]] = {jid: [] for jid in jadwal_ids}
        for sesi in sesi_rows:
            sesi_by_jadwal.setdefault(str(sesi["jadwal_id"]), []).append(sesi)

        status_by_sesi_tanggal: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        for k in kehadiran_rows:
            tanggal = str(k.get("tanggal") or "")[:10]
            if not tanggal:
                continue
            status_by_sesi_tanggal.setdefault(
                (str(k["sesi_presensi_id"]), tanggal), {}
            )[str(k["nim"])] = k

        now = common.now_wib()
        today = now.date().isoformat()
        hari_ini = common.ISO_DAY_TO_HARI.get(now.isoweekday())

        overall_counts = _new_counts()
        kelas_items: dict[str, dict[str, Any]] = {}
        kelas_counts: dict[str, dict[str, int]] = {}
        jadwal_items: list[DosenJadwalSummaryItem] = []

        for row in jadwal_rows:
            norm = _normalize_jadwal_row(row)
            jid = norm["jadwal_id"]
            cid = norm["kelas_id"]
            student_nims = nims_by_kelas.get(cid, [])
            sessions = sesi_by_jadwal.get(jid, [])

            counts = _new_counts()
            jumlah_sesi = 0
            today_is_scheduled = norm["hari"] == hari_ini
            for sesi in sessions:
                sesi_id = str(sesi["id"])
                recorded_dates = {
                    tanggal
                    for (stored_sesi_id, tanggal) in status_by_sesi_tanggal
                    if stored_sesi_id == sesi_id
                }
                tanggal_sesi = (
                    today
                    if today_is_scheduled
                    else max(recorded_dates, default=None)
                )
                if tanggal_sesi is None:
                    continue
                session_statuses = status_by_sesi_tanggal.get((sesi_id, tanggal_sesi), {})
                has_recorded = bool(session_statuses)
                schedule_start = common.parse_wib(norm.get("created_at"))
                missing_by_nim = {
                    nim: common.missing_attendance_status(
                        norm,
                        tanggal_sesi,
                        now,
                        created_at=_effective_start(
                            schedule_start,
                            student_created_by_nim.get(nim),
                        ),
                        has_recorded_attendance=has_recorded,
                    )
                    for nim in student_nims
                }
                resolved_statuses = {
                    nim: _attendance_status_for_student(
                        {
                            "status_pengajuan": attendance.get("status_pengajuan"),
                            "jenis": attendance.get("jenis_pengajuan"),
                        },
                        str(attendance.get("status") or ""),
                        missing_by_nim[nim],
                    )
                    for nim, attendance in session_statuses.items()
                    if nim in missing_by_nim
                }
                _add_counts(
                    counts,
                    _count_session_attendance(
                        student_nims,
                        resolved_statuses,
                        missing_status_by_nim=missing_by_nim,
                    ),
                )
                jumlah_sesi += 1

            period = common.academic_period(norm)
            jadwal_items.append(
                DosenJadwalSummaryItem(
                    **norm,
                    tanggal_mulai=period[0] if period is not None else None,
                    tanggal_selesai=period[1] if period is not None else None,
                    hari_ini=(norm["hari"] == hari_ini),
                    jumlah_mahasiswa=len(student_nims),
                    jumlah_sesi=jumlah_sesi,
                    sesi_aktif_id=str(sessions[0]["id"]) if sessions else None,
                    ringkasan_kehadiran=_build_summary(counts),
                )
            )

            kelas_entry = kelas_items.setdefault(
                cid,
                {
                    "kelas_id": cid,
                    "kelas": norm["kelas"],
                    "prodi": norm["prodi"],
                    "jumlah_mahasiswa": len(student_nims),
                    "jumlah_jadwal": 0,
                    "jumlah_sesi": 0,
                },
            )
            kelas_entry["jumlah_jadwal"] += 1
            kelas_entry["jumlah_sesi"] += jumlah_sesi
            _add_counts(kelas_counts.setdefault(cid, _new_counts()), counts)
            _add_counts(overall_counts, counts)

        jadwal_items.sort(key=lambda item: (item.day_of_week or 0, item.start_time))
        calendar_by_id = {item.jadwal_id: item for item in jadwal_items}
        for row in self.dosen_repo.list_jadwal_kalender(nip):
            norm = _normalize_jadwal_row(row)
            if norm["jadwal_id"] in calendar_by_id:
                continue
            period = common.academic_period(norm)
            calendar_by_id[norm["jadwal_id"]] = DosenJadwalSummaryItem(
                **norm,
                tanggal_mulai=period[0] if period else None,
                tanggal_selesai=period[1] if period else None,
                ringkasan_kehadiran=_build_summary(_new_counts()),
            )
        kelas_list = sorted(
            (
                DosenKelasSummaryItem(
                    **entry,
                    ringkasan_kehadiran=_build_summary(kelas_counts[cid]),
                )
                for cid, entry in kelas_items.items()
            ),
            key=lambda item: item.kelas or "",
        )

        return DosenDashboardResponse(
            dosen=build_dosen_profile(current_dosen),
            tanggal=today,
            hari=hari_ini,
            total_kelas=len(kelas_list),
            total_jadwal=len(jadwal_items),
            total_mahasiswa=len(mahasiswa_rows),
            ringkasan_kehadiran=_build_summary(overall_counts),
            kelas=kelas_list,
            jadwal=jadwal_items,
            jadwal_kalender=list(calendar_by_id.values()),
        )

    def get_jadwal_kehadiran(
        self,
        jadwal_id: str,
        nip: str,
        tanggal_iso: str | None = None,
    ) -> DosenKehadiranListResponse:
        """Fetch class roster and session attendance statuses for a lecturer schedule."""
        jadwal = _normalize_jadwal_row(self._get_owned_jadwal_or_raise(jadwal_id, nip))
        sesi = self.dosen_repo.get_sesi_by_jadwal_id(jadwal_id)
        if not sesi:
            raise NotFoundError("Belum ada sesi presensi untuk jadwal ini.")

        sesi_id = str(sesi["id"])
        mahasiswa_rows = self.dosen_repo.list_students_by_kelas_ids(
            [jadwal["kelas_id"]],
            columns="nim, nama_lengkap, created_at",
        )
        all_kehadiran = self.dosen_repo.list_kehadiran_for_sesi(sesi_id)
        now = common.now_wib()
        effective_tanggal = tanggal_iso or max(
            (str(row["tanggal"]) for row in all_kehadiran if row.get("tanggal")),
            default=now.date().isoformat(),
        )
        kehadiran_rows = [
            row for row in all_kehadiran if str(row.get("tanggal")) == effective_tanggal
        ]
        kehadiran_by_nim = {str(row["nim"]): row for row in kehadiran_rows}
        has_recorded = bool(kehadiran_rows)
        schedule_start = common.parse_wib(jadwal.get("created_at"))

        students: list[DosenStudentAttendanceItem] = []
        missing_by_nim: dict[str, str] = {}
        for mahasiswa in mahasiswa_rows:
            nim = str(mahasiswa["nim"])
            kehadiran = kehadiran_by_nim.get(nim) or {}
            pengajuan = kehadiran.get("pengajuan_ketidakhadiran") or {}
            if isinstance(pengajuan, list):
                pengajuan = pengajuan[0] if pengajuan else {}
            dokumen_path = pengajuan.get("dokumen_path")
            dokumen_url = (
                self.pengajuan_repo.get_document_public_url(str(dokumen_path))
                if dokumen_path and self.pengajuan_repo
                else None
            )
            jam_masuk = kehadiran.get("jam_masuk")
            student_missing = common.missing_attendance_status(
                jadwal,
                effective_tanggal,
                now,
                created_at=_effective_start(
                    schedule_start,
                    common.parse_wib(mahasiswa.get("created_at")),
                ),
                has_recorded_attendance=has_recorded,
            )
            missing_by_nim[nim] = student_missing

            students.append(
                DosenStudentAttendanceItem(
                    nim=nim,
                    name=str(mahasiswa.get("nama_lengkap") or ""),
                    className=jadwal["kelas"],
                    status=_attendance_status_for_student(
                        pengajuan,
                        str(kehadiran.get("status") or ""),
                        student_missing,
                    ),
                    checkInTime=str(jam_masuk)[:5] if jam_masuk else None,
                    note=pengajuan.get("alasan") or kehadiran.get("catatan"),
                    document=(
                        DosenStudentDocument(
                            fileName=str(dokumen_path).rsplit("/", 1)[-1],
                            path=str(dokumen_path),
                            dokumen_url=dokumen_url,
                        )
                        if dokumen_path
                        else None
                    ),
                    pengajuan_id=(
                        str(pengajuan["id"]) if pengajuan.get("id") else None
                    ),
                    pengajuan_status=pengajuan.get("status_pengajuan"),
                )
            )

        counts = _count_session_attendance(
            [s.nim for s in students],
            {s.nim: s.status for s in students},
            missing_status_by_nim=missing_by_nim,
        )
        return DosenKehadiranListResponse(
            jadwal_id=jadwal["jadwal_id"],
            sesi_presensi_id=sesi_id,
            courseName=jadwal["course_name"],
            className=jadwal["kelas"],
            date=effective_tanggal,
            summary=_build_summary(counts),
            students=students,
        )

    def _get_owned_jadwal_or_raise(self, jadwal_id: str, nip: str) -> dict[str, Any]:
        jadwal = self.dosen_repo.get_jadwal_by_id(jadwal_id)
        if not jadwal:
            raise NotFoundError("Jadwal tidak ditemukan.")
        if str(jadwal.get("dosen_nip")) != nip:
            raise ForbiddenError("Jadwal ini bukan jadwal Anda.")
        return jadwal
