"""Named workflow recipients are configured per installation."""
import json
import os

from .settings import data_directory


def review_recipient_accounts() -> tuple[str, str]:
    supervisor = os.environ.get('PLAN_REVIEW_SUPERVISOR_ACCOUNT', '').strip()
    second = os.environ.get('PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT', '').strip()
    if supervisor and second:
        return supervisor, second
    path = data_directory() / 'workflow-recipients.json'
    try:
        values = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return supervisor, second
    except (OSError, ValueError) as exc:
        raise ValueError('Cannot read workflow-recipients.json') from exc
    if not isinstance(values, dict):
        raise ValueError('Expected an object in workflow-recipients.json')

    def account(key):
        value = values.get(key, '')
        if not isinstance(value, str):
            raise ValueError(f'Expected an account string for {key} in workflow-recipients.json')
        return value.strip()

    return supervisor or account('supervisor_account'), second or account('second_reviewer_account')
