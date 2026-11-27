import json, os, re, time, threading, unicodedata
from collections import Counter, deque
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(http_options=types.HttpOptions(timeout=30000))  # 30 seconds max per call
MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]   # tried in order
app = FastAPI()

with open("kb.json", encoding="utf-8") as f:
    KB = json.load(f)

LANGS = {"en": "English", "kn": "Kannada", "hi": "Hindi", "te": "Telugu"}
FALLBACK = {
    "en": "I could not identify this clearly. Please take a clearer leaf photo and try again, or contact your nearest Krishi Vigyan Kendra.",
    "kn": "ಸ್ಪಷ್ಟವಾಗಿ ಗುರುತಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ಎಲೆಯ ಫೋಟೋ ತೆಗೆದು ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ, ಅಥವಾ ಹತ್ತಿರದ ಕೃಷಿ ವಿಜ್ಞಾನ ಕೇಂದ್ರವನ್ನು ಸಂಪರ್ಕಿಸಿ.",
    "hi": "मैं इसे साफ़ पहचान नहीं पाया। कृपया पत्ती की साफ़ फोटो लेकर फिर कोशिश करें, या अपने नज़दीकी कृषि विज्ञान केंद्र से संपर्क करें।",
    "te": "నేను దీనిని స్పష్టంగా గుర్తించలేకపోయాను. దయచేసి ఆకు యొక్క స్పష్టమైన ఫోటో తీసి మళ్లీ ప్రయత్నించండి, లేదా మీకు దగ్గరలోని కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి.",
}
BUSY = {
    "en": "The AI service is busy right now. Please try again in a few seconds.",
    "kn": "ಎಐ ಸೇವೆ ಈಗ ಬ್ಯುಸಿಯಾಗಿದೆ. ಕೆಲವು ಸೆಕೆಂಡುಗಳ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
    "hi": "एआई सेवा अभी व्यस्त है। कुछ सेकंड बाद फिर कोशिश करें।",
    "te": "ఏఐ సేవ ఇప్పుడు బిజీగా ఉంది. కొన్ని సెకన్ల తర్వాత మళ్లీ ప్రయత్నించండి.",
}
TOO_BIG = {
    "en": "This photo is too large. Please choose a smaller photo.",
    "kn": "ಈ ಫೋಟೋ ತುಂಬಾ ದೊಡ್ಡದಾಗಿದೆ. ದಯವಿಟ್ಟು ಚಿಕ್ಕ ಫೋಟೋ ಆಯ್ಕೆ ಮಾಡಿ.",
    "hi": "यह फोटो बहुत बड़ी है। कृपया छोटी फोटो चुनें।",
    "te": "ఈ ఫోటో చాలా పెద్దది. దయచేసి చిన్న ఫోటోను ఎంచుకోండి.",
}
TOO_MANY = {
    "en": "Too many requests. Please wait a minute and try again.",
    "kn": "ಹೆಚ್ಚು ವಿನಂತಿಗಳು ಬಂದಿವೆ. ದಯವಿಟ್ಟು ಒಂದು ನಿಮಿಷ ಕಾಯಿ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
    "hi": "बहुत ज़्यादा अनुरोध हो गए। कृपया एक मिनट रुककर फिर कोशिश करें।",
    "te": "చాలా అభ్యర్థనలు వచ్చాయి. దయచేసి ఒక నిమిషం ఆగి మళ్లీ ప్రయత్నించండి.",
}

# ---------------------------------------------------------------------------
# Protection for the free Gemini quota: photo size limit and request limits
# (change them on Render in the Environment tab if you need to)
# ---------------------------------------------------------------------------
MAX_PHOTO_BYTES = int(os.getenv("MAX_PHOTO_MB", "8")) * 1024 * 1024
RATE_PER_IP = int(os.getenv("RATE_PER_IP", "10"))      # photo checks per minute for one person
RATE_GLOBAL = int(os.getenv("RATE_GLOBAL", "40"))      # photo checks per minute for everyone together
RATE_WINDOW = 60
HITS = {}                 # ip address -> times of its recent checks
ALL_HITS = deque()        # times of all recent checks
RATE_LOCK = threading.Lock()


