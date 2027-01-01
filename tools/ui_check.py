"""Checks every page of the web app in a real browser and saves screenshots.

For each page, at phone width (360 px) and desktop width (1280 px), in the light and the
dark theme: no horizontal scrolling, no console errors (a CSP violation is one), and a
screenshot in docs/screenshots/<language>/. Then an accessibility audit with axe-core
(WCAG 2.1 A and AA rules; a serious or critical violation fails), written to
docs/accessibility/, and a keyboard check of the skip link. Runs in the Playwright image
against a running stack, in Turkish (the default) or English:

    docker build -t tdg-ui-check tools     # once: Playwright's image plus its Python package
    docker run --rm --add-host=host.docker.internal:host-gateway -v "$PWD:/work" -w /work \
        tdg-ui-check python tools/ui_check.py http://host.docker.internal:8080 [tr|en]

Exits non-zero if any check fails.
"""

import json
import sys
from collections import Counter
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
AXE = Path("/opt/axe/axe.min.js")  # in the tools/Dockerfile image, checksum-verified
WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
BLOCKING = {"serious", "critical"}
SKIP_LINK = {"tr": "İçeriğe geç", "en": "Skip to content"}[LANG]


def check_accessibility(browser) -> list[str]:
    """axe-core on every page, width and theme; serious or critical violations fail.

    axe is injected as a script, which the site's CSP (rightly) forbids, so this audit
    uses its own context with the CSP bypassed; the checks above run with it in force.
    """
    if not AXE.exists():
        print("skip  accessibility audit: axe-core not found (build tools/Dockerfile)")
        return []
    report, failures = [], []
    for device, (width, height) in VIEWPORTS.items():
        for theme in THEMES:
            context = browser.new_context(
                viewport={"width": width, "height": height}, color_scheme=theme,
                locale=LOCALE, bypass_csp=True,
            )
            page = context.new_page()
            for name, path in PAGES.items():
                page.goto(BASE + path, wait_until="networkidle")
                page.wait_for_timeout(1000)
                page.add_script_tag(path=str(AXE))
                result = page.evaluate(
                    "tags => axe.run(document, {runOnly: {type: 'tag', values: tags}})", WCAG
                )
                violations = [
                    {"id": v["id"], "impact": v["impact"], "help": v["help"], "nodes": len(v["nodes"])}
                    for v in result["violations"]
                ]
                blocking = [v for v in violations if v["impact"] in BLOCKING]
                report.append({
                    "page": name, "device": device, "theme": theme,
                    "rules_passed": len(result["passes"]), "violations": violations,
                })
                status = "FAIL" if blocking else "pass"
                others = len(violations) - len(blocking)
                detail = "; ".join(f"{v['impact']} {v['id']} ({v['nodes']})" for v in blocking)
                print(f"{status}  a11y {name:9} {device:7} {theme:5}  "
                      f"{len(result['passes'])} rules passed, {others} minor/moderate  {detail}")
                failures += [f"a11y {name} {device} {theme}: {v['id']}" for v in blocking]
            context.close()
    impacts = Counter(v["impact"] for row in report for v in row["violations"])
    out = Path("docs/accessibility")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"axe-{LANG}.json").write_text(json.dumps({
        "tool": "axe-core 4.14.1", "rules": WCAG, "language": LANG,
        "checked": len(report), "violations_by_impact": dict(impacts), "pages": report,
    }, indent=1, ensure_ascii=False))
    return failures


def check_keyboard(browser) -> list[str]:
    """The first Tab reaches the skip link, and following it moves focus to the content."""
    context = browser.new_context(locale=LOCALE)
    page = context.new_page()
    page.goto(BASE + "/", wait_until="networkidle")
    page.keyboard.press("Tab")
    first = page.evaluate("document.activeElement.textContent.trim()")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    target = page.evaluate("document.activeElement.id")
    context.close()
    problems = []
    if first != SKIP_LINK:
        problems.append(f"the first Tab reached {first!r}, not the skip link")
    if target != "main":
        problems.append(f"the skip link moved focus to {target!r}, not the content")
    print(f"{'FAIL' if problems else 'pass'}  keyboard: skip link  {'; '.join(problems)}")
    return [f"keyboard: {p}" for p in problems]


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
        failures += check_keyboard(browser)
        failures += check_accessibility(browser)
        browser.close()
    print(f"\n{len(failures)} problem(s); screenshots in {OUT}/")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
