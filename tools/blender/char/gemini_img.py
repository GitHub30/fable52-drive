"""Gemini image generation / edit helper.  Key from env GEMINI_IMAGE_KEY (never stored).
usage: python gemini_img.py out.png "prompt" [ref1.png ref2.png ...]"""
import sys, os, json, base64, urllib.request
URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-nano-banana-3:generateContent"

def generate(out, prompt, refs=()):
    parts = [{"text": prompt}]
    for r in refs:
        parts.append({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(open(r, "rb").read()).decode()}})
    req = urllib.request.Request(URL, data=json.dumps({"contents": [{"parts": parts}]}).encode(),
                                 headers={"x-goog-api-key": os.environ["GEMINI_IMAGE_KEY"], "Content-Type": "application/json"})
    try:
        res = json.load(urllib.request.urlopen(req, timeout=300))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read()[:600]); return False
    for c in res.get("candidates", []):
        for p in c.get("content", {}).get("parts", []):
            if "inlineData" in p:
                open(out, "wb").write(base64.b64decode(p["inlineData"]["data"]))
                print("saved", out, p["inlineData"].get("mimeType")); return True
            if "text" in p:
                print("text:", p["text"][:300])
    print("no image", json.dumps(res)[:600]); return False

if __name__ == "__main__":
    sys.exit(0 if generate(sys.argv[1], sys.argv[2], sys.argv[3:]) else 1)
