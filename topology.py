"""Graph rules shared by the editor and the real deployment."""

import re
from copy import deepcopy

TYPES = dict(
    load="压测用户",
    lb="负载均衡",
    api="投票服务",
    db="主数据库",
    replica="只读副本",
    redis="Redis",
    store="对象存储",
    queue="消息队列",
    worker="通知消费者",
    menu="餐厅服务",
)
USES = ("cache", "shared", "limit", "fresh")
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


# Old saved plans use shard for the second primary.
def kind(node):
    if node == "shard":
        return "db"
    match = re.fullmatch(r"([a-z]+)([2-9]|[1-9][0-9]+)?", node)
    if not match or match[1] not in TYPES or node == "db2" or len(node) > 63:
        raise ValueError("未知组件实例")
    return match[1]


def number(node):
    return 2 if node == "shard" else int(node[len(kind(node)) :] or 1)


def title(node):
    return f"{TYPES[kind(node)]} {number(node)}"


def instances(p, t):
    return sorted((n for n in p["nodes"] if kind(n) == t), key=number)


def linked(p, src, t):
    return [x for x in instances(p, t) if src + "-" + x in p["edges"]]


def available(p):
    return {
        "load": ["lb"] if instances(p, "lb") else ["api"],
        "lb": ["api"],
        "api": ["db", "redis", "replica", "store", "queue", "menu"],
        "worker": ["db"],
        "queue": ["worker"],
    }


def wiring(names):
    p = {"nodes": names}
    allowed = available(p)
    return sorted(
        f"{a}-{b}"
        for a in names
        for b in names
        if kind(b) in allowed.get(kind(a), [])
        and (kind(a) != "worker" or b == instances(p, "db")[0])
    )


def parent(p, node):
    return p.get("parents", {}).get(node) or next(iter(instances(p, "db")), None)


def pools(p, api, use):
    return [n for n in linked(p, api, "redis") if use in p.get("uses", {}).get(n, USES)]


def missing(p):
    disabled = {}
    apps = instances(p, "api")
    dbs = instances(p, "db")
    for option, required in dict(
        scale="api",
        index="db",
        shared="api redis",
        cache="api redis",
        limit="api redis",
        fresh="api redis replica db",
        hash="api db",
        thumb="api",
        edge="lb",
        dedup="api db",
        breaker="api menu",
    ).items():
        absent = [TYPES[t] for t in required.split() if not instances(p, t)]
        if absent:
            disabled[option] = "请添加" + "、".join(absent)
            continue
        if option == "hash" and len(dbs) < 2:
            disabled[option] = "请再添加一个主数据库"
            continue
        for a in apps:
            if option in USES and not pools(p, a, option):
                disabled[option] = f"请连接{title(a)}与支持此用途的 Redis"
            if (
                option in ("index", "hash", "dedup", "cache", "fresh")
                and linked(p, a, "db") != dbs
            ):
                disabled[option] = f"请将{title(a)}连接到全部主库"
            if option == "breaker" and not linked(p, a, "menu"):
                disabled[option] = f"请连接{title(a)}与餐厅服务"
            if option == "fresh" and not linked(p, a, "replica"):
                disabled[option] = f"请连接{title(a)}与只读副本"
        if option == "edge" and not all(
            linked(p, x, "api") for x in instances(p, "lb")
        ):
            disabled[option] = "请连接负载均衡与投票服务"
    return disabled


def check_shape(p):
    for key in ("nodes", "edges", "options"):
        a = p[key]
        if (
            not isinstance(a, list)
            or any(not isinstance(n, str) for n in a)
            or len(set(a)) != len(a)
        ):
            raise ValueError("节点、连接和优化不能重复")
    for n in p["nodes"]:
        kind(n)
    if set(p["options"]) - set(OPTIONS):
        raise ValueError("未知优化")
    for n, uses in p.get("uses", {}).items():
        if (
            n not in instances(p, "redis")
            or not isinstance(uses, list)
            or set(uses) - set(USES)
        ):
            raise ValueError("Redis 用途无效")
    for n, db in p.get("parents", {}).items():
        if n not in instances(p, "replica") or db not in instances(p, "db"):
            raise ValueError("请选择副本对应的主库")
    for n, groups in p.get("groups", {}).items():
        if (
            n not in instances(p, "db")
            or not isinstance(groups, list)
            or any(type(g) is not int or not 1 <= g <= 1000 for g in groups)
        ):
            raise ValueError("分片组号须为 1 到 1000 的整数")
    for node, weight in p.get("weights", {}).items():
        if (
            node not in instances(p, "api")
            or type(weight) is not int
            or not 1 <= weight <= 100
        ):
            raise ValueError("投票服务权重应为 1 到 100 的整数")
    for edge in p["edges"]:
        pair = edge.split("-")
        if len(pair) != 2 or any(n not in p["nodes"] for n in pair):
            raise ValueError("路径包含未知实例")


