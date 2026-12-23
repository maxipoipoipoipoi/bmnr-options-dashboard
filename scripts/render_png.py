"""
Render an HTML file to a crisp 2x Retina full-page PNG using Playwright Chromium
(cross-platform: works identically on GitHub Actions Ubuntu with fonts-noto-cjk
and on local Windows/macOS).
"""
import os
import shutil
import sys
from playwright.sync_api import sync_playwright

def render_html_to_png(html_path: str, png_path: str, viewport_width: int = 1860):
    abs_html = os.path.abspath(html_path)
    abs_png = os.path.abspath(png_path)
    os.makedirs(os.path.dirname(abs_png), exist_ok=True)
    file_url = "file:///" + abs_html.replace("\\", "/")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-gpu"])
        context = browser.new_context(
            viewport={"width": viewport_width, "height": 1200},
            device_scale_factor=2,
        )
        page = context.new_page()
        page.goto(file_url, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(400)
        page.screenshot(path=abs_png, full_page=True)
        browser.close()

    size_kb = os.path.getsize(abs_png) / 1024.0
    print(f"Rendered 2x full-page PNG: {abs_png} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python scripts/render_png.py <input.html> <output.png> [width]")
        sys.exit(1)
    width = int(sys.argv[3]) if len(sys.argv) >= 4 else 1860
    render_html_to_png(sys.argv[1], sys.argv[2], width)
