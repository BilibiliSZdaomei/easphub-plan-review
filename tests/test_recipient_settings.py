import pytest

from backend.recipient_settings import review_recipient_accounts


def test_private_account_settings_and_per_key_environment_override(tmp_path, monkeypatch):
    monkeypatch.setenv('APP_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', raising=False)
    monkeypatch.delenv('PLAN_REVIEW_SECOND_REVIEWER_ACCOUNT', raising=False)
    assert review_recipient_accounts() == ('', '')
    config = tmp_path / 'workflow-recipients.json'
    config.write_text('{"supervisor_account":" lead ", "second_reviewer_account":"second"}', encoding='utf-8-sig')
    assert review_recipient_accounts() == ('lead', 'second')
    monkeypatch.setenv('PLAN_REVIEW_SUPERVISOR_ACCOUNT', 'new-lead')
    assert review_recipient_accounts() == ('new-lead', 'second')
    config.write_text('broken', encoding='utf-8')
    with pytest.raises(ValueError, match='workflow-recipients.json'):
        review_recipient_accounts()
