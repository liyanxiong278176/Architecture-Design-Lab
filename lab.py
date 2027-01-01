"""Local-only laboratory controller. Python 3.11+, no third-party dependencies."""

import base64
import collections
from contextlib import closing
import datetime
import json
import math
import os
import re
import sqlite3
import subprocess
import threading
import time
import uuid
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlencode

import engine as e
import capacity
import topology as graph

HOST = "127.0.0.1"
PORT = 18765
LOCK = threading.RLock()
CONTROL = threading.RLock()
state = dict(
    busy=False,
    phase="等待应用方案",
    active=None,
    error="",
    live=None,
    results=[],
    events=[],
    faults={},
)
stop = threading.Event()


def db():
    conn = sqlite3.connect(e.DATA / "lab.sqlite")
    conn.execute(
        "create table if not exists items(id integer primary key, kind text, title text, data text, created text)"
    )
    return conn


def save(kind, title, item):
    with closing(db()) as con, con:
        now = datetime.datetime.now().strftime("%m-%d %H:%M:%S")
        key = con.execute(
            "insert into items(kind,title,data,created) values(?,?,?,?)",
            (kind, str(title)[:60], json.dumps(item, ensure_ascii=False), now),
        ).lastrowid
    return key


def update(**values):
    with LOCK:
        state.update(values)


def progress(text):
    update(phase=text)


def event(text):
    with LOCK:
        state["events"].append(time.strftime("%H:%M:%S") + "  " + text)


def entry():
    p = state["active"]
    return (graph.instances(p, "lb") or graph.instances(p, "api"))[0]


def same(a, b):
    return a and b and graph.runtime_key(a) == graph.runtime_key(b)


def fault(node, action):
    with CONTROL:
        p = state["active"]
        if not p or node not in p["nodes"] or graph.kind(node) in ("load", "lb"):
            raise ValueError("当前方案没有该组件")
        faults = state["faults"].copy()
        if action == "recover":
            prev = faults.get(node)
            if not prev:
                return
            if prev == "cpu":
                quota = 1.5 if "scale" in p["options"] else 0.5
                cpu(node, quota)
            else:
                e.compose("unpause" if prev == "pause" else "start", node)
            faults.pop(node)
        elif node in faults:
            raise ValueError("先恢复该组件")
        elif action == "cpu" and graph.kind(node) == "api":
            cpu(node, 0.15)
            faults[node] = action
        elif action == "pause" or (
            action == "stop" and graph.kind(node) in {"api", "worker", "menu"}
        ):
            if action == "stop":
                e.compose("stop", "-t", "2", node)
            else:
                e.compose("pause", node)
            faults[node] = action
        else:
            raise ValueError("不支持该故障")
        update(faults=faults)
        event(
            node
            + " · "
            + dict(cpu="CPU 限制为 0.15 核", pause="暂停", stop="停机", recover="恢复")[
                action
            ]
        )


def cpu(node, quota):
    cid = e.compose("ps", "-q", node).strip().splitlines()[-1]
    if not re.fullmatch("[a-f0-9]{12,64}", cid):
        raise ValueError("无运行容器")
    subprocess.run(
        ["docker", "update", "--cpus", str(quota), cid],
        check=True,
        capture_output=True,
        timeout=12,
    )


def recover():
    for node in list(state["faults"]):
        fault(node, "recover")


def metrics():
    data = json.loads(e.get("prom", "/api/v1/query?query=lab_calls_total", timeout=1))[
        "data"
    ]["result"]
    return {
        a["metric"]["instance"].split(":")[0] + "-" + a["metric"]["target"]: int(
            a["value"][1]
        )
        for a in data
    }


def traces(since):
    out = []
    for host in graph.instances(state["active"], "api"):
        try:
            raw = json.loads(
                e.get(
                    "jaeger",
                    f"/api/traces?service={host}&limit=6&start={since}",
                    timeout=1,
                )
            )
            for t in raw["data"] or []:
                spans = []
                for s in sorted(t["spans"], key=lambda x: x["startTime"]):
                    tags = {x["key"]: x["value"] for x in s["tags"]}
                    spans.append(
                        [
                            s["operationName"],
                            round(s["duration"] / 1000, 2),
                            tags.get(
                                "http.status_code",
                                "失败" if tags.get("error") else "完成",
                            ),
                        ]
                    )
                out.append(dict(id=t["traceID"], node=host, spans=spans))
        except (OSError, ValueError):
            pass
    return out


