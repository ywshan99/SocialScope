import pytest

S = "/api/subjects"
A = "/api/accounts"


def test_subject(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.post(S, json={"name": "  测试 "}).status_code == 201
    assert client.get(S + "/1").json()["name"] == "测试"
    assert client.put(S + "/1", json={"name": "新名称"}).status_code == 200
    assert client.get(S).json()[0]["name"] == "新名称"
    assert client.delete(S + "/1").status_code == 204
    assert client.get(S + "/1").status_code == 404


def test_accounts(client):
    data = dict(subject_id=1, platform="测试平台", handle="test")
    assert client.post(A, json=data).status_code == 404
    for name in ("一", "二"):
        client.post(S, json={"name": name})
    assert client.post(A, json=data).status_code == 201
    data.update(subject_id=2, nickname="改绑")
    assert client.post(A, json=data).status_code == 409
    assert client.put(A + "/1", json=data).status_code == 200
    assert client.get(A + "?subject_id=1").json() == []
    assert client.get(A + "/1").json()["nickname"] == "改绑"
    client.delete(S + "/1")
    assert len(client.get(A).json()) == 1
    assert client.delete(S + "/2").status_code == 204
    assert client.get(A).json() == []


def test_remove_account(client):
    client.post(S, json={"name": "一"})
    client.post(A, json=dict(subject_id=1, platform="测试", handle="id"))
    assert client.delete(A + "/1").status_code == 204
    assert client.delete(A + "/1").status_code == 404
    assert len(client.get(S).json()) == 1


@pytest.mark.parametrize("payload", [{"name": " "}, {"name": "字"*81}, {"name": "a", "token": "secret"}])
def test_validation(client, payload):
    response = client.post(S, json=payload)
    assert response.status_code == 422
    assert response.headers["X-Request-ID"] == response.json()["request_id"]
    assert "secret" not in response.text


