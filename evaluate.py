"""
Crop Doctor accuracy test.

How to use (the app must be running: uvicorn main:app --reload):
  1. Make a folder called test_photos next to main.py.
  2. Inside it, make one sub-folder per disease, named EXACTLY like the disease in kb.json,
     for example:  test_photos/Tomato Early Blight/leaf1.jpg
     (Optional: a folder named "Not in KB" for leaves that are none of the 8 diseases,
      for example healthy leaves. The app should say "could not identify" for these.)
  3. In a second terminal (venv active) run:   python evaluate.py
Use photos that you did NOT use when writing the symptom descriptions, otherwise the
result will look better than it really is.
"""
import csv, json, mimetypes, os, sys, time, urllib.request, uuid
from collections import Counter, defaultdict

URL = os.getenv("CROP_URL", "http://127.0.0.1:8000")
FOLDER = sys.argv[1] if len(sys.argv) > 1 else "test_photos"
DELAY = float(os.getenv("DELAY", "8"))          # seconds between photos (keeps under the free-tier limit)
EXTS = (".jpg", ".jpeg", ".png", ".webp")
NOT_IN_KB = "Not in KB"

KB = json.load(open("kb.json", encoding="utf-8"))


def post_photo(path):
    boundary = uuid.uuid4().hex
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    parts = []
    for k, v in (("lang", "en"), ("region", "Karnataka")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                  f'filename="photo{os.path.splitext(path)[1]}"\r\nContent-Type: {mime}\r\n\r\n').encode())
    with open(path, "rb") as f:
        parts.append(f.read())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(URL + "/diagnose", data=b"".join(parts),
                                 headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read().decode("utf-8"))


def check(path):
    """Returns (outcome, predicted, confidence). Retries once if the server says it is busy."""
    for attempt in (1, 2):
        try:
            d = post_photo(path)
        except Exception as e:
            d = {"status": "error", "message": repr(e)[:80]}
        if d.get("status") == "ok":
            return "answered", d.get("disease", ""), d.get("confidence")
        if d.get("status") in ("low_confidence", "possible"):
            return "unsure", "", None
        if attempt == 1:
            print("   server busy or error, waiting 30 s and trying once more...")
            time.sleep(30)
    return "error", "", None


def main():
    if not os.path.isdir(FOLDER):
        sys.exit(f"Folder '{FOLDER}' not found. Read the instructions at the top of evaluate.py.")
    rows = []
    for truth in sorted(os.listdir(FOLDER)):
        sub = os.path.join(FOLDER, truth)
        if not os.path.isdir(sub):
            continue
        if truth != NOT_IN_KB and truth not in KB:
            print(f"Skipping folder '{truth}': the name does not match any disease in kb.json")
            continue
        for name in sorted(os.listdir(sub)):
            if not name.lower().endswith(EXTS):
                continue
            outcome, pred, conf = check(os.path.join(sub, name))
            if outcome == "answered":
                result = "correct" if pred == truth else "wrong"
            elif outcome == "unsure":
                result = "correct" if truth == NOT_IN_KB else "unsure"
            else:
                result = "error"
            if truth == NOT_IN_KB and outcome == "answered":
                result = "wrong"
            rows.append({"truth": truth, "file": name, "result": result, "predicted": pred, "confidence": conf})
            print(f"{truth} / {name}: {result}" + (f" (said {pred}, {conf}%)" if pred else ""))
            time.sleep(DELAY)

    with open("results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["truth", "file", "result", "predicted", "confidence"])
        w.writeheader()
        w.writerows(rows)

    tested = [r for r in rows if r["result"] != "error"]
    errors = len(rows) - len(tested)
    n = len(tested)
    if not n:
        sys.exit("No photos could be tested. Is the server running?")
    right = sum(r["result"] == "correct" for r in tested)
    wrong = sum(r["result"] == "wrong" for r in tested)
    unsure = sum(r["result"] == "unsure" for r in tested)
    answered = right + wrong

    print("\n================ RESULT ================")
    print(f"Photos tested: {n}   (not counted because of errors: {errors})")
    print(f"Correct: {right}   Wrong: {wrong}   Could not identify: {unsure}")
    print(f"Correct out of all photos: {right}/{n} = {100 * right / n:.0f}%")
    if answered:
        print(f"Correct when the app gave an answer: {right}/{answered} = {100 * right / answered:.0f}%")

    per = defaultdict(lambda: [0, 0])
    for r in tested:
        per[r["truth"]][1] += 1
        per[r["truth"]][0] += r["result"] == "correct"
    print("\nPer disease:")
    for k, (c, t) in sorted(per.items()):
        print(f"  {k}: {c}/{t}")

    mix = Counter((r["truth"], r["predicted"]) for r in tested if r["result"] == "wrong")
    if mix:
        print("\nMost common mix-ups (real disease -> app said):")
        for (a, b), c in mix.most_common(5):
            print(f"  {a} -> {b}: {c}")

    print("\nSentence for the pitch:")
    print(f'  "In our test of {n} photos, Crop Doctor identified {right} correctly '
          f'and said it was unsure for {unsure}."')
    if n < 20:
        print(f"  Be honest in the pitch: this is a small test ({n} photos).")
    print("Details of every photo were saved in results.csv")


main()
