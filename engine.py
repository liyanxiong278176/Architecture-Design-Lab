"""Only validated, named components can become Compose services."""

import json
import shutil
import subprocess
import time
import urllib.request as url
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / ".lab"
DATA.mkdir(exist_ok=True)
FILE = DATA / "compose.json"
PROJECT = "lunchdesignlab"
COMPOSE = (
    ["docker-compose"] if shutil.which("docker-compose") else ["docker", "compose"]
)
PORTS = dict(
    api=18771, api2=18772, menu=18773, worker=18774, lb=18770, prom=18775, jaeger=18776
)
MODELS = [
    "load",
    "api",
    "db",
    "lb",
    "api2",
    "redis",
    "replica",
    "shard",
    "store",
    "queue",
    "worker",
    "menu",
]
OPTIONS = [
    "scale",
    "index",
    "cache",
    "shared",
    "fresh",
    "hash",
    "thumb",
    "edge",
    "dedup",
    "limit",
    "breaker",
]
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
]
STEPS = [
    (
        "单机与扩容",
        "给投票服务更多 CPU",
        "单实例忙于并发请求时，把 CPU 上限从 0.5 核提升到 1.5 核，检查吞吐与尾延迟。",
        "results",
        "rps",
        "",
        "scale",
    ),
    (
        "负载均衡与会话",
        "让两个实例共享会话",
        "加入 Nginx、第二个实例和 Redis，让同一用户切换实例后仍保留访问次数。",
        "session",
        "rps",
        "",
        "lb api2 redis shared",
    ),
    (
        "索引与缓存",
        "用 Redis 缓存投票结果",
        "大家反复刷新票数，数据库重复扫描投票记录。给小组建索引，缓存结果 5 秒，投票后立即清除。",
        "results",
        "reads",
        "lb api2",
        "index redis cache",
    ),
    (
        "读写分离与分片",
        "分散主库的读写压力",
        "按组路由至两个主库。主库一的查询可走流复制副本，刚投票的成员短时间内读主库。",
        "mixed",
        "db",
        "index redis",
        "replica shard hash fresh",
    ),
    (
        "图片存储与分发",
        "降低图片回源开销",
        "把菜单图从数据库迁往 MinIO，生成预览图并用 Nginx 在本机缓存。单机仅验证回源和流量。",
        "photo",
        "avgBytes",
        "lb",
        "store thumb edge",
    ),
    (
        "异步通知",
        "让关票不必等待所有通知",
        "原来逐个写入收件箱。改为 RabbitMQ 投递、消费者拆分并发送。对照响应耗时与实际送达数。",
        "close",
        "p95",
        "index",
        "queue worker",
    ),
    (
        "幂等与去重",
        "断网重发也只记一票",
        "每个操作连续提交两次。用唯一约束、更新写入和请求凭据避免重复计票，仍允许主动改票。",
        "repeat",
        "duplicates",
        "index",
        "dedup",
    ),
    (
        "按用户限流",
        "隔离高频访问者",
        "一半请求来自同一身份。每人最多积攒 10 个令牌，每秒恢复 1 个。观察 429 和其余用户的延迟。",
        "burst",
        "normal",
        "index redis",
        "limit",
    ),
    (
        "熔断与可观测性",
        "餐厅服务中断时仍能展示菜单",
        "在同一时间段暂停餐厅容器。对比超时、退避重试和熔断降级，检查 P99 与降级次数。",
        "menu",
        "p99",
        "menu",
        "breaker",
    ),
]


def wiring(names):
    a = set(names)
    links = {("load", "lb" if "lb" in a else "api")}
    for instance in a & {"api", "api2"}:
        if "lb" in a:
            links.add(("lb", instance))
        for target in a & {"db", "redis", "replica", "shard", "store", "queue", "menu"}:
            links.add((instance, target))
    if "worker" in a:
        links |= {("queue", "worker"), ("worker", "db")}
    return sorted("-".join(pair) for pair in links)


def plan(features):
    items = set(features.split()) | {"load", "api", "db"}
    nodes = [n for n in MODELS if n in items]
    return dict(
        nodes=nodes,
        edges=wiring(nodes),
        options=sorted(items - set(nodes)),
        positions={},
    )


def catalog():
    return [
        dict(
            label=l,
            title=t,
            desc=d,
            scenario=s,
            goal=g,
            before=plan(b),
            after=plan(b + " " + a),
        )
        for l, t, d, s, g, b, a in STEPS
    ]


