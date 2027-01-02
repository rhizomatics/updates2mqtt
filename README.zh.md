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


## 摘要

让 Home Assistant 告知您容器的 Docker 镜像有新的更新。

![Home Assistant 更新页面示例](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_detail.png "Home Assistant Updates")![Home Assistant 发行说明示例](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_release_notes.png "Home Assistant Release Notes"){width=300}

阅读发行说明，并可选择点击*更新*以触发 Docker *pull*（或可选的 *build*）和*更新*。

![Home Assistant 更新对话框示例](https://updates2mqtt.rhizomatics.org.uk/assets/screenshots/ha_update_dialog.png "Home Assistant Updates"){width=480}


## 描述

Updates2MQTT 定期检查是否有新版本的组件可用，并将新版本信息发布到 MQTT。支持 HomeAssistant 自动发现，因此所有更新都可以在与 Home Assistant 自身组件和插件相同的位置查看。

目前仅支持 Docker 容器，可通过镜像仓库检查（使用 v1 Docker API 或 OCI v2 API）或源码 git 仓库（参见[本地构建](https://updates2mqtt.rhizomatics.org.uk/local_builds/)）进行检查，并对 Docker、Github Container Registry、Gitlab、Codeberg、Microsoft Container Registry、Quay 和 LinuxServer Registry 进行了专门处理，对大多数其他仓库具有自适应行为。设计是模块化的，因此可以添加其他更新来源，至少用于通知。除 Docker Compose 外，还支持 **Portainer** 堆栈的容器重建/重启，参见 [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/)。之后可能会支持基于 Debian 系统的 **apt**。

组件也可以更新，可以自动更新，也可以通过 MQTT 触发，例如点击 HomeAssistant 更新对话框中的*安装*按钮。可以指定图标和发行说明以获得更好的 HA 体验。详情请参见 [Home Assistant 集成](https://updates2mqtt.rhizomatics.org.uk/home_assistant/)。

要开始使用，请阅读[安装](https://updates2mqtt.rhizomatics.org.uk/installation/)和[配置](https://updates2mqtt.rhizomatics.org.uk/configuration/)页面。

快速体验，请尝试：

```bash
docker run -v /var/run/docker.sock:/var/run/docker.sock -e MQTT_USER=user1 -e MQTT_PASS=user1 -e MQTT_HOST=192.168.1.5 ghcr.io/rhizomatics/updates2mqtt:latest
```

或不使用 Docker，使用 [uv](https://docs.astral.sh/uv/)

```bash
export MQTT_HOST=192.168.1.1;export MQTT_USER=user1;export MQTT_PASS=user1;uv run --with updates2mqtt python -m updates2mqtt
```

它还附带一个基本的命令行工具，可对单个运行中的容器执行分析，或从远程仓库获取清单、JSON blob 和标签列表（已验证可与 GitHub、GitLab、Codeberg、Quay、LSCR 和 Microsoft MCR 配合使用）。

## 发行支持

目前仅支持 Docker 容器，但计划支持其他来源，可能会优先考虑 `apt`。

| 生态系统  | 支持          | 备注                                                                                           |
|----------|---------------|-----------------------------------------------------------------------------------------------|
| Docker   | Scan、Fetch   | Fetch 为 ``docker pull``，本地构建则为 ``git pull`` 和 ``docker compose build``。支持 ``docker compose`` 和 [Portainer](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/) 堆栈容器的重启。                   |

容器使用新镜像重建后，可以选择删除旧镜像以节省磁盘空间，方法是在配置文件的 `docker` 部分设置 `remove_old_image: true`，或设置环境变量 `U2M_REMOVE_OLD_IMAGE=true`。仍被其他容器（无论运行中还是已停止）使用的镜像会被保留。

## 心跳

可选地将心跳 JSON 负载定期发布到可配置的 MQTT 主题，默认为 `healthcheck/{node_name}/updates2mqtt`。包含 Updates2MQTT 的当前版本、节点名称、时间戳、一些基本统计信息，以及 Docker 是否可访问（不可访问时附带原因）。

## 可用性

Updates2MQTT 会向保留（retained）主题 `updates2mqtt/{node_name}/availability` 发布 `online` 或 `offline`，并将 `offline` 设置为其 MQTT 遗嘱消息（last will），每个 Home Assistant 更新实体都指向该主题。当 Updates2MQTT 停止运行时（包括更新其自身容器期间），其实体在 Home Assistant 中显示为*不可用*，而不是继续显示过时的版本。详见 [Home Assistant 集成](https://updates2mqtt.rhizomatics.org.uk/home_assistant/#availability)。

## 健康检查

Docker 镜像中包含一个 `healthcheck.sh` 脚本，可将其用作 Docker 健康检查。它本身不连接 MQTT，而是读取应用写入的心跳文件，其中记录了应用上次执行心跳的时间，MQTT 代理上次确认心跳的时间，以及代理是否接受了更新命令的订阅，因此不需要 MQTT 设置或额外的软件包。要直接测试 MQTT 设置和与代理的连接，请运行 `docker exec -it updates2mqtt u2m-cli mqtt=check`。

!!! tip

    使用 `docker inspect --format "{{json .State.Health }}" updates2mqtt | jq` 检查健康检查是否正常工作（如果没有安装 jsonquery，可以省略 `| jq`，但有了它更容易阅读）

另一种方法是直接在 Docker Compose 中使用重启器服务来强制重启，在这种情况下每天一次：

```yaml title="示例 Compose 服务"
restarter:
    image: docker:cli
    volumes: ["/var/run/docker.sock:/var/run/docker.sock"]
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart updates2mqtt; done"]
    restart: unless-stopped
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

## 目标容器

虽然 `updates2mqtt` 会发现并监控 Docker 守护进程下运行的所有容器，但有一些选项可以调整它对这些容器的工作方式。

这通过向容器添加环境变量或 Docker 标签来实现，通常在 `.env` 文件中，或作为 `docker-compose.yaml` 中的 `environment` 选项。

### 自动更新

如果 Docker 容器应立即更新，无需任何确认或触发（例如来自 HomeAssistant 更新对话框），则在目标容器中将环境变量 `UPD2MQTT_UPDATE` 设置为 `Auto`（默认为 `Passive`）。更新会在其[冷却期](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#update-cooldown)（默认 3 天）过后安装。

```yaml title="示例 Compose 片段"
restarter:
    image: docker:cli
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart mailserver; done"]
    environment:
      - UPD2MQTT_UPDATE=AUTO
```

自动更新也适用于已定义 `git_repo_path` 的本地构建——如果有可拉取的远程提交，则将执行 `git pull`、`docker compose build` 和 `docker compose up`。


## 相关项目

借助 MQTT 进行自托管的其他有用应用：

- [psmqtt](https://github.com/eschava/psmqtt) - 通过 MQTT 报告系统健康状况和指标

在 [awesome-mqtt](https://github.com/rhizomatics/awesome-mqtt) 查找更多

如需功能更强大的 Docker 专注型更新管理器，请尝试 [What's Up Docker](https://getwud.github.io/wud/)

## 开发

该组件依赖多个开源包：

- [docker-py](https://docker-py.readthedocs.io/en/stable/) 用于访问 Docker API 的 Python SDK
- [Eclipse Paho](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html) MQTT 客户端
- [OmegaConf](https://omegaconf.readthedocs.io) 用于配置和验证
- [structlog](https://www.structlog.org/en/stable/) 用于结构化日志记录，[rich](https://rich.readthedocs.io/en/stable/) 用于更好的异常报告
- [hishel](https://hishel.com/) 用于缓存元数据
- [httpx](https://www.python-httpx.org) 用于获取元数据
- Astral [uv](https://docs.astral.sh/uv/) 和 [ruff](https://docs.astral.sh/ruff/) 工具用于开发和构建
- [pytest](https://docs.pytest.org/en/stable/) 和支持插件用于自动化测试
- [usingversion](https://pypi.org/project/usingversion/) 用于记录当前版本信息

## 面向 Home Assistant 的 Rhizomatics 开源项目

### Home Assistant Marketplace
- [AutoArm](https://autoarm.rhizomatics.org.uk) - 使用实体按钮、人员检测、日历、太阳及更多条件自动布防和撤防 Home Assistant 报警控制面板
- [Remote Logger](https://remote-logger.rhizomatics.org.uk) - 适用于 Home Assistant 的 OpenTelemetry (OTLP) 和 Syslog 事件采集
- [Supernotify](https://supernotify.rhizomatics.org.uk) - 统一通知，实现简便的多渠道消息推送，包括强大的门铃和安防摄像头集成。


### Python / Docker

- [Anpr2MQTT](https://anpr2mqtt.rhizomatics.org.uk) - 通过文件系统（NAS/FTP）将 ANPR/ALPR 车牌识别摄像头集成到 MQTT，支持可选图像分析和英国 DVLA 集成。
