def test_public_pages(env):
    for path, needle in (("/privacy", "speech AI provider"), ("/support", "Subscriptions"), ("/terms", "renew automatically")):
        r = env.client.get(path)
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        assert needle in r.text
