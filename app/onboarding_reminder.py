"""Reminder scheduling and escalation for onboarding compliance."""
from __future__ import annotations

import logging
import os
import smtplib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Dict, Optional, Protocol

from .slack_app import app as slack_app

logger = logging.getLogger(__name__)


def _int_from_env(key: str, default: int) -> int:
    raw_value = os.getenv(key)
    if raw_value is None:
        return default
    try:
        return max(0, int(raw_value))
    except ValueError:
        logger.warning("Invalid integer for %s; falling back to %s", key, default)
        return default


def _bool_from_env(key: str, default: bool) -> bool:
    raw_value = os.getenv(key)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


DEFAULT_DEADLINE_DAYS = _int_from_env("ONBOARDING_DEADLINE_DAYS", 7)
REMINDER_INTERVAL_HOURS = _int_from_env("ONBOARDING_REMINDER_INTERVAL_HOURS", 24)
MAX_REMINDERS = max(1, _int_from_env("ONBOARDING_MAX_REMINDERS", 3))
DEADLINE_LEAD_HOURS = _int_from_env("ONBOARDING_DEADLINE_LEAD_HOURS", 24)
ESCALATION_EMAIL_SUBJECT = os.getenv(
    "ONBOARDING_ESCALATION_SUBJECT",
    "Onboarding still pending",
)
DEFAULT_EMAIL_SENDER = os.getenv(
    "ONBOARDING_EMAIL_SENDER", os.getenv("ONBOARDING_SMTP_USERNAME", "onboarding-bot@example.com")
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class EmployeeProfile:
    """Canonical view of a new hire required for follow-ups."""

    slack_user_id: str
    full_name: str
    email: str
    manager_email: str
    join_date: datetime = field(default_factory=_utcnow)

    def __post_init__(self) -> None:
        self.join_date = _ensure_aware(self.join_date)


@dataclass
class OnboardingRecord:
    """Mutable onboarding status tracked in memory."""

    profile: EmployeeProfile
    deadline_days: int = DEFAULT_DEADLINE_DAYS
    completed: bool = False
    completion_timestamp: Optional[datetime] = None
    reminders_sent: int = 0
    last_reminder_at: Optional[datetime] = None
    escalation_sent_at: Optional[datetime] = None

    @property
    def deadline_at(self) -> datetime:
        return self.profile.join_date + timedelta(days=self.deadline_days)

    def reminder_due(self, current_time: datetime) -> bool:
        if self.completed or self.reminders_sent >= MAX_REMINDERS:
            return False
        if current_time < self.deadline_at - timedelta(hours=DEADLINE_LEAD_HOURS):
            return False
        if self.last_reminder_at is None:
            return True
        return current_time - self.last_reminder_at >= timedelta(hours=REMINDER_INTERVAL_HOURS)

    def should_escalate(self) -> bool:
        return (
            not self.completed
            and self.reminders_sent >= MAX_REMINDERS
            and self.escalation_sent_at is None
        )


class EmailSender(Protocol):
    def send_email(self, *, to_address: str, subject: str, body: str) -> None:
        ...


@dataclass
class SMTPEmailSender:
    host: str
    port: int = 587
    username: Optional[str] = None
    password: Optional[str] = None
    use_tls: bool = True
    sender: str = DEFAULT_EMAIL_SENDER
    timeout: int = 30

    def send_email(self, *, to_address: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.sender
        message["To"] = to_address
        message.set_content(body)

        with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
            if self.use_tls:
                smtp.starttls()
            if self.username and self.password:
                smtp.login(self.username, self.password)
            smtp.send_message(message)

    @classmethod
    def from_env(cls) -> Optional["SMTPEmailSender"]:
        host = os.getenv("ONBOARDING_SMTP_HOST")
        if not host:
            return None
        return cls(
            host=host,
            port=_int_from_env("ONBOARDING_SMTP_PORT", 587),
            username=os.getenv("ONBOARDING_SMTP_USERNAME"),
            password=os.getenv("ONBOARDING_SMTP_PASSWORD"),
            use_tls=_bool_from_env("ONBOARDING_SMTP_USE_TLS", True),
            sender=DEFAULT_EMAIL_SENDER,
            timeout=_int_from_env("ONBOARDING_SMTP_TIMEOUT", 30),
        )


def _ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


_ONBOARDING_REGISTRY: Dict[str, OnboardingRecord] = {}
_email_sender: Optional[EmailSender] = SMTPEmailSender.from_env()


def configure_email_sender(sender: EmailSender) -> None:
    """Allow the host app to override the email backend."""

    global _email_sender
    _email_sender = sender


def schedule_onboarding_followup(
    employee: EmployeeProfile,
    *,
    deadline_days: Optional[int] = None,
) -> OnboardingRecord:
    """Register or refresh onboarding tracking for a new hire."""

    record = _ONBOARDING_REGISTRY.get(employee.slack_user_id)
    if record:
        record.profile = employee
        if deadline_days:
            record.deadline_days = deadline_days
    else:
        record = OnboardingRecord(
            profile=employee,
            deadline_days=deadline_days or DEFAULT_DEADLINE_DAYS,
        )
        _ONBOARDING_REGISTRY[employee.slack_user_id] = record
    logger.info(
        "Scheduled onboarding follow-up for %s with deadline %s",
        employee.slack_user_id,
        record.deadline_at.isoformat(),
    )
    return record


def update_onboarding_completion(
    slack_user_id: str,
    *,
    completed: bool = True,
    timestamp: Optional[datetime] = None,
) -> Optional[OnboardingRecord]:
    """Sync completion status from the main bot or HRIS."""

    record = _ONBOARDING_REGISTRY.get(slack_user_id)
    if not record:
        logger.warning("No onboarding record found for %s", slack_user_id)
        return None

    record.completed = completed
    if completed:
        record.completion_timestamp = _ensure_aware(timestamp) if timestamp else _utcnow()
    else:
        record.completion_timestamp = None
    logger.info("Marked onboarding %s for %s", "complete" if completed else "pending", slack_user_id)
    return record


def run_onboarding_checks(*, logger_override: Optional[logging.Logger] = None, now: Optional[datetime] = None) -> None:
    """Entry point for schedulers/cron jobs to process reminders."""

    active_logger = logger_override or logger
    current_time = _ensure_aware(now) if now else _utcnow()

    for record in list(_ONBOARDING_REGISTRY.values()):
        if record.completed:
            continue
        if record.reminder_due(current_time):
            _send_slack_reminder(record, current_time, active_logger)
        if record.should_escalate():
            _escalate_to_manager(record, active_logger)


def _send_slack_reminder(record: OnboardingRecord, current_time: datetime, active_logger: logging.Logger) -> None:
    message = _compose_slack_message(record, current_time)
    try:
        dm_info = slack_app.client.conversations_open(users=record.profile.slack_user_id)
        channel_id = dm_info["channel"]["id"]
        slack_app.client.chat_postMessage(channel=channel_id, text=message)
        record.reminders_sent += 1
        record.last_reminder_at = current_time
        active_logger.info(
            "Sent onboarding reminder %s/%s to %s",
            record.reminders_sent,
            MAX_REMINDERS,
            record.profile.slack_user_id,
        )
    except Exception as exc:  # noqa: BLE001 - Slack SDK raises generic errors
        active_logger.error("Unable to send onboarding reminder to %s: %s", record.profile.slack_user_id, exc)


def _compose_slack_message(record: OnboardingRecord, current_time: datetime) -> str:
    deadline = record.deadline_at.strftime("%b %d")
    remaining = record.deadline_at - current_time
    remaining_days = max(0, remaining.days)
    need_help_text = "Let me know if you need help finding any resources."
    if remaining.total_seconds() <= 0:
        status_line = "Your onboarding deadline has passed, and I still show outstanding tasks."
    elif remaining_days == 0:
        status_line = "Your onboarding deadline is today, and there are still pending tasks."
    else:
        status_line = f"Your onboarding checklist is due by {deadline} ({remaining_days} days left)."
    return (
        f"Hi {record.profile.full_name}, just checking in on your onboarding progress. "
        f"{status_line} {need_help_text}"
    )


def _escalate_to_manager(record: OnboardingRecord, active_logger: logging.Logger) -> None:
    if not _email_sender:
        active_logger.warning(
            "Cannot escalate onboarding for %s; no email sender configured",
            record.profile.slack_user_id,
        )
        return

    body = (
        f"Hi {record.profile.manager_email},\n\n"
        f"{record.profile.full_name} has not completed their onboarding checklist even after {record.reminders_sent} reminders. "
        f"Their deadline was {record.deadline_at.date().isoformat()}.\n\n"
        "Please reach out to help them wrap up the remaining steps."
    )

    try:
        _email_sender.send_email(
            to_address=record.profile.manager_email,
            subject=ESCALATION_EMAIL_SUBJECT,
            body=body,
        )
        record.escalation_sent_at = _utcnow()
        active_logger.info(
            "Escalated onboarding delay for %s to manager %s",
            record.profile.slack_user_id,
            record.profile.manager_email,
        )
    except Exception as exc:  # noqa: BLE001 - surface all backend errors
        active_logger.error(
            "Failed to send escalation email for %s: %s",
            record.profile.slack_user_id,
            exc,
        )


def get_onboarding_record(slack_user_id: str) -> Optional[OnboardingRecord]:
    """Expose read-only access for monitoring endpoints."""

    return _ONBOARDING_REGISTRY.get(slack_user_id)