def client_ip(request):
    fwd = request.headers.get("x-forwarded-for", "")      # Render puts the real address here
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def too_many(ip):
    """True if this check should be refused. Otherwise it is counted and False is returned."""
    now = time.time()
    with RATE_LOCK:
        q = HITS.setdefault(ip, deque())
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        while ALL_HITS and now - ALL_HITS[0] > RATE_WINDOW:
            ALL_HITS.popleft()
        if len(q) >= RATE_PER_IP or len(ALL_HITS) >= RATE_GLOBAL:
            return True
        q.append(now)
        ALL_HITS.append(now)
        if len(HITS) > 500:                                # tidy up old addresses
            for k in [k for k, v in HITS.items() if not v or now - v[-1] > RATE_WINDOW]:
                del HITS[k]
        return False


SECTION_KEYS = ["symptoms", "organic", "chemical", "prevention", "practices", "safety"]

# Fields of kb.json that can be translated, and the ones that carry doses.
TR_FIELDS = ["symptoms", "organic_treatment", "chemical_treatment", "prevention",
             "practices", "safety_note", "organic_product", "chemical_product"]
DOSE_FIELDS = ("organic_product", "chemical_product")
# Fields shown to the AI when it looks at a photo (no products or doses on purpose).
PROMPT_FIELDS = ["crop", "symptoms", "organic_treatment", "chemical_treatment",
                 "safety_note", "prevention", "practices"]
KB_FOR_PROMPT = {n: {k: e[k] for k in PROMPT_FIELDS if k in e} for n, e in KB.items()}

# ---------------------------------------------------------------------------
# Names in all four languages (the English key is the id used everywhere)
# ---------------------------------------------------------------------------
NAMES = {
    "Tomato Early Blight": {
        "en": "Tomato Early Blight",
        "kn": "ಟೊಮೆಟೊ ಮುಂಚಿನ ಅಂಗಮಾರಿ ರೋಗ (ಅರ್ಲಿ ಬ್ಲೈಟ್)",
        "hi": "टमाटर अगेती झुलसा रोग (अर्ली ब्लाइट)",
        "te": "టొమాటో ముందస్తు మాడు తెగులు (ఎర్లీ బ్లైట్)"},
    "Tomato Late Blight": {
        "en": "Tomato Late Blight",
        "kn": "ಟೊಮೆಟೊ ತಡವಾದ ಅಂಗಮಾರಿ ರೋಗ (ಲೇಟ್ ಬ್ಲೈಟ್)",
        "hi": "टमाटर पछेती झुलसा रोग (लेट ब्लाइट)",
        "te": "టొమాటో ఆలస్య మాడు తెగులు (లేట్ బ్లైట్)"},
    "Tomato Septoria Leaf Spot": {
        "en": "Tomato Septoria Leaf Spot",
        "kn": "ಟೊಮೆಟೊ ಸೆಪ್ಟೋರಿಯಾ ಎಲೆ ಚುಕ್ಕೆ ರೋಗ",
        "hi": "टमाटर सेप्टोरिया पत्ती धब्बा रोग",
        "te": "టొమాటో సెప్టోరియా ఆకు మచ్చ తెగులు"},
    "Paddy Blast": {
        "en": "Paddy Blast",
        "kn": "ಭತ್ತದ ಬೆಂಕಿ ರೋಗ (ಬ್ಲಾಸ್ಟ್)",
        "hi": "धान का झोंका रोग (ब्लास्ट)",
        "te": "వరి అగ్గి తెగులు (బ్లాస్ట్)"},
    "Paddy Brown Spot": {
        "en": "Paddy Brown Spot",
        "kn": "ಭತ್ತದ ಕಂದು ಚುಕ್ಕೆ ರೋಗ",
        "hi": "धान का भूरा धब्बा रोग",
        "te": "వరి గోధుమ రంగు మచ్చ తెగులు"},
    "Paddy Bacterial Leaf Blight": {
        "en": "Paddy Bacterial Leaf Blight",
        "kn": "ಭತ್ತದ ಬ್ಯಾಕ್ಟೀರಿಯಾ ಎಲೆ ಅಂಗಮಾರಿ ರೋಗ",
        "hi": "धान का जीवाणुजनित पत्ती झुलसा रोग",
        "te": "వరి బ్యాక్టీరియల్ ఆకు ఎండు తెగులు"},
    "Maize Northern Leaf Blight": {
        "en": "Maize Northern Leaf Blight",
        "kn": "ಮೆಕ್ಕೆಜೋಳದ ಉತ್ತರ ಎಲೆ ಅಂಗಮಾರಿ ರೋಗ",
        "hi": "मक्का का उत्तरी पत्ती झुलसा रोग",
        "te": "మొక్కజొన్న ఉత్తర ఆకు మాడు తెగులు (నార్తర్న్ లీఫ్ బ్లైట్)"},
    "Maize Common Rust": {
        "en": "Maize Common Rust",
        "kn": "ಮೆಕ್ಕೆಜೋಳದ ತುಕ್ಕು ರೋಗ",
        "hi": "मक्का का सामान्य रतुआ रोग",
        "te": "మొక్కజొన్న తుప్పు తెగులు"},
}
CROP_NAMES = {
    "Tomato": {"en": "Tomato", "kn": "ಟೊಮೆಟೊ", "hi": "टमाटर", "te": "టొమాటో"},
    "Paddy": {"en": "Paddy", "kn": "ಭತ್ತ", "hi": "धान", "te": "వరి"},
    "Maize": {"en": "Maize", "kn": "ಮೆಕ್ಕೆಜೋಳ", "hi": "मक्का", "te": "మొక్కజొన్న"},
}

