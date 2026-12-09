# Common Packages

Common self-hosted packages can have enriched information including logos, release notes and source code.

There are 3 built-in sources:

- `common_packages.yaml` - built into the package, with over 100 popular packages
- `linuxserver.io` - Metadata automatically retrieved from the API
- `hotio` - Metadata retrieved from the website configuration

common_packages.yaml

```yaml
common_packages:
  updates2mqtt:
    docker:
      image_name: ghcr.io/rhizomatics/updates2mqtt
    logo_url: https://updates2mqtt.rhizomatics.org.uk/assets/images/icon.png
    release_notes_url: https://github.com/rhizomatics/updates2mqtt/releases
    source_repo_url: https://github.com/rhizomatics/updates2mqtt

  actual:
    docker:
      image_name:
        - actualbudget/actual-server
        - ghcr.io/actualbudget/actual
    logo_url: https://avatars.githubusercontent.com/u/37879538?s=48&v=4
    source_repo_url: https://github.com/actualbudget/actual

  adguardhome:
    docker:
      image_name: adguard/adguardhome
    logo_url: https://avatars.githubusercontent.com/u/8361145?s=48&v=4
    source_repo_url: https://github.com/AdguardTeam/AdGuardHome

  adminer:
    docker:
      image_name: adminer
    logo_url: https://avatars.githubusercontent.com/u/117453?s=48&v=4
    source_repo_url: https://github.com/vrana/adminer

  alertmanager:
    docker:
      image_name:
        - prom/alertmanager
        - quay.io/prometheus/alertmanager
    logo_url: https://avatars.githubusercontent.com/u/3380462?s=48&v=4
    source_repo_url: https://github.com/prometheus/alertmanager

  alloy:
    docker:
      image_name: grafana/alloy
    logo_url: https://avatars.githubusercontent.com/u/7195757?s=48&v=4
    source_repo_url: https://github.com/grafana/alloy

  anpr2mqtt:
    docker:
      image_name: ghcr.io/rhizomatics/anpr2mqtt
    logo_url: https://anpr2mqtt.rhizomatics.org.uk/assets/images/icon.png
    source_repo_url: https://github.com/rhizomatics/anpr2mqtt

  appwrite:
    docker:
      image_name: appwrite/appwrite
    source_repo_url: https://github.com/appwrite/appwrite
    logo_url: https://avatars.githubusercontent.com/u/25003669?s=48&v=4

  audiobookshelf:
    docker:
      image_name: ghcr.io/advplyr/audiobookshelf
    logo_url: https://avatars.githubusercontent.com/u/67830747?s=48&v=4
    source_repo_url: https://github.com/advplyr/audiobookshelf

  authelia:
    docker:
      image_name:
        - authelia/authelia
        - ghcr.io/authelia/authelia
    logo_url: https://avatars.githubusercontent.com/u/59122411?s=48&v=4
    source_repo_url: https://github.com/authelia/authelia

  authentik:
    docker:
      image_name: ghcr.io/goauthentik/server
    source_repo_url: https://github.com/goauthentik/authentik
    logo_url: https://avatars.githubusercontent.com/u/82976448?s=48&v=4

  backrest:
    docker:
      image_name: garethgeorge/backrest
    logo_url: https://avatars.githubusercontent.com/u/7906572?s=48&v=4
    source_repo_url: https://github.com/garethgeorge/backrest

  beszel:
    docker:
      image_name:
        - henrygd/beszel
        - henrygd/beszel-agent
    logo_url: https://avatars.githubusercontent.com/u/8519632?s=48&v=4
    source_repo_url: https://github.com/henrygd/beszel

  caddy:
    docker:
      image_name: caddy
    logo_url: https://avatars.githubusercontent.com/u/12955528?s=48&v=4
    source_repo_url: https://github.com/caddyserver/caddy

  cadvisor:
    docker:
      image_name: gcr.io/cadvisor/cadvisor
    logo_url: https://avatars.githubusercontent.com/u/1342004?s=48&v=4
    source_repo_url: https://github.com/google/cadvisor

  certbot:
    docker:
      image_name: 
        - certbot/certbot
        - certbot/dns-route53
        - certbot/dns-cloudflare
        - certbot/dns-cloudxns
        - certbot/dns-digitalocean
        - certbot/dns-dnsimple
        - certbot/dns-dnsmadeeasy
        - certbot/dns-gehirn
        - certbot/dns-linode
        - certbot/dns-luadns
        - certbot/dns-nsone
        - certbot/dns-ovh
        - certbot/dns-rfc2136
        - certbot/dns-sakuracloud
    logo_url: https://avatars.githubusercontent.com/u/17889013?s=48&v=4
    source_repo_url: https://github.com/certbot/certbot

  cloudflared:
    docker:
      image_name: cloudflare/cloudflared
    logo_url: https://avatars.githubusercontent.com/u/314135?s=48&v=4
    source_repo_url: https://github.com/cloudflare/cloudflared

  crowdsec:
    docker:
      image_name: crowdsecurity/crowdsec
    logo_url: https://avatars.githubusercontent.com/u/63284097?s=48&v=4
    source_repo_url: https://github.com/crowdsecurity/crowdsec

  dashy:
    docker:
      image_name: lissy93/dashy
    logo_url: https://avatars.githubusercontent.com/u/1862727?s=48&v=4
    source_repo_url: https://github.com/lissy93/dashy

  dex:
    docker:
      image_name: 
        - ghcr.io/dexidp/dex
        - dexidp/dex
    logo_url: https://avatars.githubusercontent.com/u/42422344?s=60&v=4
    source_repo_url: https://github.com/dexidp/dex

  diun:
    docker:
      image_name: crazymax/diun
    logo_url: https://avatars.githubusercontent.com/u/1951866?s=48&v=4
    source_repo_url: https://github.com/crazy-max/diun

  docker_cli:
    docker:
      image_name: docker:cli
    logo_url: https://www.docker.com/app/uploads/2023/05/cli_1@2x.png
    release_notes_url: https://github.com/docker-library/docker/commits/master/29/cli

  docker_dind:
    docker:
      image_name: docker
    release_notes_url: https://github.com/docker-library/docker/commits/master/29/dind

  dockhand:
    docker:
      image_name: fnsys/dockhand
    logo_url: https://avatars.githubusercontent.com/u/4663699?s=60&v=4
    source_repo_url: https://github.com/Finsys/dockhand

  dozzle:
    docker:
      image_name: amir20/dozzle
    logo_url: https://avatars.githubusercontent.com/u/260667?s=48&v=4
    source_repo_url: https://github.com/amir20/dozzle

  emby:
    docker:
      image_name: emby/embyserver
    source_repo_url: https://github.com/MediaBrowser/Emby
    logo_url: https://avatars.githubusercontent.com/u/3607473?s=48&v=4

  emqx:
    docker: 
      image_name: emqx/emqx
    logo_url: https://avatars.githubusercontent.com/u/25221711?s=48&v=4
    source_repo_url: https://github.com/emqx/emqx

  esphome:
    docker:
      image_name:
        - ghcr.io/esphome/esphome
        - esphome/esphome
    logo_url: https://avatars.githubusercontent.com/u/45919759?s=48&v=4
    source_repo_url: https://github.com/esphome/esphome

  evcc:
    docker:
      image_name: evcc/evcc
    logo_url: https://avatars.githubusercontent.com/u/81383504?s=48&v=4
    source_repo_url: https://github.com/evcc-io/evcc

  filebrowser-quantum:
    docker:
      image_name: gtsteffaniak/filebrowser
    logo_url: https://avatars.githubusercontent.com/u/42989099?s=48&v=4
    source_repo_url: https://github.com/gtsteffaniak/filebrowser

  firefly-iii:
    docker:
      image_name: fireflyiii/core
    logo_url: https://avatars.githubusercontent.com/u/22821986?s=48&v=4
    source_repo_url: https://github.com/firefly-iii/firefly-iii

  forgejo:
    docker:
      image_name: codeberg.org/forgejo/forgejo
    logo_url: https://codeberg.org/forgejo/forgejo/raw/branch/forgejo/assets/logo.svg
    release_notes_url: https://forgejo.org/releases/

  frigate:
    docker:
      image_name: ghcr.io/blakeblackshear/frigate
    logo_url: https://frigate.video/images/logo.svg
    source_repo_url: https://github.com/blakeblackshear/frigate

  garage:
    docker:
      image_name: dxflrs/garage
    logo_url: https://avatars.githubusercontent.com/u/94553604?s=60&v=4
    source_repo_url: https://github.com/deuxfleurs-org/garage

  ghost:
    docker:
      image_name: ghost
    logo_url: https://avatars.githubusercontent.com/u/2178663?s=48&v=4
    source_repo_url: https://github.com/TryGhost/Ghost

  gitea:
    docker:
      image_name: gitea/gitea
    logo_url: https://raw.githubusercontent.com/go-gitea/gitea/47b878858ada27fc4c74eeadcc1e467d2da90e04/assets/logo.svg
    source_repo_url: https://github.com/go-gitea/gitea

  gitlab:
    docker:
      image_name:
        - gitlab/gitlab-ce
        - gitlab/gitlab-ee
    logo_url: https://avatars.githubusercontent.com/u/1086321?s=48&v=4
    release_notes_url: https://about.gitlab.com/releases/categories/releases/

  glance:
    docker:
      image_name: glanceapp/glance
    logo_url: https://avatars.githubusercontent.com/u/159397742?s=48&v=4
    source_repo_url: https://github.com/glanceapp/glance

  glances:
    docker:
      image_name: nicolargo/glances
    logo_url: https://avatars.githubusercontent.com/u/776747?s=48&v=4
    source_repo_url: https://github.com/nicolargo/glances

  go2rtc:
    docker:
      image_name:
        - alexxit/go2rtc
        - ghcr.io/alexxit/go2rtc
    logo_url: https://avatars.githubusercontent.com/u/511909?s=48&v=4
    source_repo_url: https://github.com/AlexxIT/go2rtc

  gotify:
    docker:
      image_name: gotify/server
    logo_url: https://avatars.githubusercontent.com/u/36410427?s=48&v=4
    source_repo_url: https://github.com/gotify/server

  grafana:
    docker:
      image_name: grafana/grafana
    source_repo_url: https://github.com/grafana/grafana
    logo_url: https://avatars.githubusercontent.com/u/7195757?s=48&v=4

  graylog:
    docker:
      image_name: graylog/graylog
    logo_url: https://raw.githubusercontent.com/Graylog2/documentation/6de01bbddba6bb688c8b3de4f353629f24702fce/images/logo.svg
    release_notes_url: https://graylog.org/releases/

  greptime:
    docker:
      image_name: greptime/greptimedb
    logo_url: https://avatars.githubusercontent.com/u/103400677?s=48&v=4
    source_repo_url: https://github.com/GrepTimeTeam/greptimedb

  headscale:
    docker:
      image_name:
        - headscale/headscale
        - ghcr.io/juanfont/headscale
    logo_url: https://avatars.githubusercontent.com/u/181059?s=48&v=4
    source_repo_url: https://github.com/juanfont/headscale

  home-assistant:
    docker:
      image_name: ghcr.io/home-assistant/home-assistant
    logo_url: https://avatars.githubusercontent.com/u/13844975?s=48&v=4
    source_repo_url: https://github.com/home-assistant/docker

  homepage:
    docker:
      image_name: ghcr.io/gethomepage/homepage
    logo_url: https://avatars.githubusercontent.com/u/122929872?s=60&v=4
    source_repo_url: https://github.com/gethomepage/homepage

  homarr:
    docker:
      image_name: ghcr.io/homarr-labs/homarr
    logo_url: https://github.com/homarr-labs/homarr/blob/dev/docs/img/logo/2340450-2-title.png?raw=true
    source_repo_url: https://github.com/homarr-labs/homarr

  immich-server:
    docker:
      image_name: ghcr.io/immich-app/immich-server
    logo_url: https://raw.githubusercontent.com/immich-app/immich/6474a78b8be31cf6a3c2fabf2f3177ffd40624e1/design/immich-logo.svg
    source_repo_url: https://github.com/immich-app/immich

  immich-machine-learning:
    docker:
      image_name: ghcr.io/immich-app/immich-machine-learning
    logo_url: https://raw.githubusercontent.com/immich-app/immich/6474a78b8be31cf6a3c2fabf2f3177ffd40624e1/design/immich-logo.svg
    source_repo_url: https://github.com/immich-app/immich

  influxdb:
    docker:
      image_name: influxdb
    logo_url: https://raw.githubusercontent.com/gilbarbara/logos/refs/heads/main/logos/influxdb.svg
    source_repo_url: https://github.com/influxdata/influxdb

  jellyfin:
    docker:
      image_name: jellyfin/jellyfin
    logo_url: https://avatars.githubusercontent.com/u/45698031?s=48&v=4
    source_repo_url: https://github.com/jellyfin/jellyfin

  karakeep:
    docker:
      image_name: ghcr.io/karakeep-app/karakeep
    logo_url: https://avatars.githubusercontent.com/u/202258986?s=48&v=4
    source_repo_url: https://github.com/karakeep-app/karakeep

  keycloak:
    docker:
      image_name: quay.io/keycloak/keycloak
    source_repo_url: https://github.com/keycloak/keycloak
    logo_url: https://avatars.githubusercontent.com/u/4921466?s=48&v=4

  kopia:
    docker:
      image_name: kopia/kopia
    logo_url: https://avatars.githubusercontent.com/u/16365723?s=48&v=4
    source_repo_url: https://github.com/kopia/kopia

  librenms:
    docker:
      image_name: librenms/librenms
    logo_url: https://www.librenms.org/images/LibreNMS-Logo.svg
    source_repo_url: https://github.com/librenms/librenms

  linkwarden:
    docker:
      image_name: ghcr.io/linkwarden/linkwarden
    logo_url: https://avatars.githubusercontent.com/u/135248736?s=48&v=4
    source_repo_url: https://github.com/linkwarden/linkwarden

  lldap:
    docker:
      image_name: lldap/lldap
    logo_url: https://avatars.githubusercontent.com/u/129409591?s=48&v=4
    source_repo_url: https://github.com/lldap/lldap

  loki:
    docker:
      image_name: grafana/loki
    logo_url: https://avatars.githubusercontent.com/u/7195757?s=48&v=4
    source_repo_url: https://github.com/grafana/loki

  lychee:
    docker:
      image_name: lycheeorg/lychee
    source_repo_url: https://github.com/LycheeOrg/Lychee
    logo_url: https://avatars.githubusercontent.com/u/37916028?s=48&v=4

  mailserver:
    docker:
      image_name: mailserver/docker-mailserver
    source_repo_url: https://github.com/docker-mailserver/docker-mailserver
    logo_url: https://avatars.githubusercontent.com/u/76868633?s=60&v=4

  mariadb:
    docker:
      image_name: mariadb
    logo_url: https://avatars.githubusercontent.com/u/4739304?s=48&v=4
    source_repo_url: https://github.com/MariaDB/server

  matter-server:
    docker:
      image_name:
        - ghcr.io/matter-js/python-matter-server
        - ghcr.io/home-assistant-libs/python-matter-server
    logo_url: https://avatars.githubusercontent.com/u/150623506?s=48&v=4
    source_repo_url: https://github.com/matter-js/python-matter-server

  mealie:
    docker:
      image_name: ghcr.io/mealie-recipes/mealie
    logo_url: https://avatars.githubusercontent.com/u/92342333?s=48&v=4
    source_repo_url: https://github.com/mealie-recipes/mealie

  memcached:
    docker:
      image_name: memcached
    logo_url: https://avatars.githubusercontent.com/u/41836?s=48&v=4
    source_repo_url: https://github.com/memcached/memcached
    release_notes_url: https://github.com/memcached/memcached/wiki/ReleaseNotes

  memos:
    docker:
      image_name: neosmemo/memos
    logo_url: https://avatars.githubusercontent.com/u/95764151?s=48&v=4
    source_repo_url: https://github.com/usememos/memos

  mongo:
    docker:
      image_name: mongo
    logo_url: https://avatars.githubusercontent.com/u/45120?s=48&v=4
    source_repo_url: https://github.com/mongodb/mongo
    release_notes_url: https://www.mongodb.com/docs/manual/release-notes/

  mosquitto:
    docker:
      image_name: eclipse-mosquitto
    logo_url: https://avatars.githubusercontent.com/u/185921483?s=48&v=4
    source_repo_url: https://github.com/eclipse-mosquitto/mosquitto

  msmtpd:
    docker:
      image_name: crazymax/msmtpd
    logo_url: https://avatars.githubusercontent.com/u/1951866?s=48&v=4
    source_repo_url: https://github.com/crazy-max/docker-msmtpd

  music-assistant:
    docker:
      image_name: ghcr.io/music-assistant/server
    logo_url: https://avatars.githubusercontent.com/u/71128003?s=48&v=4
    source_repo_url: https://github.com/music-assistant/server

  mysql:
    docker:
      image_name: mysql
    logo_url: https://avatars.githubusercontent.com/u/2452804?s=48&v=4
    source_repo_url: https://github.com/mysql/mysql-server
    release_notes_url: https://dev.mysql.com/doc/relnotes/mysql/en/

  n8n:
    docker:
      image_name: docker.n8n.io/n8nio/n8n
    logo_url: https://avatars.githubusercontent.com/u/45487711?s=48&v=4
    source_repo_url: https://github.com/n8n-io/n8n

  nats:
    docker:
      image_name: nats
    logo_url: https://avatars.githubusercontent.com/u/10203055?s=48&v=4
    source_repo_url: https://github.com/nats-io/nats-server

  navidrome:
    docker:
      image_name: deluan/navidrome
    logo_url: https://avatars.githubusercontent.com/u/26692192?s=48&v=4
    source_repo_url: https://github.com/navidrome/navidrome

  netdata:
    docker:
      image_name: netdata/netdata
    logo_url: https://avatars.githubusercontent.com/u/43390781?s=48&v=4
    source_repo_url: https://github.com/netdata/netdata

  nextcloud:
    docker:
      image_name: nextcloud
    logo_url: https://avatars.githubusercontent.com/u/19211038?s=48&v=4
    source_repo_url: https://github.com/nextcloud/docker

  nginx:
    docker:
      image_name: nginx
    logo_url: https://avatars.githubusercontent.com/u/1412239?s=48&v=4
    source_repo_url: https://github.com/nginx/nginx
    release_notes_url: https://nginx.org/en/CHANGES

  nginx-proxy-manager:
    docker:
      image_name: jc21/nginx-proxy-manager
    logo_url: https://avatars.githubusercontent.com/u/88089605?s=48&v=4
    source_repo_url: https://github.com/NginxProxyManager/nginx-proxy-manager

  node-exporter:
    docker:
      image_name:
        - prom/node-exporter
        - quay.io/prometheus/node-exporter
    logo_url: https://avatars.githubusercontent.com/u/3380462?s=48&v=4
    source_repo_url: https://github.com/prometheus/node_exporter

  node-red:
    docker:
      image_name: nodered/node-red
    logo_url: https://avatars.githubusercontent.com/u/5375661?s=48&v=4
    source_repo_url: https://github.com/node-red/node-red

  ntfy:
    docker:
      image_name: binwiederhier/ntfy
    logo_url: https://avatars.githubusercontent.com/u/664597?s=48&v=4
    source_repo_url: https://github.com/binwiederhier/ntfy

  ollama:
    docker:
      image_name: ollama/ollama
    logo_url: https://avatars.githubusercontent.com/u/151674099?s=48&v=4
    source_repo_url: https://github.com/ollama/ollama

  open-webui:
    docker:
      image_name: ghcr.io/open-webui/open-webui
    logo_url: https://avatars.githubusercontent.com/u/158137808?s=48&v=4
    source_repo_url: https://github.com/open-webui/open-webui

  openclaw:
    docker:
      image_name: 
      - ghcr.io/openclaw/openclaw
      - openclaw/openclaw
    logo_url: https://avatars.githubusercontent.com/u/252820863?s=48&v=4
    source_repo_url: https://github.com/openclaw/openclaw

  openobserve:
    docker:
      image_name: 
       - o2cr.ai/openobserve/openobserve-enterprise
       - public.ecr.aws/zinclabs/openobserve-enterprise
       - o2cr.ai/openobserve/openobserve
       - public.ecr.aws/zinclabs/openobserve
    logo_url: https://avatars.githubusercontent.com/u/95867656?s=48&v=4
    source_repo_url: https://github.com/openobserve/openobserve

  outline:
    docker:
      image_name: outlinewiki/outline
    logo_url: https://avatars.githubusercontent.com/u/1765001?s=48&v=4
    source_repo_url: https://github.com/outline/outline

  owntone:
    docker:
      image_name: owntone/owntone
    logo_url: https://raw.githubusercontent.com/owntone/owntone-server/443fb684871e005a7e442a08cc4d610208abbe6c/docs/assets/logo.svg
    source_repo_url: https://github.com/owntone/owntone-server

  paperless-ngx:
    docker:
      image_name: ghcr.io/paperless-ngx/paperless-ngx
    logo_url: https://avatars.githubusercontent.com/u/99562962?s=48&v=4
    source_repo_url: https://github.com/paperless-ngx/paperless-ngx

  pgadmin:
    docker:
      image_name: dpage/pgadmin4
    logo_url: https://avatars.githubusercontent.com/u/113517144?s=48&v=4
    source_repo_url: https://github.com/pgadmin-org/pgadmin4
    release_notes_url: https://www.pgadmin.org/docs/pgadmin4/latest/release_notes.html

  pgvector:
    docker:
      image_name: pgvector/pgvector
    logo_url: https://avatars.githubusercontent.com/u/98363230?s=48&v=4
    source_repo_url: https://github.com/pgvector/pgvector
    release_notes_url: https://github.com/pgvector/pgvector/blob/master/CHANGELOG.md

  photoprism:
    docker:
      image_name: photoprism/photoprism
    logo_url: https://avatars.githubusercontent.com/u/32436079?s=48&v=4
    source_repo_url: https://github.com/photoprism/photoprism

  pihole:
    docker:
      image_name: pihole/pihole
    logo_url: https://avatars.githubusercontent.com/u/16827203?s=48&v=4
    source_repo_url: https://github.com/pi-hole/docker-pi-hole

  plex:
    docker:
      image_name: plexinc/pms-docker
    source_repo_url: https://github.com/plexinc/pms-docker
    logo_url: https://avatars.githubusercontent.com/u/324832?s=48&v=4

  pocketid:
    docker:
      image_name: ghcr.io/pocket-id/pocket-id
    logo_url: https://avatars.githubusercontent.com/u/197418917?s=48&v=4
    source_repo_url: https://github.com/pocket-id/pocket-id

  portainer:
    docker:
      image_name: portainer/portainer-ce
    logo_url: https://raw.githubusercontent.com/portainer/portainer/develop/build/docker-extension/portainer.svg
    source_repo_url: https://github.com/portainer/portainer

  postgres:
    docker:
      image_name: postgres
    logo_url: https://avatars.githubusercontent.com/u/177543?s=48&v=4
    source_repo_url: https://github.com/postgres/postgres
    release_notes_url: https://www.postgresql.org/docs/release/

  prometheus:
    docker:
      image_name: prom/prometheus
    source_repo_url: https://github.com/prometheus/prometheus
    logo_url: https://avatars.githubusercontent.com/u/3380462?s=48&v=4

  promtail:
    docker:
      image_name: grafana/promtail
    logo_url: https://avatars.githubusercontent.com/u/7195757?s=48&v=4
    source_repo_url: https://github.com/grafana/loki

  rabbitmq:
    docker:
      image_name: rabbitmq
    logo_url: https://avatars.githubusercontent.com/u/96669?s=48&v=4
    source_repo_url: https://github.com/rabbitmq/rabbitmq-server

  redis:
    docker:
      image_name: redis
    logo_url: https://avatars.githubusercontent.com/u/1529926?s=48&v=4
    source_repo_url: https://github.com/redis/redis

  registry:
    docker:
      image_name: registry
    logo_url: https://avatars.githubusercontent.com/u/78096003?s=48&v=4
    source_repo_url: https://github.com/distribution/distribution

  ring-mqtt:
    docker:
      image_name: tsightler/ring-mqtt
    logo_url: https://avatars.githubusercontent.com/u/17784731?s=48&v=4
    source_repo_url: https://github.com/tsightler/ring-mqtt

  rtl_433:
    docker: 
      image_name: hertzg/rtl_433
    source_repo_url: https://github.com/merbanan/rtl_433

  scrypted:
    docker:
      image_name:
        - koush/scrypted
        - ghcr.io/koush/scrypted
    logo_url: https://avatars.githubusercontent.com/u/73924?s=48&v=4
    source_repo_url: https://github.com/koush/scrypted

  searxng:
    docker:
      image_name: searxng/searxng
    logo_url: https://avatars.githubusercontent.com/u/80454229?s=48&v=4
    source_repo_url: https://github.com/searxng/searxng

  seerr:
    docker:
      image_name:
        - ghcr.io/seerr-team/seerr
        - fallenbagel/jellyseerr
    logo_url: https://avatars.githubusercontent.com/u/101442446?s=48&v=4
    source_repo_url: https://github.com/seerr-team/seerr

  stirling-pdf:
    docker:
      image_name:
        - stirlingtools/stirling-pdf
        - frooodle/s-pdf
    logo_url: https://avatars.githubusercontent.com/u/139791695?s=48&v=4
    source_repo_url: https://github.com/Stirling-Tools/Stirling-PDF

  synapse:
    docker:
      image_name:
        - matrixdotorg/synapse
        - ghcr.io/element-hq/synapse
    logo_url: https://avatars.githubusercontent.com/u/13446337?s=48&v=4
    source_repo_url: https://github.com/element-hq/synapse

  syncthing:
    docker:
      image_name: syncthing/syncthing
    logo_url: https://avatars.githubusercontent.com/u/7628018?s=48&v=4
    source_repo_url: https://github.com/syncthing/syncthing

  tailscale:
    docker:
      image_name: tailscale/tailscale
    source_repo_url: https://github.com/tailscale/tailscale
    logo_url: https://avatars.githubusercontent.com/u/48932923?s=48&v=4

  telegraf:
    docker:
      image_name: telegraf
    logo_url: https://avatars.githubusercontent.com/u/5713248?s=48&v=4
    source_repo_url: https://github.com/influxdata/telegraf

  teslamate:
    docker:
      image_name: teslamate/teslamate
    logo_url: https://avatars.githubusercontent.com/u/150616486?s=48&v=4
    source_repo_url: https://github.com/teslamate-org/teslamate

  timescaledb:
    docker:
      image_name:
        - timescale/timescaledb
        - timescale/timescaledb-ha
    logo_url: https://avatars.githubusercontent.com/u/8986001?s=48&v=4
    source_repo_url: https://github.com/timescale/timescaledb

  traefik:
    docker:
      image_name: traefik
    source_repo_url: https://github.com/traefik/traefik
    logo_url: https://avatars.githubusercontent.com/u/14280338?s=48&v=4

  umami:
    docker:
      image_name: ghcr.io/umami-software/umami
    logo_url: https://avatars.githubusercontent.com/u/105618662?s=48&v=4
    source_repo_url: https://github.com/umami-software/umami

  unbound:
    docker:
      image_name: mvance/unbound
    logo_url: https://avatars.githubusercontent.com/u/2671546?s=48&v=4
    source_repo_url: https://github.com/MatthewVance/unbound-docker

  unifi-jacobalberty:
    docker:
      image_name: jacobalberty/unifi
    logo_url: https://pbs.twimg.com/profile_images/1610157462321254402/tMCv8T-y_400x400.png
    source_repo_url: https://github.com/jacobalberty/unifi-docker

  uptime-kuma:
    docker:
      image_name: louislam/uptime-kuma
    logo_url: https://raw.githubusercontent.com/louislam/uptime-kuma/0d846be10e4334bc5ac565c9dd9a95eec545fa3c/public/icon.svg
    source_repo_url: https://github.com/louislam/uptime-kuma

  valkey:
    docker:
      image_name: valkey/valkey
    logo_url: https://avatars.githubusercontent.com/u/164458127?s=48&v=4
    source_repo_url: https://github.com/valkey-io/valkey

  vaultwarden:
    docker:
      image_name:
        - ghcr.io/dani-garcia/vaultwarden
        - quay.io/vaultwarden/server
        - vaultwarden/server
    logo_url: https://avatars.githubusercontent.com/u/725423?s=48&v=4
    source_repo_url: https://github.com/dani-garcia/vaultwarden

  vector:
    docker:
      image_name: timberio/vector
    logo_url: https://avatars.githubusercontent.com/u/16866914?s=48&v=4
    source_repo_url: https://github.com/vectordotdev/vector

  vikunja:
    docker:
      image_name: vikunja/vikunja
    logo_url: https://avatars.githubusercontent.com/u/41270016?s=48&v=4
    source_repo_url: https://github.com/go-vikunja/vikunja

  watchtower:
    docker:
      image_name:
        - nickfedor/watchtower
        - ghcr.io/nicholas-fedor/watchtower
        - containrrr/watchtower
    logo_url: https://avatars.githubusercontent.com/u/71477161?s=48&v=4
    source_repo_url: https://github.com/nicholas-fedor/watchtower

  wg-easy:
    docker:
      image_name: ghcr.io/wg-easy/wg-easy
    logo_url: https://avatars.githubusercontent.com/u/105704026?s=48&v=4
    source_repo_url: https://github.com/wg-easy/wg-easy

  woodpecker:
    docker:
      image_name:
        - woodpeckerci/woodpecker-server
        - woodpeckerci/woodpecker-agent
    logo_url: https://avatars.githubusercontent.com/u/84780935?s=48&v=4
    source_repo_url: https://github.com/woodpecker-ci/woodpecker

  wordpress:
    docker:
      image_name: wordpress
    logo_url: https://avatars.githubusercontent.com/u/276006?s=48&v=4
    source_repo_url: https://github.com/WordPress/WordPress
    release_notes_url: https://wordpress.org/news/category/releases/

  wud:
    docker:
      image_name: getwud/wud
    source_repo_url: https://github.com/getwud/wud
    logo_url: https://avatars.githubusercontent.com/u/185776544?s=48&v=4


  wyoming-openwakeword:
    docker:
      image_name: rhasspy/wyoming-openwakeword
    logo_url: https://avatars.githubusercontent.com/u/59055969?s=48&v=4
    source_repo_url: https://github.com/rhasspy/wyoming-openwakeword


  wyoming-piper:
    docker:
      image_name: OHF-Voice/wyoming-piper
    logo_url: https://avatars.githubusercontent.com/u/168038120?s=48&v=4
    source_repo_url: https://github.com/OHF-Voice/wyoming-piper


  wyoming-whisper:
    docker:
      image_name: rhasspy/wyoming-whisper
    logo_url: https://avatars.githubusercontent.com/u/168038120?s=48&v=4
    source_repo_url: https://github.com/OHF-Voice/wyoming-faster-whisper


  zigbee2mqtt:
    docker:
      image_name:
        - koenkk/zigbee2mqtt
        - ghcr.io/koenkk/zigbee2mqtt
    logo_url: https://avatars.githubusercontent.com/u/2892853?s=48&v=4
    source_repo_url: https://github.com/Koenkk/zigbee2mqtt


  zitadel:
    docker:
      image_name: ghcr.io/zitadel/zitadel
    logo_url: https://avatars.githubusercontent.com/u/70011121?s=48&v=4
    source_repo_url: https://github.com/zitadel/zitadel


  zwave-js-ui:
    docker:
      image_name:
        - zwavejs/zwave-js-ui
        - ghcr.io/zwave-js/zwave-js-ui
    logo_url: https://avatars.githubusercontent.com/u/54627315?s=48&v=4
    source_repo_url: https://github.com/zwave-js/zwave-js-ui
```
