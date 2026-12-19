import os
import re
import json
import urllib.request

CLIPS_DIR = os.path.join(
    os.environ.get("NANI_STORAGE_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "local-storage")),
    "clips",
)
os.makedirs(CLIPS_DIR, exist_ok=True)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def fetch_mixkit_urls():
    urls = []
    seen_ids = set()
    for page in [
        "https://mixkit.co/free-stock-video/cooking/",
        "https://mixkit.co/free-stock-video/food/",
        "https://mixkit.co/free-stock-video/kitchen/",
        "https://mixkit.co/free-stock-video/chef/",
        "https://mixkit.co/free-stock-video/vegetables/",
        "https://mixkit.co/free-stock-video/baking/",
    ]:
        try:
            req = urllib.request.Request(page, headers=HEADERS)
            html = urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "ignore")
            found = re.findall(r"https://assets\.mixkit\.co/videos/([0-9]+)/[0-9]+-720\.mp4", html)
            for vid_id in found:
                if vid_id not in seen_ids:
                    seen_ids.add(vid_id)
                    urls.append(f"https://assets.mixkit.co/videos/{vid_id}/{vid_id}-720.mp4")
        except Exception as e:
            print(f"Error fetching {page}: {e}")
    return urls


def main():
    urls = fetch_mixkit_urls()
    print(f"Found {len(urls)} candidate Mixkit cooking MP4 URLs")
    names = [
        "Chopping Fresh Vegetables",
        "Sizzling Pan & Ghee Prep",
        "Stirring Simmering Pot",
        "Grating & Spices Prep",
        "Pouring & Mixing Ingredients",
        "Slow Cooking & Garnishing",
        "Plating Finished Dish",
    ]
    downloaded = []
    for idx, url in enumerate(urls[:7]):
        filename = f"sample_cook_{idx + 1}.mp4"
        dest = os.path.join(CLIPS_DIR, filename)
        if not os.path.exists(dest) or os.path.getsize(dest) < 50000:
            try:
                print(f"Downloading {idx + 1}: {url}")
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=20) as resp, open(dest, "wb") as out:
                    out.write(resp.read())
            except Exception as e:
                print(f"Failed {url}: {e}")
        if os.path.exists(dest) and os.path.getsize(dest) > 50000:
            downloaded.append({
                "clipId": f"clip_{idx + 1}",
                "title": names[idx] if idx < len(names) else f"Cooking Clip {idx + 1}",
                "filename": filename,
                "source": "Sample Cooking Library",
                "sizeKb": os.path.getsize(dest) // 1024
            })

    with open(os.path.join(CLIPS_DIR, "clips.json"), "w", encoding="utf-8") as f:
        json.dump(downloaded, f, indent=2)
    print(f"Total ready cooking clips: {len(downloaded)}")


if __name__ == "__main__":
    main()
