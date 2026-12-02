"""Admin-only routes for managing student records (`/admin/mahasiswa`)."""

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_admin, get_mahasiswa_service
from app.schemas.auth import MessageResponse
from app.schemas.mahasiswa import (
    MahasiswaListResponse,
    MahasiswaMutationResponse,
    MahasiswaUpdateRequest,
)
from app.services.mahasiswa_service import MahasiswaService

router = APIRouter(prefix="/admin/mahasiswa", tags=["Admin Mahasiswa"])


@router.get("", response_model=MahasiswaListResponse)
def list_admin_mahasiswa(
    search: str | None = Query(default=None, max_length=100),
    kelas_id: str | None = Query(default=None),
    _: dict[str, Any] = Depends(get_current_admin),
    mahasiswa_service: MahasiswaService = Depends(get_mahasiswa_service),
) -> MahasiswaListResponse:
    """List students for admin management with optional search and class filter."""
    return mahasiswa_service.list_students(kelas_id=kelas_id, search=search)


@router.put("/{nim}", response_model=MahasiswaMutationResponse)
def update_admin_mahasiswa(
    nim: str,
    payload: MahasiswaUpdateRequest,
    _: dict[str, Any] = Depends(get_current_admin),
    mahasiswa_service: MahasiswaService = Depends(get_mahasiswa_service),
) -> MahasiswaMutationResponse:
    """Update a student record (including class) with an admin token."""
    return mahasiswa_service.update_profile(nim, payload)


@router.delete("/{nim}", response_model=MessageResponse)
def delete_admin_mahasiswa(
    nim: str,
    _: dict[str, Any] = Depends(get_current_admin),
    mahasiswa_service: MahasiswaService = Depends(get_mahasiswa_service),
) -> MessageResponse:
    """Delete a student record, its face embeddings, and linked Auth user."""
    return mahasiswa_service.delete_student(nim)
