"""Lecturer authentication, dashboard, roster attendance, and QR session routes."""

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_current_dosen, get_dosen_service, get_pengajuan_service
from app.schemas.auth import MessageResponse
from app.schemas.dosen import (
    DosenChangePasswordRequest,
    DosenCheckEmailResponse,
    DosenDashboardResponse,
    DosenKehadiranListResponse,
    DosenLoginRequest,
    DosenLoginResponse,
    DosenMatkulListResponse,
    DosenRegisterRequest,
    DosenRegisterResponse,
    DosenTestingToggleRequest,
    DosenTestingToggleResponse,
)
from app.schemas.pengajuan import (
    PengajuanDecisionRequest,
    PengajuanDecisionResponse,
)
from app.services.dosen_service import DosenService
from app.services.pengajuan_service import PengajuanService
from app.services.testing_toggles import testing_toggles

router = APIRouter(tags=["Dosen"])


@router.get("/auth/dosen/check-email", response_model=DosenCheckEmailResponse, tags=["Authentication"])
def check_dosen_email(
    email: str = Query(..., min_length=1, description="Email dosen yang akan dicek."),
    dosen_service: DosenService = Depends(get_dosen_service),
) -> DosenCheckEmailResponse:
    """Check whether a lecturer email is already registered."""
    return dosen_service.check_email_registered(email)


@router.post(
    "/auth/dosen/register",
    response_model=DosenRegisterResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Authentication"],
)
def register_dosen(
    payload: DosenRegisterRequest,
    dosen_service: DosenService = Depends(get_dosen_service),
) -> DosenRegisterResponse:
    """Register a new lecturer account linked to Supabase Auth and `dosen` table."""
    return dosen_service.register(payload)


@router.post("/auth/dosen/login", response_model=DosenLoginResponse, tags=["Authentication"])
def login_dosen(
    payload: DosenLoginRequest,
    dosen_service: DosenService = Depends(get_dosen_service),
) -> DosenLoginResponse:
    """Authenticate lecturer email and password and return a Bearer JWT token."""
    return dosen_service.login(payload)


@router.put(
    "/auth/dosen/change-password",
    response_model=MessageResponse,
    tags=["Authentication"],
    summary="Ubah password dosen",
    description=(
        "Mengubah password dosen di **Supabase Auth** setelah memverifikasi password saat ini. "
        "Wajib menggunakan Bearer token dosen.\n\n"
        'Contoh request body:\n```json\n{"current_password": "dosen123", "new_password": "rahasia456", "confirm_password": "rahasia456"}\n```'
    ),
)
def change_dosen_password(
    payload: DosenChangePasswordRequest,
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
    dosen_service: DosenService = Depends(get_dosen_service),
) -> MessageResponse:
    """Verify the current password and update the lecturer password in Supabase Auth."""
    return dosen_service.change_password(current_dosen, payload)


@router.get("/dosen/dashboard", response_model=DosenDashboardResponse)
def get_dosen_dashboard(
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
    dosen_service: DosenService = Depends(get_dosen_service),
) -> DosenDashboardResponse:
    """Return active classes, schedules, and attendance counts for the signed-in lecturer."""
    return dosen_service.get_dashboard(current_dosen)


@router.get("/dosen/matkul", response_model=DosenMatkulListResponse)
def list_dosen_matkul(
    kelas_id: UUID = Query(..., description="ID kelas yang dipilih dosen."),
    tanggal: date = Query(
        ...,
        description="Tanggal pilihan (YYYY-MM-DD). Dikonversi ke hari jadwal (Senin-Jumat).",
    ),
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
    dosen_service: DosenService = Depends(get_dosen_service),
) -> DosenMatkulListResponse:
    """Return matkul options limited to this lecturer's schedule for the class and date."""
    return dosen_service.list_matkul_options(
        nip=str(current_dosen["nip"]),
        kelas_id=str(kelas_id),
        tanggal_iso=tanggal.isoformat(),
    )


@router.get("/dosen/jadwal/{jadwal_id}/kehadiran", response_model=DosenKehadiranListResponse)
def get_jadwal_kehadiran(
    jadwal_id: UUID,
    tanggal: date | None = Query(
        default=None,
        description="Tanggal sesi (YYYY-MM-DD). Kosong = sesi terakhir jadwal ini.",
    ),
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
    dosen_service: DosenService = Depends(get_dosen_service),
) -> DosenKehadiranListResponse:
    """Return full student roster and attendance statuses for a lecturer session."""
    return dosen_service.get_jadwal_kehadiran(
        jadwal_id=str(jadwal_id),
        nip=str(current_dosen["nip"]),
        tanggal_iso=tanggal.isoformat() if tanggal is not None else None,
    )


@router.post(
    "/dosen/pengajuan/{pengajuan_id}/keputusan",
    response_model=PengajuanDecisionResponse,
)
def decide_pengajuan(
    pengajuan_id: UUID,
    payload: PengajuanDecisionRequest,
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
    pengajuan_service: PengajuanService = Depends(get_pengajuan_service),
) -> PengajuanDecisionResponse:
    """Approve or reject one absence request and store the derived attendance status."""
    return pengajuan_service.decide_pengajuan(
        pengajuan_id=str(pengajuan_id),
        nip=str(current_dosen["nip"]),
        keputusan=payload.keputusan,
        catatan=payload.catatan,
    )


@router.get("/dosen/testing/lokasi-bypass", response_model=DosenTestingToggleResponse)
def get_location_bypass(
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
) -> DosenTestingToggleResponse:
    """Return this lecturer's location-bypass toggle for testing."""
    nip = str(current_dosen["nip"])
    return DosenTestingToggleResponse(
        dosen_nip=nip,
        location_bypass=testing_toggles.is_location_bypass_enabled(nip),
    )


@router.put("/dosen/testing/lokasi-bypass", response_model=DosenTestingToggleResponse)
def set_location_bypass(
    payload: DosenTestingToggleRequest,
    current_dosen: dict[str, Any] = Depends(get_current_dosen),
) -> DosenTestingToggleResponse:
    """Enable/disable this lecturer's location-bypass toggle for testing."""
    nip = str(current_dosen["nip"])
    testing_toggles.set_location_bypass(nip, payload.enabled)
    return DosenTestingToggleResponse(
        dosen_nip=nip,
        location_bypass=testing_toggles.is_location_bypass_enabled(nip),
    )
