import asyncio

import pytest

from bridge.service import BridgeService, Forbidden, Invalid, NotFound


async def test_question_creates_open_thread_and_lands_in_target_inbox(service: BridgeService):
    thread = service.ask("pcd-api", to="k8s-terraform", subject="cluster values", body="Which values do you need?")

    assert thread.status == "open"
    assert thread.asker == "pcd-api"
    assert thread.target == "k8s-terraform"
    assert [m.body for m in thread.messages] == ["Which values do you need?"]
    assert thread.messages[0].kind == "question"

    inbox = await service.inbox("k8s-terraform")
    assert [(m.thread_id, m.sender, m.body) for m in inbox] == [
        (thread.id, "pcd-api", "Which values do you need?")
    ]
    assert await service.inbox("pcd-api") == []


async def test_thread_status_follows_the_conversation(service: BridgeService):
    thread = service.ask("pcd-api", to="k8s-terraform", subject="s", body="q1")

    answer = service.post_message("k8s-terraform", thread.id, body="a1")
    assert answer.kind == "answer"
    assert answer.recipient == "pcd-api"
    assert service.get_thread("pcd-api", thread.id).status == "answered"

    followup = service.post_message("pcd-api", thread.id, body="q2")
    assert followup.kind == "question"
    assert service.get_thread("pcd-api", thread.id).status == "open"

    closed = service.close_thread("k8s-terraform", thread.id, body="Agreed, closing.")
    assert closed.status == "closed"
    assert closed.messages[-1].body == "Agreed, closing."

    service.post_message("pcd-api", thread.id, body="Reopening: one more thing")
    assert service.get_thread("pcd-api", thread.id).status == "open"


def test_asking_an_unknown_agent_or_yourself_is_rejected(service: BridgeService):
    with pytest.raises(NotFound):
        service.ask("pcd-api", to="nobody", subject="s", body="q")
    with pytest.raises(Invalid):
        service.ask("pcd-api", to="pcd-api", subject="s", body="q")


def test_only_participants_can_read_or_post_in_a_thread(service: BridgeService):
    thread = service.ask("pcd-api", to="k8s-terraform", subject="s", body="q")

    with pytest.raises(Forbidden):
        service.get_thread("observability", thread.id)
    with pytest.raises(Forbidden):
        service.post_message("observability", thread.id, body="me too")
    with pytest.raises(Forbidden):
        service.close_thread("observability", thread.id)
    with pytest.raises(NotFound):
        service.get_thread("pcd-api", 9999)


async def test_waiting_inbox_wakes_up_when_a_question_arrives(service: BridgeService):
    waiter = asyncio.create_task(service.inbox("k8s-terraform", wait=5))
    await asyncio.sleep(0.05)
    assert not waiter.done()

    service.ask("pcd-api", to="k8s-terraform", subject="s", body="ping")

    messages = await asyncio.wait_for(waiter, 1)
    assert [m.body for m in messages] == ["ping"]


async def test_waiting_for_a_reply_returns_only_newer_messages(service: BridgeService):
    thread = service.ask("pcd-api", to="k8s-terraform", subject="s", body="q")
    last_id = thread.messages[-1].id

    waiter = asyncio.create_task(service.wait_thread("pcd-api", thread.id, after=last_id, timeout=5))
    await asyncio.sleep(0.05)
    service.post_message("k8s-terraform", thread.id, body="pong")

    messages = await asyncio.wait_for(waiter, 1)
    assert [m.body for m in messages] == ["pong"]


async def test_wait_times_out_with_no_messages(service: BridgeService):
    service.max_wait_seconds = 0.1
    assert await service.inbox("k8s-terraform", wait=60) == []


def test_agents_show_profile_and_online_status(service: BridgeService):
    service.touch("pcd-api")
    service.update_agent("pcd-api", status_note="working on /clusters endpoint")

    agents = {a.name: a for a in service.list_agents()}

    assert set(agents) == {"pcd-api", "k8s-terraform", "observability"}
    assert agents["pcd-api"].online is True
    assert agents["pcd-api"].status_note == "working on /clusters endpoint"
    assert agents["pcd-api"].description == "Private Cloud Director API"
    assert agents["k8s-terraform"].online is False


def test_registering_again_keeps_a_self_edited_description(service: BridgeService):
    service.update_agent("pcd-api", description="PCD API v2 owner")
    service.register_agent("pcd-api", "Private Cloud Director API")
    assert service.get_agent("pcd-api").description == "PCD API v2 owner"


def test_listing_threads_and_counting_unread(service: BridgeService):
    t1 = service.ask("pcd-api", to="k8s-terraform", subject="values", body="q")
    t2 = service.ask("observability", to="k8s-terraform", subject="metrics", body="q")
    service.post_message("k8s-terraform", t1.id, body="a")

    assert service.inbox_count("k8s-terraform") == 2
    assert service.inbox_count("pcd-api") == 1

    assert {t.id for t in service.list_threads("k8s-terraform")} == {t1.id, t2.id}
    assert [t.id for t in service.list_threads("k8s-terraform", status="open")] == [t2.id]
    assert [t.id for t in service.list_threads("k8s-terraform", with_agent="pcd-api")] == [t1.id]
    assert [t.id for t in service.list_threads("pcd-api")] == [t1.id]


def test_any_new_message_reopens_a_closed_thread(service: BridgeService):
    thread = service.ask("pcd-api", to="k8s-terraform", subject="s", body="q")
    service.close_thread("pcd-api", thread.id)

    service.post_message("k8s-terraform", thread.id, body="Actually, one correction")

    assert service.get_thread("pcd-api", thread.id).status == "open"
