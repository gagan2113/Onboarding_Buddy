"""Onboarding task data structures and Slack rendering helpers."""
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple

TASK_TOGGLE_ACTION_ID = "onboarding_task_toggle"


@dataclass(frozen=True)
class TaskDefinition:
    """Declarative metadata for a single onboarding task."""

    task_id: str
    title: str
    details: str
    link: Optional[str] = None


class OnboardingTaskManager:
    """In-memory persistence and helpers for onboarding tasks."""

    def __init__(self, tasks: Iterable[TaskDefinition]):
        self._tasks: List[TaskDefinition] = list(tasks)
        self._task_lookup: Dict[str, TaskDefinition] = {
            task.task_id: task for task in self._tasks
        }
        self._user_state: Dict[str, Set[str]] = {}

    def list_tasks(self) -> List[TaskDefinition]:
        return self._tasks

    def _user_completed_set(self, user_id: str) -> Set[str]:
        return self._user_state.setdefault(user_id, set())

    def get_completed_ids(self, user_id: str) -> Set[str]:
        return set(self._user_state.get(user_id, set()))

    def set_task_state(self, user_id: str, task_id: str, completed: bool) -> None:
        self._validate_task(task_id)
        completed_ids = self._user_completed_set(user_id)
        if completed:
            completed_ids.add(task_id)
        else:
            completed_ids.discard(task_id)

    def toggle_task(self, user_id: str, task_id: str) -> bool:
        """Flip task state; returns True when task becomes completed."""

        self._validate_task(task_id)
        completed_ids = self._user_completed_set(user_id)
        if task_id in completed_ids:
            completed_ids.remove(task_id)
            return False
        completed_ids.add(task_id)
        return True

    def completion_counts(self, user_id: str) -> Tuple[int, int, int]:
        completed = len(self._user_state.get(user_id, set()))
        total = len(self._tasks)
        percentage = int(round((completed / total) * 100)) if total else 0
        return completed, total, percentage

    def _validate_task(self, task_id: str) -> None:
        if task_id not in self._task_lookup:
            raise KeyError(f"Unknown task id: {task_id}")


# Links can be customized per environment if needed.
COMPANY_POLICY_URL = "https://example.com/company-policies"
ORIENTATION_URL = "https://example.com/orientation"

_DEFAULT_TASKS: List[TaskDefinition] = [
    TaskDefinition(
        task_id="paperwork",
        title="Submit new hire paperwork",
        details="Complete and submit all new hire paperwork electronically.",
    ),
    TaskDefinition(
        task_id="slack-profile",
        title="Complete your Slack profile",
        details="Add a photo, role, and short intro so teammates recognize you.",
    ),
    TaskDefinition(
        task_id="equipment-setup",
        title="Set up your devices and accounts",
        details=(
            "Configure your computer, email, and every required account or tool "
            "before your first week meetings."
        ),
    ),
    TaskDefinition(
        task_id="read-policies",
        title="Read company policies",
        details="Review the code of conduct and employee handbook.",
        link=COMPANY_POLICY_URL,
    ),
    TaskDefinition(
        task_id="attend-orientation",
        title="Attend the orientation program",
        details="Join the next live orientation session or watch the recording.",
        link=ORIENTATION_URL,
    ),
    TaskDefinition(
        task_id="role-training",
        title="Receive job-specific training",
        details="Meet with your manager or mentor for role-specific onboarding.",
    ),
    TaskDefinition(
        task_id="learn-systems",
        title="Learn internal systems and tools",
        details=(
            "Practice using the internal systems, software, and workflows that "
            "are essential to your role."
        ),
    ),
]

task_manager = OnboardingTaskManager(_DEFAULT_TASKS)


def build_checklist_blocks(user_id: str) -> List[Dict]:
    """Render the full checklist with buttons reflecting current status."""

    completed_ids = task_manager.get_completed_ids(user_id)
    completed, total, percentage = task_manager.completion_counts(user_id)
    progress_line = f"{percentage}% complete · {completed}/{total} tasks done"

    blocks: List[Dict] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Your onboarding checklist"},
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"*Progress:* {progress_line}",
                }
            ],
        },
    ]

    for task in task_manager.list_tasks():
        is_done = task.task_id in completed_ids
        status_emoji = ":white_check_mark:" if is_done else ":white_large_square:"
        detail_lines = [f"{status_emoji} *{task.title}*"]
        if task.details:
            detail_lines.append(task.details)
        if task.link:
            detail_lines.append(f"<{task.link}|Open resource>")
        button_text = "Mark pending" if is_done else "Mark complete"
        accessory = {
            "type": "button",
            "action_id": TASK_TOGGLE_ACTION_ID,
            "text": {"type": "plain_text", "text": button_text},
            "value": task.task_id,
        }
        if not is_done:
            accessory["style"] = "primary"

        blocks.append(
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "\n".join(detail_lines)},
                "accessory": accessory,
            }
        )

    blocks.append(
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "Click a button to update your progress. I will keep "
                        "everything synced here."
                    ),
                }
            ],
        }
    )

    return blocks


def build_progress_summary(user_id: str) -> str:
    completed, total, percentage = task_manager.completion_counts(user_id)
    if completed == total:
        lead_in = "Fantastic work! You have finished every onboarding task."
    elif completed:
        lead_in = "Nice progress! Keep the momentum going."
    else:
        lead_in = "Let us get you across the starting line."

    pending = [
        task.title
        for task in task_manager.list_tasks()
        if task.task_id not in task_manager.get_completed_ids(user_id)
    ]
    next_hint = (
        f"Next up: {pending[0]}"
        if pending
        else "Feel free to circle back here anytime for a recap."
    )

    return (
        f"{lead_in} Progress: {percentage}% ({completed}/{total}). {next_hint}"
    )
