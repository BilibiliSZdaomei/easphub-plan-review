from test_api import clients, post, ready
from test_notification_inbox import drain, feed


def test_thread_scope_and_read_state(clients):
    planner, reviewer, _, other = clients
    batch, version = ready(planner)
    assert post(planner, '/versions/' + version['id'] + '/submit', {'revision': version['revision']}).status_code == 200
    drain()
    scope = '?batch_id=' + batch['id']
    unread = feed(reviewer)['counts']['unread']
    thread = feed(reviewer, scope)
    assert thread['total'] and all(i['batch_id'] == batch['id'] for i in thread['items'])
    assert feed(reviewer, '?batch_id=unavailable')['total'] == 0
    assert feed(other, scope)['total'] == 0
    assert feed(reviewer)['counts']['unread'] == unread > 0
