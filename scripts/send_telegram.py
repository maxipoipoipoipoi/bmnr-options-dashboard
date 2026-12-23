"""
Telegram notification helper for both:
  1. BMNR Full-Ecosystem Dashboard (sendPhoto inline preview + sendDocument lossless 2x PNG)
  2. Real-time BMNR mNAV Tracker alerts (clean text message with GitHub Pages link)

Credentials read safely from environment variables (GitHub Repository Secrets):
  - TELEGRAM_BOT_TOKEN
  - TELEGRAM_CHAT_ID
  - PAGES_URL (optional, e.g. https://<user>.github.io/<repo>/)
"""
import json
import os
import sys
import requests


def get_tg_creds():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return token, chat_id


def send_text(text: str, parse_mode: str = "HTML") -> bool:
    token, chat_id = get_tg_creds()
    if not token or not chat_id:
        print("[Telegram] Skipped (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not configured).")
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    r = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        },
        timeout=20,
    )
    if not r.ok:
        print(f"[Telegram] sendMessage failed ({r.status_code}): {r.text[:300]}", file=sys.stderr)
        return False
    print("[Telegram] Text message sent successfully.")
    return True


def send_dashboard_png(png_path: str, caption: str, send_lossless_doc: bool = True) -> bool:
    token, chat_id = get_tg_creds()
    if not token or not chat_id:
        print("[Telegram] Skipped (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not configured).")
        return False
    if not os.path.exists(png_path):
        print(f"[Telegram] PNG not found: {png_path}", file=sys.stderr)
        return False

    # 1. Send inline photo preview with KPI caption (max caption 1024 chars)
    url_photo = f"https://api.telegram.org/bot{token}/sendPhoto"
    with open(png_path, "rb") as f:
        r = requests.post(
            url_photo,
            data={"chat_id": chat_id, "caption": caption[:1020], "parse_mode": "HTML"},
            files={"photo": (os.path.basename(png_path), f, "image/png")},
            timeout=60,
        )
    if r.ok:
        print("[Telegram] Inline preview photo sent.")
    else:
        print(f"[Telegram] sendPhoto warning ({r.status_code}): {r.text[:300]}", file=sys.stderr)

    # 2. Send uncompressed 2x Retina PNG document for crisp mobile zooming
    if send_lossless_doc:
        url_doc = f"https://api.telegram.org/bot{token}/sendDocument"
        with open(png_path, "rb") as f:
            r2 = requests.post(
                url_doc,
                data={
                    "chat_id": chat_id,
                    "caption": "📎 2× 高清无损原图（点开放大查看全表细节）",
                },
                files={"document": (os.path.basename(png_path), f, "image/png")},
                timeout=60,
            )
        if r2.ok:
            print("[Telegram] Lossless PNG document sent.")
        else:
            print(f"[Telegram] sendDocument failed ({r2.status_code}): {r2.text[:300]}", file=sys.stderr)
            return False
    return True


def main():
    # CLI mode: python scripts/send_telegram.py dashboard <data_json> <png_path>
    if len(sys.argv) < 2:
        print("Usage: python scripts/send_telegram.py dashboard <data_json> <png_path>")
        sys.exit(0)

    mode = sys.argv[1]
    if mode == "dashboard":
        data_json = sys.argv[2]
        png_path = sys.argv[3]
        with open(data_json, "r", encoding="utf-8") as f:
            d = json.load(f)
        ov = d.get("overview", {})
        exps = d.get("expiries", [])
        tot_oi = sum(e["totalCallOI"] + e["totalPutOI"] for e in exps)
        tot_c_chg = sum(e["totalCallOIChg"] for e in exps)
        tot_p_chg = sum(e["totalPutOIChg"] for e in exps)
        tot_vol = sum(e["totalCallVol"] + e["totalPutVol"] for e in exps)
        pages_url = os.environ.get("PAGES_URL", "").strip()

        lines = [
            f"<b>📊 BMNR 全生态白色总看板 ({d.get('fetched_at_bjt', '')})</b>",
            f"• <b>BMNR</b>: ${ov.get('bmnr_price') or '—'} ({ov.get('bmnr_1d', '')}) | <b>ETH</b>: ${ov.get('eth_price') or '—'}",
            f"• <b>mNAV</b>: {ov.get('mnav') or '—'} ({ov.get('nav_disc') or '—'}) | <b>NAV/股</b>: ${ov.get('nav_per_share') or '—'}",
            f"• <b>全{len(exps)}期持仓</b>: {tot_oi/1e4:.2f}万 (日净增 {(tot_c_chg+tot_p_chg):+,} · C {tot_c_chg:+,} / P {tot_p_chg:+,})",
            f"• <b>24H成交</b>: {tot_vol/1e4:.2f}万 | <b>RTH权利金</b>: {ov.get('rth_total_prem', '—')} (Call {ov.get('rth_call_pct', '—')}%)",
        ]
        if pages_url:
            lines.append(f"🌐 交互总看板：<a href=\"{pages_url}\">点击打开 GitHub Pages</a>")
            lines.append(f"📡 实时 mNAV：<a href=\"{pages_url.rstrip('/')}/mnav.html\">查看 mNAV 监控页</a>")

        send_dashboard_png(png_path, "\n".join(lines), send_lossless_doc=True)


if __name__ == "__main__":
    main()