# Words that tell the crop (any language) and the disease, used when a farmer types a name.
CROP_TERMS = {
    "Tomato": ["tomato", "tamato", "టొమాటో", "టమాటా", "టమోటా", "ಟೊಮೆಟೊ", "ಟೊಮ್ಯಾಟೊ", "टमाटर"],
    "Paddy": ["paddy", "rice", "వరి", "ధాన్యం", "ಭತ್ತ", "ಅಕ್ಕಿ", "धान", "चावल"],
    "Maize": ["maize", "corn", "మొక్కజొన్న", "ಮೆಕ್ಕೆಜೋಳ", "ಮೆಕ್ಕೆ ಜೋಳ", "मक्का", "मकई"],
}
SPECIFIC_TERMS = {
    "Tomato Early Blight": ["early blight", "early", "alternaria", "ముందస్తు", "ఎర్లీ", "ಮುಂಚಿನ", "ಆರಂಭಿಕ", "ಅರ್ಲಿ", "अगेती", "अर्ली"],
    "Tomato Late Blight": ["late blight", "late", "phytophthora", "ఆలస్య", "లేట్", "ತಡವಾದ", "ಲೇಟ್", "पछेती", "लेट"],
    "Tomato Septoria Leaf Spot": ["septoria", "సెప్టోరియా", "ಸೆಪ್ಟೋರಿಯಾ", "सेप्टोरिया"],
    "Paddy Blast": ["blast", "అగ్గి", "బ్లాస్ట్", "ಬೆಂಕಿ", "ಬ್ಲಾಸ್ಟ್", "झोंका", "ब्लास्ट"],
    "Paddy Brown Spot": ["brown spot", "గోధుమ", "ಕಂದು", "भूरा"],
    "Paddy Bacterial Leaf Blight": ["bacterial", "blb", "బాక్టీరియల్", "బ్యాక్టీరియల్", "ಬ್ಯಾಕ್ಟೀರಿಯಾ", "जीवाणु", "बैक्टीरियल"],
    "Maize Northern Leaf Blight": ["northern", "nlb", "turcicum", "నార్తర్న్", "ఉత్తర", "ಉತ್ತರ", "उत्तरी"],
    "Maize Common Rust": ["rust", "తుప్పు", "ತುಕ್ಕು", "रतुआ", "रस्ट"],
}
BLIGHT_FAMILY_TERMS = ["blight", "బ్లైట్", "మాడు", "ಬ್ಲೈಟ್", "ಅಂಗಮಾರಿ", "ब्लाइट", "झुलसा"]
BLIGHT_FAMILY = {"Tomato Early Blight", "Tomato Late Blight",
                 "Paddy Bacterial Leaf Blight", "Maize Northern Leaf Blight"}


