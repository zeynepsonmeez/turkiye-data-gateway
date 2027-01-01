"""The interactive API reference at /docs.

FastAPI's built-in page loads Swagger UI from a CDN without Subresource Integrity and
without a Content-Security-Policy. This page pins one Swagger UI release, checks both files
against their SHA-384 digests, and its Content-Security-Policy allows exactly these two
files (by full URL, not the whole CDN) and one inline script, by hash.

To upgrade Swagger UI, change VERSION and recompute the two digests:
    curl -s https://cdn.jsdelivr.net/npm/swagger-ui-dist@<v>/<file> \
        | openssl dgst -sha384 -binary | openssl base64 -A
"""

import base64
import hashlib

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

VERSION = "5.36.0"
CDN = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{VERSION}"
SCRIPT_SRI = "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+"
STYLE_SRI = "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc"

SCRIPT_URL = f"{CDN}/swagger-ui-bundle.js"
STYLE_URL = f"{CDN}/swagger-ui.css"

INIT_SCRIPT = (
    'window.ui = SwaggerUIBundle({url: "/openapi.json", dom_id: "#swagger-ui", '
    "deepLinking: true, presets: [SwaggerUIBundle.presets.apis], layout: 'BaseLayout'});"
)
INIT_HASH = base64.b64encode(hashlib.sha256(INIT_SCRIPT.encode()).digest()).decode()

CSP = "; ".join(
    [
        "default-src 'none'",
        f"script-src {SCRIPT_URL} 'sha256-{INIT_HASH}'",
        f"style-src {STYLE_URL}",
        "img-src 'self' data:",
        "font-src data:",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)

PAGE = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>API reference · Türkiye Data Gateway</title>
    <link rel="stylesheet" href="{STYLE_URL}" integrity="{STYLE_SRI}"
          crossorigin="anonymous" referrerpolicy="no-referrer">
  </head>
  <body>
    <div id="swagger-ui"></div>
    <script src="{SCRIPT_URL}" integrity="{SCRIPT_SRI}"
            crossorigin="anonymous" referrerpolicy="no-referrer"></script>
    <script>{INIT_SCRIPT}</script>
  </body>
</html>
"""

router = APIRouter(include_in_schema=False)


@router.get("/docs", response_class=HTMLResponse)
def api_reference() -> HTMLResponse:
    return HTMLResponse(PAGE, headers={"Content-Security-Policy": CSP})
