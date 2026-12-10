# Tenda WiFi - Cloud per Home Assistant

[Note di rilascio](CHANGELOG.md)

L’integrazione mostra la connettività cloud dei dispositivi associati a un account Tenda WiFi con email e password. Cerca i dispositivi nella regione dell’account e aggiorna l’inventario ogni due minuti. Il sensore di connettività distingue un dispositivo dichiarato offline dal cloud da un inventario temporaneamente indisponibile.

## Installazione

### HACS

Quando il repository è pubblicato su GitHub, aggiungilo in HACS come integrazione oppure cercalo tra le integrazioni disponibili. HACS installerà automaticamente `custom_components/tenda_cloud` e gli aggiornamenti pubblicati con tag semantici.

### Installazione manuale

1. Copia la cartella `custom_components/tenda_cloud` nella directory di configurazione di Home Assistant, sotto `custom_components`.
2. Riavvia Home Assistant per caricare il componente.
3. Apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione** e cerca **Tenda WiFi - Cloud**.
4. Inserisci l’email, la password e il codice paese dell’account Tenda WiFi. Per un account registrato in Italia usa `IT`.

Home Assistant conserva il token della sessione nelle voci di configurazione. Se il cloud revoca la sessione, Home Assistant richiede di inserire di nuovo la password.

## Riavvio del 4G03V4

Per il Tenda 4G03V4, la pagina del dispositivo mostra il pulsante **Riavvia** nella sezione **Configurazione**. Per un account già configurato con la versione 0.1.0, apri il menu dell’integrazione **Tenda WiFi - Cloud**, scegli **Riconfigura** e immetti la password Tenda WiFi. Home Assistant conserva il valore derivato richiesto per autenticarsi al server dei dispositivi.

Il pulsante invia una sola richiesta e attende la risposta del modem. In **Diagnostica**, **Esito richiesta di riavvio** distingue la ricezione confermata dall’effettivo riavvio verificato con il **Tempo di attività del modem**. Home Assistant attende 80 secondi e aggiorna i sensori automaticamente, senza ricaricare l’integrazione. Se il modem non è pronto, ritenta solo la lettura a intervalli di almeno 30 secondi, per un massimo di cinque minuti; poi riprende il polling normale. Durante il recupero, **Aggiorna diagnostica** non aggiunge richieste.

## Info Internet del 4G03V4

Nella stessa sezione trovi stato SIM e connessione mobile, operatore, rete, banda, qualità e potenza del segnale, IP WAN, traffico e velocità. Le tacche seguono la qualità riportata dal modem e usata dall’app Tenda: 3 per Eccellente, 2 per Buono, 1 per Discreto, 0 per Nessun segnale. La potenza in dBm resta negli attributi del sensore. Il tempo di attività è mostrato in ore, minuti e secondi e conserva i secondi totali negli attributi. I sensori si aggiornano a ogni lettura riuscita e restano indisponibili quando il modem non restituisce il dato. **Numero SIM** e **IMEI** si possono abilitare dalle impostazioni delle singole entità: sono disabilitati inizialmente perché identificano la SIM e il modem.

L’app Tenda WiFi Android legge queste informazioni quando si apre la schermata. In Home Assistant c’è una prima lettura all’avvio, poi il polling automatico attende almeno cinque minuti dall’ultimo tentativo sullo stesso modem (normalmente circa sei minuti, al primo aggiornamento utile dell’inventario). Tutti i sensori condividono una sola sessione; abilitare **Numero SIM** o **IMEI** non aggiunge richieste. Le velocità sono quindi campioni periodici, non misure in tempo reale.

Il pulsante **Aggiorna diagnostica** chiede subito una lettura se sono passati almeno 30 secondi dall’ultimo tentativo sul modem. Altrimenti la accoda allo scadere dei 30 secondi, senza duplicare la richiesta in caso di più pressioni. Il normale polling automatico non cambia.

**Dispositivi Wi-Fi collegati** mostra il numero di client online; l’attributo `devices` contiene una voce per client, con i dettagli restituiti dal modem (nome, alias, IP, MAC, SSID, banda, produttore, tempo online, velocità e, se presenti, segnale e limiti). I client via cavo e quelli offline non sono inclusi. Viene effettuata una sola lettura aggiuntiva nella sessione diagnostica, non una richiesta per client. Il valore è indisponibile se il modem non risponde e vale zero solo quando non risultano client Wi-Fi online.

## Dashboard Tenda WiFi - Cloud

