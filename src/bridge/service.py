"""Domain logic of the bridge. REST and MCP are thin adapters over this class."""

from datetime import timedelta

from bridge.models import Agent, Message, MessageKind, Thread, ThreadDetail, ThreadStatus
from bridge.notifier import Notifier
from bridge.store import Store, now


class BridgeError(Exception):
    """Base class for domain errors."""


class NotFound(BridgeError):
    pass


class Forbidden(BridgeError):
    pass


class Invalid(BridgeError):
    pass


class BridgeService:
    def __init__(
        self,
        store: Store,
        notifier: Notifier,
        *,
        max_wait_seconds: float = 50,
        online_window_seconds: float = 300,
    ):
        self.store = store
        self.notifier = notifier
        self.max_wait_seconds = max_wait_seconds
        self.online_window = timedelta(seconds=online_window_seconds)

    # --- agents -----------------------------------------------------------

    def register_agent(self, name: str, description: str = "") -> None:
        self.store.upsert_agent(name, description)

    def sign_in(self, name: str, description: str = "") -> str:
        """Register (if new) and mark active an authenticated caller; returns its agent name.

        Every adapter (REST, MCP) goes through here, so agents that only exist in the
        identity provider (e.g. OIDC) are registered on first use.
        """
        self.register_agent(name, description)
        self.touch(name)
        return name

    def touch(self, agent: str) -> None:
        """Record that the agent is active (called on every authenticated request)."""
        self.store.touch_agent(agent)

    def list_agents(self) -> list[Agent]:
        return [self._with_online(a) for a in self.store.list_agents()]

    def get_agent(self, name: str) -> Agent:
        agent = self.store.get_agent(name)
        if agent is None:
            raise _unknown_agent(name)
        return self._with_online(agent)

    def update_agent(self, name: str, *, description: str | None = None, status_note: str | None = None) -> Agent:
        self.store.update_agent(name, description=description, status_note=status_note)
        return self.get_agent(name)

    def _with_online(self, agent: Agent) -> Agent:
        agent.online = agent.last_seen is not None and now() - agent.last_seen < self.online_window
        return agent

    # --- threads ----------------------------------------------------------

    def ask(self, asker: str, *, to: str, subject: str, body: str) -> ThreadDetail:
        if to == asker:
            raise Invalid("you cannot ask yourself a question")
        if self.store.get_agent(to) is None:
            raise _unknown_agent(to)
        thread_id = self.store.create_thread(subject, asker, to)
        self.store.add_message(thread_id, asker, to, "question", body)
        self.notifier.notify()
        return self._detail(thread_id)

    def get_thread(self, agent: str, thread_id: int, *, mark_read: bool = True) -> ThreadDetail:
        detail = self._detail(thread_id)
        if not detail.has_participant(agent):
            raise Forbidden(f"{agent} is not a participant of thread {thread_id}")
        if mark_read:
            self.store.mark_read([m.id for m in detail.messages if m.recipient == agent and m.read_at is None])
        return detail

    def post_message(self, agent: str, thread_id: int, *, body: str, kind: MessageKind | None = None) -> Message:
        thread = self.get_thread(agent, thread_id, mark_read=False)
        is_target = agent == thread.target
        message_id = self.store.add_message(
            thread_id, agent, thread.counterpart(agent), kind or ("answer" if is_target else "question"), body
        )
        # The target answering settles an open question; anything else (incl. any message
        # on a closed thread) means the conversation is open again.
        answered = is_target and thread.status != "closed"
        self.store.set_thread_status(thread_id, "answered" if answered else "open")
        self.notifier.notify()
        return self.store.get_message(message_id)

    def close_thread(self, agent: str, thread_id: int, *, body: str | None = None) -> ThreadDetail:
        if body:
            self.post_message(agent, thread_id, body=body, kind="note")
        else:
            self.get_thread(agent, thread_id, mark_read=False)
        self.store.set_thread_status(thread_id, "closed")
        self.notifier.notify()
        return self._detail(thread_id)

    async def wait_thread(self, agent: str, thread_id: int, *, after: int, timeout: float) -> list[Message]:
        """Long-poll for messages in a thread newer than message id `after`."""
        self.get_thread(agent, thread_id, mark_read=False)
        messages = await self.notifier.wait_for(
            lambda: self.store.thread_messages(thread_id, after=after), self._clamp(timeout)
        )
        self.store.mark_read([m.id for m in messages if m.recipient == agent])
        return messages

    def _detail(self, thread_id: int) -> ThreadDetail:
        thread = self.store.get_thread(thread_id)
        if thread is None:
            raise NotFound(f"thread {thread_id} not found")
        return ThreadDetail(**thread.model_dump(), messages=self.store.thread_messages(thread_id))

    def list_threads(
        self, agent: str, *, status: ThreadStatus | None = None, with_agent: str | None = None, limit: int = 50
    ) -> list[Thread]:
        return self.store.list_threads(agent, status=status, with_agent=with_agent, limit=max(1, min(limit, 200)))

    # --- inbox ------------------------------------------------------------

    def inbox_count(self, agent: str) -> int:
        return self.store.count_unread(agent)

    async def inbox(self, agent: str, *, wait: float = 0, peek: bool = False) -> list[Message]:
        messages = await self.notifier.wait_for(lambda: self.store.unread_messages(agent), self._clamp(wait))
        if not peek:
            self.store.mark_read([m.id for m in messages])
        return messages

    def _clamp(self, seconds: float) -> float:
        return max(0.0, min(seconds, self.max_wait_seconds))

    def ready(self) -> bool:
        self.store.list_agents()
        return True


def _unknown_agent(name: str) -> NotFound:
    return NotFound(f"agent '{name}' is not registered on the bridge")
