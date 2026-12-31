"""Одна очередь браузерных пакетов; каждый слот владеет ровно одним аккаунтом."""
from concurrent.futures import ThreadPoolExecutor
import json
from queue import Empty, Queue
from threading import Lock
import time

from scripts.browser_matrix_watchdog import atomic_json
from utils.concurrent_runs import runner_issue

SLOTS = ("VALID", "SECOND", "THIRD", "TEST", *(f"UI{i}" for i in range(5, 13)))


def slots_for(plan, env):
    assigned = [profile["account_prefix"] for profile in plan["profiles"].values()]
    slots = json.loads(env.get("SLIDER_UI_SLOTS", json.dumps(assigned)))
    if not isinstance(slots, list) or not set(assigned) <= set(slots) <= set(SLOTS):
        raise ValueError("Профили не соответствуют разрешённым слотам")
    if len(slots) > 4 and (len(assigned) != 4 or len(slots) not in (8, 12)):
        raise ValueError("Расширенная матрица требует четыре браузера и 8 или 12 слотов")
    emails = {env.get(slot + "_EMAIL", "").strip().casefold() for slot in slots}
    if "" in emails or len(emails) != len(slots) or not all(env.get(s + "_PASSWORD") for s in slots):
        raise ValueError("Каждому слоту нужен отдельный доступный аккаунт")
    return assigned + sorted(set(slots) - set(assigned))


def browser_nodes(nodes, brand):
    if brand != "firefox":
        return nodes
    return [node.replace("[chromium]", "[firefox]").replace("[chromium-", "[firefox-", 1)
            for node in nodes]


def combine(brand, nodes, parts, root):
    """Учитывать пакет только с подтверждёнными браузером, составом и завершением."""
    actual = browser_nodes(nodes, brand)
    mapping = dict(zip(actual, nodes))
    reports, collected = [], []
    ok = True
    for selection, result in parts:
        if runner_issue(result, selection):
            ok = False
            continue
        ledger = result["ledger"]
        ok &= result["returncode"] == ledger["exitstatus"] == 0
        collected.extend(selection)
        reports.extend({**r, "nodeid": mapping[r["nodeid"]]} for r in ledger["reports"])
    complete = sorted(collected) == sorted(actual)
    code = 0 if ok and complete else 1
    ledger = {"browser": parts[0][1]["ledger"]["browser"] if complete else {}, "finished": complete,
              "collected": nodes if complete else [mapping[n] for n in collected],
              "reports": reports, "exitstatus": code}
    atomic_json(root / brand / "ledger.json", ledger)
    return {"browser": brand, "returncode": code, "ledger": ledger}


def batch_queue(profiles, nodes, slots):
    queue = Queue()
    if len(profiles) == 4:
        lanes = min(len(nodes), len(slots) // 4)
        boundaries = [i * len(nodes) // lanes for i in range(lanes + 1)]
    else:
        size = max(4, (len(nodes) + len(slots) - 1) // len(slots))
        boundaries = [*range(0, len(nodes), size), len(nodes)]
    for offset, end in zip(boundaries, boundaries[1:]):
        for brand in profiles:
            queue.put((brand, offset, end))
    return queue


def preparation_failed(result, selection):
    return runner_issue(result, selection) or any(
        r["when"] != "call" and r["outcome"] == "failed" for r in result["ledger"]["reports"])


def save_batches(root, parts):
    batches = [{k: v for k, v in result.items() if k != "ledger"}
               for group in parts.values() for _, result in group]
    atomic_json(root / "batches.json", batches)


def schedule(plan, root, env, cancelled, run_child):
    slots = slots_for(plan, env)
    profiles = plan["profiles"]
    nodes = plan["nodes"]
    started = time.monotonic()
    deadline = started + plan["timeout_seconds"]
    parts = {brand: [] for brand in profiles}
    blocked = set()
    lock = Lock()
    for brand in profiles:
        (root / brand).mkdir(mode=0o700)
    queue = batch_queue(profiles, nodes, slots)

    def worker(slot):
        while not cancelled.is_set() and time.monotonic() < deadline:
            try:
                brand, offset, end = queue.get_nowait()
            except Empty:
                return
            with lock:
                if brand in blocked:
                    continue
            selection = browser_nodes(nodes[offset:end], brand)
            profile = {**profiles[brand], "account_prefix": slot}
            directory = root / brand / f"batch-{offset}"
            wait = time.monotonic() - started
            result = run_child(brand, profile, selection, directory, env,
                               max(0, deadline - time.monotonic()), cancelled)
            result.update(slot=slot, queue_wait_ms=round(wait * 1000), batch=offset,
                          finished_ms=round((time.monotonic() - started) * 1000))
            with lock:
                parts[brand].append((selection, result))
                if preparation_failed(result, selection):
                    blocked.add(brand)

    with ThreadPoolExecutor(max_workers=len(slots)) as pool:
        list(pool.map(worker, slots))
    children = [combine(b, nodes, parts[b], root) for b in profiles]
    save_batches(root, parts)
    return children
