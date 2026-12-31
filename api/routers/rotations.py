import csv

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from crud import rotations as crud_rotations
from crud import settings as crud_settings
from database import get_db
from schemas import (
    EmptyRotationResponse,
    RotationScheduleResponse,
    RotationUploadResponse,
)
from services import phi_guard
from services.rotation_parser import parse_rotation_csv, sample_csv
from services.uploads import iter_capped

router = APIRouter()

_MAX_CSV_BYTES = 2 * 1024 * 1024


@router.get("", response_model=None)
def get_rotations(db: Session = Depends(get_db)):
    """Return the stored rotation schedule, or an empty marker when none exists."""
    schedule = crud_rotations.get_current_schedule(db)
    if not schedule:
        return EmptyRotationResponse(has_schedule=False)

    payload = crud_rotations.load_payload(schedule)
    return RotationScheduleResponse(
        month_label=schedule.month_label,
        start_date=payload["start_date"],
        end_date=payload["end_date"],
        years=payload["years"],
        source_filename=schedule.source_filename,
        uploaded_at=schedule.uploaded_at,
        fellows=payload["fellows"],
        entries=payload["entries"],
    )


@router.get("/sample.csv", response_class=Response)
def rotation_sample():
    """An example of the format, with the dates of this week and the next."""
    return Response(content=sample_csv(), media_type="text/csv", headers={
        "Content-Disposition": "attachment; filename=rotation-schedule-example.csv"})


@router.post("/upload", response_model=RotationUploadResponse)
def upload_rotation_schedule(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="Only CSV files are accepted")
    # Uploaded file names are user-authored text: strict PHI tier.
    phi_guard.require_clean(file.filename, phi_guard.STRICT)
    if len(file.filename) > 255:
        raise HTTPException(status_code=422, detail="The file name is too long")

    raw = b"".join(iter_capped(file, _MAX_CSV_BYTES))
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # The sample export is cp1252-encoded; tolerate it rather than failing.
        content = raw.decode("cp1252", errors="replace")

    try:
        payload = parse_rotation_csv(content)
    except csv.Error:
        raise HTTPException(status_code=400, detail="This file is not a valid CSV")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Rotation CSV cells are user-authored text: strict PHI tier.
    # The parser splits "MRN (123)" and "MRN/123" into two values, and the page
    # shows them side by side, so the parts are checked together.
    cells = {
        text
        for entry in payload["entries"]
        for text in (
            f"{entry['fellow_name']} {entry['rotation'] or ''}",
            f"{entry['am'] or ''} {entry['pm'] or ''}",
        )
    }
    phi_guard.check_all(cells, phi_guard.STRICT)

    repeated = payload.pop("repeated_rows")  # about the file, not the schedule
    crud_rotations.replace_schedule(db, payload, source_filename=file.filename)

    words = crud_settings.trainee_words(db)
    people = len(payload["fellows"])
    message = (f"Loaded {payload['month_label']} · {people} "
               f"{words['one'] if people == 1 else words['many']}")
    if repeated:
        message += (". 1 row repeated another row and was" if repeated == 1
                    else f". {repeated} rows repeated other rows and were") + " counted once"
    return RotationUploadResponse(
        message=message,
        month_label=payload["month_label"],
        fellow_count=len(payload["fellows"]),
        entry_count=len(payload["entries"]),
    )