def norm(text):
    """Lower-case, NFC, and turn punctuation into spaces (keeps letters and Indic vowel signs)."""
    text = unicodedata.normalize("NFC", str(text)).lower()
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        out.append(ch if cat[0] in "LMN" else " ")
    return " ".join("".join(out).split())


def find_diseases(query):
    q = norm(query)
    if len(q) < 2:
        return []
    # 1. exact full name in any language
    for name, names in NAMES.items():
        if q in {norm(v) for v in names.values()}:
            return [name]
    # 2. crop mentioned?
    crop_hit = [c for c, terms in CROP_TERMS.items() if any(norm(t) in q for t in terms)]
    in_crop = lambda n: (not crop_hit) or KB[n]["crop"] in crop_hit
    # 3. disease-specific words
    specific = [n for n, terms in SPECIFIC_TERMS.items() if any(norm(t) in q for t in terms)]
    specific = [n for n in specific if in_crop(n)]
    if specific:
        return specific
    # 4. generic "blight" words
    if any(norm(t) in q for t in BLIGHT_FAMILY_TERMS):
        fam = [n for n in KB if n in BLIGHT_FAMILY and in_crop(n)]
        if fam:
            return fam
    # 5. only a crop was typed: offer that crop's diseases
    if crop_hit:
        return [n for n in KB if KB[n]["crop"] in crop_hit]
    return []


# ---------------------------------------------------------------------------
# Gemini helper
# ---------------------------------------------------------------------------
def generate(contents, config=None):
    """Try each model once; if Google is busy, move to the next model quickly."""
    last_error = None
    for model in MODELS:
        try:
            start = time.time()
            r = client.models.generate_content(model=model, contents=contents, config=config)
            print(f"USED MODEL: {model} ({time.time() - start:.1f}s)")
            return r.text
        except Exception as e:
            last_error = e
            print(f"{model} failed:", repr(e)[:200])
    raise last_error


# ---------------------------------------------------------------------------
# Cached translation of knowledge-base entries (with a number check for doses)
# ---------------------------------------------------------------------------
CACHE_FILE = "translations_cache.json"
CACHE_LOCK = threading.Lock()
try:
    with open(CACHE_FILE, encoding="utf-8") as f:
        CACHE = json.load(f)
except Exception:
    CACHE = {}


def save_cache():
    try:
        with CACHE_LOCK:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(CACHE, f, ensure_ascii=False, indent=1)
    except Exception as e:
        print("cache save failed:", repr(e)[:100])


def numbers_in(text):
    """All numbers in a text, with native-script digits turned into 0-9."""
    ascii_text = "".join(str(unicodedata.digit(ch, "")) if ch.isdigit() else ch for ch in str(text))
    return Counter(re.findall(r"\d+(?:\.\d+)?", ascii_text))


def numbers_ok(source, translated):
    need, got = numbers_in(source), numbers_in(translated)
    return all(got[k] >= v for k, v in need.items())


def english_fields(name):
    e = KB[name]
    return {f: e.get(f, "") for f in TR_FIELDS}


SCRIPT_RANGES = {"te": (0x0C00, 0x0C7F), "kn": (0x0C80, 0x0CFF), "hi": (0x0900, 0x097F)}


