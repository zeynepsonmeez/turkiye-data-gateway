import base64
import hashlib
import re

from fastapi.testclient import TestClient

from app.docs import INIT_SCRIPT, SCRIPT_SRI, STYLE_SRI
from app.main import app

client = TestClient(app)


def test_docs_load_swagger_ui_with_subresource_integrity() -> None:
    page = client.get("/docs")

    assert page.status_code == 200
    assert f'integrity="{SCRIPT_SRI}"' in page.text
    assert f'integrity="{STYLE_SRI}"' in page.text
    assert page.text.count('crossorigin="anonymous"') == 2


def test_docs_csp_allows_only_the_page_s_own_inline_script() -> None:
    csp = client.get("/docs").headers["content-security-policy"]

    digest = base64.b64encode(hashlib.sha256(INIT_SCRIPT.encode()).digest()).decode()
    assert f"'sha256-{digest}'" in csp
    assert "unsafe-inline" not in csp
    assert "unsafe-eval" not in csp
    assert "frame-ancestors 'none'" in csp


def test_the_inline_script_on_the_page_is_the_hashed_one() -> None:
    inline = re.findall(r"<script>(.*?)</script>", client.get("/docs").text, re.S)
    assert inline == [INIT_SCRIPT]


def test_openapi_schema_is_still_published() -> None:
    assert client.get("/openapi.json").json()["info"]["title"] == "Türkiye Data Gateway"
