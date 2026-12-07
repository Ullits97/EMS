"""Security hardening helpers (see docs/security-review.md).

Kept out of api/main.py so the hot file only carries small hook lines.
"""

from __future__ import annotations

import base64
import hashlib
import re
from functools import lru_cache
from pathlib import Path

_INLINE_SCRIPT_RE = re.compile(r"<script>(.*?)</script>", re.S)


@lru_cache(maxsize=8)
def _inline_script_hashes(path: str, mtime_ns: int) -> tuple[str, ...]:
    text = Path(path).read_text(encoding="utf-8")
    return tuple(
        "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"
        for body in _INLINE_SCRIPT_RE.findall(text)
    )


def static_page_csp(path: Path) -> str:
    """Strict Content-Security-Policy for a self-contained static page
    (admin inbox): only its own inline scripts (by hash) may run, it may only
    talk to this origin, and it can't be framed or have its forms/base
    redirected. Inline styles stay allowed (the page uses a style attribute)."""
    hashes = _inline_script_hashes(str(path), path.stat().st_mtime_ns)
    return "; ".join(
        (
            "default-src 'none'",
            "script-src " + (" ".join(hashes) or "'none'"),
            "style-src 'unsafe-inline'",
            "img-src 'self' data:",
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        )
    )