def in_native_script(text, lang):
    """True if most of the letters are in the language's own script (not English letters)."""
    lo, hi = SCRIPT_RANGES.get(lang, (0, 0))
    if not lo:
        return True
    letters = [c for c in str(text) if c.isalpha()]
    if len(letters) < 25:          # very short text (names, labels): do not judge
        return True
    native = sum(lo <= ord(c) <= hi for c in letters)
    return native / len(letters) >= 0.5


def translate_entry(name, lang):
    """Return (fields, translated_ok). Never raises; falls back to English."""
    if lang == "en" or lang not in LANGS:
        return english_fields(name), True
    key = f"{name}|{lang}"
    if key in CACHE:
        return CACHE[key], True
    src = english_fields(name)
    prompt = (
        f"Translate the JSON values below into simple {LANGS[lang]} for Indian farmers. "
        f"Write every sentence in the native {LANGS[lang]} script, NOT in English letters and NOT transliterated. "
        "Keep the JSON keys unchanged. Rules: keep every number, unit and value exactly as given and write "
        "numbers with digits 0-9 (not native-script digits); keep product and chemical names "
        "(for example Mancozeb, Tricyclazole, Trichoderma viride) in English letters; "
        "do not add, remove or change any dose, product or instruction; no markdown. "
        "Reply with JSON only. JSON: " + json.dumps(src, ensure_ascii=False)
    )
    data = None
    for attempt in (1, 2, 3):
        try:
            raw = generate(prompt, config=types.GenerateContentConfig(response_mime_type="application/json"))
            d = json.loads(raw.replace("```json", "").replace("```", "").strip())
        except Exception as e:
            print("translate failed:", name, lang, repr(e)[:150])
            continue
        bad = [f for f in TR_FIELDS if str(d.get(f, "")).strip() and not in_native_script(d.get(f, ""), lang)]
        if not bad:
            data = d
            break
        print(f"wrong script (attempt {attempt}), retrying:", name, lang, bad)
    if data is None:
        return src, False          # not cached, so it is tried again next time
    out = {}
    for f in TR_FIELDS:
        text = str(data.get(f, "")).strip()
        if not text:
            text = src[f]
        elif f in DOSE_FIELDS and not numbers_ok(src[f], text):
            print("dose number check failed, using English:", name, lang, f)
            text = src[f]
        out[f] = text
    CACHE[key] = out
    save_cache()
    return out, True


WARMING = set()


def warm(lang):
    """Translate every disease for one language in the background (so pages open fast)."""
    if lang == "en" or lang in WARMING:
        return
    WARMING.add(lang)

    def work():
        for name in KB:
            if f"{name}|{lang}" not in CACHE:
                translate_entry(name, lang)
                time.sleep(5)   # stay under the free-tier request limit
        WARMING.discard(lang)

    threading.Thread(target=work, daemon=True).start()


@app.on_event("startup")
def startup():
    if os.getenv("WARM", "1") == "1":
        def all_langs():
            for lg in ("te", "kn", "hi"):
                warm(lg)
                while lg in WARMING:
                    time.sleep(2)
        threading.Thread(target=all_langs, daemon=True).start()


def pack(name, lang, fields, extra=None):
    e = KB[name]
    d = {
        "disease": name,
        "disease_local": NAMES[name].get(lang, name),
        "crop": e["crop"],
        "crop_local": CROP_NAMES[e["crop"]].get(lang, e["crop"]),
        "severity": e["severity"],
        "source": e["source"],
        "dose_source": e.get("dose_source", ""),
        "organic_product": fields["organic_product"],
        "chemical_product": fields["chemical_product"],
        "organic_product_en": e.get("organic_product", ""),
        "chemical_product_en": e.get("chemical_product", ""),
    }
    d.update(extra or {})
    return d


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/")
def home():
    return FileResponse("index.html")


@app.get("/names")
def names():
    """Disease and crop names in all four languages (for typing and buttons)."""
    return {"diseases": [{"name": n, "crop": KB[n]["crop"], "names": NAMES[n]} for n in KB],
            "crops": CROP_NAMES}


@app.get("/lookup")
def lookup(q: str = ""):
    return {"matches": find_diseases(q)}


