import sys
import time

import engine as e
import lab

failed = []
for n in list(map(int, sys.argv[1:])) or [7, 3, 4, 5, 6, 9, 8, 1, 2]:
    step = e.catalog()[n - 1]
    cfg = dict(
        users=100, concurrency=4, seconds=8 if n == 9 else 4, scenario=step["scenario"]
    )
    print("BEGIN", n)
    lab.start(
        dict(kind="compare", before=step["before"], plan=step["after"], config=cfg)
    )
    while lab.state["busy"]:
        time.sleep(0.5)
    for item in lab.state["results"]:
        print(n, item["label"], item["stats"], len(item["traces"]))
    if lab.state["error"]:
        failed.append(n)
        print("FAILED", n, lab.state["error"])
    else:
        print("PASS", n)
if failed:
    raise SystemExit(f"Failed {failed}")
