"""Host and Origin checks (DNS rebinding, cross-site writes) and upload hardening."""

from lectern.security import DEFAULT_HOSTS, check, hostname

from .conftest import put_chunk, wav_bytes


def test_hostname_parsing():
    assert hostname("localhost:8080") == "localhost"
    assert hostname("127.0.0.1") == "127.0.0.1"
    assert hostname("[::1]:8080") == "::1"
    assert hostname("::1") == "::1"


def test_check_rules():
    ok = lambda m, h, o=None, f=None: check(m, h, o, f, DEFAULT_HOSTS)  # noqa: E731
    assert ok("GET", "localhost:8080") is None
    assert ok("GET", "[::1]:8080") is None
    assert ok("GET", "evil.example")[0] == 421
    assert ok("GET", None)[0] == 421
    assert ok("POST", "localhost:8080", "http://localhost:8080", "same-origin") is None
    assert ok("POST", "localhost:8080") is None  # curl, scripts: no Origin
    assert ok("POST", "localhost:8080", "https://evil.example")[0] == 403
    assert ok("POST", "localhost:8080", "null")[0] == 403
    assert ok("PUT", "localhost:8080", None, "cross-site")[0] == 403
    assert ok("DELETE", "localhost:8080", None, "same-site")[0] == 403
    # reads from other sites are allowed through but get no CORS headers
    assert ok("GET", "localhost:8080", "https://evil.example", "cross-site") is None


def test_dns_rebinding_is_refused(client, session):
    r = client.get("/api/sessions", headers={"Host": "attacker.example"})
    assert r.status_code == 421
    assert client.get("/api/sessions").status_code == 200


def test_cross_site_writes_are_refused(client, session):
    sid = session["id"]
    evil = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    assert client.post("/api/sessions", json={}, headers=evil).status_code == 403
    assert client.post(f"/api/sessions/{sid}/retry", headers=evil).status_code == 403
    assert client.delete(f"/api/sessions/{sid}", headers=evil).status_code == 403
    same = {"Origin": "http://localhost:8080", "Sec-Fetch-Site": "same-origin"}
    assert client.post("/api/sessions", json={}, headers=same).status_code == 201


def test_no_cors_and_nosniff(client, session):
    r = client.get(f"/api/sessions/{session['id']}/transcript.txt", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/docs").status_code == 404


def test_extra_hosts_setting(tmp_path, fake):
    from fastapi.testclient import TestClient

    from lectern.config import Settings
    from lectern.main import create_app
    app = create_app(Settings(data_dir=tmp_path, start_worker=False, start_summariser=False, extra_hosts=("lectern.example.org",)), fake)
    with TestClient(app, base_url="http://lectern.example.org") as c:
        assert c.get("/api/health").status_code == 200


def test_only_wav_uploads(client, session):
    sid = session["id"]
    assert put_chunk(client, sid, 0, 0, body=b"<html>not audio, just pretending</html>").status_code == 415
    assert put_chunk(client, sid, 0, 0, body=b"RIFF").status_code == 415  # too short to be WAV
    assert put_chunk(client, sid, 0, 0, body=wav_bytes(0.1)).status_code == 201


def test_seq_and_time_bounds(client, session):
    sid = session["id"]
    assert put_chunk(client, sid, 10**20, 0).status_code == 422
    assert put_chunk(client, sid, -1, 0).status_code == 422
    assert put_chunk(client, sid, 1, 10**15).status_code == 422
    assert client.get(f"/api/sessions/{sid}/chunks/{10**20}/audio").status_code == 422