def validate(p):
    check_shape(p)
    names = p["nodes"]
    edges = set(p["edges"])
    dbs = instances(p, "db")
    apps = instances(p, "api")
    if not apps or not dbs or not instances(p, "load"):
        raise ValueError("至少需要压测用户、投票服务和主数据库")
    if len(apps) > 1 and not instances(p, "lb"):
        raise ValueError("多台投票服务需要负载均衡")
    allowed = available(p)
    for edge in edges:
        a, b = edge.split("-")
        if kind(b) not in allowed.get(kind(a), []):
            raise ValueError(f"不支持的路径 {title(a)} → {title(b)}")
    for n in names:
        if kind(n) != "load" and not any(e.endswith("-" + n) for e in edges):
            raise ValueError(f"请连接上游与{title(n)}")
        if kind(n) in ("load", "lb", "queue") and not any(
            e.startswith(n + "-") for e in edges
        ):
            raise ValueError(f"请为{title(n)}连接下游")
        if kind(n) == "worker" and linked(p, n, "db") != [dbs[0]]:
            raise ValueError(f"请将{title(n)}连接到收件箱所在的{title(dbs[0])}")
    for a in apps:
        if linked(p, a, "db") != dbs:
            raise ValueError(f"请将{title(a)}连接到全部主库，保证分片一致")
    groups = [g for ids in p.get("groups", {}).values() for g in ids]
    if len(groups) != len(set(groups)):
        raise ValueError("同一小组只能指定一个主库")
    disabled = missing(p)
    for opt in p["options"]:
        if opt in disabled:
            raise ValueError(disabled[opt])
    return set(names + p["options"])


def runtime_key(p):
    return (
        tuple(tuple(sorted(p[k])) for k in ("nodes", "edges", "options")),
        *(p.get(k, {}) for k in ("uses", "parents", "groups", "weights")),
    )


def routes(p, node):
    t = kind(node)

    def targets(k):
        return linked(p, node, k)

    dbs = instances(p, "db")
    queues = (
        targets("queue")
        if t == "api"
        else [q for q in instances(p, "queue") if node in linked(p, q, "worker")]
    )
    return dict(
        primaries=dbs if t == "api" else dbs[:1],
        replicas={r: parent(p, r) for r in targets("replica")},
        redis={k: pools(p, node, k) for k in USES if k in p["options"]},
        stores=targets("store"),
        menus=targets("menu"),
        queues=queues,
        groups=p.get("groups", {}) if t == "api" else {},
    )


# Two application rows wrap the shared resources. Leave vertical routing
# channels between the database columns and a straight queue -> worker -> db.
SLOTS = dict(
    load=(0, 0),
    lb=(204, 0),
    api=(610, -275),
    api2=(610, 275),
    db=(1084, -160),
    shard=(828, 134),
    replica=(828, -134),
    replica2=(1340, 0),
    redis=(610, 0),
    store=(393, 158),
    menu=(393, -158),
    queue=(1084, 160),
    worker=(1084, 0),
)


def layout(p):
    positions = p.setdefault("positions", {})
    for n in p["nodes"]:
        if n in positions:
            continue
        role = kind(n)
        x, y = SLOTS.get(n, SLOTS[role])
        step = -168 if role in ("api", "menu", "db", "replica") else 168
        while any(
            abs(z["x"] - x) < 180 and abs(z["y"] - y) < 152
            for z in positions.values()
        ):
            y += step
        positions[n] = {"x": x, "y": y}


def edit(original, action="", node="", value=None):
    p = deepcopy(original)
    check_shape(p)
    layout(p)
    nodes = p["nodes"]
    edges = set(p["edges"])
    if action == "layout":
        p["positions"] = {}
    elif action == "add":
        if node not in TYPES:
            raise ValueError("未知组件")
        t = node
        i = max((number(n) for n in instances(p, t)), default=0) + 1
        node = t if i == 1 else "shard" if t == "db" and i == 2 else t + str(i)
        nodes.append(node)
        if not p.get("advanced"):
            if t == "lb" and i == 1:
                edges = {e for e in edges if kind(e.split("-")[0]) != "load"}
            edges.update(e for e in wiring(nodes) if node in e.split("-"))
    elif action == "remove":
        if node in nodes:
            nodes.remove(node)
            edges = {e for e in edges if node not in e.split("-")}
            for key in ("positions", "uses", "parents", "groups", "weights"):
                p.get(key, {}).pop(node, None)
            p["parents"] = {n: v for n, v in p.get("parents", {}).items() if v != node}
        else:
            edges.discard(node)
    elif action == "connect":
        if (
            node not in nodes
            or value not in nodes
            or kind(value) not in available(p).get(kind(node), [])
        ):
            raise ValueError("这两个组件不支持该调用方向")
        edges.add(node + "-" + value)
    elif action == "advanced":
        p["advanced"] = bool(value)
    elif action == "rewire":
        edges = set(wiring(nodes))
    elif action in ("uses", "parents", "weights", "groups"):
        if value is None:
            p.get(action, {}).pop(node, None)
        else:
            p.setdefault(action, {})[node] = value
    elif action == "option":
        if node in p["options"]:
            p["options"].remove(node)
        elif node in missing(p):
            raise ValueError(missing(p)[node])
        else:
            p["options"].append(node)
    p["edges"] = sorted(edges)
    layout(p)
    check_shape(p)
    disabled = missing(p)
    # Adding an unconnected node in advanced mode is a work in progress.
    # Only destructive edits invalidate an existing selection automatically.
    removed = (
        [x for x in p["options"] if x in disabled]
        if action in ("remove", "uses", "rewire")
        else []
    )
    p["options"] = sorted(set(p["options"]) - set(removed))
    try:
        validate(p)
        issue = ""
    except ValueError as e:
        issue = str(e)
    return dict(plan=p, selected=node, disabled=disabled, removed=removed, issue=issue)
