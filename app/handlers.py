import re
from typing import List, Optional

from .slack_app import app
from .groq_client import get_groq_response
from .config import SLACK_WELCOME_CHANNEL
from .task_manager import (
    TASK_TOGGLE_ACTION_ID,
    build_checklist_blocks,
    build_progress_summary,
    task_manager,
)
from .slack_profile import check_profile_completion

_WELCOME_CHANNEL_CACHE = None


_CHECKLIST_KEYWORDS = {"checklist", "onboarding", "tasks", "progress"}


def _post_channel_message(channel: str, text: str) -> None:
    """Send a root-level message irrespective of thread context."""
    app.client.chat_postMessage(channel=channel, text=text)


def _open_dm_channel(user_id: str) -> str:
    """Return (and create if needed) a DM channel ID for the given user."""
    dm_info = app.client.conversations_open(users=user_id)
    return dm_info["channel"]["id"]


def _resolve_welcome_channel(logger):
    """Find the channel ID for public welcomes, falling back to #general."""
    global _WELCOME_CHANNEL_CACHE

    if SLACK_WELCOME_CHANNEL:
        return SLACK_WELCOME_CHANNEL

    if _WELCOME_CHANNEL_CACHE:
        return _WELCOME_CHANNEL_CACHE

    try:
        response = app.client.conversations_list(types="public_channel", limit=200)
        channels = response.get("channels", [])
        for channel in channels:
            if channel.get("is_general"):
                _WELCOME_CHANNEL_CACHE = channel["id"]
                logger.info(
                    "SLACK_WELCOME_CHANNEL unset; using #general (%s) for welcomes.",
                    _WELCOME_CHANNEL_CACHE,
                )
                return _WELCOME_CHANNEL_CACHE

        if channels:
            _WELCOME_CHANNEL_CACHE = channels[0]["id"]
            logger.info(
                "SLACK_WELCOME_CHANNEL unset; defaulting to first public channel (%s).",
                _WELCOME_CHANNEL_CACHE,
            )
            return _WELCOME_CHANNEL_CACHE

        logger.warning(
            "SLACK_WELCOME_CHANNEL unset and no public channels available for fallback."
        )
    except Exception as exc:
        logger.error("Unable to resolve fallback welcome channel: %s", exc)

    return None


def _send_direct_message(user_id: str, text: str, logger) -> None:
    """Open an IM channel with the user and send onboarding details."""
    try:
        dm_channel = _open_dm_channel(user_id)
        app.client.chat_postMessage(channel=dm_channel, text=text)
    except Exception as exc:
        logger.error("Unable to send onboarding DM to %s: %s", user_id, exc)


def _send_onboarding_checklist(
    user_id: str, logger, channel: Optional[str] = None
) -> None:
    """Render the interactive onboarding checklist for the user."""

    try:
        target_channel = channel or _open_dm_channel(user_id)
        blocks = build_checklist_blocks(user_id)
        summary = build_progress_summary(user_id)
        app.client.chat_postMessage(
            channel=target_channel,
            text=summary,
            blocks=blocks,
        )
    except Exception as exc:
        logger.error("Unable to send onboarding checklist to %s: %s", user_id, exc)


def _notify_profile_requirements(
    client,
    channel_id: str,
    user_id: str,
    message_ts: str,
    missing_requirements: List[str],
) -> None:
    """Let the user know why their Slack profile task cannot be completed."""

    hint_lines = "\n".join(f"• {hint}" for hint in missing_requirements)
    message = (
        f"Hi <@{user_id}>, I can mark *Complete your Slack profile* once you:\n"
        f"{hint_lines}\n"
        "Update your Slack profile in Slack and tap the button again."
    )
    client.chat_postMessage(channel=channel_id, thread_ts=message_ts, text=message)

@app.event("app_mention")
def handle_app_mention_events(body, logger):
    logger.info(body)
    event = body["event"]
    text = event["text"]
    user = event["user"]
    # Remove mention (e.g. <@U123456>)
    cleaned_text = re.sub(r"<@\w+>", "", text).strip()

    if not cleaned_text:
        _post_channel_message(event["channel"], f"Hey <@{user}>, how can I help you?")
        return

    try:
        response = get_groq_response(cleaned_text)
        _post_channel_message(event["channel"], response)
    except Exception as e:
        logger.error(f"Error calling Groq: {e}")
        _post_channel_message(
            event["channel"],
            f"Sorry <@{user}>, I encountered an error processing your request.",
        )


