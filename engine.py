"""Only validated, named components can become Compose services."""

import json
import shutil
import subprocess
import time
import urllib.request as url
from pathlib import Path

from topology import (
    kind,
    instances,
    linked,
    parent,
    routes,
    wiring,
    validate as validate,
)
from course import catalog as catalog

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".lab"
DATA.mkdir(exist_ok=True)
FILE = DATA / "compose.json"
PROJECT = "lunchdesignlab"
COMPOSE = (
    ["docker-compose"] if shutil.which("docker-compose") else ["docker", "compose"]
)
DEFAULT_PORTS = dict(
    api=18771, api2=18772, menu=18773, worker=18774, lb=18770, prom=18775, jaeger=18776
)
PORTS = DEFAULT_PORTS.copy()
SCENARIOS = [
    "results",
    "mixed",
    "session",
    "vote",
    "photo",
    "close",
    "repeat",
    "burst",
    "menu",
    "restaurants",
]


def plan(features):
    from topology import OPTIONS

    items = set(features.split()) | {"load", "api", "db"}
    nodes = sorted(items - set(OPTIONS))
    return dict(
        nodes=nodes,
        edges=wiring(nodes),
        options=sorted(items - set(nodes)),
        positions={},
    )


def compose(*args, timeout=240):
    cmd = COMPOSE + ["-p", PROJECT, "-f", str(FILE), *args]
    r = subprocess.run(
        cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout
    )
    result = r.stdout.decode("utf8", "replace")
    if r.returncode:
        raise RuntimeError(result[-1500:])
    return result


def get(node, path, post=False, timeout=5, data=None):
    req = url.Request(
        f"http://127.0.0.1:{PORTS[node]}" + path,
        method="POST" if post else "GET",
        data=data,
        headers={"Content-Type": "image/jpeg" if data else "application/json"},
    )
    with url.urlopen(req, timeout=timeout) as res:
        return res.read()


def down():
    if FILE.exists():
        compose("down", "-v", "--remove-orphans", timeout=120)


def postgres_services(p, add, check, directory):
    pg = dict(POSTGRES_USER="lab", POSTGRES_PASSWORD="local-lab", POSTGRES_DB="lunch")
    for name in instances(p, "db"):
        add(
            name,
            "postgres:17-alpine",
            environment=pg,
            mem_limit="400m",
            healthcheck=check("pg_isready -h 127.0.0.1 -U lab -d lunch"),
            volumes=["./replication.sh:/docker-entrypoint-initdb.d/replication.sh:ro"],
        )
    (directory / "replication.sh").write_text(
        '#!/bin/sh\necho "host replication lab all scram-sha-256" >> "$PGDATA/pg_hba.conf"\n',
        encoding="utf8",
        newline="\n",
    )

    def healthy(key):
        return {key: {"condition": "service_healthy"}}

    for name in instances(p, "replica"):
        source = parent(p, name)
        add(
            name,
            "postgres:17-alpine",
            user="postgres",
            depends_on=healthy(source),
            mem_limit="400m",
            environment={
                "PGPASSWORD": "local-lab",
                "PGDATA": "/var/lib/postgresql/data/standby",
            },
            entrypoint=[
                "sh",
                "-ec",
                'if [ ! -f "$$PGDATA/PG_VERSION" ]; then pg_basebackup -h %s -U lab -D "$$PGDATA" -R -X stream; fi; exec postgres -D "$$PGDATA"'
                % source,
            ],
            healthcheck=check("pg_isready -h 127.0.0.1 -U lab -d lunch"),
        )


