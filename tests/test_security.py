import pytest

from app.security import RateLimiter, UrlRejected, validate_alias, validate_url


def test_adds_https_and_accepts_normal_urls():
    assert validate_url("example.com/a?b=1") == "https://example.com/a?b=1"
    assert validate_url("http://example.com") == "http://example.com"


@pytest.mark.parametrize("bad", [
    "", "javascript:alert(1)", "ftp://example.com", "file:///etc/passwd", "data:text/html,hi",
    "http://localhost:8000", "http://127.0.0.1", "http://192.168.1.5/admin", "http://10.0.0.1",
    "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://user:pw@example.com",
    "http://intranet", "http://printer.local", "https://bit.ly/abc", "http://exa mple.com",
    "http://example.com:99999", "https://" + "a" * 2100 + ".com",
])
def test_rejects_dangerous_urls(bad):
    with pytest.raises(UrlRejected):
        validate_url(bad)


def test_rejects_own_host():
    with pytest.raises(UrlRejected):
        validate_url("https://trimly.app/abc", own_host="trimly.app")


def test_alias_rules():
    assert validate_alias("my-link_1") == "my-link_1"
    for bad in ["ab", "has space", "api", "Admin", "x" * 33, "ça"]:
        with pytest.raises(UrlRejected):
            validate_alias(bad)


def test_rate_limiter_window():
    rl = RateLimiter()
    assert all(rl.check("k", 3, 60)[0] for _ in range(3))
    ok, retry = rl.check("k", 3, 60)
    assert not ok and retry >= 1
    assert rl.check("other", 3, 60)[0]


def test_client_ip_uses_the_last_forwarded_hop():
    from app.main import client_ip

    class Req:
        def __init__(self, headers, host="10.0.0.7"):
            self.headers = headers
            self.client = type("C", (), {"host": host})()

    # A caller who writes their own header gets the proxy's entry appended, and only that
    # last entry is trusted, so a fresh address cannot be invented for every request.
    assert client_ip(Req({"x-forwarded-for": "1.2.3.4, 203.0.113.9"})) == "203.0.113.9"
    assert client_ip(Req({"x-forwarded-for": "203.0.113.9"})) == "203.0.113.9"
    assert client_ip(Req({})) == "10.0.0.7"
