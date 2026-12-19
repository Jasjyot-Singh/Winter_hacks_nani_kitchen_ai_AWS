"""
Keyless internet trend research for Nani's Kitchen assistant.

Signals (no API keys needed, cached for 6 hours):
  * YouTube search results (recent uploads only): views and upload age -> "views per day" momentum
  * Google / YouTube autocomplete: what people are typing right now (ranked by popularity)
Only dish names / generic food queries are sent - never personal or business data.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

CACHE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "local-storage", "cache", "trends"))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TTL = 6 * 3600


def _cache(key: str, fn, ttl: int = TTL):
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    val = fn()
    if val:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(val, f, ensure_ascii=False)
        except Exception:
            pass
    return val


def _get(url: str, timeout: float = 8.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")


def _parse_views(txt: str) -> int:
    t = (txt or "").lower().replace(",", "")
    m = re.search(r"([\d.]+)\s*([kmb]?)", t)
    if not m:
        return 0
    n = float(m.group(1))
    mult = {"k": 1e3, "m": 1e6, "b": 1e9}.get(m.group(2), 1)
    return int(n * mult)


def _parse_age_days(txt: str) -> float:
    t = (txt or "").lower()
    m = re.search(r"(\d+)\s*(second|minute|hour|day|week|month|year)", t)
    if not m:
        return 30.0
    n = int(m.group(1))
    return n * {"second": 1 / 86400, "minute": 1 / 1440, "hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}[m.group(2)]


def youtube_search(query: str, recent: str = "month", limit: int = 12) -> list:
    """Scrape YouTube search results. recent: 'week' | 'month' | '' (any time)."""
    sp = {"week": "EgIIAw%3D%3D", "month": "EgIIBA%3D%3D"}.get(recent, "")

    def run():
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + (f"&sp={sp}" if sp else "")
        try:
            html = _get(url)
        except Exception:
            return []
        out = []
        for m in re.finditer(r'"videoRenderer":\{"videoId":"([\w-]{11})"', html):
            chunk = html[m.start(): m.start() + 6000]
            tm = re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', chunk)
            vm = re.search(r'"viewCountText":\{"simpleText":"([^"]+)"', chunk)
            am = re.search(r'"publishedTimeText":\{"simpleText":"([^"]+)"', chunk)
            if not tm:
                continue
            try:
                title = json.loads('"' + tm.group(1) + '"')
            except Exception:
                title = tm.group(1)
            views = _parse_views(vm.group(1)) if vm else 0
            age = _parse_age_days(am.group(1)) if am else 30.0
            out.append({"title": title[:110], "views": views, "ageDays": round(age, 2),
                        "viewsPerDay": int(views / max(1.0, age)), "videoId": m.group(1)})
            if len(out) >= limit:
                break
        return out

    return _cache(f"yt|{query}|{recent}|{limit}", run) or []


def autocomplete(query: str, youtube: bool = True) -> list:
    def run():
        url = ("https://suggestqueries.google.com/complete/search?client=firefox&hl=en&gl=IN"
               + ("&ds=yt" if youtube else "") + "&q=" + urllib.parse.quote(query))
        try:
            data = json.loads(_get(url, timeout=5))
            return [s for s in data[1] if isinstance(s, str)][:10]
        except Exception:
            return []

    return _cache(f"ac|{query}|{youtube}", run, ttl=3 * 3600) or []


def clean_dish_name(name: str) -> str:
    n = re.sub(r"\(.*?\)", "", str(name or ""))
    n = re.sub(r"\b\d+\s*(g|gm|kg|ml|l|pcs|pc|piece|plate)\b", "", n, flags=re.I)
    return re.sub(r"\s+", " ", n).strip(" -&,")


def dish_trend(dish: str) -> dict:
    base = clean_dish_name(dish)
    vids = youtube_search(f"{base} recipe", recent="month")
    sug = autocomplete(base.lower())
    vids_sorted = sorted(vids, key=lambda v: v["viewsPerDay"], reverse=True)
    momentum = sum(v["viewsPerDay"] for v in vids_sorted[:8])
    return {
        "dish": dish, "query": base,
        "recentUploadsThisMonth": len(vids),
        "viewsPerDayTop8": momentum,
        "topRecentVideo": vids_sorted[0] if vids_sorted else None,
        "peopleAlsoSearch": sug[:5],
    }


def rank_menu(menu: list) -> list:
    names = [str(m.get("name") if isinstance(m, dict) else m) for m in (menu or []) if m]
    names = [n for n in names if n.strip()][:15]
    if not names:
        return []
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(dish_trend, names))
    top = max([r["viewsPerDayTop8"] for r in res] + [1])
    for r in res:
        r["trendScore"] = round(100.0 * r["viewsPerDayTop8"] / top, 1)
    res.sort(key=lambda r: r["trendScore"], reverse=True)
    for i, r in enumerate(res):
        r["rank"] = i + 1
    return res


SEASON_SEEDS = {
    "winter": ["winter special recipe", "winter recipes indian", "winter sweets recipe", "winter snacks recipe"],
    "christmas": ["christmas cake recipe", "christmas recipes indian"],
    "new year": ["new year party recipes"],
    "lohri": ["lohri special recipe", "lohri recipes", "pinni recipe", "gajak recipe", "makki ki roti sarson ka saag"],
    "sankranti": ["makar sankranti recipe", "til ladoo recipe"],
    "pongal": ["pongal recipe"],
}


def seasonal_trends(topics: list | None = None) -> dict:
    """What people are searching for / watching now for the given seasons/festivals."""
    topics = [t.lower() for t in (topics or ["winter"])]
    seeds = []
    for t in topics:
        for k, v in SEASON_SEEDS.items():
            if k in t or t in k:
                seeds.extend(v)
    if not seeds:
        seeds = [f"{t} recipe" for t in topics[:3]]
    seeds = list(dict.fromkeys(seeds))[:6]
    with ThreadPoolExecutor(max_workers=6) as ex:
        sugg = list(ex.map(autocomplete, seeds))
        vids = list(ex.map(lambda q: youtube_search(q, recent="month", limit=10), seeds))
    hot_videos = sorted([v for vs in vids for v in vs], key=lambda v: v["viewsPerDay"], reverse=True)
    seen, top_videos = set(), []
    for v in hot_videos:
        if v["videoId"] in seen:
            continue
        seen.add(v["videoId"])
        top_videos.append({k: v[k] for k in ("title", "views", "ageDays", "viewsPerDay")})
        if len(top_videos) >= 12:
            break
    return {"searchesPeopleType": {s: sg[:8] for s, sg in zip(seeds, sugg)}, "hottestRecentVideos": top_videos,
            "note": "viewsPerDay = views / days since upload, uploads from the last month only"}


def web_search(query: str, limit: int = 6) -> list:
    """Keyless DuckDuckGo HTML results: title + snippet (prices, market info, news)."""
    import html as _html

    def bing():
        try:
            h = _get("https://www.bing.com/search?setlang=en&cc=in&q=" + urllib.parse.quote(query), timeout=8)
        except Exception:
            return []
        clean = lambda x: _html.unescape(re.sub(r"<.*?>", "", x)).strip()
        out = []
        for blk in re.findall(r'<li class="b_algo".*?</li>', h, re.S):
            t = re.search(r"<h2[^>]*>(.*?)</h2>", blk, re.S)
            sn = re.search(r'<p[^>]*>(.*?)</p>', blk, re.S)
            if t and sn:
                out.append({"title": clean(t.group(1))[:110], "snippet": clean(sn.group(1))[:260]})
        return out[:limit]

    def run():
        try:
            h = _get("https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query) + "&kl=in-en", timeout=8)
        except Exception:
            return bing()
        titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', h, re.S)
        snips = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', h, re.S)
        clean = lambda x: _html.unescape(re.sub(r"<.*?>", "", x)).strip()
        res = [{"title": clean(a)[:110], "snippet": clean(b)[:260]} for a, b in list(zip(titles, snips))[:limit]]
        return res or bing()

    return _cache(f"web2|{query}", run, ttl=6 * 3600) or []


def research_query(query: str) -> dict:
    """Generic food/business question -> recent videos + autocomplete around it."""
    q = re.sub(r"\s+", " ", query).strip()[:80]
    with ThreadPoolExecutor(max_workers=3) as ex:
        f1 = ex.submit(youtube_search, q, "month", 10)
        f2 = ex.submit(autocomplete, q)
        f3 = ex.submit(web_search, q)
        vids, sug, web = f1.result(), f2.result(), f3.result()
    vids = sorted(vids, key=lambda v: v["viewsPerDay"], reverse=True)[:8]
    return {"query": q, "recentVideos": [{k: v[k] for k in ("title", "views", "ageDays", "viewsPerDay")} for v in vids],
            "peopleAlsoSearch": sug[:8], "webResults": web}


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    t = time.time()
    print(json.dumps(rank_menu([{"name": "Gajar Ka Halwa (250g)"}, {"name": "Sarson Ka Saag & Makki Roti"}, {"name": "Rajma Chawal"}]), ensure_ascii=False, indent=1)[:2500])
    print(round(time.time() - t, 1), "s")
    t = time.time()
    st = seasonal_trends(["winter", "lohri"])
    print(json.dumps(st, ensure_ascii=False)[:1500])
    print(round(time.time() - t, 1), "s")
