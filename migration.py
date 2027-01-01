"""Offline expansion lab. Its Compose project owns only disposable lesson data."""

import json
import os
import subprocess
import threading
import time
import uuid
from collections import defaultdict, Counter
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

import capacity
import engine
import topology

PROJECT = "lunchmigration"
DIR = engine.DATA / "migration"
DIR.mkdir(exist_ok=True)
FILE = DIR / "compose.json"
LOCK = threading.Lock()
STATE = dict(busy=False, phase="等待实验", runs=[], error="")
HOST = "127.0.0.1"
PORT = 18766
ORIGIN = "http://127.0.0.1:18765"


def validate(c):
    for key, low, high in [
        ("groups", 10, 1000),
        ("votes", 1, 500),
        ("size", 2, 4),
        ("copies", 1, 256),
        ("batch", 100, 5000),
    ]:
        if type(c.get(key)) is not int or not low <= c[key] <= high:
            raise ValueError(f"{key} 须为 {low} 至 {high} 的整数")
    if c.get("mode") not in ("mod", "hash", "both"):
        raise ValueError("请选择分片算法")
    return {k: c[k] for k in ("groups", "votes", "size", "copies", "batch", "mode")}


def routes(size, copies, groups):
    java = Path("D:/jdk21/jdk-21.0.10/bin/java.exe")
    if not java.exists():
        java = Path(os.getenv("JAVA_HOME", "")) / "bin/java.exe"
    return json.loads(
        subprocess.check_output(
            [
                str(java) if java.exists() else "java",
                "-cp",
                str(engine.ROOT / "service/target/classes"),
                "lab.ShardRouter",
                str(size),
                str(copies),
                str(groups),
            ],
            timeout=15,
        )
    )


def compose(*args):
    result = subprocess.run(
        [*engine.COMPOSE, "-p", PROJECT, "-f", str(FILE), *args],
        cwd=DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=210,
        encoding="utf8",
        errors="replace",
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-900:])
    return result.stdout.strip()


def down():
    if FILE.exists():
        compose("down", "-v", "--remove-orphans")


def services(size, copies):
    dbs = ["db", "shard", "db3", "db4", "db5"][:size]
    readers = ["replica", *["replica" + str(i) for i in range(2, size + 1)]]
    plan = dict(
        nodes=["api", *dbs, *readers], parents=dict(zip(readers, dbs)), options=[]
    )
    plan["edges"] = topology.wiring(plan["nodes"])
    services = {}

    def add(name, image, **kwargs):
        services[name] = dict(image=image, ports=["127.0.0.1::5432"], **kwargs)

    def check(cmd):
        return dict(test=["CMD-SHELL", cmd], interval="1s", timeout="3s", retries=65)

    engine.postgres_services(plan, add, check, DIR)
    services["api"] = dict(
        image="eclipse-temurin:21-jre-alpine",
        ports=["127.0.0.1::8080"],
        mem_limit="460m",
        volumes=["../../service/target/lab.jar:/opt/lab.jar:ro"],
        command=[
            "java",
            "-Xmx220m",
            "-XX:ActiveProcessorCount=2",
            "-jar",
            "/opt/lab.jar",
        ],
        environment=dict(
            ROUTES=json.dumps(topology.routes(plan, "api")),
            FEATURES="migrated,hash" if copies else "migrated",
            VIRTUAL_NODES=str(copies),
        ),
    )
    FILE.write_text(json.dumps(dict(services=services)), encoding="utf8")
    return dbs, readers


def port(host, internal):
    return int(compose("port", host, str(internal)).rsplit(":", 1)[1])


def connect(stack, host):
    import psycopg

    return stack.enter_context(
        psycopg.connect(
            host=HOST,
            port=port(host, 5432),
            dbname="lunch",
            user="lab",
            password="local-lab",
            autocommit=True,
            connect_timeout=6,
            options="-c statement_timeout=30000",
        )
    )


def seed(db, groups, votes):
    with db.transaction():
        db.execute(
            "create table rounds(g int primary key, closed boolean default false)"
        )
        db.execute("create table votes(g int,uid int,choice int,primary key(g,uid))")
        db.execute(
            "create table inbox(g int, uid int, delivered timestamptz default now())"
        )
        db.execute("insert into rounds(g) select unnest(%s::int[])", (groups,))
        db.execute(
            """insert into votes select g,-u,u%%3+1 from rounds
                    cross join generate_series(1,%s::int) u""",
            (votes,),
        )


