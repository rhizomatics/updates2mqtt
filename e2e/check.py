"""Runs an updates2mqtt image as its docs say, against a real broker, registry and Docker, and checks it works.

Two instances: `quick`, the README's one-line docker run, then `u2m`, the docs' compose file with a config file.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

VERSION, OUT = os.environ["VERSION"].removeprefix("v"), Path(os.environ["OUT"])
IMAGE = os.environ["IMAGE"]
REG = "localhost:5000"  # on localhost, both Docker and updates2mqtt accept a registry using plain http
SELF = f"{REG}/ghcr.io/rhizomatics/updates2mqtt"  # built from the release, where the check can publish a newer one
SOCK = "-v /var/run/docker.sock:/var/run/docker.sock"
WORK = Path(tempfile.mkdtemp(prefix="e2e-"))
APPS, NODE = WORK / "apps", "updates2mqtt/e2e"
GENERAL_KEYS = {
    "name",
    "node",
    "provider",
    "first_scan",
    "last_scan",
    "scan_count",
    "installed_version",
    "latest_version",
    "version_basis",
    "title",
    "can_update",
    "can_build",
    "can_restart",
    "device_icon",
    "update_type",
    "status",
    "features",
    "entity_picture_url",
    "update_policy",
    "publish_policy",
    "version_policy",
    "update",
    "installation_detail",
    "current_detail",
    "latest_detail",
    "cooldown",
    "tag_moved",
}
# no persistence, as is Mosquitto's default, so a restarted broker has lost its retained messages
BROKER_CONF = "listener 1883\npassword_file /mosquitto/config/pw\nacl_file /mosquitto/config/acl\n"
# updates2mqtt and homeassistant have the access given in the docs' security page
ACL = """user watcher\ntopic readwrite #
user updates2mqtt\ntopic readwrite updates2mqtt/#\ntopic readwrite homeassistant/update/#\ntopic readwrite healthcheck/#
user homeassistant\ntopic readwrite homeassistant/#\ntopic read updates2mqtt/#\ntopic write updates2mqtt/+/+
"""
DEMO = f"services:\n  demo:\n    container_name: demo\n    image: {REG}/demo:latest\n    command: sleep 9999\n    init: true\n"
U2M = f"""services:
  updates2mqtt:
    container_name: u2m
    image: {SELF}:latest
    network_mode: host
    restart: always
    security_opt: ["no-new-privileges:true"]
    volumes: ["./conf:/app/conf", "/var/run/docker.sock:/var/run/docker.sock", "{APPS}:{APPS}"]
    environment: {{MQTT_HOST: 127.0.0.1, MQTT_USER: updates2mqtt, MQTT_PASS: pw}}
"""
CONFIG = "node:\n  name: e2e\nscan_interval: 3\ndocker:\n  cooldown: 0\n  registry:\n    mutable_cache_ttl: 1\n"
results: list[tuple[str, bool]] = []


@contextmanager
def check(name: str) -> Iterator[None]:
    """Report a check's name and result, and carry on whatever happens"""
    start, problem = time.time(), ""
    try:
        yield
    except Exception as e:
        problem = f"{type(e).__name__}: {e}"
    results.append((name, not problem))
    print(f"{'FAIL' if problem else 'PASS'} {name} ({time.time() - start:.0f}s) {problem}")


def wait(what: str, test: Callable[[], Any], secs: float = 40) -> Any:
    """Poll until true, as every change takes a scan or a reconnection to show"""
    end, last = time.time() + secs, None
    while time.time() < end:
        try:
            if last := test():
                return last
        except (KeyError, RuntimeError) as e:
            last = repr(e)
        time.sleep(0.5)
    raise AssertionError(f"not within {secs}s: {what} (last: {last})")


