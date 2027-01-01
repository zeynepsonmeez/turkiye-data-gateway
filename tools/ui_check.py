"""Checks every page of the web app in a real browser and saves screenshots.

For each page, at phone width (360 px) and desktop width (1280 px), in the light and the
dark theme: no horizontal scrolling, no console errors (a CSP violation is one), and a
screenshot in docs/screenshots/<language>/. Runs in the Playwright image against a running
stack, in Turkish (the default) or English:

    docker build -t tdg-ui-check tools     # once: Playwright's image plus its Python package
    docker run --rm --add-host=host.docker.internal:host-gateway -v "$PWD:/work" -w /work \
        tdg-ui-check python tools/ui_check.py http://host.docker.internal:8080 [tr|en]

Exits non-zero if any check fails.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://localhost:8080"
LANG = sys.argv[2] if len(sys.argv) > 2 else "tr"
# The app picks its language from the browser's (navigator.language).
LOCALE = {"tr": "tr-TR", "en": "en-GB"}[LANG]
OUT = Path("docs/screenshots") / LANG
PAGES = {
    "overview": "/",
    "quakes": "/quakes",
    "fx": "/fx",
    "air": "/air",
    "sources": "/sources",
    "api": "/api",
}
VIEWPORTS = {"phone": (360, 780), "desktop": (1280, 860)}
THEMES = ("light", "dark")


def check_missing_page_chunk(browser) -> list[str]:
    """After a redeploy, an open tab asks for a page chunk that no longer exists.

    The page area must offer a reload, and the header must stay: not a blank screen.
    """
    context = browser.new_context(locale=LOCALE)
    page = context.new_page()
    page.route("**/assets/Quakes-*.js", lambda route: route.abort())
    page.goto(BASE + "/quakes", wait_until="networkidle")
    alert = page.get_by_role("alert")
    problems = []
    try:
        alert.wait_for(timeout=5000)
        if not alert.get_by_role("button").is_visible():
            problems.append("no reload button")
    except Exception:
        problems.append("no error message, the page area stayed empty")
    if not page.get_by_role("navigation").is_visible():
        problems.append("the navigation disappeared")
    context.close()
    status = "FAIL" if problems else "pass"
    print(f"{status}  missing page chunk (after a redeploy)  {'; '.join(problems)}")
    return [f"missing chunk: {p}" for p in problems]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    failures = []
    with sync_playwright() as p:
        # A container reaches the stack over plain HTTP at a non-local name, which browsers
        # do not count as a secure origin, so they would ignore COOP (the server uses
        # HTTPS). Treat it as secure, so the page is checked with its headers in force.
        browser = p.chromium.launch(args=[f"--unsafely-treat-insecure-origin-as-secure={BASE}"])
        for device, (width, height) in VIEWPORTS.items():
            for theme in THEMES:
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    color_scheme=theme,
                    device_scale_factor=2 if device == "phone" else 1,
                    is_mobile=device == "phone",
                    has_touch=device == "phone",
                    locale=LOCALE,
                )
                page = context.new_page()
                errors: list[str] = []
                page.on("console", lambda m: m.type == "error" and errors.append(m.text))
                page.on("pageerror", lambda e: errors.append(str(e)))
                for name, path in PAGES.items():
                    errors.clear()
                    page.goto(BASE + path, wait_until="networkidle")
                    page.wait_for_timeout(1500)  # charts measure themselves, map tiles settle
                    scroll = page.evaluate("document.documentElement.scrollWidth")
                    client = page.evaluate("document.documentElement.clientWidth")
                    shot = OUT / f"{name}-{device}-{theme}.png"
                    page.screenshot(path=str(shot), full_page=device == "phone")
                    problems = []
                    if scroll > client:
                        problems.append(f"scrolls sideways ({scroll} px wide in {client})")
                    problems += [f"console: {e[:160]}" for e in errors]
                    status = "FAIL" if problems else "pass"
                    print(f"{status}  {name:9} {device:7} {theme:5}  {'; '.join(problems)}")
                    failures += [f"{name} {device} {theme}: {x}" for x in problems]
                context.close()
        failures += check_missing_page_chunk(browser)
        browser.close()
    print(f"\n{len(failures)} problem(s); screenshots in {OUT}/")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
