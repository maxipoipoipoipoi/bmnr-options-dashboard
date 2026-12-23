"""
Telegram notification helper for both:
  1. BMNR Fusion Full-Ecosystem Dashboard (sendPhoto inline preview + sendDocument lossless 2x PNG)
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
        json={"chat_id": chat_id, "text": text, "parse_mode": parse_mode, "disable_web_page_preview": True},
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

    if send_lossless_doc:
        url_doc = f"https://api.telegram.org/bot{token}/sendDocument"
        with open(png_path, "rb") as f:
            r2 = requests.post(
                url_doc,
                data={"chat_id": chat_id, "caption": "📎 2× 高清无损原图（点开放大查看全表细节）"},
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
    if len(sys.argv) < 4 or sys.argv[1] != "dashboard":
        print("Usage: python scripts/send_telegram.py dashboard <fusion_json> <png_path>")
        sys.exit(0)

    data_json, png_path = sys.argv[2], sys.argv[3]
    with open(data_json, "r", encoding="utf-8") as f:
        d = json.load(f)

    mnav_m = d.get("mnav", {})
    tot_oi = d.get("total_oi", 0)
    tot_vol = d.get("total_vol", 0)
    tot_chg = d.get("total_oi_chg")
    vol_c = d.get("total_vol_call", 0)
    vol_p = d.get("total_vol_put", 0)
    vol_pc = vol_p / vol_c if vol_c else 0.0
    n_exp = d.get("total_expiries", 0)
    pos_g = d.get("pos_gamma_count", 0)
    pages_url = os.environ.get("PAGES_URL", "").strip()
    chg_txt = f" (日净增 {tot_chg:+,})" if tot_chg is not None else ""

    lines = [
        f"<b>📊 BMNR 双源融合全生态总看板 ({d.get('generated_at_bjt', '')})</b>",
        f"• <b>BMNR</b>: ${d.get('spot', 0):.2f} ({d.get('change_pct', 0):+.2f}%) ｜ <b>ETH</b>: ${float(mnav_m.get('eth_price') or 0):,.0f}",
        f"• <b>mNAV</b>: {float(mnav_m.get('mnav') or 0):.3f}× ({mnav_m.get('discount_pct', '—')}) ｜ <b>NAV/股</b>: ${float(mnav_m.get('value_per_share') or 0):.2f}",
        f"• <b>全{n_exp}期持仓</b>: {tot_oi/1e4:.2f}万{chg_txt} ｜ <b>正Gamma</b>: {pos_g}/{n_exp}",
        f"• <b>当日成交</b>: {tot_vol/1e4:.2f}万 (P/C {vol_pc:.2f}) ｜ <b>IV/HV</b>: {d.get('iv30',0):.1f}% / {d.get('hv30',0):.1f}%",
    ]
    if pages_url:
        lines.append(f"🌐 <a href=\"{pages_url}\">期权融合总看板</a> ｜ <a href=\"{pages_url.rstrip('/')}/mnav.html\">实时 mNAV 监控</a>")

    send_dashboard_png(png_path, "\n".join(lines), send_lossless_doc=True)


if __name__ == "__main__":
    main()
