"""Make the `dokumen-pengajuan` Storage bucket publicly readable.

Public object URLs never expire, so attendance letters keep working for images
and PDFs without authentication. Existing objects become readable as soon as
the bucket is public, so this also fixes documents uploaded before the change.

Usage:
    python -m scripts.make_pengajuan_bucket_public --dry-run
    python -m scripts.make_pengajuan_bucket_public
"""

import argparse
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.config import get_settings
from app.db.session import get_supabase_client


def run(dry_run: bool = False) -> None:
    """Ensure the absence-document bucket is public, idempotently."""
    settings = get_settings()
    bucket = settings.storage_bucket_pengajuan
    storage = get_supabase_client(settings).storage

    info = storage.get_bucket(bucket)
    is_public = info.get("public") if isinstance(info, dict) else info.public
    print(f"{bucket}: public={is_public}")
    if is_public:
        print("Bucket sudah publik. Tidak ada perubahan.")
        return

    if dry_run:
        print(f"[dry-run] Akan menjadikan '{bucket}' publik.")
        return

    storage.update_bucket(bucket, {"public": True})
    info = storage.get_bucket(bucket)
    is_public = info.get("public") if isinstance(info, dict) else info.public
    if not is_public:
        raise SystemExit(f"Gagal menjadikan bucket '{bucket}' publik.")
    print(f"{bucket}: public={is_public}. URL dokumen lama dan baru kini permanen.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan rencana tanpa mengubah.")
    args = parser.parse_args()
    run(dry_run=args.dry_run)
