import base64
import hashlib
import re

from fastapi.testclient import TestClient

from app.docs import INIT_SCRIPT, SCRIPT_SRI, SCRIPT_URL, STYLE_SRI, STYLE_URL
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


def test_docs_csp_allows_the_two_files_not_the_whole_cdn() -> None:
    # Found in a second review: script-src allowed every file on cdn.jsdelivr.net.
    directives = dict(
        d.strip().split(" ", 1)
        for d in client.get("/docs").headers["content-security-policy"].split(";")
    )
    assert directives["script-src"].split()[0] == SCRIPT_URL
    assert directives["style-src"] == STYLE_URL
    for directive in directives.values():
        assert not re.search(r"https://cdn\.jsdelivr\.net/?(\s|$)", directive)


def test_the_inline_script_on_the_page_is_the_hashed_one() -> None:
    inline = re.findall(r"<script>(.*?)</script>", client.get("/docs").text, re.S)
    assert inline == [INIT_SCRIPT]


def test_openapi_schema_is_still_published() -> None:
    assert client.get("/openapi.json").json()["info"]["title"] == "Türkiye Data Gateway"
