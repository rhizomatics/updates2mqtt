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


## Samenvatting

Laat Home Assistant u informeren over nieuwe updates voor Docker-images van uw containers.

![Voorbeeld Home Assistant updatepagina](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_detail.png "Home Assistant Updates")![Voorbeeld Home Assistant release-opmerkingen](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_release_notes.png "Home Assistant Release Notes"){width=300}

Lees de release-opmerkingen en klik optioneel op *Bijwerken* om een Docker *pull* (of optioneel *build*) en *update* te starten.

![Voorbeeld Home Assistant updatevenster](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_dialog.png "Home Assistant Updates"){width=480}


## Beschrijving

Updates2MQTT controleert periodiek of er nieuwe versies van componenten beschikbaar zijn en publiceert nieuwe versie-informatie naar MQTT. HomeAssistant automatische detectie wordt ondersteund, zodat alle updates op dezelfde plek te zien zijn als Home Assistants eigen componenten en add-ins.

Momenteel worden alleen Docker-containers ondersteund, via een image registry controle (met v1 Docker API's of de OCI v2 API), of een git-repo als bron (zie [Lokale Builds](https://updates2mqtt.rhizomatics.org.uk/local_builds/)), met specifieke verwerking voor Docker, Github Container Registry, Gitlab, Codeberg, Microsoft Container Registry, Quay en LinuxServer Registry, met adaptief gedrag voor de meeste anderen. Het ontwerp is modulair, zodat andere updatebronnen kunnen worden toegevoegd, in ieder geval voor meldingen. Naast Docker Compose worden ook **Portainer**-stacks ondersteund voor het opnieuw bouwen/herstarten van containers, zie [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/). Ondersteuning voor **apt** op Debian-gebaseerde systemen kan volgen.

Componenten kunnen ook worden bijgewerkt, automatisch of getriggerd via MQTT, bijvoorbeeld door op de knop *Installeren* in het HomeAssistant-updatevenster te klikken. Pictogrammen en release-opmerkingen kunnen worden opgegeven voor een betere HA-ervaring. Zie [Home Assistant Integratie](https://updates2mqtt.rhizomatics.org.uk/home_assistant/) voor details.

Lees de pagina's [Installatie](https://updates2mqtt.rhizomatics.org.uk/installation/) en [Configuratie](https://updates2mqtt.rhizomatics.org.uk/configuration/) om aan de slag te gaan.

Probeer dit voor een snelle proefrit:

```bash
docker run -v /var/run/docker.sock:/var/run/docker.sock -e MQTT_USER=user1 -e MQTT_PASS=user1 -e MQTT_HOST=192.168.1.5 ghcr.io/rhizomatics/updates2mqtt:latest
```

of zonder Docker, met [uv](https://docs.astral.sh/uv/)

```bash
export MQTT_HOST=192.168.1.1;export MQTT_USER=user1;export MQTT_PASS=user1;uv run --with updates2mqtt python -m updates2mqtt
```

Het bevat ook een eenvoudig opdrachtregelprogramma dat de analyse uitvoert voor één actieve container, of manifests, JSON-blobs en taglijsten ophaalt uit externe registers (bekend werkend met GitHub, GitLab, Codeberg, Quay, LSCR en Microsoft MCR).

## Release Ondersteuning

Momenteel worden alleen Docker-containers ondersteund, hoewel andere gepland zijn, waarschijnlijk met prioriteit voor `apt`.

| Ecosysteem | Ondersteuning | Opmerkingen                                                                                                        |
|------------|---------------|--------------------------------------------------------------------------------------------------------------------|
| Docker     | Scan, Fetch   | Fetch is ``docker pull``, of ``git pull`` en ``docker compose build`` voor lokale builds. Herstart-ondersteuning voor ``docker compose``- en [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/)-stack-containers. |

Nadat een container opnieuw is aangemaakt met zijn nieuwe image, kan het oude image optioneel worden verwijderd om schijfruimte te besparen, door `remove_old_image: true` in te stellen in de `docker`-sectie van het configuratiebestand, of de omgevingsvariabele `U2M_REMOVE_OLD_IMAGE=true`. Images die nog door een andere container worden gebruikt, actief of gestopt, blijven behouden.

## Heartbeat

Een heartbeat JSON-payload wordt optioneel periodiek gepubliceerd naar een configureerbaar MQTT-onderwerp, standaard `healthcheck/{node_name}/updates2mqtt`. Het bevat de huidige versie van Updates2MQTT, de knooppuntnaam, een tijdstempel, wat basisstatistieken en of Docker bereikbaar is, met de reden als dat niet zo is.

## Beschikbaarheid

Updates2MQTT publiceert `online` of `offline` naar een bewaard (retained) topic `updates2mqtt/{node_name}/availability`, waarbij `offline` ook als MQTT last will is ingesteld, en elke Home Assistant update-entiteit verwijst ernaar. Zolang Updates2MQTT niet draait, ook tijdens het bijwerken van zijn eigen container, worden de entiteiten in Home Assistant als *niet beschikbaar* getoond in plaats van verouderde versies te houden. Zie [Home Assistant Integratie](https://updates2mqtt.rhizomatics.org.uk/home_assistant/#availability).

## Gezondheidcontrole (Healthcheck)

Een `healthcheck.sh`-script is opgenomen in de Docker-image en kan worden gebruikt als Docker healthcheck. Het maakt zelf geen verbinding met MQTT. In plaats daarvan leest het een heartbeat-bestand dat de app schrijft, waarin staat wanneer de app voor het laatst zijn heartbeat heeft uitgevoerd wanneer de MQTT-broker er voor het laatst een heeft bevestigd en of de broker het abonnement op updateopdrachten heeft geaccepteerd. Er zijn dus geen MQTT-instellingen of extra pakketten nodig. Voer `docker exec -it updates2mqtt u2m-cli mqtt=check` uit om de MQTT-instellingen en de verbinding met de broker rechtstreeks te testen.

!!! tip

    Controleer of de healthcheck werkt met `docker inspect --format "{{json .State.Health }}" updates2mqtt | jq` (u kunt `| jq` weglaten als u jsonquery niet hebt geïnstalleerd, maar het is veel gemakkelijker te lezen mét)

Een andere aanpak is het gebruik van een herstarterservice direct in Docker Compose om een herstart te forceren, in dit geval eenmaal per dag:

```yaml title="Voorbeeld Compose Service"
restarter:
    image: docker:cli
    volumes: ["/var/run/docker.sock:/var/run/docker.sock"]
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart updates2mqtt; done"]
    restart: unless-stopped
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

## Doelcontainers

Hoewel `updates2mqtt` alle containers die onder de Docker-daemon draaien zal ontdekken en bewaken, zijn er enkele opties om het gedrag voor die containers af te stemmen.

Dit gebeurt door omgevingsvariabelen of Docker-labels aan de containers toe te voegen, doorgaans in een `.env`-bestand of als `environment`-opties in `docker-compose.yaml`.

### Geautomatiseerde Updates

Als Docker-containers onmiddellijk moeten worden bijgewerkt zonder bevestiging of trigger, bijv. vanuit het HomeAssistant-updatevenster, stel dan de omgevingsvariabele `UPD2MQTT_UPDATE` in de doelcontainer in op `Auto` (standaard is `Passive`). Updates worden geïnstalleerd zodra hun [wachttijd](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#update-cooldown) voorbij is, standaard 3 dagen.

```yaml title="Voorbeeld Compose Fragment"
restarter:
    image: docker:cli
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart mailserver; done"]
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

Geautomatiseerde updates kunnen ook gelden voor lokale builds, waarbij een `git_repo_path` is gedefinieerd - als er externe commits beschikbaar zijn om te pullen, worden `git pull`, `docker compose build` en `docker compose up` uitgevoerd.


## Gerelateerde Projecten

Andere nuttige apps voor zelfhosting met MQTT:

- [psmqtt](https://github.com/eschava/psmqtt) - Systeemgezondheid en statistieken rapporteren via MQTT

Vind meer op [awesome-mqtt](https://github.com/rhizomatics/awesome-mqtt)

Voor een krachtigere Docker-gerichte updatemanager, probeer [What's Up Docker](https://getwud.github.io/wud/)

## Ontwikkeling

Dit component maakt gebruik van verschillende open source-pakketten:

- [docker-py](https://docker-py.readthedocs.io/en/stable/) Python SDK voor toegang tot Docker API's
- [Eclipse Paho](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) MQTT-client
- [OmegaConf](https://omegaconf.readthedocs.io) voor configuratie en validatie
- [structlog](https://www.structlog.org/en/stable/) voor gestructureerde logging en [rich](https://rich.readthedocs.io/en/stable/) voor betere uitzonderingsrapportage
- [hishel](https://hishel.com/) voor het cachen van metadata
- [httpx](https://www.python-httpx.org) voor het ophalen van metadata
- De Astral [uv](https://docs.astral.sh/uv/) en [ruff](https://docs.astral.sh/ruff/) tools voor ontwikkeling en build
- [pytest](https://docs.pytest.org/en/stable/) en ondersteunende add-ins voor geautomatiseerd testen
- [usingversion](https://pypi.org/project/usingversion/) om huidige versie-informatie te loggen

## Rhizomatics Open Source voor Home Assistant

### Home Assistant Marketplace
- [AutoArm](https://autoarm.rhizomatics.org.uk) - Automatisch in- en uitschakelen van Home Assistant alarmbedieningspanelen met fysieke knoppen, aanwezigheid, kalenders, zon en meer
- [Remote Logger](https://remote-logger.rhizomatics.org.uk) - OpenTelemetry (OTLP) en Syslog-gebeurtenisopname voor Home Assistant
- [Supernotify](https://supernotify.rhizomatics.org.uk) - Uniforme notificatie voor eenvoudige multi-channel messaging, inclusief krachtige integratie van deurbellen en beveiligingscamera's.


### Python / Docker

- [Anpr2MQTT](https://anpr2mqtt.rhizomatics.org.uk) - Integratie met ANPR/ALPR kentekenplaatcamera's via bestandssysteem (NAS/FTP) naar MQTT met optionele beeldanalyse en UK DVLA-integratie.
