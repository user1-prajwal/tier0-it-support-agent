"""Serves the static UI (three small pages and a document viewer, no build step).

The files live in `static/` at the repository root. Every response from here carries the
security headers in app/ui_headers.py.
"""

from pathlib import Path

from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from app.ui_headers import SECURITY_HEADERS

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class UiFiles(StaticFiles):
    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers.update(SECURITY_HEADERS)
        return response