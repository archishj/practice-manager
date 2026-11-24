"""SPA fallback routing — everything non-API serves HTML."""

def test_root_serves_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp["Content-Type"].startswith("text/html")


def test_deep_link_serves_html(client):
    resp = client.get("/calendar")
    assert resp.status_code == 200
    assert resp["Content-Type"].startswith("text/html")


def test_unknown_api_path_is_404_not_spa(client):
    # Unknown API routes must 404 (they are real API misses, not SPA routes)
    assert client.get("/api/does-not-exist/").status_code == 404
