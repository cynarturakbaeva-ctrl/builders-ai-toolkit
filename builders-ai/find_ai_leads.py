#!/usr/bin/env python3
"""Fast parallel lead radar for AI Video, Photo Revival, Reels/Shorts, Telegram Bots & Design.
Scans Telegram public order channels + Kwork + Habr Freelance + FL.ru in ~5 seconds.
"""
import concurrent.futures
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
}

TG_CHANNELS = [
    # High-fit AI / UGC / Kaspi & WB Sellers
    "neirosetiwork", "ugcblog", "sellersellerwb",
    "aivacancychannel", "neiro_ai_vacancy", "Reelsvacancyhub", "neurodromo",
    # Blue Ocean Regional (UZ / KG / KZ / AZ)
    "smmprtashkent", "ugcuzb", "freelance_uzb", "itcloz", "bestjob_uz", "ish_bor",
    "smmvbishkek", "rabota_almaty", "likeostan", "hellojobaz",
    # CIS Remote / SMM / Freelance
    "theyseeku", "vakansii_smm", "normrabota", "finder_vc", "vdhl_good",
    "dnative_job", "kadrof_work", "freelance_taverna", "tg_freelance",
    "smm_rabota", "ai_job_ru", "distantsiya", "digital_vacancies",
]

BLUE_OCEAN_SET = {
    "neirosetiwork", "ugcblog", "sellersellerwb",
    "smmprtashkent", "ugcuzb", "freelance_uzb", "itcloz", "bestjob_uz", "ish_bor",
    "smmvbishkek", "rabota_almaty", "likeostan", "hellojobaz",
}

SKILL_PAT = re.compile(
    r"(?:(?<![a-zа-яёәғқңөұүһі])(?:ии|ai|ugc|veo|kling|sora|runway|higgsfield|reels|shorts|pptx)(?![a-zа-яёәғқңөұүһі])"
    r"|нейро|видео|ролик|рилс|монтаж|мобилограф|рилсмейкер|ожив|аватар|анимац|мультик"
    r"|презентац|слайд|powerpoint|инфографик|карточк[аиу]|ai-креатор|ии-креатор|ai-видео|ии-видео|видеоконтент"
    r"|video|montaj|mobilograf|rolik|animatsiya|телеграм[\s\-]?бот|telegram[\s\-]?bot)",
    re.I,
)

BUYER_KWS = [
    "ищу", "ищем", "нужен", "нужна", "нужны", "требуется", "заказ", "срочно",
    "сделать", "создать", "смонтировать", "бюджет", "оплата", "вакансия",
    # UZ / KZ / KG / AZ
    "kerak", "qidirmoqda", "izlayapmiz", "ishga", "vakansiya", "talab",
    "керек", "қажет", "іздеп", "тапсырыс", "axtarılır", "tələb olunur",
]

EXCLUDE_KWS = [
    "без использования ии", "без ии", "без нейросетей", "зимняя акция для ai-креаторов",
    "я анастасия", "привет! я роман", "автор курса", "практикума", "размещение резюме",
    "ищу работу", "ищу проекты", "меня зовут", "моё портфолио", "я мобилограф",
    "всё в одной папке", "в одну удобную вкладку", "подборка каналов",
    "техничк", "уборщиц", "сварщик", "электрик", "кассир", "грузчик", "водитель",
]

ADMIN_HANDLES = {
    "@aivacancychannel", "@reelsvacancyhub", "@neiro_ai_vacancy",
    "@vmpradmin", "@almazovaalinaa", "@vacancy_admin", "@ishboruz_admin",
    "@olya_inwork_b2b", "@hellojobazreklam", "@rivolari",
    "@sellersellerwb", "@ugcblog", "@neirosetiwork", "@smmprtashkent",
    "@smmvbishkek", "@casttashkent", "@castingbishkek", "@ishbor_adminbot",
}