@app.get("/disease")
def disease(name: str, lang: str = "en"):
    """Full advice for one disease, written from the knowledge base (used for typed names)."""
    if name not in KB:
        return {"status": "error", "message": "Unknown disease."}
    fields, ok = translate_entry(name, lang)
    return pack(name, lang, fields, {
        "status": "ok",
        "typed": True,
        "translated": ok,
        "confidence": None,
        "symptoms": fields["symptoms"],
        "organic": fields["organic_treatment"],
        "chemical": fields["chemical_treatment"],
        "prevention": fields["prevention"],
        "practices": fields["practices"],
        "safety": fields["safety_note"],
    })


@app.get("/diseases")
def diseases(lang: str = "en"):
    """Used by the Library page. Uses only cached translations so it is always quick."""
    if lang not in LANGS:
        lang = "en"
    rows, pending = [], False
    for name, entry in KB.items():
        if lang == "en":
            fields, done = english_fields(name), True
        else:
            fields = CACHE.get(f"{name}|{lang}")
            done = fields is not None
            if not done:
                fields, pending = english_fields(name), True
        rows.append({"name": name, "name_local": NAMES[name].get(lang, name),
                     "crop": entry["crop"], "crop_local": CROP_NAMES[entry["crop"]].get(lang, entry["crop"]),
                     "regions": entry.get("regions", []), "translated": done,
                     "source": entry["source"], "dose_source": entry.get("dose_source", ""),
                     "aliases": list(NAMES[name].values()), **fields})
    if pending:
        warm(lang)
    return {"pending": pending, "items": rows}


POSSIBLE = {
    "en": "Not sure. It may be {d}. Please check with your Krishi Vigyan Kendra before you spray anything.",
    "te": "ఖచ్చితంగా తెలియదు. ఇది {d} అయి ఉండవచ్చు. ఏదైనా పిచికారీ చేసే ముందు మీ కృషి విజ్ఞాన కేంద్రాన్ని సంప్రదించండి.",
    "kn": "ಖಚಿತವಿಲ್ಲ. ಇದು {d} ಆಗಿರಬಹುದು. ಏನನ್ನಾದರೂ ಸಿಂಪಡಿಸುವ ಮೊದಲು ನಿಮ್ಮ ಕೃಷಿ ವಿಜ್ಞಾನ ಕೇಂದ್ರವನ್ನು ಸಂಪರ್ಕಿಸಿ.",
    "hi": "पक्का नहीं है। यह {d} हो सकता है। कुछ भी छिड़कने से पहले अपने कृषि विज्ञान केंद्र से सलाह लें।",
}


