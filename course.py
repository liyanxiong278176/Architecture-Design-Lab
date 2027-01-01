"""Each row adds one change to the previous running architecture."""

from copy import deepcopy
from topology import OPTIONS, layout, wiring, validate

TOPICS = [
    (
        "单机与扩容",
        [
            (
                "午餐高峰，一台服务忙不过来",
                "用户同时刷新票数，单台投票服务只有半核 CPU。增加算力能缩短排队时间吗？",
                "提高单机算力",
                "把投票服务的 CPU 上限从 0.5 核调到 1.5 核。观察吞吐量和 P95，单机资源仍有上限。",
                "results",
                "rps",
                "scale",
                "api",
            ),
        ],
    ),
    (
        "负载均衡与会话",
        [
            (
                "单机扩容也有上限",
                "投票服务已经扩容，仍只有一个入口。一台机器停机，谁来接手？",
                "分流到两台投票服务",
                "保留扩容配置，引入负载均衡和第二台服务。入口改为轮询两台实例，代价是多一次转发。",
                "results",
                "rps",
                "lb api2",
                "lb api2",
            ),
            (
                "换台服务，访问次数重新计数",
                "轮询让同一用户的请求落到不同实例。手动连续查看会话，观察实例名和计数。",
                "把会话放到 Redis",
                "两台实例共用访问计数。切换实例后计数应继续增长，每次访问会多一次 Redis 调用。",
                "session",
                "p95",
                "redis shared",
                "redis api api2",
            ),
        ],
    ),
    (
        "索引与缓存",
        [
            (
                "应用分流了，数据库仍在扫描",
                "两台服务查询同一个主库。只查一个小组的票数，为什么还要扫描其他组？",
                "按小组建立索引",
                "为组号建立 B 树索引，观察查询 P95。写票时还需维护索引。",
                "results",
                "p95",
                "index",
                "db",
            ),
            (
                "有了索引，刷新仍会重复统计",
                "每次刷新都要重新统计同一组的票数。哪些请求可以省掉这次主库查询？",
                "复用 Redis 缓存票数",
                "保留共享会话。票数缓存 5 秒，投票时清除旧结果。检查命中次数和主库调用。",
                "results",
                "reads",
                "cache",
                "redis",
            ),
        ],
    ),
    (
        "读写分离与分片",
        [
            (
                "缓存未命中，读写仍争用主库",
                "不同小组同时读写，未命中的查询仍要访问主库。怎样分担这些读取？",
                "增加只读副本",
                "把未命中的查询转到流复制副本。主库继续写入，副本可能暂时落后。",
                "mixed",
                "db",
                "replica",
                "replica",
            ),
            (
                "刚投完票，读到的还是旧数字",
                "副本同步需要时间。提交者怎样立即确认自己的投票？",
                "让提交者短暂读主库",
                "在 Redis 标记最近写入者，5 秒内绕过缓存和副本。用手动投票和查票核对，主库读取可能增加。",
                "mixed",
                "reads",
                "fresh",
                "api api2 redis",
            ),
            (
                "副本分担读，写入仍集中",
                "新投票最终仍写到同一个主库。小组之间互不影响，可以分开存吗？",
                "按组分片",
                "每片一主一从。整数哈希值就是组号，分片编号 = 组号 % 分片数 + 1。写入和提交后 5 秒内的本人回读走该片主库，普通查询未命中缓存时走该片读库。扩容后归属会变吗？",
                "mixed",
                "db",
                "shard replica2",
                "shard replica2",
            ),
            (
                "只加一个分片，为什么大部分数据都要搬家？",
                "普通哈希取模的除数随分片数改变，连旧分片之间也要大量搬迁数据，增加磁盘读写、网络开销和同步压力。运行真实扩容，对比两种算法迁移的投票行数。",
                "使用一致性哈希",
                "组号与分片的虚拟节点映射到固定的哈希环上。顺时针遇到的第一个节点决定归属。新增分片只接管部分区间，其他组留在原片。每片仍有独立读库。",
                "mixed",
                "shard",
                "hash",
                "db shard",
            ),
        ],
    ),
    (
        "图片存储与分发",
        [
            (
                "菜单照片也在占用主库",
                "票数读写已经分散，下载大图仍会访问数据库。",
                "分离图片存储",
                "将菜单图片放到对象存储，查看主库调用。下载原图仍要传输全部字节。",
                "photo",
                "reads",
                "store",
                "store",
            ),
            (
                "手机只需要一张小图",
                "图片已移出主库，列表却仍要下载完整原图。",
                "生成预览图",
                "上传时缩小到 320 × 200。比较平均响应字节数，图像细节会减少。",
                "photo",
                "avgBytes",
                "thumb",
                "store api api2",
            ),
            (
                "每次刷新都回源",
                "预览图变小了，但每次仍经过投票服务去取图。",
                "在入口缓存图片",
                "复用负载均衡代理缓存图片 10 秒。检查代理命中，更新后旧图可能短暂保留。",
                "photo",
                "edgeHits",
                "edge",
                "lb",
            ),
        ],
    ),
    (
        "异步通知",
        [
            (
                "关票要等全组收到通知",
                "图片已能快速返回，关票仍逐个写收件箱。成员越多，等待越久。",
                "把通知交给队列和消费者",
                "关票后投递任务，由消费者拆分并发送。响应与送达分开，检查响应耗时和最终送达数。",
                "close",
                "p95",
                "queue worker",
                "queue worker",
            ),
        ],
    ),
    (
        "幂等与去重",
        [
            (
                "断网重发，多算了一票",
                "通知可以重试，投票也可能被重发。同一请求怎样只生效一次，同时允许主动改票？",
                "识别重发和改票",
                "结合唯一约束、请求凭据和更新写入。重复投票与通知去重，需额外保存操作记录。",
                "repeat",
                "duplicates",
                "dedup",
                "db shard worker",
            ),
        ],
    ),
    (
        "按用户限流",
        [
            (
                "重复刷新挤占正常请求",
                "去重保证票数正确，但高频用户仍占用服务。让一半请求来自同一身份，观察其他用户。",
                "按用户分配令牌",
                "复用 Redis 令牌桶，最多积攒 10 个，每秒恢复 1 个。结合 429 次数看普通用户 P95。",
                "burst",
                "normal",
                "limit",
                "redis",
            ),
        ],
    ),
    (
        "熔断与可观测性",
        [
            (
                "菜单需要独立更新",
                "评分和营业时间由餐厅提供。把本地菜单换成远程查询，会增加哪些依赖？",
                "接入餐厅服务",
                "菜单查询经投票服务访问独立餐厅服务。先观察正常请求路径，多了一次远程调用。",
                "restaurants",
                "p95",
                "menu",
                "menu",
            ),
            (
                "餐厅服务卡住了",
                "限流挡不住下游卡顿。对照时两轮都暂停餐厅服务，观察 P99 和错误率。",
                "限制等待并熔断降级",
                "调用超时缩短到 1 秒，退避重试，连续失败 5 次后熔断 30 秒。保留菜单，暂时隐藏评分。",
                "menu",
                "p99",
                "breaker",
                "menu api api2",
            ),
        ],
    ),
]


def catalog():
    p = dict(
        nodes=["load", "api", "db"],
        edges=wiring(["load", "api", "db"]),
        options=[],
        positions={},
    )
    layout(p)
    result = []
    for topic, (label, rows) in enumerate(TOPICS, 1):
        parts = []
        for i, (problem, why, title, desc, scenario, goal, adds, changed) in enumerate(
            rows, 1
        ):
            before = deepcopy(p)
            for item in adds.split():
                p["options" if item in OPTIONS else "nodes"].append(item)
            if "replica2" in adds.split():
                p["parents"] = {"replica": "db", "replica2": "shard"}
            p["edges"] = wiring(p["nodes"])
            layout(p)
            validate(p)
            parts.append(
                dict(
                    id=f"{topic}.{i}",
                    topic=topic,
                    label=label,
                    problem=problem,
                    why=why,
                    title=title,
                    desc=desc,
                    goal=goal,
                    scenario=scenario,
                    changed=changed.split(),
                    before=before,
                    after=deepcopy(p),
                )
            )
        result.append(dict(parts[-1], steps=parts))
    return result