def fetch(url, timeout=8):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def scan_tg(ch):
    out = []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=4)).strftime("%Y-%m-%d")
    try:
        page = fetch(f"https://t.me/s/{ch}", timeout=7)
        if "tgme_widget_message_wrap" not in page:
            return []
        blocks = page.split("tgme_widget_message_wrap")[1:]
        for b in reversed(blocks[-15:]):
            dm = re.search(r'datetime="([^"]+)"', b)
            dt = dm.group(1)[:16] if dm else ""
            if dt and dt[:10] < cutoff:
                continue
            tm = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', b, re.S)
            lm = re.search(r'data-post="([^"]+)"', b)
            if not tm:
                continue
            txt = html.unescape(re.sub(r"<br\s*/?>", "\n", tm.group(1)))
            txt = re.sub(r"<[^>]+>", "", txt).strip()
            low = txt.lower()
            if any(bad in low for bad in EXCLUDE_KWS):
                continue
            if SKILL_PAT.search(low) and any(bk in low for bk in BUYER_KWS):
                contacts = [
                    c for c in dict.fromkeys(re.findall(r"@[A-Za-z0-9_]{4,}", txt))
                    if c.lower() != f"@{ch.lower()}" and c.lower() not in ADMIN_HANDLES
                ]
                phones = [
                    p.strip() for p in dict.fromkeys(re.findall(r"(?:\+?(?:998|996|994|7)\d{9,10}|0[57]\d{8})", re.sub(r"[\s\-()]", "", txt)))
                ]
                all_contacts = contacts[:3] + phones[:2]
                if not all_contacts:
                    continue
                out.append({
                    "source": f"TG/@{ch}",
                    "blue_ocean": ch in BLUE_OCEAN_SET,
                    "date": dt,
                    "title": txt.splitlines()[0][:95],
                    "contact": ", ".join(all_contacts[:3]),
                    "url": f"https://t.me/{lm.group(1)}" if lm else f"https://t.me/{ch}",
                    "desc": re.sub(r"\s+", " ", txt)[:240],
                })
    except Exception:
        pass
    return out


def scan_kwork():
    out = []
    dec = json.JSONDecoder()
    seen = set()
    for cid, cname in [(7, "Видео"), (41, "IT/Боты"), (15, "Дизайн")]:
        try:
            page = fetch(f"https://kwork.ru/projects?c={cid}", timeout=9)
            idx = page.find("window.stateData=")
            if idx < 0:
                idx = page.find("window.stateData =")
            if idx < 0:
                continue
            sd, _ = dec.raw_decode(page, page.find("{", idx))
            wants = []
            def fw(o):
                if isinstance(o, dict):
                    if "wants" in o and isinstance(o["wants"], list):
                        wants.extend(o["wants"])
                    for v in o.values():
                        fw(v)
                elif isinstance(o, list):
                    for x in o:
                        fw(x)
            fw(sd)
            for w in wants[:30]:
                if not isinstance(w, dict):
                    continue
                wid = w.get("id")
                if not wid or wid in seen:
                    continue
                cnt = int(w.get("kwork_count") or 99)
                name = str(w.get("name", ""))
                desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(w.get("description", "")))).strip()
                low = (name + " " + desc).lower()
                if any(bad in low for bad in EXCLUDE_KWS):
                    continue
                if cnt <= 15 and SKILL_PAT.search(low):
                    seen.add(wid)
                    out.append({
                        "source": f"Kwork/{cname}",
                        "date": str(w.get("timeLeft") or ""),
                        "title": name[:95],
                        "price": f"{w.get('priceLimit')} ₽ (откл: {cnt})",
                        "url": f"https://kwork.ru/projects/{wid}/view",
                        "desc": desc[:220],
                    })
        except Exception:
            pass
    return out


def scan_habr():
    out = []
    seen = set()
    urls = [
        "https://freelance.habr.com/tasks?categories=content_video,design_animation,development_bots,development_scripts",
        "https://freelance.habr.com/tasks",
    ]
    for u in urls:
        try:
            page = fetch(u, timeout=8)
            cards = re.findall(r'<article class="task[^"]*">(.*?)</article>', page, re.S)
            for c in cards[:25]:
                tm = re.search(r'<div class="task__title"[^>]*>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', c, re.S)
                if not tm:
                    continue
                href = "https://freelance.habr.com" + tm.group(1)
                if href in seen:
                    continue
                title = html.unescape(re.sub(r"<[^>]+>", "", tm.group(2))).strip()
                pm = re.search(r'<span class="count">(.*?)</span>', c, re.S)
                price = html.unescape(re.sub(r"<[^>]+>", "", pm.group(1))).strip() if pm else "договорная"
                low = title.lower()
                if SKILL_PAT.search(low):
                    seen.add(href)
                    out.append({
                        "source": "Habr Freelance",
                        "date": "fresh",
                        "title": title[:95],
                        "price": price,
                        "url": href,
                        "desc": "",
                    })
        except Exception:
            pass
    return out