def sh(cmd: str, check: bool = True, stdin: str | None = None, cwd: Path | None = None) -> str:
    p = subprocess.run(
        cmd,
        shell=True,
        check=False,
        text=True,
        input=stdin,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=300,
    )
    if check and p.returncode:
        raise RuntimeError(f"`{cmd}` exited {p.returncode}: {p.stdout[-600:]}")
    return p.stdout.strip()


def inspect(name: str, path: str) -> str:
    return sh(f"docker inspect -f '{{{{{path}}}}}' {name}")


def topics() -> dict[str, dict[str, Any]]:
    """Every retained message on the broker"""
    out = sh("docker exec broker mosquitto_sub -u watcher -P pw -q 1 -t '#' --retained-only -W 1 -F %j", check=False)
    return {m["topic"]: m for m in map(json.loads, (x for x in out.split("\n") if x.startswith("{")))}


def get(topic: str, among: dict[str, dict[str, Any]] | None = None) -> Any:
    payload = (topics() if among is None else among)[topic]["payload"]
    return json.loads(payload) if payload.startswith("{") else payload


def state(name: str, node: str = NODE) -> tuple[str, str]:
    s = get(f"{node}/docker/{name}/state")
    return s["installed_version"], s["latest_version"]


def send(topic: str, payload: str, flags: str = "") -> None:
    sh(f"docker exec broker mosquitto_pub -u homeassistant -P pw -t '{topic}' -m '{payload}' {flags}")


def exited(name: str) -> bool:
    return inspect(name, ".State.Status") == "exited"


def logs(name: str, since: float = 0) -> str:
    return sh(f"docker logs --since {since:.3f} {name}")


def errors(log: str) -> list[str]:
    return [x for x in log.splitlines() if re.search(r"\[(error|critical)\s*\]|Traceback|Exception", x)]


def no_errors(log: str) -> None:
    found = errors(log)
    assert not found, found[:5]


def two_scans(since: float) -> bool:
    return len(re.findall(r"Scan #\d+ complete", logs("u2m", since))) >= 2


def publish(repo: str, version: str, base: str = "busybox:1") -> None:
    """Release a version, moving `latest` only in the registry, as if it was built on another machine"""
    sh(
        f"docker build -q -t {repo}:{version} -",
        stdin=f"FROM {base}\nLABEL org.opencontainers.image.version={version}\n",
    )
    sh(f"docker push -q {repo}:{version} && docker buildx imagetools create -t {repo}:latest {repo}:{version}")


def setup() -> None:
    sh("for i in eclipse-mosquitto:2 registry:3 busybox:1; do docker pull -q $i & done; wait")
    for path, text in {
        "mq/mosquitto.conf": BROKER_CONF,
        "mq/acl": ACL,
        "apps/demo/compose.yaml": DEMO,
        "mq/pw": "watcher:pw\nupdates2mqtt:pw\nhomeassistant:pw\n",
        "apps/u2m/compose.yaml": U2M,
        "apps/u2m/conf/config.yaml": CONFIG,
    }.items():
        (WORK / path).parent.mkdir(parents=True, exist_ok=True)
        (WORK / path).write_text(text)
    sh(f"docker run --rm -v {WORK}/mq:/mosquitto/config eclipse-mosquitto:2 mosquitto_passwd -U /mosquitto/config/pw")
    sh(f"docker run -d --name broker -p 1883:1883 -v {WORK}/mq:/mosquitto/config eclipse-mosquitto:2")
    sh(
        "docker run -d --name recorder --network host eclipse-mosquitto:2 "
        "mosquitto_sub -h 127.0.0.1 -u watcher -P pw -t '#' -F '%I %r %t %p'"
    )
    sh("docker run -d --name registry -p 5000:5000 registry:3")
    wait("registry", lambda: sh(f"curl -fs http://{REG}/v2/"))
    publish(f"{REG}/demo", "1.0.0")
    publish(SELF, VERSION, IMAGE)
    sh("docker compose up -d", cwd=APPS / "demo")


