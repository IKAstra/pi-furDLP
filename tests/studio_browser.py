"""Headless checks on file:// with networking disabled. Requires Playwright + Chrome.

    python tests/studio_browser.py [--screenshots]
"""
from pathlib import Path
import json
import sys
import time
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SNAPS = ROOT / "docs" / "images"


def shoot(page, name):
    if "--screenshots" in sys.argv:
        SNAPS.mkdir(exist_ok=True)
        page.wait_for_timeout(810)
        page.screenshot(path=SNAPS / f"{name}.png", full_page=True)


def until(page, expression, arg=None):
    deadline = time.monotonic()+15
    while not page.evaluate(expression, arg):
        if time.monotonic()>deadline:
            raise TimeoutError((expression, page.inner_text("#toast")))
        page.wait_for_timeout(60)


def wait_load(page, name):
    until(page, """name=>document.querySelector('#progress').hidden &&
        document.querySelector('#filename').textContent===name&&
        document.querySelector('#ratio').textContent.includes('%')""", arg=name)


def check(page):
    url = (ROOT / "FurDLP-Studio.html").as_uri()
    page.goto(url)
    wait_load(page, "Helix.stl")
    page.wait_for_timeout(600)
    assert not page.locator("#fallback").is_visible()
    assert page.inner_text("#stage") == "蓝光曝光"
    assert page.inner_text("#layer-count") == "144"
    shoot(page, "demo")
    page.click("#tour")
    page.click("#story-play")
    assert page.inner_text("#story-num") == "01"
    page.click("#story-next")
    assert page.inner_text("#story-num") == "02"
    page.click("#story-next")
    assert page.inner_text("#story-num") == "03"
    page.keyboard.press("Escape")
    assert page.locator("#story").is_hidden()
    assert page.inner_text("#stage") == "蓝光曝光"
    page.click("#play")
    until(page, "!document.querySelector('#stage').textContent.includes('曝光')")
    page.click("#interlock")
    assert page.inner_text("#stage") == "已停机"
    assert page.is_disabled("#play")
    page.click("#clear-fault")
    assert page.inner_text("#elapsed") == "00:00:00"
    page.click("#phases button:nth-child(5)")
    assert page.inner_text("#stage") == "蓝光曝光"
    page.click("#next")
    assert page.inner_text("#layer-now") == "002"
    page.click("#prev")
    page.click("#cameras [data-view=plate]")
    page.wait_for_timeout(880)
    page.click("#edit")
    assert page.input_value("#opt-bottom") == "8"
    page.click("#example")
    wait_load(page, "Helix.stl")
    shoot(page, "slice")
    page.click("#section")
    page.click("#zoom")
    assert page.is_visible("#full-mask")
    with page.expect_download() as dl:
        page.click("#save-png")
    assert dl.value.path().read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    page.click("#close")
    page.click("#section")
    page.click("#option-tabs [data-form=place]")
    page.fill("#opt-scale", "210")
    page.press("#opt-scale", "Enter")
    page.wait_for_selector("#problem")
    assert page.is_disabled("#export")
    page.click("#fit")
    page.wait_for_selector("#problem", state="hidden")
    page.click("#option-tabs [data-form=motion]")
    page.fill("#opt-down", "88")
    page.press("#opt-down", "Enter")
    until(page, "!document.querySelector('#export').disabled")
    page.set_input_files("#file", EXAMPLES / "demo.stl")
    wait_load(page, "demo.stl")
    page.fill("#opt-h", "0.05")
    page.press("#opt-h", "Enter")
    until(page, "document.querySelector('#layer-count').textContent==='20'")
    with page.expect_download() as download:
        page.click("#export")
    from furdlp.card import verify_card
    report = verify_card(download.value.path())
    assert report["layers"] == 20 and report["params"][8] == 88000
    page.set_input_files("#file", EXAMPLES / "DEMO.FDP")
    wait_load(page, "DEMO.FDP")
    assert page.is_visible("#readonly")
    assert page.inner_text("#layer-count") == "20"
    page.click("#demo-link")
    page.click("#tabs [data-page=level]")
    page.click("#cal-tabs [data-cal=level]")
    shoot(page, "level")
    assert page.inner_text("#spread") == "200 μm"
    page.click("#reset-level")
    assert page.inner_text("#spread") == "0 μm"
    page.click("#cal-tabs [data-cal=home]")
    assert page.is_visible("#home-z")
    page.click("#phases button:nth-child(4)")
    assert page.inner_text("#home-stage") == "抵达液面"
    page.click("#cal-tabs [data-cal=optic]")
    for axis in ["x","y"]:
        page.fill("#measured-"+axis, "37.5")
    assert page.inner_text("#optical-result") == "50 × 50 mm"
    assert page.is_disabled("#apply-optics")  # a finished card is immutable
    with page.expect_download() as dl:
        page.click("#target")
    from PIL import Image
    with Image.open(dl.value.path()) as im:
        assert im.size == (1920,1080)
    page.click("#cal-tabs [data-cal=focus]")
    for key,reading in zip(("tl","tr","bl","br"),(-.02,.04,-.04,.02)):
        page.fill("#focus-"+key,str(reading))
    assert page.inner_text("#focus-residual")=="0 μm"
    assert page.inner_text("#focus-a").startswith("降 ")
    assert page.inner_text("#focus-b").startswith("升 ")
    assert page.locator("#cameras [data-view=cradle]").evaluate("el=>el.classList.contains('active')")
    page.locator("#focus-br").blur()
    shoot(page,"focus")
    page.fill("#focus-tr","0.08")
    assert page.inner_text("#focus-residual")=="10 μm"
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"broken.FDP"
        path.write_bytes((EXAMPLES / "DEMO.FDP").read_bytes()[:-1])
        page.set_input_files("#file", path)
        until(page, "document.querySelector('#toast').textContent.includes('截断')")
        assert page.inner_text("#filename") == "DEMO.FDP"
    page.reload()
    wait_load(page, "Helix.stl")
    page.set_viewport_size(dict(width=800,height=480))
    page.click("#tabs [data-page=slice]")
    page.wait_for_timeout(350)
    assert page.evaluate("document.documentElement.scrollWidth<=800 && document.documentElement.scrollHeight<=480")
    assert page.evaluate("document.querySelector('aside').scrollHeight<=432")
    assert page.locator("#opt-d").bounding_box()["y"] < page.locator("#export").bounding_box()["y"]-32
    shoot(page,"touch")
    page.click("#tabs [data-page=demo]")
    page.set_viewport_size(dict(width=390,height=844))
    page.wait_for_timeout(400)
    assert page.evaluate("document.documentElement.scrollWidth<=390")
    shoot(page, "mobile")
    page.click("#tabs [data-page=slice]")
    assert page.evaluate("document.documentElement.scrollWidth<=390")
    page.click("#export")
    page.click("#cancel")
    assert page.locator("#progress").is_hidden()