def resources(done, readings):
    while not done.is_set():
        try:
            names = (
                subprocess.check_output(
                    [
                        "docker",
                        "ps",
                        "-q",
                        "--filter",
                        "label=com.docker.compose.project=" + e.PROJECT,
                    ],
                    timeout=4,
                )
                .decode()
                .split()
            )
            if not names:
                return
            txt = subprocess.check_output(
                [
                    "docker",
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{.Name}} {{.CPUPerc}} {{.MemUsage}}",
                    *names,
                ],
                timeout=10,
            ).decode()
            values = {}
            for line in txt.splitlines():
                name, cpu_pct, mem, *_ = line.split()
                match = re.fullmatch(r"([0-9.]+)([KMG]?i?B)", mem, re.I)
                if match:
                    mb = (
                        float(match[1])
                        * dict(b=1 / 1048576, kib=1 / 1024, mib=1, gib=1024)[
                            match[2].lower()
                        ]
                    )
                    values[name.split("-")[-2]] = [
                        float(cpu_pct.rstrip("%")),
                        round(mb, 1),
                    ]
            readings.append(values)
        except Exception:
            pass
        done.wait(1)


def quant(seq, p):
    return round(seq[math.ceil(p * len(seq)) - 1], 2) if seq else None


class Sample:
    def __init__(self):
        self.users = set()
        self.latencies = []
        self.normal = []
        self.events = collections.Counter()
        self.body_count = 0
        self.errors = self.inflight = self.rejected = self.size = 0
        self.start = self.end = None
        self.log = collections.deque(maxlen=10)

    def read(self, pipe):
        for line in pipe:
            parts = line.strip().split()
            if len(parts) == 2 and parts[0] == "S":
                if not self.start:
                    self.start = time.monotonic()
                self.users.add(int(parts[1]))
                self.inflight += 1
            elif len(parts) in (7, 8) and parts[0] == "E":
                _, status, ms, hot, instance, cache, size, *edge = parts
                if edge:
                    self.events[edge[0]] += 1
                self.inflight -= 1
                self.end = time.monotonic()
                self.latencies.append(float(ms))
                if hot == "0":
                    self.normal.append(float(ms))
                self.size += int(size)
                self.body_count += int(size) > 0
                self.errors += not (200 <= int(status) < 400)
                self.rejected += status == "429"
                self.events[instance] += 1
                self.events[cache] += 1
            else:
                self.log.append(line.strip())


