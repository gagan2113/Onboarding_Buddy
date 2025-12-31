"""Slack profile helpers for onboarding validation."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Tuple

from .slack_app import app

logger = logging.getLogger(__name__)


@dataclass
class SlackProfileStatus:
    """Represents whether a Slack profile satisfies onboarding requirements."""

    has_photo: bool
    has_role: bool
    has_intro: bool

    @property
    def is_complete(self) -> bool:
        return self.has_photo and self.has_role and self.has_intro


def _normalize_field(value: str | None) -> str:
    return (value or "").strip()


def fetch_slack_profile_status(user_id: str) -> SlackProfileStatus:
    """Fetch Slack profile details for a user and map to completion booleans."""

    response = app.client.users_profile_get(user=user_id)
    profile = response.get("profile", {})
    photo_url = profile.get("image_original") or profile.get("image_512") or profile.get("image_192")
    return SlackProfileStatus(
        has_photo=bool(photo_url),
        has_role=bool(_normalize_field(profile.get("title"))),
        has_intro=bool(_normalize_field(profile.get("status_text"))),
    )


def check_profile_completion(user_id: str) -> Tuple[bool, List[str]]:
    """Return completion state and missing requirement hints for Slack profile."""

    try:
        status = fetch_slack_profile_status(user_id)
    except Exception as exc:  # noqa: BLE001 - Slack SDK raises base Exception
        logger.error("Unable to fetch Slack profile for %s: %s", user_id, exc)
        return False, [
            "I could not reach Slack to verify your profile. Please try again once your profile is updated.",
        ]

    missing: List[str] = []
    if not status.has_photo:
        missing.append("Upload a profile photo so teammates recognize you.")
    if not status.has_role:
        missing.append("Add your role or title to your profile.")
    if not status.has_intro:
        missing.append("Set a short status or intro so people know what you do.")

    return status.is_complete, missing
