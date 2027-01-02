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


## Resumo

Deixe o Home Assistant informá-lo sobre novas atualizações de imagens Docker para os seus containers.

![Exemplo de página de atualização do Home Assistant](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_detail.png "Home Assistant Updates")![Exemplo de notas de versão do Home Assistant](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_release_notes.png "Home Assistant Release Notes"){width=300}

Leia as notas de versão e, opcionalmente, clique em *Atualizar* para acionar um Docker *pull* (ou opcionalmente *build*) e *atualização*.

![Exemplo de diálogo de atualização do Home Assistant](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_dialog.png "Home Assistant Updates"){width=480}


## Descrição

O Updates2MQTT verifica periodicamente a disponibilidade de novas versões dos componentes e publica as informações sobre novas versões via MQTT. O descobrimento automático do HomeAssistant é suportado, de modo que todas as atualizações podem ser vistas no mesmo lugar que os próprios componentes e add-ins do Home Assistant.

Atualmente, apenas containers Docker são suportados, seja por meio de uma verificação de registro de imagens (usando as APIs Docker v1 ou a API OCI v2) ou um repositório git para o código-fonte (consulte [Builds Locais](https://updates2mqtt.rhizomatics.org.uk/local_builds/)), com tratamento específico para Docker, Github Container Registry, Gitlab, Codeberg, Microsoft Container Registry, Quay e LinuxServer Registry, com comportamento adaptativo para a maioria dos outros. O design é modular, portanto outras fontes de atualização podem ser adicionadas, pelo menos para notificação. Além do Docker Compose, os stacks do **Portainer** também são suportados para reconstrução/reinicialização de containers, consulte [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/). O suporte ao **apt** em sistemas baseados em Debian pode vir a seguir.

Os componentes também podem ser atualizados, automaticamente ou acionados via MQTT, por exemplo, clicando no botão *Instalar* no diálogo de atualização do HomeAssistant. Ícones e notas de versão podem ser especificados para uma melhor experiência no HA. Consulte [Integração com o Home Assistant](https://updates2mqtt.rhizomatics.org.uk/home_assistant/) para detalhes.

Para começar, leia as páginas [Instalação](https://updates2mqtt.rhizomatics.org.uk/installation/) e [Configuração](https://updates2mqtt.rhizomatics.org.uk/configuration/).

Para um teste rápido, experimente:

```bash
docker run -v /var/run/docker.sock:/var/run/docker.sock -e MQTT_USER=user1 -e MQTT_PASS=user1 -e MQTT_HOST=192.168.1.5 ghcr.io/rhizomatics/updates2mqtt:latest
```

ou sem Docker, usando [uv](https://docs.astral.sh/uv/)

```bash
export MQTT_HOST=192.168.1.1;export MQTT_USER=user1;export MQTT_PASS=user1;uv run --with updates2mqtt python -m updates2mqtt
```

Também inclui uma ferramenta básica de linha de comando que realizará a análise de um único container em execução, ou buscará manifestos, blobs JSON e listas de tags de registros remotos (comprovadamente funciona com GitHub, GitLab, Codeberg, Quay, LSCR e Microsoft MCR).

## Suporte a Versões

Atualmente, apenas containers Docker são suportados, embora outros estejam planejados, provavelmente com prioridade para `apt`.

| Ecossistema | Suporte       | Comentários                                                                                                          |
|-------------|---------------|----------------------------------------------------------------------------------------------------------------------|
| Docker      | Scan, Fetch   | Fetch é ``docker pull``, ou ``git pull`` e ``docker compose build`` para builds locais. Suporte a reinicialização para containers do ``docker compose`` e de stacks do [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/). |

Depois que um container é recriado com a nova imagem, a imagem antiga pode ser removida opcionalmente para economizar espaço em disco, definindo `remove_old_image: true` na seção `docker` do arquivo de configuração, ou a variável de ambiente `U2M_REMOVE_OLD_IMAGE=true`. Imagens ainda usadas por outro container, em execução ou parado, são mantidas.

## Heartbeat

Um payload JSON de heartbeat é opcionalmente publicado periodicamente em um tópico MQTT configurável, com padrão `healthcheck/{node_name}/updates2mqtt`. Contém a versão atual do Updates2MQTT, o nome do nó, um timestamp, algumas estatísticas básicas e se o Docker está acessível, com o motivo quando não está.

## Disponibilidade

O Updates2MQTT publica `online` ou `offline` num tópico retido `updates2mqtt/{node_name}/availability`, com `offline` também definido como o seu last will MQTT, e cada entidade de atualização do Home Assistant aponta para ele. Enquanto o Updates2MQTT não está em execução, incluindo enquanto atualiza o seu próprio container, as suas entidades aparecem como *indisponíveis* no Home Assistant em vez de manterem versões desatualizadas. Veja [Integração com Home Assistant](https://updates2mqtt.rhizomatics.org.uk/home_assistant/#availability).

## Verificação de Saúde (Healthcheck)

Um script `healthcheck.sh` está incluído na imagem Docker e pode ser usado como healthcheck do Docker. Não se liga ao MQTT por si próprio. Em vez disso, lê um ficheiro de heartbeat escrito pela aplicação, que regista quando a aplicação executou o último heartbeat quando o broker MQTT confirmou um pela última vez e se o broker aceitou a subscrição dos comandos de atualização, pelo que não precisa de definições MQTT nem de pacotes adicionais. Para testar diretamente as definições MQTT e a ligação ao broker, execute `docker exec -it updates2mqtt u2m-cli mqtt=check`.

!!! tip

    Verifique se o healthcheck está funcionando usando `docker inspect --format "{{json .State.Health }}" updates2mqtt | jq` (pode omitir `| jq` se não tiver o jsonquery instalado, mas é muito mais fácil de ler com ele)

Outra abordagem é usar um serviço restarter diretamente no Docker Compose para forçar uma reinicialização, neste caso uma vez por dia:

```yaml title="Exemplo de Serviço Compose"
restarter:
    image: docker:cli
    volumes: ["/var/run/docker.sock:/var/run/docker.sock"]
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart updates2mqtt; done"]
    restart: unless-stopped
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

## Containers Alvo

Embora o `updates2mqtt` descubra e monitore todos os containers em execução no daemon Docker, existem algumas opções para ajustar seu funcionamento nesses containers.

Isso é feito adicionando variáveis de ambiente ou labels Docker aos containers, normalmente dentro de um arquivo `.env` ou como opções `environment` dentro do `docker-compose.yaml`.

### Atualizações Automatizadas

Se os containers Docker devem ser atualizados imediatamente, sem qualquer confirmação ou acionamento, por exemplo, a partir do diálogo de atualização do HomeAssistant, defina a variável de ambiente `UPD2MQTT_UPDATE` no container alvo como `Auto` (o padrão é `Passive`). As atualizações são instaladas depois de passado o seu [período de espera](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#update-cooldown), 3 dias por padrão.

```yaml title="Exemplo de Trecho Compose"
restarter:
    image: docker:cli
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart mailserver; done"]
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

As atualizações automatizadas também podem se aplicar a builds locais, onde um `git_repo_path` foi definido - se houver commits remotos disponíveis para pull, então `git pull`, `docker compose build` e `docker compose up` serão executados.


## Projetos Relacionados

Outros aplicativos úteis para self-hosting com a ajuda do MQTT:

- [psmqtt](https://github.com/eschava/psmqtt) - Reportar saúde do sistema e métricas via MQTT

Encontre mais em [awesome-mqtt](https://github.com/rhizomatics/awesome-mqtt)

Para um gerenciador de atualizações mais poderoso focado em Docker, experimente [What's Up Docker](https://getwud.github.io/wud/)

## Desenvolvimento

Este componente depende de vários pacotes de código aberto:

- [docker-py](https://docker-py.readthedocs.io/en/stable/) SDK Python para acesso às APIs Docker
- [Eclipse Paho](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) cliente MQTT
- [OmegaConf](https://omegaconf.readthedocs.io) para configuração e validação
- [structlog](https://www.structlog.org/en/stable/) para logging estruturado e [rich](https://rich.readthedocs.io/en/stable/) para melhor relatório de exceções
- [hishel](https://hishel.com/) para cache de metadados
- [httpx](https://www.python-httpx.org) para recuperar metadados
- As ferramentas Astral [uv](https://docs.astral.sh/uv/) e [ruff](https://docs.astral.sh/ruff/) para desenvolvimento e build
- [pytest](https://docs.pytest.org/en/stable/) e add-ins de suporte para testes automatizados
- [usingversion](https://pypi.org/project/usingversion/) para registrar informações da versão atual

## Rhizomatics Open Source para Home Assistant

### Home Assistant Marketplace
- [AutoArm](https://autoarm.rhizomatics.org.uk) - Armar e desarmar automaticamente painéis de controle de alarme do Home Assistant usando botões físicos, presença, calendários, sol e muito mais
- [Remote Logger](https://remote-logger.rhizomatics.org.uk) - Captura de eventos OpenTelemetry (OTLP) e Syslog para Home Assistant
- [Supernotify](https://supernotify.rhizomatics.org.uk) - Notificação unificada para mensagens multicanais fáceis, incluindo poderosa integração de campainha e câmera de segurança.


### Python / Docker

- [Anpr2MQTT](https://anpr2mqtt.rhizomatics.org.uk) - Integração com câmeras ANPR/ALPR de placas de veículos via sistema de arquivos (NAS/FTP) para MQTT com análise de imagens opcional e integração com a DVLA do Reino Unido.