def quick_start() -> None:
    """The README's quick start, and at the same time the ways it's commonly varied or got wrong"""
    creds = f"-e MQTT_USER=updates2mqtt -e MQTT_HOST={sh('hostname -I').split()[0]} -e MQTT_PASS"
    sh(f"docker run -d --name quick {SOCK} {creds}=pw {IMAGE}")
    sh(
        f"docker run -d --name nonroot -u 12345:{os.stat('/var/run/docker.sock').st_gid} -e NODE_NAME=nonroot -e MQTT_VERSION=5 "
        f"{SOCK} {creds}=pw {IMAGE}"
    )
    sh(f"docker run -d --name badpass {SOCK} {creds}=wrong {IMAGE}")
    sh(f"docker run -d --name nocreds {SOCK} -v {WORK}/newconf:/app/conf {IMAGE}")
    sh(f"docker run -d --name nosocket {creds}=pw {IMAGE}")
    node = inspect("quick", ".Config.Hostname")
    root = f"updates2mqtt/{node}"
    with check("quick start: connects, and publishes availability and a heartbeat with the released version"):
        wait("online", lambda: get(f"{root}/availability") == "online")
        beat = wait("heartbeat", lambda: get(f"healthcheck/{node}/updates2mqtt"))
        assert (beat["version"], beat["node"]) == (VERSION, node) and {"startup_stamp", "scan_count"} <= beat.keys(), (
            beat
        )
    with check("quick start: every container has the documented topics, retained, and is up to date"):
        wait("scan", lambda: "Scan #1 complete" in logs("quick"))
        found = topics()
        for name in ("demo", "broker", "registry", "recorder", "quick"):
            top, config_topic = f"{root}/docker/{name}", f"homeassistant/update/{node}_docker_{name}/update/config"
            info, st, conf = (get(t, found) for t in (top, f"{top}/state", config_topic))
            assert not GENERAL_KEYS - info.keys(), f"{name} lacks {GENERAL_KEYS - info.keys()}"
            assert st["installed_version"] and st["installed_version"] == st["latest_version"], f"{name}: {st}"
            assert st["title"] and st["in_progress"] is False, f"{name}: {st}"
            want = {
                "unique_id": f"docker_{node}_{name}",
                "state_topic": f"{top}/state",
                "json_attributes_topic": top,
                "default_entity_id": f"update.{node}_docker_{name}",
                "availability_topic": f"{root}/availability",
            }
            if name != "quick" or "/" in IMAGE:  # an image only built here has nowhere to be updated from
                want |= {"command_topic": f"{root}/docker", "payload_install": f"docker|{name}|install"}
            assert want.items() <= conf.items(), f"{name}: {conf}"
            assert conf["origin"]["sw_version"] == conf["device"]["sw_version"] == VERSION, f"{name}: {conf}"
        assert state("demo", root) == ("1.0.0", "1.0.0")
    with check("quick start: healthcheck.sh and the u2m-cli commands work in the container"):
        sh("docker exec quick /app/healthcheck.sh")
        for command, answer in (
            ("mqtt=check", "succeeded"),
            ("dump=csv", '"demo"'),
            ("manifest=ghcr.io/rhizomatics/updates2mqtt:latest", '"schemaVersion"'),
        ):
            assert answer in sh(f"docker exec quick u2m-cli {command}"), command
    with check("runs as a non-root user in the docker group, with MQTT 5, as documented"):
        wait("scan", lambda: state("demo", "updates2mqtt/nonroot") == ("1.0.0", "1.0.0"))
        sh("docker exec nonroot /app/healthcheck.sh")
    for name, mistake, reason in (
        ("badpass", "wrong MQTT password", "Invalid MQTT credentials"),
        ("nocreds", "no MQTT user or password", "MQTT_USER"),
    ):
        with check(f"{mistake}: stops with an error exit code and says why"):
            wait("exit", partial(exited, name), 30)
            assert inspect(name, ".State.ExitCode") != "0" and re.search(reason, logs(name)), logs(name)[-400:]
    with check("Docker socket not mounted: keeps running, healthy, and says why it can't scan"):
        node = inspect("nosocket", ".Config.Hostname")
        docker = wait("heartbeat", lambda: get(f"healthcheck/{node}/updates2mqtt")["providers"]["docker"])
        assert docker["available"] is False and "socket" in docker["diagnosis"], docker
        assert "Docker unavailable" in logs("nosocket") and inspect("nosocket", ".State.Status") == "running"
        sh("docker exec nosocket /app/healthcheck.sh")
    with check("no config file or credentials: writes a default config.yaml, readable only by its owner"):
        assert sh(f"sudo stat -c %a {WORK}/newconf/config.yaml") == "600"
    with check("no errors or stack traces logged by the quick start"):
        no_errors(logs("quick") + "\n" + logs("nonroot"))

    sh("docker rm -f nonroot nosocket; docker stop broker")
    sh("docker compose up -d", cwd=APPS / "u2m")
    with check("broker down at startup: connects once it's up, given the documented restart policy"):
        wait("a failed start", lambda: int(inspect("u2m", ".RestartCount")) > 0, 30)
        sh("docker start broker")
        wait("online", lambda: get(f"{NODE}/availability") == "online")
    with check("broker restarted while running: reconnects and shows online again"):
        wait("online", lambda: get(f"{root}/availability") == "online")
    with check("docker stop: exits promptly, not killed, and shows offline"):
        start = time.time()
        sh("docker stop quick")
        assert time.time() - start < 9 and inspect("quick", ".State.ExitCode") in ("0", "143"), inspect(
            "quick", ".State"
        )
        assert get(f"{root}/availability") == "offline"


