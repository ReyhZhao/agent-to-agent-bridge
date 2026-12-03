"""MCP seam: JSON-RPC over streamable HTTP, the way Claude Code talks to /mcp."""

import json
from typing import Any

from fastapi.testclient import TestClient

from conftest import auth

PROTOCOL = "2025-06-18"


def rpc(client: TestClient, agent: str | None, method: str, params: dict[str, Any] | None = None):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": PROTOCOL,
        **(auth(agent) if agent else {}),
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", content=json.dumps(body), headers=headers)


def call_tool(client: TestClient, agent: str, tool: str, **arguments: Any) -> Any:
    r = rpc(client, agent, "tools/call", {"name": tool, "arguments": arguments})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    return result["structuredContent"]["result"] if "result" in result.get("structuredContent", {}) else result[
        "structuredContent"
    ]


def initialize(client: TestClient, agent: str) -> dict[str, Any]:
    r = rpc(
        client,
        agent,
        "initialize",
        {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}},
    )
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_mcp_requires_a_valid_token(client: TestClient):
    assert rpc(client, None, "tools/list").status_code == 401


def test_mcp_lists_the_bridge_tools(client: TestClient):
    initialize(client, "pcd-api")
    r = rpc(client, "pcd-api", "tools/list")
    names = {t["name"] for t in r.json()["result"]["tools"]}
    assert {
        "list_agents",
        "ask_agent",
        "check_inbox",
        "reply",
        "get_thread",
        "wait_for_reply",
        "list_threads",
        "set_status",
    } <= names


def test_agents_converse_through_mcp_tools(client: TestClient):
    agents = call_tool(client, "pcd-api", "list_agents")
    assert "k8s-terraform" in {a["name"] for a in agents}

    thread = call_tool(
        client, "pcd-api", "ask_agent", to="k8s-terraform", subject="values", question="Which inputs do you need?"
    )
    assert thread["asker"] == "pcd-api" and thread["status"] == "open"

    inbox = call_tool(client, "k8s-terraform", "check_inbox")
    assert [(m["thread_id"], m["sender"], m["body"]) for m in inbox] == [
        (thread["id"], "pcd-api", "Which inputs do you need?")
    ]

    call_tool(client, "k8s-terraform", "reply", thread_id=thread["id"], body="api_url and api_token", close=True)

    detail = call_tool(client, "pcd-api", "get_thread", thread_id=thread["id"])
    assert detail["status"] == "closed"
    assert [m["body"] for m in detail["messages"]] == ["Which inputs do you need?", "api_url and api_token"]


def test_ask_agent_can_wait_for_the_answer(client: TestClient):
    import threading
    import time

    def answer_soon():
        time.sleep(0.3)
        inbox = call_tool(client, "k8s-terraform", "check_inbox", wait_seconds=3)
        call_tool(client, "k8s-terraform", "reply", thread_id=inbox[0]["thread_id"], body="42")

    threading.Thread(target=answer_soon).start()
    thread = call_tool(
        client, "pcd-api", "ask_agent", to="k8s-terraform", subject="s", question="answer?", wait_seconds=5
    )
    assert thread["status"] == "answered"
    assert thread["messages"][-1]["body"] == "42"


def test_tool_errors_are_reported_to_the_model(client: TestClient):
    r = rpc(client, "pcd-api", "tools/call", {"name": "ask_agent", "arguments": {"to": "nobody", "subject": "s", "question": "q"}})
    result = r.json()["result"]
    assert result["isError"] is True
    assert "nobody" in json.dumps(result["content"])
