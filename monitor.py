"""
網站公告監控器：抓取指定網頁區塊，發現新項目時推播到 Telegram。
設定只需改下方 TARGETS。
"""
import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# ===== 只需要改這裡 =====
# name: 自訂名稱；url: 公告頁網址；selector: 每一則公告的 CSS 選擇器
# （在 Chrome 對公告標題按右鍵 → 檢查 → 對該元素右鍵 → Copy → Copy selector，
#   再把其中的 :nth-child(n) 拿掉，讓它能選到「每一則」）
# include（選填）：標題含任一關鍵字才通知；不填 = 所有新公告都通知
# exclude（選填）：標題含任一關鍵字就不通知（優先於 include）
# 關鍵字不分英文大小寫
TARGETS = [
    {
        "name": "屏東客運",
        "url": "https://www.ptbus.com.tw/news_list/0/1",
        "selector": "a.news-area__title-link",
        # 「～)」的全形、半形寫法都算，例如「(12/1～)」「(12/1~)」
        "include": ["～)", "～）", "~)", "~）", "〜)", "〜）"],
    },
    {
        "name": "嘉義縣公車處",
        "url": "https://bus.cyhg.gov.tw/News.aspx?n=4433&sms=17617",
        "selector": "td.CCMS_jGridView_td_Class_0 a",
        "include": ["調整"],
    },
    # 可繼續新增，例如：
    # {"name": "系網", "url": "https://...", "selector": "..."},
]
# ========================

STATE_FILE = "state.json"
TOKEN = os.environ["TG_TOKEN"]
CHAT_ID = os.environ["TG_CHAT_ID"]
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; page-monitor/1.0)"}
TPE = timezone(timedelta(hours=8))


def notify(text: str) -> None:
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": text[:4000], "disable_web_page_preview": True},
        timeout=20,
    )
    r.raise_for_status()


def fetch_items(t: dict) -> list[dict]:
    r = requests.get(t["url"], headers=HEADERS, timeout=30)
    r.raise_for_status()
    r.encoding = r.apparent_encoding  # 避免中文網站亂碼
    soup = BeautifulSoup(r.text, "html.parser")
    items = []
    for el in soup.select(t["selector"]):
        text = " ".join(el.get_text(" ", strip=True).split())
        if not text:
            continue
        a = el if el.name == "a" else el.find("a")
        link = urljoin(t["url"], a["href"]) if a and a.get("href") else t["url"]
        key = hashlib.sha1(f"{text}|{link}".encode()).hexdigest()[:16]
        items.append({"key": key, "text": text, "link": link})
    return items


def matches(t: dict, text: str) -> bool:
    low = text.lower()
    if any(k.lower() in low for k in t.get("exclude", [])):
        return False
    inc = t.get("include", [])
    return not inc or any(k.lower() in low for k in inc)


def safe_fetch(t: dict):
    try:
        items = fetch_items(t)
        if not items:
            raise RuntimeError("選擇器沒有抓到任何項目（網站改版或 selector 有誤）")
        return t, items, None
    except Exception as e:
        return t, None, e


def main() -> int:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        state = {}

    errors = state.setdefault("_errors", {})
    # 同時抓多個網站，監控幾十個也能在一分鐘內跑完
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(safe_fetch, TARGETS))

    for t, items, err in results:
        name = t["name"]
        if err:
            errors[name] = errors.get(name, 0) + 1
            if errors[name] == 3:  # 連續失敗 3 次才通知，避免偶發錯誤洗版
                notify(f"⚠️ 監控異常：{name}\n{err}\n{t['url']}")
            continue

        errors[name] = 0
        seen = set(state.get(name, []))
        new = [i for i in items if i["key"] not in seen and matches(t, i["text"])]

        if name in state and new:  # 第一次執行只建立基準，不通知
            lines = [f"🔔 {name} 有 {len(new)} 則新內容"]
            for i in new[:10]:
                lines.append(f"• {i['text']}\n  {i['link']}")
            notify("\n".join(lines))

        state[name] = list(dict.fromkeys([i["key"] for i in items] + list(seen)))[:500]

    # 每月變動一次，確保 repo 有活動，避免 GitHub 停用排程
    state["_heartbeat"] = datetime.now(TPE).strftime("%Y-%m")

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
