# Linee guida per agenti AI — Monitoraggio Bandi

Questo file definisce le regole operative per qualsiasi agente AI che lavora sul repository `Monitoraggio-bandi`.

## 1. Avviso obbligatorio prima della prima modifica

- **La prima volta che stai per effettuare un cambiamento** (all'inizio di una sessione o prima della prima modifica ai file del repository), **avvisa sempre l'utente** spiegando brevemente quali file intendi modificare e perché, prima di applicare la modifica.

## 2. Metodologia di lavoro: TDD per aree funzionali

Ogni nuova funzionalità, modifica o correzione di bug deve seguire il **Test-Driven Development (TDD)** organizzato per **aree funzionali**:

1. **Red**: scrivi prima i test automatici per l'area funzionale coinvolta e verifica che falliscano.
2. **Green**: scrivi il codice minimo necessario a far passare i test.
3. **Refactor**: migliora leggibilità e struttura mantenendo tutti i test verdi.

### Aree funzionali del progetto

| Area funzionale | File principali | Responsabilità |
| --- | --- | --- |
| **Scraping e raccolta link** | `monitor.py` (`parse_page_items`, `fetch_page_items`, `KEYWORDS`), `tests/test_monitor.py` | Scaricamento pagine con retry, rimozione elementi rumorosi, normalizzazione URL, risoluzione titoli CTA, filtro link pertinenti e calcolo hash. Test con `python3 -m unittest discover -s tests -v`. |
| **Gestione stato e notifiche** | `monitor.py` (`check_sites`, `render_email_html`, `main`, `send_email`), `email_template.html`, `state.json`, `tests/test_monitor.py` | Controllo concorrente dei portali, conservazione stato in caso di errore, aggiornamento di `state.json`, rendering template HTML e invio email di riepilogo. |
| **Configurazione portali** | `sites.json` | Elenco degli enti e degli URL monitorati. |
| **Dashboard HTML e filtri** | `index.html`, `styles.css`, `dashboard.js`, `app.js`, `tests/dashboard.test.js` | Struttura e stili della dashboard, classificazione lato client (`inferArea`, `inferCategory`), filtri rapidi e combinati, rendering delle card. Test eseguibili con `npm test` (`node --test`). |
| **Automazione GitHub Actions** | `.github/workflows/blank.yml` | Esecuzione schedulata quotidiana di `monitor.py` e commit automatico di `state.json`. |

## 3. Regole generali

- Non modificare `state.json` manualmente se non richiesto esplicitamente (viene aggiornato dal workflow automatico).
- Mantieni le modifiche piccole, mirate all'area funzionale richiesta e facilmente verificabili.
- Esegui sempre i test dell'area funzionale modificata (e della suite esistente) prima di fare commit.