def deploy(p, progress=print):
    choices = validate(p)
    down()
    services = {}

    def add(name, image, port=None, **kwargs):
        obj = dict(image=image, **kwargs)
        if port:
            obj["ports"] = [f"127.0.0.1:{DEFAULT_PORTS.get(name, '')}:{port}"]
        services[name] = obj
        return obj

    def check(cmd):
        return dict(test=["CMD-SHELL", cmd], interval="2s", timeout="3s", retries=45)

    postgres_services(p, add, check, DATA)
    for name in instances(p, "redis"):
        add(
            name,
            "redis:7-alpine",
            mem_limit="160m",
            healthcheck=check("redis-cli ping | grep PONG"),
        )
    for name in instances(p, "store"):
        add(
            name,
            "bitnamilegacy/minio:latest",
            entrypoint=["minio", "server", "/tmp/images"],
            environment=dict(
                MINIO_ROOT_USER="lunchlab", MINIO_ROOT_PASSWORD="local-lab-photos"
            ),
            mem_limit="512m",
        )
    for name in instances(p, "queue"):
        add(
            name,
            "rabbitmq:4-management-alpine",
            mem_limit="512m",
            environment=dict(
                RABBITMQ_DEFAULT_USER="lab",
                RABBITMQ_DEFAULT_PASS="local-lab",
                RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS="+S 2:2",
            ),
            healthcheck=check("rabbitmq-diagnostics -q ping"),
        )
    add(
        "jaeger",
        "jaegertracing/all-in-one:1.67.0",
        16686,
        mem_limit="300m",
        environment=dict(COLLECTOR_OTLP_ENABLED="true", MEMORY_MAX_TRACES="1500"),
    )
    apps = [n for n in p["nodes"] if kind(n) in ("api", "menu", "worker")]
    deps = {
        s: {"condition": "service_healthy"}
        for s, v in services.items()
        if "healthcheck" in v
    }
    for name in apps:
        add(
            name,
            "eclipse-temurin:21-jre-alpine",
            8080,
            mem_limit="460m",
            cpus=(1.5 if "scale" in choices else 0.5) if name.startswith("api") else 1,
            depends_on=deps if kind(name) != "menu" else {},
            environment=dict(
                NODE=name,
                ROLE=kind(name),
                FEATURES=",".join(p["options"]),
                ROUTES=json.dumps(routes(p, name)),
            ),
            volumes=["../service/target/lab.jar:/opt/lab.jar:ro"],
            command=[
                "java",
                "-Xms48m",
                "-Xmx220m",
                "-XX:ActiveProcessorCount=2",
                "-Djava.awt.headless=true",
                "-jar",
                "/opt/lab.jar",
            ],
        )
    for balancer in instances(p, "lb"):
        config = """proxy_cache_path /tmp/photos levels=1:2 keys_zone=images:5m max_size=64m;
upstream lunch {
    SECOND
}
server {
    listen 80;
    client_max_body_size 6m;
    location / {
        proxy_pass http://lunch;
        proxy_set_header X-Lab-Proxy BALANCER;
        proxy_next_upstream error timeout http_502 http_503;
        proxy_connect_timeout 1s;
        CACHE
    }
}
""".replace(
            "SECOND",
            "\n".join(
                f"server {n}:8080 weight={p.get('weights', {}).get(n, 1)} max_fails=1 fail_timeout=3s;"
                for n in linked(p, balancer, "api")
            ),
        ).replace("BALANCER", balancer)
        config = config.replace(
            "CACHE",
            """proxy_cache images;
        proxy_cache_key $uri;
        proxy_cache_valid 200 10s;
        proxy_cache_bypass $skip;
        proxy_no_cache $skip;
        add_header X-Cache $upstream_cache_status;"""
            if "edge" in choices
            else "",
        )
        (DATA / (balancer + ".conf")).write_text(
            "map $uri $skip { default 1; /photo 0; }\n" + config, encoding="utf8"
        )
        add(
            balancer,
            "nginx:alpine",
            80,
            depends_on=[x for x in apps if x.startswith("api")],
            volumes=[f"./{balancer}.conf:/etc/nginx/conf.d/default.conf:ro"],
        )
    config = {
        "global": {"scrape_interval": "1s", "scrape_timeout": "900ms"},
        "scrape_configs": [
            dict(
                job_name="lunch",
                scrape_protocols=["PrometheusText0.0.4"],
                static_configs=[{"targets": [x + ":8080" for x in apps]}],
            )
        ],
    }
    (DATA / "prom.yml").write_text(json.dumps(config), encoding="utf8")
    add(
        "prom",
        "prom/prometheus:latest",
        9090,
        mem_limit="300m",
        volumes=["./prom.yml:/etc/prometheus/prometheus.yml:ro"],
    )
    FILE.write_text(json.dumps({"services": services}), encoding="utf8")
    progress("启动容器，等待依赖就绪")
    compose("up", "-d", "--remove-orphans")
    # Docker assigns an available loopback port to each additional instance.
    for line in compose("ps", "--format", "json").strip().splitlines():
        if not line.startswith(("{", "[")):
            continue
        rows = json.loads(line)
        for row in rows if isinstance(rows, list) else [rows]:
            for pub in row.get("Publishers") or []:
                if pub.get("PublishedPort") and pub.get("URL") == "127.0.0.1":
                    PORTS[row["Service"]] = pub["PublishedPort"]
    wait(apps + instances(p, "lb") + ["prom", "jaeger"], progress)
    for _ in range(15):
        targets = json.loads(get("prom", "/api/v1/targets"))["data"]["activeTargets"]
        if len(targets) == len(apps) and all(v["health"] == "up" for v in targets):
            return choices
        time.sleep(1)
    raise RuntimeError("Prometheus 尚未采集到全部实例，请检查 /metrics")


def wait(names, progress=print):
    remaining = set(names)
    for _ in range(110):
        for name in list(remaining):
            try:
                get(
                    name,
                    {"prom": "/-/ready", "jaeger": "/api/services"}.get(name, "/ready"),
                    timeout=0.6,
                )
                remaining.remove(name)
            except OSError:
                pass
        if not remaining:
            return
        progress("等待就绪 · " + ", ".join(sorted(remaining)))
        time.sleep(1)
    raise RuntimeError(
        "容器未就绪 "
        + str(remaining)
        + compose("logs", "--tail", "8", *sorted(remaining))[-1000:]
    )
