from test_api import clients, post, ready


def test_lookup_is_current_exact_visible_and_read_only(clients):
    planner, reviewer, _, outside = clients
    batch, version = ready(planner)
    material = version['items'][0]['input']['material_code']
    data = {'code': material.swapcase(), 'versions': [version['id']]}
    result = post(planner, '/material-lookup', data)
    assert result.status_code == 200
    assert result.json()[0]['code'] == material
    assert post(planner, '/material-lookup', dict(data, code=material + 'x')).json() == []
    assert post(outside, '/material-lookup', data).status_code == 409
    assert post(reviewer, '/material-lookup', data).status_code == 409
    assert post(planner, '/material-lookup', dict(data, versions=[version['id']] * 13)).status_code == 422
    assert post(planner, '/versions/' + version['id'] + '/submit', {'revision': version['revision']}).status_code == 200
    assert post(reviewer, '/material-lookup', data).status_code == 200
