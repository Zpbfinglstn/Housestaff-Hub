from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from services import storage
from services.uploads import STORED_NAME

router = APIRouter()


@router.get("/{name}")
def get_file(name: str):
    """Serve an uploaded PDF. Only names this app generated can match."""
    path = storage.library_dir() / name if STORED_NAME.fullmatch(name) else None
    if path is None or path.is_symlink() or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(
        path, media_type="application/pdf", filename=name, content_disposition_type="inline"
    )
