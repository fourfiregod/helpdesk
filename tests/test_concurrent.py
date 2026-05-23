"""
并发多用户测试

模拟 N 个用户同时登录、发消息，验证系统在并发下的正确性和稳定性。
"""
import pytest
import threading
import time
import requests

API = "http://localhost:8000"


def _user_flow(username: str, results: list, idx: int):
    """单个用户完整流程：登录 → 发消息 → 验证"""
    try:
        # 1. 登录 / 寻迹
        r = requests.post(f"{API}/auth/login", json={"username": username}, timeout=5)
        assert r.status_code == 200
        data = r.json()
        session_id = data["session_id"]
        assert data["username"] == username

        # 2. 发送消息
        r = requests.post(f"{API}/chat", json={
            "session_id": session_id,
            "message": f"我是 {username}，测试并发"
        }, timeout=30)
        assert r.status_code == 200
        reply = r.json()
        assert reply["session_id"] == session_id
        assert len(reply["reply"]) > 0  # 必须有回复

        # 3. 验证会话历史
        r = requests.get(f"{API}/sessions/{session_id}", timeout=5)
        assert r.status_code == 200
        info = r.json()
        assert len(info["messages"]) >= 2  # user + assistant

        results[idx] = (True, username, session_id)
    except Exception as e:
        results[idx] = (False, username, str(e))


@pytest.mark.concurrent
def test_5_users_concurrent():
    """5 个用户同时并发对话"""
    threads = []
    results = [None] * 5
    usernames = [f"concurrent_test_user_{i}" for i in range(5)]

    for i, name in enumerate(usernames):
        t = threading.Thread(target=_user_flow, args=(name, results, i))
        t.start()
        threads.append(t)

    # 等待全部完成
    for t in threads:
        t.join(timeout=60)

    # 统计结果
    successes = sum(1 for r in results if r and r[0])
    failures = [r for r in results if r and not r[0]]

    print(f"\n并发测试完成: {successes}/{len(results)} 成功")
    for f in failures:
        print(f"  ❌ {f[1]}: {f[2]}")

    assert successes == len(results), f"{len(failures)} 个用户失败: {failures}"


@pytest.mark.concurrent
def test_10_rounds_single_user():
    """单用户连续 10 轮对话，验证上下文连贯性"""
    username = "concurrent_stress_user"

    # 登录
    r = requests.post(f"{API}/auth/login", json={"username": username}, timeout=5)
    sid = r.json()["session_id"]

    last_reply = ""
    for i in range(10):
        r = requests.post(f"{API}/chat", json={
            "session_id": sid,
            "message": f"第 {i+1} 轮测试消息"
        }, timeout=30)
        assert r.status_code == 200
        reply = r.json()["reply"]
        assert len(reply) > 0
        last_reply = reply

    # 验证消息数
    r = requests.get(f"{API}/sessions/{sid}", timeout=5)
    msgs = r.json()["messages"]
    # 10 轮 = 10 user + 10 assistant = 20 条消息（加减 welcome/系统消息）
    assert len(msgs) >= 18
    print(f"\n单用户 10 轮测试完成，共 {len(msgs)} 条消息")


if __name__ == "__main__":
    print("=== 5 用户并发测试 ===")
    test_5_users_concurrent()
    print("\n=== 单用户 10 轮压力测试 ===")
    test_10_rounds_single_user()