def scan_fl():
    out = []
    seen = set()
    for rss in ["https://www.fl.ru/rss/all.xml?category=11", "https://www.fl.ru/rss/all.xml?category=5", "https://www.fl.ru/rss/all.xml"]:
        try:
            xml = fetch(rss, timeout=8)
            root = ET.fromstring(xml)
            for item in root.findall(".//item")[:25]:
                link = (item.findtext("link") or "").strip()
                if not link or link in seen:
                    continue
                title = html.unescape((item.findtext("title") or "").strip())
                desc = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))).strip()
                pub = (item.findtext("pubDate") or "")[:22]
                low = (title + " " + desc).lower()
                if any(bad in low for bad in EXCLUDE_KWS):
                    continue
                if SKILL_PAT.search(low):
                    seen.add(link)
                    out.append({
                        "source": "FL.ru" + (" [FREE]" if "(для всех)" in title else ""),
                        "date": pub,
                        "title": title[:95],
                        "price": "",
                        "url": link,
                        "desc": desc[:200],
                    })
        except Exception:
            pass
    return out


def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        tg_futs = [ex.submit(scan_tg, ch) for ch in TG_CHANNELS]
        kw_f = ex.submit(scan_kwork)
        hb_f = ex.submit(scan_habr)
        fl_f = ex.submit(scan_fl)

        tg_all = []
        for f in tg_futs:
            tg_all.extend(f.result())
        kw_all = kw_f.result()
        hb_all = hb_f.result()
        fl_all = fl_f.result()

    # Deduplicate TG by contact + first 40 chars
    tg_all.sort(key=lambda x: x["date"], reverse=True)
    tg_uniq, seen_tg = [], set()
    for x in tg_all:
        k = (x["contact"], x["title"][:35])
        if k not in seen_tg:
            seen_tg.add(k)
            tg_uniq.append(x)

    bo_uniq = [x for x in tg_uniq if x.get("blue_ocean")]
    cis_uniq = [x for x in tg_uniq if not x.get("blue_ocean")]

    print(f"=== 1A. BLUE OCEAN (UZ / KG / KZ / AZ + AI/UGC/KASPI): {len(bo_uniq)} ===")
    for i, x in enumerate(bo_uniq[:15], 1):
        print(f"{i}. [{x['date']}] {x['source']} | Contact: {x['contact']}")
        print(f"   {x['title']}")
        print(f"   {x['url']}")
        print(f"   {x['desc']}")

    print(f"\n=== 1B. CIS TELEGRAM CLIENTS (NO SIGNUP NEEDED): {len(cis_uniq)} ===")
    for i, x in enumerate(cis_uniq[:10], 1):
        print(f"{i}. [{x['date']}] {x['source']} | Contact: {x['contact']}")
        print(f"   {x['title']}")
        print(f"   {x['url']}")
        print(f"   {x['desc']}")

    print(f"\n=== 2. KWORK (FREE BIDS, <=15 OFFERS): {len(kw_all)} ===")
    for i, x in enumerate(kw_all[:10], 1):
        print(f"{i}. [{x['source']} | {x['price']}] {x['title']}")
        print(f"   {x['url']}")
        print(f"   {x['desc']}")

    print(f"\n=== 3. HABR FREELANCE (FREE SIGNUP): {len(hb_all)} ===")
    for i, x in enumerate(hb_all[:8], 1):
        print(f"{i}. [{x['price']}] {x['title']} -> {x['url']}")

    print(f"\n=== 4. FL.RU FRESH ORDERS: {len(fl_all)} ===")
    for i, x in enumerate(fl_all[:8], 1):
        print(f"{i}. [{x['source']} | {x['date']}] {x['title']}")
        print(f"   {x['url']}")
        print(f"   {x['desc']}")


if __name__ == "__main__":
    main()
