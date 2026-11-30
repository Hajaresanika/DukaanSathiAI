# DukaanSathi AI

**Your shop. Your language. Your voice.**

A voice-first order-taking prototype for Indian neighbourhood retailers. A shopkeeper speaks an order in Hindi, Marathi or English; the browser transcribes speech; the app extracts supported products and quantities, previews the total, confirms the order and creates a printable receipt.

## Problem
Many small retailers take orders verbally but may still write them manually or switch between screens and forms. This creates friction during busy periods and can make digital tools harder to use for people who are more comfortable speaking than typing.

## What this prototype does
1. Captures speech using the browser Web Speech API (Hindi, Marathi or English locale selection).
2. Shows the transcript so the shopkeeper can review it.
3. Parses a small demo catalogue (rice, wheat, sugar, oil, milk, tea, soap and dal).
4. Previews the line items and total.
5. Saves a confirmed order and generates a printable receipt.

The prototype intentionally focuses on one end-to-end flow rather than claiming to be a complete retail management product.

## Run with Docker Compose
Requirements: Docker Desktop with Docker Compose.

```bash
docker compose up --build
```

Open http://localhost:8000

To stop:
```bash
docker compose down
```

Orders are stored in a Docker named volume (`dukaan_data`).

## Environment variables and API keys
No environment variables or API keys are required for the current prototype. `.env.example` is included. The app must start without a `.env` file.

## Voice and browser dependency
Live voice capture uses the browser's Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`). Use a current version of Google Chrome and allow microphone access. Browser support and recognition quality vary by device, locale, accent and internet connection. The browser's speech service may process audio outside this application; this prototype does not operate as an offline speech recognizer. If speech recognition is unavailable, the transcript field can be used as a demo fallback, but the intended primary interaction is voice.

## API endpoints
- `GET /api/health` — health check
- `GET /api/catalog` — demo catalogue
- `POST /api/parse` — parse a transcript and preview an order
- `POST /api/orders` — confirm and save an order
- `GET /api/orders` — list recent orders

## Example demo phrases
- Hindi/English: `2 kilo chawal at 60 rupees per kilo and 1 litre oil at 150 rupees per litre`
- English: `3 kg wheat and 2 soap`
- Marathi: `दोन किलो तांदूळ`

The catalogue has demo prices. Confirm or edit pricing before any real-world use. This is a hackathon prototype, not a production billing or accounting system.

## Tech stack
- Python 3.11
- FastAPI
- Vanilla HTML, CSS and JavaScript
- Browser Web Speech API
- Docker Compose

## Limitations and next steps
- Current parser supports a small fixed catalogue and simple order phrases.
- Quantity, product and price extraction should be validated with shopkeepers across accents and dialects.
- Production deployment would need authentication, tenant separation, stronger data validation, secure storage, backups, privacy controls and a robust speech provider strategy.
- Future versions could add local product catalogues, customer credit ledgers, inventory alerts and integrations with retailer tools.

## Market context
A Government of Maharashtra Economic Advisory Council report describes approximately 12–13 million kirana and neighbourhood stores in India (report section: Trade and Retail; estimate references 2021-era sources). This is a broad market context figure, not a verified count of addressable paying customers. The first target segment should be owner-operated grocery shops in tier-2/tier-3 cities.

## Pitch deck
See `pitch_deck.pdf` in this repository.
