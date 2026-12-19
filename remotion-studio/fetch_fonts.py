"""
Download the open-licence (SIL OFL) Google Fonts used by the caption / title system
into remotion-studio/public/fonts/. Safe to re-run: existing files are skipped.

Usage:  python remotion-studio/fetch_fonts.py
"""
import os
import sys
import urllib.request

BASE = "https://github.com/google/fonts/raw/main/ofl"
FONTS = {
    # key (used in code)          : (repo path, local filename)
    "Montserrat": ("montserrat/Montserrat%5Bwght%5D.ttf", "Montserrat.ttf"),
    "Poppins": ("poppins/Poppins-Bold.ttf", "Poppins-Bold.ttf"),
    "PoppinsSemi": ("poppins/Poppins-SemiBold.ttf", "Poppins-SemiBold.ttf"),
    "BebasNeue": ("bebasneue/BebasNeue-Regular.ttf", "BebasNeue.ttf"),
    "Anton": ("anton/Anton-Regular.ttf", "Anton.ttf"),
    "PlayfairDisplay": ("playfairdisplay/PlayfairDisplay%5Bwght%5D.ttf", "PlayfairDisplay.ttf"),
    "PlayfairItalic": ("playfairdisplay/PlayfairDisplay-Italic%5Bwght%5D.ttf", "PlayfairDisplay-Italic.ttf"),
    "DMSerifDisplay": ("dmserifdisplay/DMSerifDisplay-Regular.ttf", "DMSerifDisplay.ttf"),
    "Caveat": ("caveat/Caveat%5Bwght%5D.ttf", "Caveat.ttf"),
    "Nunito": ("nunito/Nunito%5Bwght%5D.ttf", "Nunito.ttf"),
    "Oswald": ("oswald/Oswald%5Bwght%5D.ttf", "Oswald.ttf"),
    "Lora": ("lora/Lora%5Bwght%5D.ttf", "Lora.ttf"),
    "Baloo2": ("baloo2/Baloo2%5Bwght%5D.ttf", "Baloo2.ttf"),
    "Mukta": ("mukta/Mukta-Bold.ttf", "Mukta-Bold.ttf"),
    "Kalam": ("kalam/Kalam-Bold.ttf", "Kalam-Bold.ttf"),
    "Fredoka": ("fredoka/Fredoka%5Bwdth,wght%5D.ttf", "Fredoka.ttf"),
}


def main() -> int:
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public", "fonts")
    os.makedirs(out_dir, exist_ok=True)
    failed = []
    for key, (repo_path, fname) in FONTS.items():
        dest = os.path.join(out_dir, fname)
        if os.path.exists(dest) and os.path.getsize(dest) > 10_000:
            print(f"[skip] {fname}")
            continue
        url = f"{BASE}/{repo_path}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "curl/8.5.0"})
            data = urllib.request.urlopen(req, timeout=60).read()
            if len(data) < 10_000:
                raise RuntimeError(f"unexpectedly small download ({len(data)} bytes)")
            with open(dest, "wb") as f:
                f.write(data)
            print(f"[ok]   {fname} ({len(data) // 1024} KB)")
        except Exception as e:  # noqa: BLE001
            failed.append(key)
            print(f"[fail] {key}: {e}")
    print(f"Fonts directory: {out_dir}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