La [dashboard YAML](custom_components/tenda_cloud/dashboards/modem.yaml) mostra la connessione mobile, l’esito del riavvio e la lista dei client Wi-Fi. Il pulsante di riavvio chiede conferma e mostra il conto alla rovescia di 80 secondi. Tra le antenne compaiono le tacche, il nome dell’operatore e la generazione della rete mobile (per esempio 4G); il valore tecnico resta nell’attributo `raw_band`. Sotto al modem sono disposti IP WAN, traffico e velocità, mentre il tempo di attività compare nell’angolo inferiore dell’immagine. Le entità **Ultimo riavvio** e **Ultimo aggiornamento diagnostica** indicano rispettivamente l’orario di avvio stimato dal tempo di attività e l’ora dell’ultima lettura riuscita. Il protocollo Mobile Data del modem fornisce il giorno reale di azzeramento mensile (`start_date`) e il contatore `monthly_used`; l’entità **Data inizio statistiche** mostra quindi il giorno configurato e il traffico viene visualizzato in MB o GB in base alla dimensione. La scheda **Aggiorna diagnostica** mostra i secondi di attesa e si abilita allo scadere dei 30 secondi dall’ultimo tentativo.

Su un’altra installazione, aggiungi questo blocco a `configuration.yaml` (oppure unisci la voce a `lovelace.dashboards` se esiste già). Se le tue entità hanno ID diversi, sostituisci gli ID nel file YAML con quelli del tuo modem, incluso l’ID usato nella scheda della lista client. Poi riavvia Home Assistant.

```yaml
lovelace:
  dashboards:
    tenda-cloud:
      mode: yaml
      title: Tenda WiFi - Cloud
      icon: mdi:router-wireless
      require_admin: true
      filename: custom_components/tenda_cloud/dashboards/modem.yaml
```

Il pannello è riservato agli amministratori perché mostra gli indirizzi IP e MAC dei client. La dashboard non usa blueprint: il blueprint disponibile per il riavvio è descritto nella sezione seguente.

## Riavvio automatico ogni 4 ore

È incluso il blueprint [riavvio_modem_4_ore.yaml](custom_components/tenda_cloud/blueprints/automation/tenda_cloud/riavvio_modem_4_ore.yaml). Copialo nella cartella `blueprints/automation/tenda_cloud/` della configurazione Home Assistant, quindi crea un’automazione da **Impostazioni → Automazioni e scene → Blueprint**. Seleziona il pulsante **Riavvia** e il sensore **Ultimo riavvio** dello stesso modem Tenda WiFi. Il blueprint controlla il sensore ogni minuto e invia il comando solo dopo almeno quattro ore dall’ultimo riavvio (con una protezione aggiuntiva di quattro ore dall’ultima esecuzione); non viene attivato automaticamente dall’integrazione.

Per visualizzare la foto e il pulsante con conto alla rovescia su un’altra installazione, copia [modem-4g03v4-trasparente.png](custom_components/tenda_cloud/dashboards/modem-4g03v4-trasparente.png) e [tenda-diagnostics-card.js](custom_components/tenda_cloud/dashboards/tenda-diagnostics-card.js) in `www/tenda-cloud/` nella cartella di configurazione di Home Assistant. Aggiungi `/local/tenda-cloud/tenda-diagnostics-card.js` come risorsa di tipo **Modulo JavaScript** in **Impostazioni → Plance → Risorse**. Se gestisci già le risorse via YAML, aggiungila a `lovelace.resources` con `type: module`.

## Protocollo verificato

Il client segue il flusso di selezione della regione, controllo dell’account, autenticazione, rinnovo del token e lettura dell’inventario identificato nel bytecode dell’APK Android `com.tenda.router.app`, versione 4.7.8, build 222. Ho controllato l’integrità dell’archivio e la corrispondenza dei file DEX esaminati. [Download ufficiale Tenda WiFi](https://download.cloud.tenda.com.cn/down/app)

Se il token salvato è scaduto al riavvio di Home Assistant, la lettura iniziale solleva `ConfigEntryAuthFailed`: Home Assistant avvia automaticamente il flusso **Riautenticazione** previsto dalla configurazione dell’integrazione, senza richiedere la rimozione o il reinserimento dell’account.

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

Completa la configurazione iniziale, poi apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Tenda WiFi - Cloud**. Inserisci le credenziali Tenda WiFi nell’interfaccia per verificare l’inventario e lo stato cloud dei tuoi dispositivi.
