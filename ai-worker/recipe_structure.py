"""Turn a dictated / typed free-text recipe into structured JSON (title, ingredients, steps).
Usage: python recipe_structure.py --text-b64 <base64 utf-8 text>   -> prints RECIPE_JSON:{...}
Works for Hindi / Hinglish / Punjabi / English input; output is English with the original wording kept per ingredient."""
import argparse, base64, json, re, sys

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
sys.path.insert(0, __file__.rsplit("\\", 1)[0] if "\\" in __file__ else __file__.rsplit("/", 1)[0])
import kitchen_assistant as ka

SYS = (
    "You convert a home cook's spoken or typed recipe (Hindi, Hinglish, Punjabi or English) into clean structured JSON. "
    "Return ONLY JSON: {\"title\":str,\"cuisine\":str,\"prepTimeMinutes\":int,\"cookTimeMinutes\":int,\"servings\":int,"
    "\"description\":str(one line),\"naniTips\":[str],\"ingredients\":[{\"name\":str(English),\"originalExpression\":str(her exact words),"
    "\"estimatedQuantity\":number,\"unit\":str,\"needsUserConfirmation\":bool}],"
    "\"steps\":[{\"instruction\":str(clear English, one action per step),\"visualCue\":str(what it should look like, may be empty)}]}\n"
    "Rules: keep every step she mentioned, in order; do not invent ingredients or steps she did not say; if a quantity is vague "
    "('thoda sa ghee') estimate it and set needsUserConfirmation true; if time/servings are not stated, make a sensible estimate."
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text-b64", required=True)
    text = base64.b64decode(ap.parse_args().text_b64).decode("utf-8")[:6000]
    out = {}
    try:
        raw = ka.llm(SYS, [{"role": "user", "content": text}], json_mode=True)[0]
        out = ka._json(raw) or {}
    except Exception as e:
        print("structure failed:", e, file=sys.stderr)
    print("RECIPE_JSON:" + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