def verify(db, expected, votes):
    # PK + valid uid range + exact per-group cardinality implies every original uid exists.
    actual = db.execute(
        """select g,count(*),bool_and(uid between %s and -1
                and choice is not distinct from ((-uid)%%3+1))
                from votes group by g order by g""",
        (-votes,),
    ).fetchall()
    rounds = db.execute("select g,closed from rounds order by g").fetchall()
    if actual != [(g, votes, True) for g in expected] or rounds != [
        (g, False) for g in expected
    ]:
        raise ValueError("小组、票数、用户、选项或归属校验失败")
    return sum(row[1] for row in actual)


def transfer(source, target, groups, batch, on_commit):
    # No writers in this project until the cutover. Commit and verify the destination
    # before deleting an identical source batch. On failure never enable the new route.
    with target.transaction():
        target.execute("insert into rounds(g) select unnest(%s::int[])", (groups,))
    while True:
        with source.transaction():
            rows = source.execute(
                """select g,uid,choice from votes where g=any(%s::int[])
                              order by g,uid limit %s for update""",
                (groups, batch),
            ).fetchall()
            if not rows:
                break
            gs, users, choices = map(list, zip(*rows))
            with target.transaction():
                inserted = target.execute(
                    """insert into votes select * from
                    unnest(%s::int[],%s::int[],%s::int[]) returning g,uid,choice""",
                    (gs, users, choices),
                ).fetchall()
                if sorted(inserted) != rows:
                    raise ValueError("目标批次校验失败")
            removed = source.execute(
                """delete from votes v using unnest(%s::int[],%s::int[]) k(g,uid)
                    where v.g=k.g and v.uid=k.uid returning v.g,v.uid,v.choice""",
                (gs, users),
            ).fetchall()
            if sorted(removed) != rows:
                raise ValueError("源库批次校验失败")
        on_commit(list(Counter(gs).items()))
    if source.execute(
        "delete from rounds where g=any(%s::int[])", (groups,)
    ).rowcount != len(groups):
        raise ValueError("小组元数据迁移失败")


def phase(name):
    with LOCK:
        STATE["phase"] = name


def check_api(dbs, owners, votes):
    compose("up", "-d", "--no-deps", "api")
    base = f"http://{HOST}:{port('api', 8080)}"
    for attempt in range(45):
        try:
            with urlopen(base + "/ready", timeout=2):
                break
        except OSError:
            if attempt % 5 == 4 and not compose("ps", "-q", "api"):
                raise RuntimeError("投票服务启动失败，请查看 lunchmigration 的 api 日志")
            time.sleep(1)
    else:
        raise RuntimeError("扩容后的投票服务未就绪")
    for g, owner in enumerate(owners, 1):
        with urlopen(f"{base}/audit?g={g}&uid=1", timeout=10) as res:
            result = json.load(res)
        if (
            result["primary"] != dbs[owner - 1]
            or result["votes"] != votes
            or result["duplicates"]
        ):
            raise ValueError(f"小组 {g} 的实际服务路由或票数不符")