def validate(p):
    nodes, edges, opts = (p[k] for k in ("nodes", "edges", "options"))
    if any(
        not isinstance(x, list) or len(set(x)) != len(x) for x in (nodes, edges, opts)
    ):
        raise ValueError("节点、连接和优化不能重复")
    if set(nodes) - set(MODELS) or set(opts) - set(OPTIONS):
        raise ValueError("未知组件或优化")
    features = set(nodes + opts)
    for key, needs in dict(
        load="api db",
        api2="lb",
        shared="redis",
        cache="redis",
        fresh="replica redis",
        hash="shard",
        queue="worker",
        worker="queue",
        limit="redis",
        breaker="menu",
        edge="lb",
    ).items():
        if key in features and not set(needs.split()) <= features:
            raise ValueError(f"{key} 依赖 {needs}")
    if not {"load", "api", "db"} <= features:
        raise ValueError("至少需要压测用户、投票服务和主数据库")
    expected = set(wiring(nodes))
    if set(edges) - expected:
        raise ValueError("不支持的路径 " + ", ".join(sorted(set(edges) - expected)))
    if expected - set(edges):
        raise ValueError("请连接 " + ", ".join(sorted(expected - set(edges))))
    return features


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


def deploy(p, progress=print):
    choices = validate(p)
    down()
    services = {}

    def add(name, image, port=None, **kwargs):
        obj = dict(image=image, **kwargs)
        if port:
            obj["ports"] = [f"127.0.0.1:{PORTS[name]}:{port}"]
        services[name] = obj
        return obj

    def check(cmd):
        return dict(test=["CMD-SHELL", cmd], interval="2s", timeout="3s", retries=45)

    pg = dict(POSTGRES_USER="lab", POSTGRES_PASSWORD="local-lab", POSTGRES_DB="lunch")
    for name in choices & {"db", "shard"}:
        add(
            name,
            "postgres:17-alpine",
            environment=pg,
            mem_limit="400m",
            healthcheck=check("pg_isready -h 127.0.0.1 -U lab -d lunch"),
            volumes=["./replication.sh:/docker-entrypoint-initdb.d/replication.sh:ro"],
        )
    (DATA / "replication.sh").write_text(
        '#!/bin/sh\necho "host replication lab all scram-sha-256" >> "$PGDATA/pg_hba.conf"\n',
        encoding="utf8",
        newline="\n",
    )
    healthy = lambda key: {key: {"condition": "service_healthy"}}
    if "replica" in choices:
        add(
            "replica",
            "postgres:17-alpine",
            user="postgres",
            depends_on=healthy("db"),
            mem_limit="400m",
            environment={
                "PGPASSWORD": "local-lab",
                "PGDATA": "/var/lib/postgresql/data/standby",
            },
            entrypoint=[
                "sh",
                "-ec",
                'if [ ! -f "$$PGDATA/PG_VERSION" ]; then pg_basebackup -h db -U lab -D "$$PGDATA" -R -X stream; fi; exec postgres -D "$$PGDATA"',
            ],
            healthcheck=check("pg_isready -h 127.0.0.1 -U lab -d lunch"),
        )
    if "redis" in choices:
        add(
            "redis",
            "redis:7-alpine",
            mem_limit="160m",
            healthcheck=check("redis-cli ping | grep PONG"),
        )
    if "store" in choices:
        add(
            "store",
            "bitnamilegacy/minio:latest",
            entrypoint=["minio", "server", "/tmp/images"],
            environment=dict(
                MINIO_ROOT_USER="lunchlab", MINIO_ROOT_PASSWORD="local-lab-photos"
            ),
            mem_limit="512m",
        )
    if "queue" in choices:
        add(
            "queue",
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
    apps = sorted(choices & {"api", "api2", "menu", "worker"})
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
            depends_on=deps if name != "menu" else {},
            environment=dict(NODE=name, FEATURES=",".join(sorted(choices))),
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
    if "lb" in choices:
        config = """proxy_cache_path /tmp/photos levels=1:2 keys_zone=images:5m max_size=64m;
upstream lunch {
    server api:8080 max_fails=1 fail_timeout=3s;
    SECOND
}
server {
    listen 80;
    client_max_body_size 6m;
    location / {
        proxy_pass http://lunch;
        proxy_next_upstream error timeout http_502 http_503;
        proxy_connect_timeout 1s;
        CACHE
    }
}
""".replace(
            "SECOND",
            "server api2:8080 max_fails=1 fail_timeout=3s;"
            if "api2" in choices
            else "",
        )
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
        (DATA / "nginx.conf").write_text(
            "map $uri $skip { default 1; /photo 0; }\n" + config, encoding="utf8"
        )
        add(
            "lb",
            "nginx:alpine",
            80,
            depends_on=[x for x in apps if x.startswith("api")],
            volumes=["./nginx.conf:/etc/nginx/conf.d/default.conf:ro"],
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
    wait(apps + (["lb"] if "lb" in choices else []) + ["prom", "jaeger"], progress)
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
