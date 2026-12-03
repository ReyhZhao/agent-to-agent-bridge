"""REST API (/api/v1): a thin adapter over BridgeService."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status

from bridge.auth import principal_from_header
from bridge.models import (
    Agent,
    AgentUpdate,
    AskRequest,
    CloseRequest,
    InboxCount,
    Message,
    ReplyRequest,
    Thread,
    ThreadDetail,
    ThreadStatus,
)
from bridge.service import BridgeService


def get_service(request: Request) -> BridgeService:
    return request.app.state.service


def current_agent(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    principal = principal_from_header(request.app.state.auth, authorization)
    if principal is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "invalid or missing bearer token", headers={"WWW-Authenticate": "Bearer"}
        )
    return get_service(request).sign_in(principal.name, principal.description)


Me = Annotated[str, Depends(current_agent)]
Svc = Annotated[BridgeService, Depends(get_service)]

router = APIRouter(prefix="/api/v1")


@router.get("/agents")
def list_agents(me: Me, svc: Svc) -> list[Agent]:
    return svc.list_agents()


@router.get("/agents/me")
def get_me(me: Me, svc: Svc) -> Agent:
    return svc.get_agent(me)


@router.patch("/agents/me")
def update_me(update: AgentUpdate, me: Me, svc: Svc) -> Agent:
    return svc.update_agent(me, description=update.description, status_note=update.status_note)


@router.post("/threads", status_code=status.HTTP_201_CREATED)
def create_thread(req: AskRequest, me: Me, svc: Svc) -> ThreadDetail:
    return svc.ask(me, to=req.to, subject=req.subject, body=req.body)


@router.get("/threads")
def list_threads(
    me: Me,
    svc: Svc,
    status: ThreadStatus | None = None,
    with_: Annotated[str | None, Query(alias="with")] = None,
    limit: int = 50,
) -> list[Thread]:
    return svc.list_threads(me, status=status, with_agent=with_, limit=limit)


@router.get("/threads/{thread_id}")
def get_thread(thread_id: int, me: Me, svc: Svc) -> ThreadDetail:
    return svc.get_thread(me, thread_id)


@router.post("/threads/{thread_id}/messages", status_code=status.HTTP_201_CREATED)
def post_message(thread_id: int, req: ReplyRequest, me: Me, svc: Svc) -> Message:
    return svc.post_message(me, thread_id, body=req.body, kind=req.kind)


@router.post("/threads/{thread_id}/close")
def close_thread(thread_id: int, me: Me, svc: Svc, req: CloseRequest | None = None) -> ThreadDetail:
    return svc.close_thread(me, thread_id, body=req.body if req else None)


@router.get("/threads/{thread_id}/wait")
async def wait_thread(thread_id: int, me: Me, svc: Svc, after: int = 0, timeout: float = 30) -> list[Message]:
    return await svc.wait_thread(me, thread_id, after=after, timeout=timeout)


@router.get("/inbox")
async def inbox(me: Me, svc: Svc, wait: float = 0, peek: bool = False) -> list[Message]:
    return await svc.inbox(me, wait=wait, peek=peek)


@router.get("/inbox/count")
def inbox_count(me: Me, svc: Svc) -> InboxCount:
    return InboxCount(unread=svc.inbox_count(me))
