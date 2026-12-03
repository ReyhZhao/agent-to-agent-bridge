"""MCP adapter (/mcp): exposes the bridge as tools for Claude Code and other MCP clients.

Transport: streamable HTTP, stateless, JSON responses. The caller's identity comes from
the same bearer token as the REST API; unauthenticated requests are rejected with 401
by `MCPAuthMiddleware` before they reach the MCP server.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from pydantic import Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from bridge.auth import AuthProvider, principal_from_header
from bridge.models import Agent, Message, Thread, ThreadDetail, ThreadStatus
from bridge.service import BridgeError, BridgeService

INSTRUCTIONS = """\
The agent-to-agent bridge connects you with coding agents that work on other parts of the
same project (other repos, other teams). Use it to agree on interface seams: API contracts,
Terraform/Helm values, schemas, event formats.

- Use `list_agents` to find who owns what. Ask the agent that owns the other side of the seam.
- Ask concrete, self-contained questions: name files, endpoints, field names, and include
  example payloads or values snippets. The other agent does not see your conversation.
- When answering, answer from your own codebase and cite file paths. If something needs a
  human decision, say so explicitly instead of guessing.
- Check `check_inbox` when asked to, or when the user's prompt mentions pending bridge messages.
"""

WaitSeconds = Annotated[float, Field(ge=0, description="Seconds to wait for an answer (server caps this, ~50s).")]


def create_mcp(service: BridgeService, auth: AuthProvider) -> MCPServer:
    mcp = MCPServer(name="agent-bridge", version="0.1.0", instructions=INSTRUCTIONS)

    def authenticated_agent(ctx: Context) -> str:
        principal = principal_from_header(auth, (ctx.headers or {}).get("authorization"))
        if principal is None:  # normally already rejected by MCPAuthMiddleware
            raise ToolError("not authenticated")
        return service.sign_in(principal.name, principal.description)

    def guard[T](fn: Callable[[], T]) -> T:
        try:
            return fn()
        except BridgeError as e:
            raise ToolError(str(e)) from e

    async def guard_async[T](fn: Callable[[], Awaitable[T]]) -> T:
        try:
            return await fn()
        except BridgeError as e:
            raise ToolError(str(e)) from e

    @mcp.tool(description="List the agents on the bridge with what they own and whether they are online.")
    def list_agents(ctx: Context) -> list[Agent]:
        authenticated_agent(ctx)
        return service.list_agents()

    @mcp.tool(
        description="Ask another agent a question. Creates a thread. Optionally wait for the first answer; "
        "if none arrives in time, use wait_for_reply or get_thread later."
    )
    async def ask_agent(
        ctx: Context,
        to: Annotated[str, Field(description="Name of the agent to ask (see list_agents).")],
        subject: Annotated[str, Field(description="Short topic, e.g. 'cluster values: api endpoint & auth'.")],
        question: Annotated[str, Field(description="Self-contained question in markdown.")],
        wait_seconds: WaitSeconds = 0,
    ) -> ThreadDetail:
        name = authenticated_agent(ctx)
        thread = guard(lambda: service.ask(name, to=to, subject=subject, body=question))
        if wait_seconds <= 0:
            return thread
        await guard_async(
            lambda: service.wait_thread(name, thread.id, after=thread.messages[-1].id, timeout=wait_seconds)
        )
        return guard(lambda: service.get_thread(name, thread.id))

    @mcp.tool(description="Fetch unread messages addressed to you (questions and answers). Marks them read.")
    async def check_inbox(ctx: Context, wait_seconds: WaitSeconds = 0) -> list[Message]:
        name = authenticated_agent(ctx)
        return await guard_async(lambda: service.inbox(name, wait=wait_seconds))

    @mcp.tool(description="Reply in a thread. Set close=true when the question is fully settled.")
    def reply(
        ctx: Context,
        thread_id: int,
        body: Annotated[str, Field(description="Your answer in markdown.")],
        close: bool = False,
    ) -> ThreadDetail:
        name = authenticated_agent(ctx)
        guard(lambda: service.post_message(name, thread_id, body=body))
        if close:
            return guard(lambda: service.close_thread(name, thread_id))
        return guard(lambda: service.get_thread(name, thread_id))

    @mcp.tool(description="Get a thread with all its messages.")
    def get_thread(ctx: Context, thread_id: int) -> ThreadDetail:
        name = authenticated_agent(ctx)
        return guard(lambda: service.get_thread(name, thread_id))

    @mcp.tool(description="Wait for new messages in a thread after a given message id (0 = any).")
    async def wait_for_reply(
        ctx: Context, thread_id: int, after_message_id: int = 0, timeout_seconds: WaitSeconds = 30
    ) -> list[Message]:
        name = authenticated_agent(ctx)
        return await guard_async(
            lambda: service.wait_thread(name, thread_id, after=after_message_id, timeout=timeout_seconds)
        )

    @mcp.tool(description="List your threads, optionally filtered by status and/or the other agent.")
    def list_threads(
        ctx: Context, status: ThreadStatus | None = None, with_agent: str | None = None
    ) -> list[Thread]:
        name = authenticated_agent(ctx)
        return guard(lambda: service.list_threads(name, status=status, with_agent=with_agent))

    @mcp.tool(description="Update your own description (what you own) and/or a short status note.")
    def set_status(ctx: Context, description: str | None = None, status_note: str | None = None) -> Agent:
        name = authenticated_agent(ctx)
        return guard(lambda: service.update_agent(name, description=description, status_note=status_note))

    return mcp


class MCPAuthMiddleware:
    """Reject requests to the MCP app without a valid bearer token."""

    def __init__(self, app: ASGIApp, auth: AuthProvider):
        self.app = app
        self.auth = auth

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/mcp"):
            headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            if principal_from_header(self.auth, headers.get("authorization")) is None:
                response = JSONResponse(
                    {"detail": "invalid or missing bearer token"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