@app.event("team_join")
def handle_team_join_event(body, logger):
    event = body.get("event", {})
    user_info = event.get("user", {})
    user_id = user_info.get("id")

    if not user_id:
        logger.warning("team_join event missing user id: %s", body)
        return

    welcome_message = (
        f"Welcome to the team, <@{user_id}>! I'm your onboarding agent, "
        "and I'll help you with the onboarding process."
    )

    channel_id = _resolve_welcome_channel(logger)
    if channel_id:
        _post_channel_message(channel_id, welcome_message)
    else:
        logger.warning(
            "No welcome channel configured or discoverable; skipping public welcome for %s",
            user_id,
        )

    onboarding_dm = (
        f"Hey <@{user_id}>! Here are your next steps to get started:\n"
        "1. Review the onboarding guide pinned in #handbook.\n"
        "2. Complete your account checklist in the internal portal.\n"
        "3. Drop a quick hello in #introductions so the team can meet you.\n"
        "4. DM me any time if you need help finding resources."
    )

    _send_direct_message(user_id, onboarding_dm, logger)
    _send_onboarding_checklist(user_id, logger)


@app.event("message")
def handle_message_events(body, logger):
    logger.info(body)
    event = body.get("event", {})

    # Only handle direct messages; ignore channel chatter handled by mention hook.
    if event.get("channel_type") != "im":
        return

    # Skip bot messages and message_changed subtypes to avoid echoes.
    if event.get("bot_id") or event.get("subtype"):
        return

    user = event.get("user")
    text = (event.get("text") or "").strip()

    if not user or not event.get("channel"):
        logger.warning("Skipping malformed DM event: %s", event)
        return

    if not text:
        _post_channel_message(event["channel"], f"Hey <@{user}>, send me a question.")
        return

    normalized_text = text.lower()
    if any(keyword in normalized_text for keyword in _CHECKLIST_KEYWORDS):
        _send_onboarding_checklist(user, logger, channel=event["channel"])
        return

    try:
        response = get_groq_response(text)
        _post_channel_message(event["channel"], response)
    except Exception as e:
        logger.error(f"Error calling Groq: {e}")
        _post_channel_message(
            event["channel"],
            f"Sorry <@{user}>, I encountered an error processing your request.",
        )


@app.event("member_joined_channel")
def handle_member_joined_channel_events(body, logger):
    """Ack member_joined_channel events to avoid unhandled warnings."""
    logger.info("member_joined_channel event received: %s", body)


@app.event("user_profile_changed")
def handle_user_profile_changed_events(body, logger):
    """Ack user_profile_changed events so Bolt stops flagging them."""
    logger.info("user_profile_changed event received: %s", body)

@app.message("hello")
def message_hello(message, say):
    say(f"Hey there <@{message['user']}>!")


@app.action(TASK_TOGGLE_ACTION_ID)
def handle_task_toggle_action(ack, body, client, logger):
    ack()

    try:
        user_id = body.get("user", {}).get("id")
        action = (body.get("actions") or [{}])[0]
        task_id = action.get("value")
        if not user_id or not task_id:
            raise ValueError("Missing user or task id in action payload")

        channel_id = (
            body.get("channel", {}).get("id")
            or body.get("container", {}).get("channel_id")
        )
        message_ts = (
            body.get("message", {}).get("ts")
            or body.get("container", {}).get("message_ts")
        )

        if not channel_id or not message_ts:
            raise ValueError("Missing channel or timestamp for checklist update")

        already_completed = task_id in task_manager.get_completed_ids(user_id)
        if task_id == "slack-profile" and not already_completed:
            profile_complete, missing = check_profile_completion(user_id)
            if not profile_complete:
                _notify_profile_requirements(
                    client,
                    channel_id,
                    user_id,
                    message_ts,
                    missing or [
                        "Complete your Slack profile before marking this task done."
                    ],
                )
                return

        task_manager.toggle_task(user_id, task_id)

        updated_blocks = build_checklist_blocks(user_id)
        summary = build_progress_summary(user_id)

        client.chat_update(
            channel=channel_id,
            ts=message_ts,
            text=summary,
            blocks=updated_blocks,
        )
        client.chat_postMessage(
            channel=channel_id,
            thread_ts=message_ts,
            text=summary,
        )
    except Exception as exc:
        logger.error("Unable to process onboarding task toggle: %s", exc)