def start_load(cfg, container):
    env = dict(
        USERS=cfg["users"],
        CONCURRENCY=cfg["concurrency"],
        SECONDS=cfg["seconds"],
        MODE=cfg["scenario"],
        ENTRIES=json.dumps(
            [edge for edge in state["active"]["edges"] if edge.startswith("load")]
        ),
        RUN=uuid.uuid4().hex,
    )
    args = [
        "docker",
        "run",
        "--rm",
        "--name",
        container,
        "--network",
        e.PROJECT + "_default",
        "--label",
        "lab.owner=" + e.PROJECT,
        "-v",
        str(e.ROOT / "load.js") + ":/load.js:ro",
    ]
    for k, v in env.items():
        args += ["-e", str(k) + "=" + str(v)]
    return subprocess.Popen(
        args
        + [
            "grafana/k6:latest",
            "run",
            "-q",
            "--log-format",
            "raw",
            "--log-output",
            "stdout",
            "/load.js",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf8",
        errors="replace",
    )


def audit():
    return json.loads(e.get(entry(), "/audit?g=6&uid=1"))


def run(cfg, label, p):
    start = int(time.time() * 1e6)
    baseline = metrics()
    sample = Sample()
    done = threading.Event()
    readings = []
    points = []
    data = dict(
        label=label,
        plan=p,
        config=cfg,
        points=[],
        traces=[],
        events=[],
        stats={},
        resources={},
    )
    update(live=data, events=[])
    event("开始 " + label)
    container = e.PROJECT + "-load-" + uuid.uuid4().hex[:12]
    proc = start_load(cfg, container)
    reader = threading.Thread(target=sample.read, args=(proc.stdout,), daemon=True)
    reader.start()
    stats_thread = threading.Thread(
        target=resources, args=(done, readings), daemon=True
    )
    stats_thread.start()
    prev_t = time.monotonic()
    prev_n = 0
    prev_metrics = baseline
    prev_events = collections.Counter()
    menus = graph.instances(p, "menu")
    injected = False
    deadline = time.monotonic() + cfg["seconds"] + 120
    try:
        while True:
            if stop.is_set() or time.monotonic() > deadline:
                raise ValueError("实验已停止或超时")
            ending = proc.poll() is not None
            if ending:
                reader.join(5)
                if proc.returncode or not sample.latencies:
                    raise RuntimeError("k6 未完成请求 " + " ".join(sample.log))
                time.sleep(1.3)
            elapsed = time.monotonic() - sample.start if sample.start else 0
            if cfg["scenario"] == "menu" and menus and not ending:
                if not injected and elapsed >= cfg["seconds"] * 0.2:
                    fault(menus[0], "pause")
                    injected = True
                if (
                    injected
                    and elapsed >= cfg["seconds"] * 0.7
                    and menus[0] in state["faults"]
                ):
                    fault(menus[0], "recover")
            now = time.monotonic()
            n = len(sample.latencies)
            dt = max(now - prev_t, 0.001)
            try:
                current = metrics()
            except OSError:
                current = {}

            def total(key):
                hits = [
                    max(0, v - baseline.get(k, 0))
                    for k, v in current.items()
                    if k.endswith("-" + key)
                ]
                return sum(hits) if hits else None

            def by_type(t):
                values = [total(n) for n in graph.instances(p, t)]
                return (
                    sum(v for v in values if v is not None)
                    if any(v is not None for v in values)
                    else None
                )

            edges = {}
            events = sample.events.copy()
            for edge in p["edges"]:
                src, target = edge.split("-")
                key = edge
                now_counts, old_counts = current, prev_metrics
                if graph.kind(src) == "load":
                    now_counts, old_counts = events, prev_events
                elif graph.kind(src) in ("lb", "queue"):
                    key = target + "-from_" + src
                value = None
                if key in now_counts:
                    if ending and sample.start and sample.end:
                        value = max(0, now_counts[key] - baseline.get(key, 0)) / max(
                            0.001, sample.end - sample.start
                        )
                    else:
                        value = max(0, now_counts[key] - old_counts.get(key, 0)) / dt
                edges[edge] = round(value, 1) if value is not None else None
            prev_events = events
            times = sorted(sample.latencies[:n])
            duration = (sample.end - sample.start) if ending else elapsed
            data["stats"] = dict(
                requests=n,
                covered=len(sample.users),
                inflight=sample.inflight,
                seconds=round(duration, 2),
                rps=round(n / max(duration, 0.001), 1),
                p95=quant(times, 0.95),
                p99=quant(times, 0.99),
                normal=quant(sorted(sample.normal), 0.95),
                errors=round(100 * sample.errors / n, 2) if n else None,
                rejected=sample.rejected,
                bytes=sample.size if sample.body_count else None,
                avgBytes=round(sample.size / sample.body_count, 1)
                if sample.body_count
                else None,
                hits=total("hit"),
                fallback=total("fallback"),
                retry=total("retry"),
                db=total(graph.instances(p, "db")[0]),
                reads=by_type("db"),
                replica=by_type("replica"),
                shard=total(graph.instances(p, "db")[1])
                if len(graph.instances(p, "db")) > 1
                else None,
                edgeHits=sample.events["HIT"],
                consumed=total("consumed"),
            )
            if sample.start and (not ending or prev_n != n or not points):
                points.append(
                    dict(
                        t=round(duration, 1),
                        rate=round((n - prev_n) / dt, 1),
                        p95=quant(sorted(sample.latencies[prev_n:n]), 0.95),
                        edges=edges,
                    )
                )
            if ending:
                data["meanEdges"] = edges
            data["points"] = points.copy()
            data["events"] = state["events"].copy()
            if readings:
                data["resources"] = readings[-1]
            if ending or len(points) % 3 == 1:
                data["traces"] = traces(start)
            update(live=data.copy())
            if ending:
                break
            if current:
                prev_metrics = current
            prev_n, prev_t = n, now
            time.sleep(0.9)
    finally:
        done.set()
        if proc.poll() is None:
            subprocess.run(
                ["docker", "stop", "-t", "2", container],
                capture_output=True,
                timeout=15,
            )
        recover()
    if cfg["scenario"] == "close":
        progress("检查站内通知送达情况")
        for _ in range(60):
            if audit()["delivered"] >= min(10000, cfg["users"]) or stop.is_set():
                break
            time.sleep(0.5)
    try:
        data["stats"].update(audit())
    except OSError:
        event("未能核对业务数据，可能仍在恢复")
    if cfg["scenario"] == "close" and data["stats"].get("delivered", 0) < min(
        10000, cfg["users"]
    ):
        event("30 秒观察窗口内未确认全部送达")
    data["events"] = state["events"].copy()
    stats_thread.join(4)
    if readings:
        data["resources"] = {
            k: [round(max(r[k][i] for r in readings if k in r), 2) for i in (0, 1)]
            for k in set().union(*readings)
        }
    save("run", label + " · " + cfg["scenario"], data)
    return data


def execute(job):
    try:
        results = []
        for label, p in job["plans"]:
            if stop.is_set():
                break
            if job["reset"] or not same(state["active"], p):
                with CONTROL:
                    recover()
                    update(active=None, live=None)
                    e.deploy(p, lambda txt: progress(label + " · " + txt))
                    update(active=p)
            if job["kind"] != "apply" and not stop.is_set():
                progress(label + " · k6 实测中")
                report = run(job["config"], label, p)
                results.append(report)
                update(results=results.copy(), live=None)
        progress("已停止" if stop.is_set() else "实验完成" if results else "环境已就绪")
    except Exception as ex:
        update(error=str(ex), phase="运行中断", live=None)
    finally:
        update(busy=False)


def start(body):
    kind = body["kind"]
    if kind not in ("apply", "compare", "single"):
        raise ValueError("无效操作")
    p = body["plan"]
    plans = [("当前方案", p)]
    if kind == "compare":
        plans = [("优化前", body["before"]), ("优化后", p)]
    for _, plan in plans:
        e.validate(plan)
    if state["busy"]:
        raise ValueError("实验正在运行")
    budget = capacity.measure(e.PROJECT, True)
    for _, plan in plans:
        if kind == "compare" or body.get("reset") or not same(state["active"], plan):
            capacity.guard(plan["nodes"], budget)
    cfg = body.get("config", {})
    if kind != "apply":
        for key, cap in dict(users=1000000, concurrency=500, seconds=300).items():
            if type(cfg.get(key)) is not int or not 1 <= cfg[key] <= cap:
                raise ValueError(f"{key} 请输入 1 至 {cap}")
        if cfg["scenario"] not in e.SCENARIOS:
            raise ValueError("无效场景")
        if cfg["scenario"] == "burst" and cfg["users"] < 2:
            raise ValueError("限流实验至少需要两个用户")
    with LOCK:
        if state["busy"]:
            raise ValueError("实验正在运行")
        stop.clear()
        update(busy=True, phase="准备环境", results=[], error="", live=None, events=[])
    threading.Thread(
        target=execute,
        args=(
            dict(
                kind=kind,
                plans=plans,
                config=cfg,
                reset=kind == "compare" or body.get("reset", False),
            ),
        ),
        daemon=True,
    ).start()


def action(op, b):
    if op == "draft":
        result = graph.edit(
            b["plan"], b.get("action", ""), b.get("node", ""), b.get("value")
        )
        if b.get("action") == "add":
            result["capacity"] = capacity.guard(
                result["plan"]["nodes"], capacity.measure(e.PROJECT)
            )
        return result
    if op == "run":
        start(b)
        return True
    if op == "stop":
        stop.set()
        return True
    if op == "save":
        graph.check_shape(b["plan"])
        return save("plan", b["title"], dict(plan=b["plan"]))
    if op == "delete":
        with closing(db()) as conn, conn:
            conn.execute("delete from items where id=?", (int(b["id"]),))
        return True
    if op == "list":
        with closing(db()) as conn:
            return conn.execute(
                "select id,kind,title,created from items order by id desc"
            ).fetchall()
    if op == "open":
        with closing(db()) as conn:
            return json.loads(
                conn.execute(
                    "select data from items where id=?", (int(b["id"]),)
                ).fetchone()[0]
            )
    if op == "fault":
        if state["busy"] and "k6" not in state["phase"]:
            raise ValueError("正在切换环境")
        fault(b["node"], b["action"])
        return True
    if state["busy"]:
        raise ValueError("请等待实验结束")
    if op == "clean":
        with CONTROL:
            recover()
            e.down()
            update(active=None, live=None, phase="环境已清理", error="")
        return True
    if op == "manual":
        if not state["active"]:
            raise ValueError("请先应用方案")
        path = b["path"]
        if path not in [
            "audit",
            "results",
            "vote",
            "close",
            "session",
            "menu",
            "photo",
        ]:
            raise ValueError("未知请求")
        query = urlencode(
            {
                key: value
                for key, value in b.items()
                if key in ["g", "uid", "members", "choice", "token"]
            }
        )
        image = base64.b64decode(b["image"], validate=True) if b.get("image") else None
        raw = e.get(
            entry(),
            "/" + path + "?" + query,
            path in ["vote", "close"] or bool(image),
            timeout=60,
            data=image,
        )
        if path == "photo" and not image:
            return "data:image/jpeg;base64," + base64.b64encode(raw).decode()
        return raw.decode()
    raise ValueError("操作不存在")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(e.ROOT / "web" / "dist"), **kwargs)

    def log_message(self, *args):
        pass

    def valid(self):
        return (
            self.headers.get("Host") == f"{HOST}:{PORT}"
            and self.headers.get("Origin", f"http://{HOST}:{PORT}")
            == f"http://{HOST}:{PORT}"
        )

    def output(self, value, status=200):
        raw = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if not self.valid():
            return self.send_error(403)
        if self.path in ("/api/capacity", "/api/capacity?refresh=1"):
            return self.output(capacity.measure(e.PROJECT, refresh="?" in self.path))
        if self.path == "/api/catalog":
            return self.output(e.catalog())
        if self.path == "/api/state":
            with LOCK:
                snap = state.copy()
            return self.output(snap)
        super().do_GET()

    def do_POST(self):
        if not self.valid() or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 8500000:
                raise ValueError("请求过大")
            self.output(
                action(
                    self.path.removeprefix("/api/"), json.loads(self.rfile.read(length))
                )
            )
        except HTTPError as exc:
            self.output(
                {
                    "error": f"业务请求返回 HTTP {exc.code} "
                    + {409: "本轮已关票", 429: "请求被限流"}.get(exc.code, "")
                },
                400,
            )
        except Exception as exc:
            self.output({"error": str(exc)}, 400)


if __name__ == "__main__":
    address = f"http://{HOST}:{PORT}"
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    import migration
    try:
        expansion = ThreadingHTTPServer((HOST, migration.PORT), migration.Handler)
    except OSError as exc:
        print("扩容服务端口已被占用", exc, flush=True)
    else:
        threading.Thread(target=expansion.serve_forever, daemon=True).start()
    print("架构设计实验室", address, flush=True)
    if not os.getenv("LAB_NO_BROWSER"):
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stop.set()
        while state["busy"]:
            time.sleep(0.25)
        recover()
