"""Write the OpenAPI schema to frontend/openapi.json without starting the server or
loading models. The frontend then generates its types:  cd frontend; npm run gen:api

    python -m backend.scripts.export_openapi
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("LOAD_MODELS", "false")

from backend.app.main import app  # noqa: E402
from backend.app.settings import ROOT  # noqa: E402

out = ROOT / "frontend" / "openapi.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
print(f"wrote {out}")