def trial(c, mode):
    size, votes = c["size"], c["votes"]
    copies = c["copies"] if mode == "hash" else 0
    run = dict(
        mode=mode,
        groups=[],
        batches=[],
        total=0,
        moved=0,
        ready=0,
        checks=[],
        complete=False,
    )
    with LOCK:
        STATE["runs"].append(run)
    phase("准备独立数据库")
    down()
    old = routes(size, copies, c["groups"])
    new = routes(size + 1, copies, c["groups"])
    dbs, readers = services(size + 1, copies)
    compose("up", "-d", "--wait", *dbs[:-1], *readers[:-1])
    with ExitStack() as stack:
        writers = [connect(stack, n) for n in dbs[:-1]]
        phase("写入并核对初始数据")
        for i, db in enumerate(writers, 1):
            ids = [g for g, n in enumerate(old, 1) if n == i]
            seed(db, ids, votes)
            count = verify(db, ids, votes)
            rows = db.execute(
                "select g,count(*) from votes group by g order by g"
            ).fetchall()
            with LOCK:
                run["groups"].extend([g, i, new[g - 1], n] for g, n in rows)
                run["total"] += count
                run["ready"] = i
        phase("新增主库和只读副本")
        compose("up", "-d", "--wait", dbs[-1], readers[-1])
        writers.append(connect(stack, dbs[-1]))
        seed(writers[-1], [], votes)
        flows = defaultdict(list)
        for g, a, b, n in run["groups"]:
            if a != b:
                flows[a, b].append(g)
        with LOCK:
            run["ready"] = size + 1
            run["planned"] = sum(n for g, a, b, n in run["groups"] if a != b)
        phase("分批迁移投票")
        start = time.monotonic()
        for (a, b), ids in flows.items():

            def committed(parts):
                count = sum(n for _, n in parts)
                with LOCK:
                    run["moved"] += count
                    run["batches"].append(
                        dict(
                            src=a,
                            dst=b,
                            parts=parts,
                            count=count,
                            ms=round((time.monotonic() - start) * 1000, 2),
                        )
                    )

            transfer(writers[a - 1], writers[b - 1], ids, c["batch"], committed)
        elapsed = round((time.monotonic() - start) * 1000, 2)
        if run["moved"] != run["planned"]:
            raise ValueError("实际迁移行数不符")
        phase("核对主库与只读副本")
        for i, db in enumerate(writers, 1):
            ids = [g for g, n in enumerate(new, 1) if n == i]
            total = verify(db, ids, votes)
            lsn = db.execute("select pg_current_wal_flush_lsn()::text").fetchone()[0]
            replica = connect(stack, readers[i - 1])
            for _ in range(120):
                if replica.execute(
                    "select pg_is_in_recovery() and pg_last_wal_replay_lsn()>=%s::pg_lsn",
                    (lsn,),
                ).fetchone()[0]:
                    break
                time.sleep(0.25)
            else:
                raise RuntimeError(f"分片 {i} 的副本未同步")
            copied = verify(replica, ids, votes)
            with LOCK:
                run["checks"].append(dict(primary=total, replica=copied))
        phase("切换投票服务并逐组验证路由")
        check_api(dbs, new, votes)
        with LOCK:
            run.update(complete=True, ms=elapsed)


def execute(config):
    try:
        if not config:
            down()
            with LOCK:
                STATE.clear()
                STATE.update(busy=True, runs=[], error="", phase="已重置")
            return
        import psycopg  # noqa: F401

        capacity.guard(
            ["db", "replica"] * (config["size"] + 1) + ["api"],
            capacity.measure(PROJECT, True),
        )
        for mode in ["mod", "hash"] if config["mode"] == "both" else [config["mode"]]:
            trial(config, mode)
        phase("实验完成")
        with LOCK:
            data = dict(STATE, busy=False)
            tmp = DIR / "latest.tmp"
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
            tmp.replace(DIR / (STATE["id"] + ".json"))
    except Exception as exc:
        with LOCK:
            STATE.update(error=str(exc), phase="实验中断")
    finally:
        with LOCK:
            STATE["busy"] = False


def action(op, body):
    with LOCK:
        if op == "state":
            return json.dumps(STATE)
        if op == "history":
            return json.dumps(
                [p.stem for p in sorted(DIR.glob("run-*.json"), reverse=True)]
            )
        if op == "open":
            for p in DIR.glob("run-*.json"):
                if p.stem == body.get("id"):
                    return p.read_text("utf8")
            raise ValueError("记录不存在")
        if op not in ("run", "reset") or STATE["busy"]:
            raise ValueError("请等待当前实验结束")
        config = validate(body) if op == "run" else None
        STATE.clear()
        STATE.update(
            id=time.strftime("run-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6],
            config=config,
            runs=[],
            busy=True,
            phase="检查资源" if config else "重置中",
            error="",
        )
        threading.Thread(target=execute, args=(config,), daemon=False).start()
        return json.dumps(STATE)


class Handler(BaseHTTPRequestHandler):
    def valid(self):
        return (
            self.headers.get("Host") == f"{HOST}:{PORT}"
            and self.headers.get("Origin") == ORIGIN
        )

    def reply(self, status, data):
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data.encode())

    def do_OPTIONS(self):
        if not self.valid():
            return self.send_error(403)
        self.reply(200, "{}")

    def do_POST(self):
        if not self.valid() or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 2048:
                raise ValueError("参数错误")
            self.reply(
                200, action(self.path.removeprefix("/"), json.loads(self.rfile.read(n)))
            )
        except Exception as exc:
            self.reply(400, json.dumps(dict(error=str(exc))))

    def log_message(self, *args):
        pass


def serve():
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    serve()

