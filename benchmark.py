"""
压测脚本 — 模拟 N 个用户同时发消息

用法:
    python benchmark.py --users 5          # 5 个用户并发
    python benchmark.py --users 20         # 20 个用户并发
    python benchmark.py --ramp 5..30       # 从 5 逐步增加到 30
"""
import sys
import time
import threading
import requests
from datetime import datetime

API = "http://localhost:8000"
results = []  # [(success, username, latency_ms, error?)]


def user_flow(username):
    """单个用户：登录 → 发消息 → 记录耗时"""
    t0 = time.perf_counter()
    try:
        # 登录
        r = requests.post(f"{API}/auth/login", json={"username": username}, timeout=10)
        if r.status_code != 200:
            results.append((False, username, 0, f"login {r.status_code}"))
            return
        sid = r.json()["session_id"]

        # 发消息
        r = requests.post(f"{API}/chat", json={
            "session_id": sid,
            "message": f"{username} 的压测消息"
        }, timeout=60)
        elapsed = (time.perf_counter() - t0) * 1000

        if r.status_code != 200:
            results.append((False, username, elapsed, f"chat {r.status_code}"))
            return
        if not r.json().get("reply"):
            results.append((False, username, elapsed, "empty reply"))
            return

        results.append((True, username, elapsed, None))
    except Exception as e:
        elapsed = (time.perf_counter() - t0) * 1000
        results.append((False, username, elapsed, str(e)[:60]))


def run_benchmark(num_users: int):
    """运行一次批量压测"""
    global results
    results = []

    usernames = [f"bench_user_{int(time.time())}_{i}" for i in range(num_users)]

    print(f"\n🚀 {num_users} 用户并发 — 开始  {datetime.now().strftime('%H:%M:%S')}")
    print(f"{'─' * 50}")

    threads = []
    t_start = time.perf_counter()

    for name in usernames:
        t = threading.Thread(target=user_flow, args=(name,))
        t.start()
        threads.append(t)

    for t in threads:
        t.join(timeout=120)

    total_ms = (time.perf_counter() - t_start) * 1000

    # 统计
    successes = [r for r in results if r[0]]
    failures = [r for r in results if not r[0]]
    latencies = [r[2] for r in successes]

    avg_latency = sum(latencies) / len(latencies) if latencies else 0
    max_latency = max(latencies) if latencies else 0
    p99 = sorted(latencies)[int(len(latencies) * 0.99) - 1] if len(latencies) >= 100 else (max_latency if latencies else 0)

    print(f"\n{'─' * 50}")
    print(f"📊 结果 ({num_users} 用户)")
    print(f"  ✅ 成功:     {len(successes)} / {num_users}")
    print(f"  ❌ 失败:     {len(failures)}")
    print(f"  ⏱  总耗时:   {total_ms:.0f} ms")
    print(f"  📈 吞吐:     {num_users / (total_ms / 1000):.1f} 请求/秒")
    print(f"  ⚡ 平均延迟:  {avg_latency:.0f} ms")
    print(f"  🔺 P99 延迟:  {p99:.0f} ms")

    for f in failures:
        print(f"  ❌ {f[1]}: {f[3]}")

    return len(successes), len(failures)


if __name__ == "__main__":
    # 解析参数
    args = sys.argv[1:]

    if "--ramp" in args:
        idx = args.index("--ramp")
        if idx + 1 < len(args):
            parts = args[idx + 1].split("..")
            start = int(parts[0])
            end = int(parts[-1])
            for n in range(start, end + 1):
                run_benchmark(n)
                time.sleep(1)  # 每次间隔 1s 让系统恢复
    elif "--users" in args:
        idx = args.index("--users")
        if idx + 1 < len(args):
            run_benchmark(int(args[idx + 1]))
    else:
        # 默认跑一组
        for n in [1, 3, 5, 10, 20]:
            run_benchmark(n)
            time.sleep(1)
