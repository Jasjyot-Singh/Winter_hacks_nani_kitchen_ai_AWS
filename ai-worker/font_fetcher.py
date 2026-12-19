"""Fetch a font from Google Fonts (no API key) into remotion-studio/public/fonts and register it for the video editor.
Usage: python font_fetcher.py "Pacifico"  -> prints FONT_JSON:{"key":..,"family":..} or FONT_JSON:{"error":..}"""
import json, os, re, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS_DIR = os.path.abspath(os.path.join(HERE, "..", "remotion-studio", "public", "fonts"))
REG = os.path.abspath(os.path.join(HERE, "..", "local-storage", "fonts_extra.json"))
UA_TTF = "Mozilla/5.0 (Linux; U; Android 4.0.3; en-us) AppleWebKit/534.30 (KHTML, like Gecko) Version/4.0 Mobile Safari/534.30"


def fetch(family: str, weight: int = 700) -> dict:
    family = re.sub(r"[^A-Za-z0-9 ]", "", family).strip()
    if not family or len(family) > 40:
        return {"error": "invalid font name"}
    key = re.sub(r"[^a-z0-9]+", "_", family.lower()).strip("_")
    url = "https://fonts.googleapis.com/css2?family=" + urllib.parse.quote(family.replace(" ", "+"), safe="+") + f":wght@{weight}"
    css = None
    for u in (url, "https://fonts.googleapis.com/css?family=" + urllib.parse.quote(family.replace(" ", "+"), safe="+")):
        try:
            css = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA_TTF}), timeout=12).read().decode("utf8", "ignore")
            break
        except Exception:  # noqa: BLE001
            continue
    if not css:
        return {"error": f"'{family}' was not found on Google Fonts"}
    m = re.search(r"url\((https://[^)]+\.(?:ttf|otf))\)", css)
    if not m:
        return {"error": "no downloadable font file"}
    os.makedirs(FONTS_DIR, exist_ok=True)
    fname = key + ".ttf"
    data = urllib.request.urlopen(urllib.request.Request(m.group(1), headers={"User-Agent": UA_TTF}), timeout=25).read()
    if len(data) < 5000:
        return {"error": "font download looked wrong"}
    with open(os.path.join(FONTS_DIR, fname), "wb") as fh:
        fh.write(data)
    reg = {}
    if os.path.exists(REG):
        try:
            reg = json.load(open(REG, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            reg = {}
    reg[key] = {"family": family, "file": fname, "weight": weight, "feel": "fetched from Google Fonts"}
    os.makedirs(os.path.dirname(REG), exist_ok=True)
    json.dump(reg, open(REG, "w", encoding="utf-8"), indent=1)
    return {"key": key, "family": family}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("FONT_JSON:" + json.dumps(fetch(" ".join(sys.argv[1:]) or "Pacifico")))