def touch_and_recipes(browser):
    page=browser.new_page(viewport=dict(width=800,height=480),has_touch=True,offline=True)
    page.set_default_timeout(15000)
    page.goto((ROOT/"FurDLP-Studio.html").as_uri()+"#slice")
    wait_load(page,"Helix.stl")
    page.tap("#opt-h")
    assert page.is_visible("#pad")
    for key in ("0",".","0","8"):
        page.tap(f'#pad [data-key="{key}"]')
    assert page.inner_text("#pad output")=="0.08"
    shoot(page,"keypad")
    page.tap("#pad-apply")
    until(page,"document.querySelector('#layer-count').textContent==='180'")
    page.tap("#recipe")
    page.tap("#recipe-pin")
    assert "已保存" in page.inner_text("#recipe-note")
    with page.expect_download() as saved:
        page.tap("#recipe-out")
    from furdlp.models import SliceSettings,strict_dataclass
    cfg=strict_dataclass(SliceSettings,json.loads(saved.value.path().read_text(encoding="utf-8")))
    cfg.validate()
    assert cfg.layer_height_mm==.08
    page.set_input_files("#recipe-file",ROOT/"profiles"/"slicing.example.json")
    until(page,"document.querySelector('#layer-count').textContent==='288'")
    page.reload()
    wait_load(page,"Helix.stl")
    assert page.input_value("#opt-h")=="0.08"
    page.tap("#recipe")
    page.tap("#recipe-forget")
    page.tap("#recipe-close")
    page.tap("#opt-h")
    page.tap("#pad-cancel")
    assert page.input_value("#opt-h")=="0.08"
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport=dict(width=1440,height=900), offline=True)
        page.set_default_timeout(15000)
        errors, remote = [], []
        page.on("pageerror", lambda err: errors.append(str(err)[:200]))
        page.on("request", lambda req: remote.append(req.url) if req.url.startswith("http") else None)
        try:
            check(page)
            touch_and_recipes(browser)
        finally:
            browser.close()
        assert not errors, errors
        assert not remote, remote
        print("OK: offline WebGL, imports, file integrity, calibration, preview, interlock, slicing, downloads & mobile")
