from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from sh_common.db import Base, IdMixin, utcnow


class Conversation(Base):
    """Short-term memory index. Message history lives in LangGraph checkpoints (restricted, expires)."""
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_sub: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    owner_role: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_activity: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    turns: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Approval(IdMixin, Base):
    __tablename__ = "approvals"
    thread_id: Mapped[str] = mapped_column(String(80), nullable=False)
    agent: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    approver_role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    approver_staff_id: Mapped[str | None] = mapped_column(String(64))
    requested_by_sub: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[str] = mapped_column(String(300), nullable=False)
    steps: Mapped[list] = mapped_column(JSON, nullable=False)
    editable_field: Mapped[str | None] = mapped_column(String(40))
    draft: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    patient_ref: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decision_reason: Mapped[str | None] = mapped_column(String(300))
    edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    outcome: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRun(IdMixin, Base):
    __tablename__ = "agent_runs"
    thread_id: Mapped[str] = mapped_column(String(80), nullable=False)
    agent: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    intent: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    caller_role: Mapped[str] = mapped_column(String(32), nullable=False)
    patient_ref: Mapped[str | None] = mapped_column(String(20))
    llm_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    guardrails: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    __table_args__ = (Index("ix_agent_runs_created", "created_at"),)


class Advisory(IdMixin, Base):
    """Agent output for staff that needs no approval (L1), for example pharmacy safety reviews."""
    __tablename__ = "advisories"
    subject: Mapped[str] = mapped_column(String(80), nullable=False, index=True)  # prescription:<id>
    agent: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    citations: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Escalation(IdMixin, Base):
    __tablename__ = "escalations"
    rules: Mapped[list] = mapped_column(JSON, nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_by_role: Mapped[str] = mapped_column(String(32), nullable=False)
    patient_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False, index=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Preference(Base):
    """Long-term memory: only non-clinical preferences, only with the patient's consent."""
    __tablename__ = "preferences"
    patient_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    language: Mapped[str | None] = mapped_column(String(16))
    reminder_channel: Mapped[str | None] = mapped_column(String(8))
    preferred_department: Mapped[str | None] = mapped_column(String(20))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
