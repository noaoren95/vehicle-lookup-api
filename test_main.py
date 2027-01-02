import httpx
import pytest
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)

CAR = {"manufacturer": "טויוטה", "model": "קורולה", "year": 2020, "color": "לבן"}


def lookup(plate, code=200):
    response = client.post("/vehicle-info", json={"license_plate": plate})
    assert response.status_code == code
    return response.json()


@pytest.fixture
def upstream(monkeypatch):
    """Replace their API with a scripted list of replies or errors."""
    calls = []

    def use(*replies):
        queue = list(replies)

        def fake_post(url, json, timeout):
            calls.append(json["license_plate"])
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            status, body = reply
            return httpx.Response(status, json=body, request=httpx.Request("POST", url))

        monkeypatch.setattr(main.httpx, "post", fake_post)
        return calls

    return use


def test_found_is_translated_and_plate_is_cleaned(upstream):
    calls = upstream((200, {"success": True, "data": CAR}))
    assert lookup("123-45 678") == {
        "status": "found", "license_plate": "12345678", "manufacturer": "Toyota",
        "model": "Corolla", "year": 2020, "color": "White",
    }
    assert calls == ["12345678"]


@pytest.mark.parametrize("plate", ["", "123456", "123456789", "abc12345678"])
def test_invalid_plate_never_reaches_their_api(upstream, plate):
    calls = upstream()
    assert lookup(plate, code=422)["status"] == "invalid_plate"
    assert calls == []


def test_not_found_is_not_retried(upstream):
    calls = upstream((404, {"detail": {"success": False}}))
    assert lookup("00000000", code=404)["status"] == "not_found"
    assert len(calls) == 1


def test_one_failure_is_retried(upstream):
    upstream(httpx.ReadTimeout("slow"), (200, {"data": CAR}))
    assert lookup("12345678")["status"] == "found"


@pytest.mark.parametrize("failure", [
    httpx.ReadTimeout("slow"), (500, {}), (200, {"unexpected": True}),
])
def test_repeated_failure_is_unavailable(upstream, failure):
    calls = upstream(failure, failure)
    assert lookup("12345678", code=503)["status"] == "unavailable"
    assert len(calls) == 2


def test_lookup_works_as_a_link(upstream):
    calls = upstream((200, {"data": CAR}))
    response = client.get("/vehicle-info", params={"license_plate": "123-45-678"})
    assert response.json()["status"] == "found"
    assert calls == ["12345678"]


@pytest.mark.parametrize("body, code", [
    ('{"license_plate": null}', 422),
    ('{"license_plate": 12345.5}', 422),
    ("null", 422),
    ('{"license_plate": "12345678"', 400),  # missing bracket
    ('{"license_plate": "12345678" "a": 1}', 400),  # missing comma
    ("not json", 400),
    ("", 400),
    (b'{"license_plate": "\xff"}', 400),  # not UTF-8
])
def test_unreadable_request(upstream, body, code):
    calls = upstream()
    response = client.post(
        "/vehicle-info", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == code
    assert response.json()["status"] == "invalid_plate"
    assert calls == []


def test_returned_text_is_escaped(upstream):
    upstream((200, {"data": {**CAR, "model": "<b>x</b>"}}))
    assert lookup("12345678")["model"] == "&lt;b&gt;x&lt;/b&gt;"
    assert lookup("<script>", code=422)["license_plate"] == "&lt;script&gt;"
