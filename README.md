# Tenda Cloud per Home Assistant

[Note di rilascio](CHANGELOG.md)

L’integrazione mostra la connettività cloud dei dispositivi associati a un account Tenda WiFi con email e password. Cerca i dispositivi nella regione dell’account e aggiorna l’inventario ogni due minuti. Il sensore di connettività distingue un dispositivo dichiarato offline dal cloud da un inventario temporaneamente indisponibile.

## Installazione

1. Copia la cartella `custom_components/tenda_cloud` nella directory di configurazione di Home Assistant, sotto `custom_components`.
2. Riavvia Home Assistant per caricare il componente.
3. Apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione** e cerca **Tenda Cloud**.
4. Inserisci l’email, la password e il codice paese dell’account Tenda WiFi. Per un account registrato in Italia usa `IT`.

Home Assistant conserva il token della sessione nelle voci di configurazione. Se il cloud revoca la sessione, Home Assistant richiede di inserire di nuovo la password.

## Riavvio del 4G03V4

Per il Tenda 4G03V4, la pagina del dispositivo mostra il pulsante **Riavvia** nella sezione **Configurazione**. Per un account già configurato con la versione 0.1.0, apri il menu dell’integrazione **Tenda Cloud**, scegli **Riconfigura** e immetti la password Tenda WiFi. Home Assistant conserva il valore derivato richiesto per autenticarsi al server dei dispositivi.

Il pulsante invia una sola richiesta e attende la risposta del modem. In **Diagnostica**, **Esito richiesta di riavvio** distingue la ricezione confermata dall’effettivo riavvio verificato con il **Tempo di attività del modem**. Home Assistant attende un minuto e aggiorna i sensori automaticamente, senza ricaricare l’integrazione. Se il modem non è pronto, ritenta solo la lettura a intervalli di almeno 30 secondi, per un massimo di cinque minuti; poi riprende il polling normale. Durante il recupero, **Aggiorna diagnostica** non aggiunge richieste.

## Info Internet del 4G03V4

Nella stessa sezione trovi stato SIM e connessione mobile, operatore, rete, banda, qualità e potenza del segnale, IP WAN, traffico e velocità. La potenza del segnale è mostrata come 1–4 tacche (scala indicativa), con il valore in dBm negli attributi. Il tempo di attività è mostrato in ore, minuti e secondi e conserva i secondi totali negli attributi. I sensori si aggiornano a ogni lettura riuscita e restano indisponibili quando il modem non restituisce il dato. **Numero SIM** e **IMEI** si possono abilitare dalle impostazioni delle singole entità: sono disabilitati inizialmente perché identificano la SIM e il modem.

L’app Tenda WiFi Android legge queste informazioni quando si apre la schermata. In Home Assistant c’è una prima lettura all’avvio, poi almeno cinque minuti tra i tentativi sullo stesso modem (normalmente circa sei minuti, al primo aggiornamento utile dell’inventario). Tutti i sensori condividono tre letture su una sola sessione; abilitare **Numero SIM** o **IMEI** non aggiunge richieste. Le velocità sono quindi campioni periodici, non misure in tempo reale.

Il pulsante **Aggiorna diagnostica** chiede una lettura anticipata quando sono trascorsi almeno cinque minuti dall’ultimo tentativo. Se la lettura è ancora recente o una sessione è già in corso, non invia richieste e il normale aggiornamento automatico rimane attivo.

## Protocollo verificato

Il client segue il flusso di selezione della regione, controllo dell’account, autenticazione, rinnovo del token e lettura dell’inventario identificato nel bytecode dell’APK Android `com.tenda.router.app`, versione 4.7.8, build 222. Ho controllato l’integrità dell’archivio e la corrispondenza dei file DEX esaminati. [Download ufficiale Tenda WiFi](https://download.cloud.tenda.com.cn/down/app)

SHA-256 dell’APK

```text
b9978292e0da7fe5f1893f24bedb6f115cc2a9d014609dd46783f4be8d043bd8
```

Il servizio Tenda ha confermato il server europeo per l’Italia. Il client Python ha verificato la connessione HTTPS e ricevuto una risposta JSON dal server regionale in una prova senza account.

I test automatici simulano login, inventario, scadenza della sessione, risposte malformate e trasporto del comando di riavvio. Eseguili in un ambiente Python con Home Assistant installato tramite `python -m unittest discover -s tests -v`.

Il collaudo locale su Home Assistant Core 2026.12.0 ha verificato l’aggiunta e la rimozione dell’integrazione, l’aggiornamento dei sensori, il rinnovo del token e la riautenticazione con risposte cloud simulate.

Con un account Tenda WiFi effettivo sono state verificate le letture diagnostiche e il riavvio di un 4G03V4.

## Istanza di prova sul Mac

L’istanza locale usa Home Assistant Core 2026.12.0 e la configurazione in `.tenda-tools/ha-local`. Il componente caricato è quello di questo progetto. [Apri Home Assistant locale](http://127.0.0.1:8123/)

Completa la configurazione iniziale, poi apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Tenda Cloud**. Inserisci le credenziali Tenda WiFi nell’interfaccia per verificare l’inventario e lo stato cloud dei tuoi dispositivi.
