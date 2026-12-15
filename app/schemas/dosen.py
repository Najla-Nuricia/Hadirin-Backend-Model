"""Pydantic schemas for lecturer authentication, dashboard, attendance list, and QR sessions."""

from datetime import date

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class DosenRegisterRequest(BaseModel):
    """Payload for lecturer self-registration."""

    model_config = ConfigDict(populate_by_name=True)

    nip: str = Field(
        ...,
        min_length=3,
        max_length=30,
        validation_alias=AliasChoices("nip", "staffId"),
    )
    nama: str = Field(
        ...,
        min_length=2,
        max_length=120,
        validation_alias=AliasChoices("nama", "name", "fullName"),
    )
    email: str = Field(..., min_length=3, max_length=150)
    password: str = Field(..., min_length=6, max_length=128)
    no_hp: str | None = Field(
        default=None,
        max_length=20,
        validation_alias=AliasChoices("no_hp", "phoneNumber"),
    )

    @field_validator("nip", "nama")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field wajib diisi.")
        return cleaned

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or " " in cleaned:
            raise ValueError("Format email tidak valid.")
        return cleaned

    @field_validator("no_hp")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class DosenCheckEmailResponse(BaseModel):
    """Availability check response for lecturer email registration."""

    email: str
    registered: bool


class DosenChangePasswordRequest(BaseModel):
    """Payload to change the authenticated lecturer's password."""

    model_config = ConfigDict(populate_by_name=True)

    current_password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        validation_alias=AliasChoices("current_password", "old_password", "oldPassword"),
    )
    new_password: str = Field(
        ...,
        min_length=6,
        max_length=128,
        validation_alias=AliasChoices("new_password", "newPassword"),
    )
    confirm_password: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("confirm_password", "confirmPassword"),
    )


class DosenLoginRequest(BaseModel):
    """Credentials payload for lecturer sign-in."""

    email: str = Field(..., min_length=1, max_length=150)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class DosenProfileResponse(BaseModel):
    """Normalized lecturer profile compatible with mobile and QA clients."""

    nip: str
    staffId: str
    fullName: str
    email: str
    phoneNumber: str = ""
    role: str = "Dosen"


class DosenLoginResponse(DosenProfileResponse):
    """Lecturer authentication response issuing a Bearer JWT access token."""

    token: str
    access_token: str
    token_type: str = "bearer"


class DosenRegisterResponse(DosenProfileResponse):
    """Lecturer registration response returning created profile and message."""

    message: str = "Registrasi dosen berhasil."


class AttendanceCountsSummary(BaseModel):
    """Aggregated attendance counts per schedule, class, session, or dashboard."""

    hadir: int = 0
    izin: int = 0
    sakit: int = 0
    belum_absen: int = 0
    alfa: int = 0
    total: int = 0
    persentase_kehadiran: int = 0


class DosenJadwalSummaryItem(BaseModel):
    """Single course schedule item enriched with session counts and attendance stats."""

    jadwal_id: str
    course_code: str | None = None
    course_name: str | None = None
    sks: int | None = None
    kelas_id: str
    kelas: str | None = None
    prodi: str | None = None
    hari: str
    day_of_week: int | None = None
    start_time: str = ""
    end_time: str = ""
    room: str | None = None
    semester: str | int | None = None
    tanggal_mulai: date | None = None
    tanggal_selesai: date | None = None
    hari_ini: bool = False
    jumlah_mahasiswa: int = 0
    jumlah_sesi: int = 0
    sesi_aktif_id: str | None = None
    ringkasan_kehadiran: AttendanceCountsSummary


class DosenKelasSummaryItem(BaseModel):
    """Class-level attendance aggregation on the lecturer dashboard."""

    kelas_id: str
    kelas: str | None = None
    prodi: str | None = None
    jumlah_mahasiswa: int = 0
    jumlah_jadwal: int = 0
    jumlah_sesi: int = 0
    ringkasan_kehadiran: AttendanceCountsSummary


class DosenDashboardResponse(BaseModel):
    """Lecturer dashboard response with active semester classes, schedules, and stats."""

    dosen: DosenProfileResponse
    tanggal: str
    hari: str | None = None
    total_kelas: int = 0
    total_jadwal: int = 0
    total_mahasiswa: int = 0
    ringkasan_kehadiran: AttendanceCountsSummary
    kelas: list[DosenKelasSummaryItem]
    jadwal: list[DosenJadwalSummaryItem]
    jadwal_kalender: list[DosenJadwalSummaryItem] = Field(default_factory=list)


class DosenStudentDocument(BaseModel):
    """Attached permission document metadata shown in lecturer attendance lists."""

    fileName: str
    path: str
    dokumen_url: str | None = None


class DosenStudentAttendanceItem(BaseModel):
    """Single student attendance row in a lecturer's course session."""

    nim: str
    name: str
    className: str | None = None
    status: str = "belum_absen"
    checkInTime: str | None = None
    note: str | None = None
    document: DosenStudentDocument | None = None
    pengajuan_id: str | None = None
    pengajuan_status: str | None = None


class DosenKehadiranListResponse(BaseModel):
    """Full attendance roster for a specific lecturer course session."""

    jadwal_id: str
    sesi_presensi_id: str
    courseName: str | None = None
    className: str | None = None
    date: str
    summary: AttendanceCountsSummary
    students: list[DosenStudentAttendanceItem]


class DosenMatkulItem(BaseModel):
    """A course option derived from the lecturer's own schedule for a class and day."""

    jadwal_id: str
    kode: str
    nama: str
    course_code: str
    course_name: str
    sks: int | None = None
    jam_mulai: str = ""
    jam_selesai: str = ""
    ruangan_kode: str | None = None
    ruangan_nama: str | None = None


class DosenMatkulListResponse(BaseModel):
    """Course options filtered by selected class and date (mapped to a weekday)."""

    kelas_id: str
    kelas_nama: str | None = None
    tanggal: str
    hari: str
    data: list[DosenMatkulItem]
    total: int


class DosenTestingToggleRequest(BaseModel):
    """Payload untuk mengubah toggle testing milik dosen yang sedang login."""

    enabled: bool


class DosenTestingToggleResponse(BaseModel):
    """Status toggle testing untuk dosen yang sedang login."""

    dosen_nip: str
    location_bypass: bool
