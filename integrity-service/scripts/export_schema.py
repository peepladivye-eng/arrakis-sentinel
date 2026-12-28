import json

from sentinel_integrity.api import app
from sentinel_integrity.config import ROOT

(ROOT / "artifacts" / "schema").mkdir(parents=True, exist_ok=True)
(ROOT / "artifacts" / "schema" / "openapi.json").write_text(json.dumps(app.openapi(), indent=1))