def compose_install() -> None:
    normal, run = time.time(), f"docker run -d --init --name {{}} {REG}/demo:latest sleep 9999"
    with check("container started while running is picked up, one with the ignore label isn't"):
        sh(run.format("late") + " && " + run.format("ignored -l updates2mqtt.ignore=true"))
        wait("late", lambda: state("late") == ("1.0.0", "1.0.0"))
        wait("scan", lambda: two_scans(normal))
        assert f"{NODE}/docker/ignored" not in topics()
    with check("broker restarted, and its retained messages lost: published again by the next scan"):
        sh("docker restart broker")
        wait("topics", lambda: state("demo") == state("late") == ("1.0.0", "1.0.0"), 30)
    with check("container removed while running: its topics go within a few scans"):
        sh("docker rm -f late")
        wait("late gone", lambda: f"{NODE}/docker/late" not in topics(), 28)
    with check("new version published: shown as an update"):
        publish(f"{REG}/demo", "1.1.0")
        wait("update", lambda: state("demo") == ("1.0.0", "1.1.0"))
    with check("registry down: scans carry on, and the update already found is still shown"):
        sh("docker stop registry")
        down = time.time()
        wait("2 scans", lambda: two_scans(down))
        shown = state("demo")
        sh("docker start registry")
        back = time.time()
        assert shown == ("1.0.0", "1.1.0"), shown
    with check("registry back: the update is shown again"):
        wait("2 scans", lambda: two_scans(back))
        assert state("demo") == ("1.0.0", "1.1.0"), state("demo")
    with check(
        "killed: shown offline. Started again: same entities and history, old containers' topics and commands dropped"
    ):

        def entities() -> dict[str, dict[str, Any]]:
            return {
                # without the release notes, which come and go with GitHub's rate limit
                t: {k: v for k, v in json.loads(m["payload"]).items() if k != "release_summary"}
                for t, m in topics().items()
                if (t.startswith(NODE) and t.endswith("/state")) or t.startswith("homeassistant/update/e2e_")
            }

        history = f"sudo cat {APPS}/u2m/conf/release_history.json"
        running = sh("docker ps --format '{{.Names}}'").split()
        before, seen = (
            {t: p for t, p in entities().items() if any(f"/{n}/" in t or f"_{n}/" in t for n in running)},
            sh(history),
        )
        sh("docker kill u2m")
        wait("offline", lambda: get(f"{NODE}/availability") == "offline", 10)
        send("homeassistant/update/e2e_docker_gone/update/config", '{"name": "gone"}', "-r")
        send(f"{NODE}/docker", "docker|demo|install", "-r")  # must not be replayed
        start = time.time()
        sh("docker start u2m")
        wait("2 scans", lambda: two_scans(start), 60)
        after = entities()
        assert before and before == after, f"changed: {[t for t in before | after if before.get(t) != after.get(t)]}"
        assert get(f"{NODE}/availability") == "online" and sh(history) == seen, "offline, or history changed"
    with check("commands that are malformed, or for an unknown container or another digest, change nothing"):
        container = inspect("demo", ".Id")
        for bad in ("rubbish", "docker|nosuch|install", "docker|demo|remove", f"docker|demo|install|sha256:{'0' * 64}"):
            send(f"{NODE}/docker", bad)
        time.sleep(3)
        assert inspect("demo", ".Id") == container and state("demo") == ("1.0.0", "1.1.0")
    with check("install, sent as Home Assistant would: container recreated on the new version, with progress shown"):
        conf, start = get("homeassistant/update/e2e_docker_demo/update/config"), time.time()
        send(conf["command_topic"], conf["payload_install"])
        wait(
            "updated",
            lambda: state("demo") == ("1.1.0", "1.1.0") and not get(f"{NODE}/docker/demo/state")["in_progress"],
        )
        assert inspect("demo", 'index .Config.Labels "org.opencontainers.image.version"') == "1.1.0"
        assert inspect("demo", ".State.Running") == "true" and inspect("demo", ".Id") != container
        assert re.search(r'docker/demo/state .*"in_progress": true', logs("recorder", start)), "never in progress"
    with check("no errors or stack traces logged in normal use"):
        no_errors(logs("u2m", normal))

    (OUT / "u2m-before-self-update.log").write_text(logs("u2m"))
    with check("updates itself: replaced by the newer version, online, with no helper container left"):
        old = inspect("u2m", ".Id")
        publish(SELF, "999.0.0", IMAGE)
        wait("update", lambda: state("u2m") == (VERSION, "999.0.0"))
        send(f"{NODE}/docker", "docker|u2m|install")
        wait("replaced", lambda: inspect("u2m", ".Id") != old and state("u2m") == ("999.0.0", "999.0.0"), 60)
        assert get(f"{NODE}/availability") == "online" and "_self_update_" not in sh(
            "docker ps -a --format '{{.Names}}'"
        )
        no_errors(logs("u2m"))
    with check(
        "image rebuilt locally while its container still runs the old one: the other containers are still scanned"
    ):
        for build in 1, 2:
            sh("docker build -q -t e2e-local -", stdin=f"FROM busybox:1\nLABEL build={build}\n")
            sh("docker inspect rebuilt || docker run -d --init --name rebuilt e2e-local sleep 9999")
        kept = sh(f"docker image inspect -f kept {inspect('rebuilt', '.Image')}", check=False)
        assert kept != "kept", (
            "the old image is still there, so nothing's tested: needs Docker's containerd image store"
        )
        start = time.time()
        wait("2 scans", lambda: two_scans(start))
        assert not (found := errors(logs("u2m", start))) and inspect("u2m", ".RestartCount") == "0", found[:5]


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    try:
        for part in setup, quick_start, compose_install:
            began = time.time()
            part()
            print(f"-- {part.__name__} took {time.time() - began:.0f}s")
    finally:
        for name in sh("docker ps -a --format '{{.Names}}'").split():
            (OUT / f"{name}.log").write_text(logs(name))
    failed = [name for name, ok in results if not ok]
    print(f"\n{VERSION}: {len(results) - len(failed)} passed, {len(failed)} failed", *failed, sep="\n  ")
    sys.exit(bool(failed) or not results)
