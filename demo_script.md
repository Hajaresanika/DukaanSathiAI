# 3-minute YouTube demo script

**0:00–0:20 — Problem**
Small shopkeepers take orders all day. Typing or navigating forms can interrupt customer service. DukaanSathi AI lets the shopkeeper start with speech.

**0:20–0:40 — Open the app**
Show the app at localhost:8000. Select Hindi, Marathi or English and explain that the browser microphone is the primary input.

**0:40–1:25 — Live voice flow**
Click the microphone and say: “2 kilo chawal at 60 rupees per kilo and 1 litre oil at 150 rupees per litre.” Show the transcript appearing. If recognition is unavailable during recording, fix browser microphone permissions and retry; do not pretend typed text is a voice interaction.

**1:25–2:05 — Preview and confirm**
Click Preview order. Show extracted products, quantities and total. Confirm the order.

**2:05–2:35 — Receipt and order history**
Show the generated receipt, print/save action and recent orders list.

**2:35–3:00 — Dependencies and roadmap**
Explain: FastAPI + Docker Compose; speech recognition via browser Web Speech API, with browser/internet/locale availability risks; no paid API keys required for the current prototype. Mention next steps: field testing, broader catalogue and stronger multilingual parsing.
