"""Export the native Windows resource after changing the gallery's vector mark."""
from io import BytesIO
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
MARK = ROOT / "src/organizer/web/static/lpo.svg"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 64, "height": 64}, device_scale_factor=16)
        page.set_content('<style>body{margin:0}</style>' + MARK.read_text(encoding="utf8"))
        png = page.screenshot(omit_background=True)
        browser.close()
    with Image.open(BytesIO(png)) as icon:
        icon.save(ROOT / "packaging/lpo.ico", sizes=[(n, n) for n in SIZES])
