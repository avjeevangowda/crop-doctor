# 🏆 Avishkaar Season 4: Virtual Hackathon

---

# Crop Doctor

**Team: Code Hackers**
**Members:** Jeevan Gowda A V, Hruthwick M S, Shuchivrath S M

**Live app:** https://crop-doctor-hv9v.onrender.com
(The free Render plan sleeps when nobody uses it. The first visit can take 30 to 60 seconds.)

**Demo video:** https://youtube.com/shorts/eGc44G71iYU

**Supporting documents (screenshots and extra files):** https://drive.google.com/drive/folders/1CbkMlbRjp2XJqUBbQIhH96FBfDIySBNq?usp=drive_link

**Source code:** https://github.com/avjeevangowda/crop-doctor

Crop Doctor helps farmers find out what is wrong with a crop leaf. The farmer takes a photo, and the app names the likely disease and gives treatment advice in English, Telugu, Kannada or Hindi. It also shows the local weather and a simple spray guide.

<img width="1917" height="1078" alt="Screenshot 2026-11-27 210129" src="https://github.com/user-attachments/assets/a7341a39-90eb-4218-9885-21a5ab9c2afb" />


## What it does

- **Photo diagnosis.** Upload a leaf photo and get the likely disease, a confidence level, symptoms, organic and chemical treatment with doses, prevention and safe-spraying notes.
- **Honest about uncertainty.** Full treatment advice appears only when confidence is 70% or more. At 50 to 70% the app shows a "possible match" and says to check with your Krishi Vigyan Kendra before spraying. Below that it says it could not identify the leaf.
- **Type or speak the disease name.** Farmers can search the disease library by typing, or by voice in Chrome and Edge.
- **Four languages.** English, Telugu, Kannada and Hindi, with a Listen button that reads the advice aloud.
- **Weather and spray guide.** A 5-day forecast from Open-Meteo, with a simple "spray / do not spray" hint.
- **Choose your location in four ways.**
  - GPS
  - Village or town name search (Open-Meteo and OpenStreetMap)
  - 6-digit PIN code
  - Tap on a map, with a satellite view
- **Remembers the last location** on that phone.
- **Installable and works offline.** It can be added to the phone's home screen. Pages opened before, such as the Library, open without internet. Taking a new photo needs internet.
- **Farmer feedback.** "Was this result correct?" buttons save answers to `feedback.jsonl`, so accuracy can be measured on real use.

## Diseases covered (8)

| Crop | Diseases |
|---|---|
| Tomato | Early Blight, Late Blight, Septoria Leaf Spot |
| Paddy | Blast, Brown Spot, Bacterial Leaf Blight |
| Maize | Northern Leaf Blight, Common Rust |

States: Karnataka, Tamil Nadu, Maharashtra and Andhra Pradesh (the list varies by crop).

## How it works

1. The photo is sent to the Gemini API together with the symptom descriptions from our knowledge base (`kb.json`).
2. Gemini picks the best matching disease and gives a confidence score. It can only choose from the 8 diseases in the knowledge base, or say it is unsure.
3. Treatment text and doses come from `kb.json`, not from the AI. Sources are TNAU, ICAR and the ICAR-Indian Institute of Maize Research, and each disease lists its source.
4. For Telugu, Kannada and Hindi, the text is translated by Gemini. The app checks that the result is written in the correct script, retries if not, and saves good translations in `translations_cache.json`.

## Tech

- Backend: Python, FastAPI, Google Gemini API
- Frontend: one `index.html` page with plain JavaScript (no framework)
- Offline and install: service worker (`sw.js`) and web manifest
- Maps and weather: Leaflet with OpenStreetMap, Open-Meteo, OpenStreetMap Nominatim
- Hosting: Render

## Run it on your computer

1. Install Python 3.10 or newer.
2. In the project folder:
   ```
   python -m venv venv
   venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Create a file named `.env` with your Gemini key from Google AI Studio:
   ```
   GEMINI_API_KEY=your-key-here
   ```
4. Start the app:
   ```
   uvicorn main:app --reload
   ```
5. Open http://127.0.0.1:8000

Never commit `.env`. It is listed in `.gitignore`.

## Deploy on Render

- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Environment variable: `GEMINI_API_KEY`
- Push to GitHub and Render redeploys by itself.

Render's disk resets on each deploy, so translations are made again and feedback answers are lost. Open each language once before a demo.

## Measuring accuracy

`evaluate.py` tests the running app on your own photos.

1. Make a folder `test_photos` with one sub-folder per disease, named exactly like the disease in `kb.json`. Use photos that were not used to write the symptom text.
2. Start the app, then run `python evaluate.py`.
3. It prints correct, wrong and "could not identify" counts and saves every result in `results.csv`.

**Test result:** We have not yet run a measured accuracy test, so we do not quote an accuracy percentage. The test script is ready, and a test on real field photos is our next step. Until then, the app is built to say it is not sure when confidence is low, instead of guessing.

## Limits

- Diagnosis is Gemini's reading of a photo compared with our 8-disease knowledge base. It is not a laboratory test.
- No accuracy percentage has been measured yet.
- Only 8 diseases are covered. A leaf with another disease may be matched to the closest one or reported as unsure.
- Doses are crop-level figures from TNAU and ICAR pages. Some diseases have no tested dose, and the app says so. Always read the product label and ask your Krishi Vigyan Kendra.
- Telugu, Kannada and Hindi text is machine translated and still needs a native-speaker check.
- Village search does not cover every village in India. GPS, PIN code and the map picker work for any place.
- The map, weather and village name lookup need internet. The free Nominatim service is fine for a demo but not for heavy traffic.
- The free Gemini quota limits how many photos can be checked per minute and per day.

## Next steps

- Accuracy test on real field photos
- Native-speaker review of Telugu, Kannada and Hindi text
- More crops and diseases
- Weather risk warnings, once temperature and humidity limits are confirmed from a TNAU or ICAR source
- Full village directory from Census data

## Files

| File | Purpose |
|---|---|
| `main.py` | Server, Gemini calls, translation, feedback |
| `index.html` | The whole app page |
| `kb.json` | Disease knowledge base with doses and sources |
| `sw.js` | Offline and install support |
| `evaluate.py` | Accuracy test |
| `organic_alternatives.xlsx` | Organic options and doses with sources (kept in the Google Drive folder) |
| `requirements.txt` | Python packages |