@app.get("/manifest.json")
def manifest():
    return JSONResponse({"name": "Crop Doctor", "short_name": "Crop Doctor", "start_url": "/",
                         "display": "standalone", "background_color": "#123524", "theme_color": "#123524",
                         "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}]})


@app.get("/icon.svg")
def icon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512" fill="#123524"/>'
           '<path d="M256 96C150 150 120 250 190 340c20 26 50 40 66 76 16-36 46-50 66-76 70-90 40-190-66-244z" fill="#8fbf8f"/>'
           '<path d="M256 150v230" stroke="#123524" stroke-width="14" fill="none"/></svg>')
    return Response(svg, media_type="image/svg+xml")


@app.get("/sw.js")
def service_worker():
    return FileResponse("sw.js", media_type="application/javascript")


@app.post("/feedback")
async def feedback(request: Request):
    """Saves a farmer's 'was this correct?' answer to feedback.jsonl (real accuracy data after the hackathon)."""
    try:
        d = await request.json()
        row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "disease": str(d.get("disease", ""))[:80],
               "correct": bool(d.get("correct")), "lang": str(d.get("lang", ""))[:3],
               "confidence": d.get("confidence")}
        with open("feedback.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {"status": "ok"}
    except Exception:
        return {"status": "error"}


@app.post("/diagnose")
async def diagnose(request: Request, file: UploadFile = File(...), lang: str = Form("en"),
                   region: str = Form("Karnataka")):
    try:
        if lang not in LANGS:
            lang = "en"
        if too_many(client_ip(request)):
            return {"status": "error", "message": TOO_MANY.get(lang, TOO_MANY["en"])}
        img_bytes = await file.read(MAX_PHOTO_BYTES + 1)
        if len(img_bytes) > MAX_PHOTO_BYTES:
            return {"status": "error", "message": TOO_BIG.get(lang, TOO_BIG["en"])}
        media = file.content_type or "image/jpeg"
        if not media.startswith("image/"):
            return {"status": "low_confidence", "message": FALLBACK.get(lang, FALLBACK["en"])}
        language = LANGS[lang]

        prompt = (
            "You are a plant pathologist helping Indian farmers. Look at this leaf photo carefully. "
            f"Here is the verified knowledge base: {json.dumps(KB_FOR_PROMPT, ensure_ascii=False)}. "
            "Step 1: describe what you see: the SHAPE of the damage (round spots, diamond-shaped spots, "
            "long stripes or streaks, powdery pustules, or ooze), spot size (tiny/small/large), "
            "number of spots (few/many), and whether there are concentric rings, tiny black dots, or yellow halos. "
            "Step 2: compare these observations against the 'symptoms' of EVERY knowledge base entry. "
            "Choose the disease ONLY from the knowledge base keys, or 'unknown' if none fits well. "
            "If two diseases look similar, pick the one whose description matches best, and lower your confidence. "
            "Only choose a disease if at least TWO distinguishing features from its 'symptoms' are clearly visible in the photo. "
            "Never describe a feature in your advice that is not visible in the photo. "
            "Confidence must be below 0.6 if you are unsure. "
            f"Step 3: if it matches, write each section below in simple {language}, "
            "each one 1 or 2 short sentences (under 35 words), using ONLY that disease's entry. "
            f"Farmer's region: {region}. "
            "symptoms = what the farmer should look for; "
            "organic = what to do now (organic and cultural steps first); "
            "chemical = chemical control as a LAST option, as per label; "
            "prevention = how to stop it coming back; "
            "practices = good farming practices; "
            "safety = the safety precautions from the entry's safety_note, plus: follow the product label and "
            "consult a Krishi Vigyan Kendra before spraying, and do not spray when rain is expected. "
            "Do not invent doses or products. No markdown. "
            'Reply with JSON only: {"observations": "...", "disease": "...", "confidence": 0.0 to 1.0, '
            '"symptoms": "...", "organic": "...", "chemical": "...", "prevention": "...", '
            '"practices": "...", "safety": "..."}. '
            'If unknown, use "" for every section.'
        )
        raw = await run_in_threadpool(
            generate,
            [types.Part.from_bytes(data=img_bytes, mime_type=media), prompt],
            types.GenerateContentConfig(response_mime_type="application/json"),
        )
        print("RAW MODEL OUTPUT:", raw[:1000])
        result = json.loads(raw.replace("```json", "").replace("```", "").strip())

        name = result.get("disease", "unknown")
        conf = float(result.get("confidence", 0))
        sections = {k: str(result.get(k, "")).strip() for k in SECTION_KEYS}

        if name in KB and 0.5 <= conf < 0.7:
            shown = NAMES[name].get(lang, name)
            return {"status": "possible", "disease": name,
                    "message": POSSIBLE.get(lang, POSSIBLE["en"]).format(d=shown)}
        if name not in KB or conf < 0.7 or not sections["symptoms"] or not sections["organic"]:
            return {"status": "low_confidence", "message": FALLBACK.get(lang, FALLBACK["en"])}

        fields, ok = await run_in_threadpool(translate_entry, name, lang)
        return pack(name, lang, fields, {"status": "ok", "translated": ok,
                                         "confidence": round(conf * 100), **sections})
    except Exception as e:
        print("ERROR:", repr(e))
        return {"status": "error", "message": BUSY.get(lang, BUSY["en"])}
