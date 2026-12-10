# Note di rilascio

## Prossima versione

- Recuperato il giorno reale di inizio delle statistiche dalla sezione Mobile Data (`start_date`).
- Il traffico mensile usa `monthly_used` e viene esposto in MB sotto 1 GB, oppure in GB oltre 1 GB; i byte grezzi restano nell’attributo `raw_data_used_bytes`.

## 0.4.2 — 2026-12-08

- Aggiunta l’icona ufficiale dell’app Tenda WiFi in `custom_components/tenda_cloud/brand/icon.png`.

## 0.4.1 — 2026-12-07

- Rinominata l’integrazione in **Tenda WiFi - Cloud** senza modificare il dominio tecnico `tenda_cloud`.

## 0.4.0 — 2026-12-07

### Riavvio automatico

- Aggiunto il blueprint **Tenda WiFi - Cloud - riavvio modem ogni 4 ore**.
- Il conteggio parte dal sensore **Ultimo riavvio** del modem selezionato e include una protezione per non inviare richieste duplicate durante il recupero.

### Dashboard e diagnostica

- Aggiornata la dashboard con layout a larghezza uniforme per comandi e timestamp.
- Aggiunti client Wi-Fi, informazioni Internet, stato cloud e recupero automatico dopo il riavvio.
- L’entità **Data inizio statistiche** non mostra più una data calcolata: il modem non fornisce questo campo nel protocollo LTE.

### Distribuzione HACS

- Aggiunto `hacs.json` per identificare il repository come integrazione HACS.
- Aggiunta la validazione automatica del repository tramite GitHub Actions.

## 0.3.0 — 2026-12-07

### Riavvio e recupero

- Il pulsante **Riavvia** del Tenda 4G03V4 usa il comando di riavvio di sistema. L’esito distingue la ricezione del comando dal riavvio verificato tramite il tempo di attività.
- Dopo il comando, Home Assistant attende **60 secondi** e aggiorna automaticamente i sensori, senza ricaricare l’integrazione. Se il modem non è pronto, ritenta solo la lettura a intervalli di almeno **30 secondi**, per un massimo di **5 minuti**. Il comando di riavvio non viene reinviato.
- Corretta l’apertura della sessione con il server del modem. Le sessioni cloud scadute o non più valide vengono rinnovate, quando possibile; altrimenti Home Assistant richiede di ricollegare l’account.

### Diagnostica del 4G03V4

- Aggiunti stato SIM e connessione mobile, operatore, rete, banda, segnale, IP WAN, traffico, velocità e tempo di attività. Il segnale è mostrato con 1–4 tacche e il tempo di attività in ore, minuti e secondi; i valori originali restano negli attributi.
- Aggiunto **Aggiorna diagnostica**. L’inventario si aggiorna ogni 2 minuti, le letture dettagliate normalmente ogni 6 minuti. Il pulsante rispetta l’intervallo minimo e non duplica le richieste durante il recupero.
- **Numero SIM** e **IMEI** sono attivabili dalle impostazioni delle entità e disabilitati per impostazione predefinita. Abilitarli non aggiunge richieste.

Il comando di riavvio è stato verificato su un 4G03V4 reale; il recupero automatico è stato verificato con test simulati e confermato dall’utente nell’istanza locale.
