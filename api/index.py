"""The whole API as one Vercel Function. vercel.json sends /api/* here; the CDN serves the pages."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
# Only Vercel runs this file, so its forwarded address is the one to count, whatever the project's
# "system environment variables" setting says. Without it every visitor would share one limit.
os.environ.setdefault("VERCEL", "1")

from firelens.api import create_app  # noqa: E402

app = create_app()
