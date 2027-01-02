<img src="https://updates2mqtt.rhizomatics.org.uk/assets/images/icon.png" width="128" height="128" alt="Updates2MQTT logo">

# updates2mqtt

[![Rhizomatics Open Source](https://img.shields.io/badge/rhizomatics%20open%20source-lightseagreen)](https://github.com/rhizomatics)

[![PyPI - Version](https://img.shields.io/pypi/v/updates2mqtt)](https://pypi.org/project/updates2mqtt/)
[![PyPI Downloads](https://static.pepy.tech/personalized-badge/updates2mqtt?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads)](https://pepy.tech/projects/updates2mqtt)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/rhizomatics/updates2mqtt)
[![Coverage](https://raw.githubusercontent.com/rhizomatics/updates2mqtt/refs/heads/badges/badges/coverage.svg)](https://updates2mqtt.rhizomatics.org.uk/developer/coverage/)
![Tests](https://raw.githubusercontent.com/rhizomatics/updates2mqtt/refs/heads/badges/badges/tests.svg)
[![Publish Python 🐍 distribution 📦 to PyPI and TestPyPI](https://github.com/rhizomatics/updates2mqtt/actions/workflows/pypi-publish.yml/badge.svg)](https://github.com/rhizomatics/updates2mqtt/actions/workflows/pypi-publish.yml)
[![CI](https://github.com/rhizomatics/updates2mqtt/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rhizomatics/updates2mqtt/actions/workflows/ci.yml)
[![CodeQL](https://github.com/rhizomatics/updates2mqtt/actions/workflows/github-code-scanning/codeql/badge.svg)](https://github.com/rhizomatics/updates2mqtt/actions/workflows/github-code-scanning/codeql)
[![Dependabot Updates](https://github.com/rhizomatics/updates2mqtt/actions/workflows/dependabot/dependabot-updates/badge.svg)](https://github.com/rhizomatics/updates2mqtt/actions/workflows/dependabot/dependabot-updates)


## Riepilogo

Lascia che Home Assistant ti informi dei nuovi aggiornamenti alle immagini Docker per i tuoi container.

![Esempio di pagina di aggiornamento Home Assistant](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_detail.png "Home Assistant Updates")![Esempio di note di rilascio Home Assistant](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_release_notes.png "Home Assistant Release Notes"){width=300}

Leggi le note di rilascio e, facoltativamente, fai clic su *Aggiorna* per avviare un Docker *pull* (o facoltativamente *build*) e un *aggiornamento*.

![Esempio di dialogo di aggiornamento Home Assistant](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_dialog.png "Home Assistant Updates"){width=480}


## Descrizione

Updates2MQTT verifica periodicamente la disponibilità di nuove versioni dei componenti e pubblica le informazioni sulle nuove versioni tramite MQTT. Il rilevamento automatico di HomeAssistant è supportato, in modo che tutti gli aggiornamenti possano essere visualizzati nello stesso posto dei componenti e dei componenti aggiuntivi di Home Assistant.

Attualmente sono supportati solo i container Docker, tramite una verifica del registro delle immagini (usando le API Docker v1 o l'API OCI v2) o un repository git per il sorgente (vedi [Build Locali](https://updates2mqtt.rhizomatics.org.uk/local_builds/)), con gestione specifica per Docker, Github Container Registry, Gitlab, Codeberg, Microsoft Container Registry, Quay e LinuxServer Registry, con comportamento adattivo per la maggior parte degli altri. Il design è modulare, quindi è possibile aggiungere altre sorgenti di aggiornamento, almeno per le notifiche. Oltre a Docker Compose, sono supportati anche gli stack **Portainer** per la ricostruzione/il riavvio dei container, vedi [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/). Potrebbe seguire il supporto per **apt** sui sistemi basati su Debian.

I componenti possono anche essere aggiornati, automaticamente o attivati tramite MQTT, ad esempio premendo il pulsante *Installa* nel dialogo di aggiornamento di HomeAssistant. Icone e note di rilascio possono essere specificate per una migliore esperienza HA. Consulta [Integrazione con Home Assistant](https://updates2mqtt.rhizomatics.org.uk/home_assistant/) per i dettagli.

Per iniziare, leggi le pagine [Installazione](https://updates2mqtt.rhizomatics.org.uk/installation/) e [Configurazione](https://updates2mqtt.rhizomatics.org.uk/configuration/).

Per una prova rapida, esegui:

```bash
docker run -v /var/run/docker.sock:/var/run/docker.sock -e MQTT_USER=user1 -e MQTT_PASS=user1 -e MQTT_HOST=192.168.1.5 ghcr.io/rhizomatics/updates2mqtt:latest
```

o senza Docker, usando [uv](https://docs.astral.sh/uv/)

```bash
export MQTT_HOST=192.168.1.1;export MQTT_USER=user1;export MQTT_PASS=user1;uv run --with updates2mqtt python -m updates2mqtt
```

Include anche uno strumento base da riga di comando che eseguirà l'analisi per un singolo container in esecuzione, o recupererà manifest, blob JSON e liste di tag da registri remoti (verificato funzionante con GitHub, GitLab, Codeberg, Quay, LSCR e Microsoft MCR).

## Supporto alle Versioni

Attualmente sono supportati solo i container Docker, anche se altri sono pianificati, probabilmente con priorità per `apt`.

| Ecosistema | Supporto      | Note                                                                                                               |
|------------|---------------|--------------------------------------------------------------------------------------------------------------------|
| Docker     | Scan, Fetch   | Fetch è ``docker pull``, oppure ``git pull`` e ``docker compose build`` per le build locali. Supporto al riavvio per i container ``docker compose`` e degli stack [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/).       |

Dopo che un container è stato ricreato con la nuova immagine, la vecchia immagine può essere rimossa facoltativamente per risparmiare spazio su disco, impostando `remove_old_image: true` nella sezione `docker` del file di configurazione, oppure la variabile d'ambiente `U2M_REMOVE_OLD_IMAGE=true`. Le immagini ancora utilizzate da un altro container, in esecuzione o fermo, vengono mantenute.

## Heartbeat

Un payload JSON di heartbeat viene facoltativamente pubblicato periodicamente su un topic MQTT configurabile, con valore predefinito `healthcheck/{node_name}/updates2mqtt`. Contiene la versione corrente di Updates2MQTT, il nome del nodo, un timestamp, alcune statistiche di base e se Docker è raggiungibile, con il motivo quando non lo è.

## Disponibilità

Updates2MQTT pubblica `online` o `offline` su un topic mantenuto (retained) `updates2mqtt/{node_name}/availability`, con `offline` impostato anche come last will MQTT, e ogni entità di aggiornamento di Home Assistant punta a questo topic. Mentre Updates2MQTT non è in esecuzione, anche durante l'aggiornamento del proprio container, le sue entità risultano *non disponibili* in Home Assistant invece di mostrare versioni non aggiornate. Vedi [Integrazione con Home Assistant](https://updates2mqtt.rhizomatics.org.uk/home_assistant/#availability).

## Healthcheck

Nell'immagine Docker è incluso uno script `healthcheck.sh`, utilizzabile come healthcheck Docker. Non si collega direttamente a MQTT. Legge invece un file di heartbeat scritto dall'app, che registra quando l'app ha eseguito l'ultimo heartbeat quando il broker MQTT ne ha confermato uno l'ultima volta e se il broker ha accettato la sottoscrizione ai comandi di aggiornamento, quindi non servono impostazioni MQTT né pacchetti aggiuntivi. Per verificare direttamente le impostazioni MQTT e la connessione al broker, esegui `docker exec -it updates2mqtt u2m-cli mqtt=check`.

!!! tip

    Verifica che l'healthcheck funzioni usando `docker inspect --format "{{json .State.Health }}" updates2mqtt | jq` (puoi omettere `| jq` se non hai jsonquery installato, ma è molto più facile da leggere con esso)

Un altro approccio è utilizzare un servizio di riavvio direttamente in Docker Compose per forzare un riavvio, in questo caso una volta al giorno:

```yaml title="Esempio di Servizio Compose"
restarter:
    image: docker:cli
    volumes: ["/var/run/docker.sock:/var/run/docker.sock"]
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart updates2mqtt; done"]
    restart: unless-stopped
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

## Container Target

Mentre `updates2mqtt` scoprirà e monitorerà tutti i container in esecuzione sotto il daemon Docker, esistono alcune opzioni per ottimizzarne il funzionamento su quei container.

Ciò avviene aggiungendo variabili d'ambiente o label Docker ai container, tipicamente all'interno di un file `.env`, o come opzioni `environment` all'interno di `docker-compose.yaml`.

### Aggiornamenti Automatici

Se i container Docker devono essere aggiornati immediatamente, senza alcuna conferma o attivatore, ad esempio dal dialogo di aggiornamento di HomeAssistant, imposta la variabile d'ambiente `UPD2MQTT_UPDATE` nel container di destinazione su `Auto` (il valore predefinito è `Passive`). Gli aggiornamenti vengono installati una volta trascorso il loro [periodo di attesa](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#update-cooldown), 3 giorni per impostazione predefinita.

```yaml title="Esempio di Frammento Compose"
restarter:
    image: docker:cli
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart mailserver; done"]
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

Gli aggiornamenti automatici possono applicarsi anche alle build locali, dove è stato definito un `git_repo_path` - se sono disponibili commit remoti da scaricare, verranno eseguiti `git pull`, `docker compose build` e `docker compose up`.


## Progetti Correlati

Altre app utili per il self-hosting con l'aiuto di MQTT:

- [psmqtt](https://github.com/eschava/psmqtt) - Segnala salute del sistema e metriche tramite MQTT

Trova altri su [awesome-mqtt](https://github.com/rhizomatics/awesome-mqtt)

Per un gestore di aggiornamenti più potente incentrato su Docker, prova [What's Up Docker](https://getwud.github.io/wud/)

## Sviluppo

Questo componente si basa su diversi pacchetti open source:

- [docker-py](https://docker-py.readthedocs.io/en/stable/) SDK Python per l'accesso alle API Docker
- [Eclipse Paho](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) client MQTT
- [OmegaConf](https://omegaconf.readthedocs.io) per configurazione e validazione
- [structlog](https://www.structlog.org/en/stable/) per la registrazione strutturata e [rich](https://rich.readthedocs.io/en/stable/) per una migliore segnalazione delle eccezioni
- [hishel](https://hishel.com/) per la memorizzazione nella cache dei metadati
- [httpx](https://www.python-httpx.org) per il recupero dei metadati
- Gli strumenti Astral [uv](https://docs.astral.sh/uv/) e [ruff](https://docs.astral.sh/ruff/) per lo sviluppo e la compilazione
- [pytest](https://docs.pytest.org/en/stable/) e add-in di supporto per i test automatizzati
- [usingversion](https://pypi.org/project/usingversion/) per registrare le informazioni sulla versione corrente

## Rhizomatics Open Source per Home Assistant

### Home Assistant Marketplace
- [AutoArm](https://autoarm.rhizomatics.org.uk) - Inserimento e disinserimento automatico dei pannelli di controllo allarme di Home Assistant utilizzando pulsanti fisici, presenza, calendari, sole e altro ancora
- [Remote Logger](https://remote-logger.rhizomatics.org.uk) - Acquisizione di eventi OpenTelemetry (OTLP) e Syslog per Home Assistant
- [Supernotify](https://supernotify.rhizomatics.org.uk) - Notifica unificata per una messaggistica multicanale semplice, con potente integrazione di campanelli e telecamere di sicurezza.


### Python / Docker

- [Anpr2MQTT](https://anpr2mqtt.rhizomatics.org.uk) - Integrazione con telecamere ANPR/ALPR per targhe tramite file system (NAS/FTP) a MQTT con analisi delle immagini opzionale e integrazione DVLA del Regno Unito.
