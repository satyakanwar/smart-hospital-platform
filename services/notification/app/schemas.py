from datetime import datetime

from pydantic import BaseModel, Field


class NotificationOut(BaseModel):
    id: str
    recipient_kind: str
    patient_id: str | None
    appointment_id: str | None
    channel: str
    template_code: str
    priority: str
    status: str
    scheduled_for: datetime
    attempts: int
    last_error: str | None
    sent_at: datetime | None
    created_at: datetime
    model_config = {"from_attributes": True}


class TemplateIn(BaseModel):
    channel: str = Field(pattern="^(sms|email)$")
    subject: str | None = Field(default=None, max_length=160)
    body: str = Field(min_length=1, max_length=1000)


class TemplateOut(TemplateIn):
    code: str
    model_config = {"from_attributes": True}


class AdHoc(BaseModel):
    recipient_kind: str = Field(pattern="^(patient|doctor|role)$")
    recipient_ref: str
    template_code: str
    channel: str = Field(default="sms", pattern="^(sms|email)$")
    context: dict = Field(default_factory=dict)
    priority: str = Field(default="normal", pattern="^(normal|urgent)$")
    idempotency_key: str = Field(min_length=8, max_length=120)


class NotificationStats(BaseModel):
    by_status: dict[str, int]
    sent_last_hour: int
    failed_last_24h: int
    pending: int
