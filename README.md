# Quiz di Economia — UniPD

App web per allenarsi sulle **domande chiuse di controllo** del corso di Economia e
Organizzazione Aziendale. Tutte le **458 domande** sono già caricate, con le risposte
corrette verificate sul solutore ufficiale.

## Funzionalità
- 🎯 Quiz per singolo argomento (FC0, F1…F6, C1…C7) o su tutti gli argomenti
- 🔁 Modalità "ripassa gli errori": ripropone solo le domande sbagliate (pesate per
  numero di errori e recenza)
- 📈 Progressi e statistiche nel tempo, con precisione per argomento
- 📱 Interfaccia responsive: telefono, iPad e PC
- 🌐 Funziona in locale sulla tua rete Wi-Fi

## Stack
- Backend: Python + Flask, database SQLite (`sqlite3` stdlib)
- Frontend: single-page in HTML/JS/CSS vanilla (niente build), grafici con Chart.js

## Avvio
```bash
pip install -r requirements.txt
python import_questions.py   # carica le domande in quiz.db (idempotente)
python app.py                # avvia il server
```
All'avvio vengono stampati due indirizzi:
- `http://localhost:5000` — su questo dispositivo
- `http://<ip-locale>:5000` — da iPad/altri device sulla stessa rete Wi-Fi

> Quest'app può essere usata solo sulla rete locale quando la avvii.

## Struttura
```
app.py                 server Flask + API + creazione schema
import_questions.py    importer idempotente (legge seed/*.json)
seed/                  banca dati delle domande (JSON)
static/index.html      frontend (SPA)
requirements.txt
```
