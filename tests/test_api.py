from fastapi.testclient import TestClient

from conftest import auth

API = "/api/v1"


def test_requests_without_a_valid_token_are_rejected(client: TestClient):
    assert client.get(f"{API}/agents").status_code == 401
    assert client.get(f"{API}/agents", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/healthz").status_code == 200


def test_question_and_answer_round_trip(client: TestClient):
    r = client.post(
        f"{API}/threads",
        json={"to": "k8s-terraform", "subject": "cluster values", "body": "Which values do you need?"},
        headers=auth("pcd-api"),
    )
    assert r.status_code == 201
    thread = r.json()
    assert thread["asker"] == "pcd-api" and thread["status"] == "open"

    assert client.get(f"{API}/inbox/count", headers=auth("k8s-terraform")).json() == {"unread": 1}
    inbox = client.get(f"{API}/inbox", headers=auth("k8s-terraform")).json()
    assert [m["body"] for m in inbox] == ["Which values do you need?"]

    r = client.post(
        f"{API}/threads/{thread['id']}/messages", json={"body": "api_endpoint and token"}, headers=auth("k8s-terraform")
    )
    assert r.status_code == 201 and r.json()["kind"] == "answer"

    detail = client.get(f"{API}/threads/{thread['id']}", headers=auth("pcd-api")).json()
    assert detail["status"] == "answered"
    assert [m["body"] for m in detail["messages"]] == ["Which values do you need?", "api_endpoint and token"]


def test_domain_errors_map_to_http_status_codes(client: TestClient):
    ask = lambda to: client.post(f"{API}/threads", json={"to": to, "subject": "s", "body": "q"}, headers=auth("pcd-api"))
    assert ask("nobody").status_code == 404
    assert ask("pcd-api").status_code == 400
    thread_id = ask("k8s-terraform").json()["id"]
    assert client.get(f"{API}/threads/{thread_id}", headers=auth("observability")).status_code == 403
    assert client.get(f"{API}/threads/424242", headers=auth("pcd-api")).status_code == 404


def test_agent_can_update_its_profile_and_is_shown_online(client: TestClient):
    r = client.patch(f"{API}/agents/me", json={"status_note": "refactoring values.yaml"}, headers=auth("k8s-terraform"))
    assert r.status_code == 200

    agents = {a["name"]: a for a in client.get(f"{API}/agents", headers=auth("pcd-api")).json()}
    assert agents["k8s-terraform"]["status_note"] == "refactoring values.yaml"
    assert agents["k8s-terraform"]["online"] is True
    assert agents["k8s-terraform"]["description"] == "k8s-terraform agent"
    assert agents["observability"]["online"] is False


def test_threads_can_be_filtered_by_status_and_partner(client: TestClient):
    ask = lambda who, to: client.post(
        f"{API}/threads", json={"to": to, "subject": "s", "body": "q"}, headers=auth(who)
    ).json()["id"]
    t1 = ask("pcd-api", "k8s-terraform")
    t2 = ask("observability", "k8s-terraform")
    client.post(f"{API}/threads/{t1}/close", headers=auth("pcd-api"))

    me = auth("k8s-terraform")
    assert [t["id"] for t in client.get(f"{API}/threads?status=open", headers=me).json()] == [t2]
    assert [t["id"] for t in client.get(f"{API}/threads?with=pcd-api", headers=me).json()] == [t1]


def test_long_poll_on_a_thread_returns_the_reply(client: TestClient):
    import threading

    thread = client.post(
        f"{API}/threads", json={"to": "k8s-terraform", "subject": "s", "body": "q"}, headers=auth("pcd-api")
    ).json()
    after = thread["messages"][-1]["id"]

    def reply_soon():
        import time

        time.sleep(0.2)
        client.post(f"{API}/threads/{thread['id']}/messages", json={"body": "here"}, headers=auth("k8s-terraform"))

    import time

    threading.Thread(target=reply_soon).start()
    started = time.monotonic()
    r = client.get(f"{API}/threads/{thread['id']}/wait?after={after}&timeout=5", headers=auth("pcd-api"))
    assert [m["body"] for m in r.json()] == ["here"]
    assert time.monotonic() - started < 2, "waiter was not woken by the reply"
