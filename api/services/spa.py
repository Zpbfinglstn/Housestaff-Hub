"""Serves the built frontend (STATIC_DIR) with history fallback."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from services.access_policy import SPA_ROUTE
from services.auth_service import StartupError


def mount_spa(app: FastAPI, static_dir: str) -> None:
    """Register the catch-all. Call last: it matches every remaining GET."""
    root = Path(static_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        raise StartupError(f"Refusing to start: STATIC_DIR has no index.html ({root}).")

    @app.get(SPA_ROUTE, include_in_schema=False)
    def spa(spa_path: str):
        parts = [part for part in spa_path.split("/") if part]
        if parts[:1] == ["api"] or any(part.startswith(".") for part in parts):
            raise HTTPException(status_code=404, detail="Not found")
        try:
            # resolve() follows symlinks, so links out of the build are refused too.
            candidate = root.joinpath(*parts).resolve()
            servable = candidate.is_relative_to(root) and candidate.is_file()
        except (OSError, ValueError):  # e.g. NUL byte or over-long name
            raise HTTPException(status_code=404, detail="Not found")

        if servable and candidate != index:
            hashed = parts[0] == "assets"  # Vite puts a content hash in these names
            cache = "public, max-age=31536000, immutable" if hashed else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        if parts and "." in parts[-1] and candidate != index:
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
