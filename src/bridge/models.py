"""Pydantic schemas shared by the REST API and the MCP tools."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ThreadStatus = Literal["open", "answered", "closed"]
MessageKind = Literal["question", "answer", "note"]


class Agent(BaseModel):
    name: str
    description: str = ""
    status_note: str = ""
    last_seen: datetime | None = None
    online: bool = False


class Message(BaseModel):
    id: int
    thread_id: int
    sender: str
    recipient: str
    kind: MessageKind
    body: str
    created_at: datetime
    read_at: datetime | None = None


class Thread(BaseModel):
    id: int
    subject: str
    asker: str
    target: str
    status: ThreadStatus
    created_at: datetime
    updated_at: datetime

    def has_participant(self, agent: str) -> bool:
        return agent in (self.asker, self.target)

    def counterpart(self, agent: str) -> str:
        """The other participant of the thread."""
        return self.asker if agent == self.target else self.target


class ThreadDetail(Thread):
    messages: list[Message] = Field(default_factory=list)


# --- request bodies -------------------------------------------------------


class AgentUpdate(BaseModel):
    description: str | None = None
    status_note: str | None = None


class AskRequest(BaseModel):
    to: str
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)


class ReplyRequest(BaseModel):
    body: str = Field(min_length=1)
    kind: MessageKind | None = None


class CloseRequest(BaseModel):
    body: str | None = None


class InboxCount(BaseModel):
    unread: int
