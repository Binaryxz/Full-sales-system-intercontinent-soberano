import httpx
import pytest

from bx.radar.collector import BlockedURL, Fetcher, check_url, diff_text, html_to_text, text_hash

PUBLIC = lambda host: {"evil.example": ["10.0.0.5"], "meta.example": ["169.254.169.254"]}.get(host, ["93.184.216.34"])


@pytest.mark.parametrize("url", ["ftp://a.example/x", "http://a.example:8080/", "http://u:p@a.example/", "file:///etc/passwd",
                                 "http://evil.example/", "http://meta.example/latest", "http:///nohost"])
def test_check_url_blocks(url):
    with pytest.raises(BlockedURL):
        check_url(url, PUBLIC)


def test_check_url_blocks_loopback_and_v6():
    for ip in ("127.0.0.1", "::1", "fd00::1", "0.0.0.0", "192.168.1.1"):
        with pytest.raises(BlockedURL):
            check_url("https://x.example/", lambda h, ip=ip: [ip])
    check_url("https://ok.example/pricing", PUBLIC)


def test_html_to_text_drops_scripts_and_keeps_blocks():
    t = html_to_text("<html><head><title>Preços</title><script>var a=1</script><style>p{}</style></head>"
                     "<body><h1>Plano  Pro</h1><p>US$ 49 /mês</p><noscript>x</noscript></body></html>")
    assert t.splitlines() == ["Preços", "Plano Pro", "US$ 49 /mês"]


def test_hash_ignores_build_ids_and_diff_counts():
    assert text_hash("a\nbuild 0123456789abcdef0123") == text_hash("a\nbuild fedcba9876543210ffff")
    d = diff_text("Pro US$49\nGrátis", "Pro US$59\nGrátis\nNovo: agente de voz")
    assert (d.added, d.removed) == (2, 1)
    assert "+Novo: agente de voz" in d.text and "-Pro US$49" in d.text
    assert diff_text(None, "a\nb").added == 2


def _fetcher(handler):
    return Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), resolve=PUBLIC)


def test_fetch_ok_and_respects_robots():
    def h(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, html="<p>Olá</p>")
    f = _fetcher(h)
    r = f.get("https://c.example/pricing")
    assert r.text == "Olá" and r.error is None
    assert "robots" in f.get("https://c.example/private/x").error


def test_redirect_to_internal_is_blocked():
    def h(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "http://evil.example/admin"})
    r = _fetcher(h).get("https://c.example/")
    assert r.text is None and r.error.startswith("bloqueado")


def test_size_and_content_type_limits():
    def h(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/big":
            return httpx.Response(200, headers={"content-type": "text/html"}, content=b"a" * 2_100_000)
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")
    f = _fetcher(h)
    assert "2 MB" in f.get("https://c.example/big").error
    assert "não textual" in f.get("https://c.example/doc.pdf").error


def test_registration_check_without_dns():
    check_url("https://nao-resolve.example.com/", dns=False)
    for u in ("http://127.0.0.1/", "http://[::1]/", "http://localhost/", "http://db.internal/", "http://10.1.2.3/"):
        with pytest.raises(BlockedURL):
            check_url(u, dns=False)


def test_rss_and_instagram_handles():
    from bx.radar.sources import _name_pattern, ig_username, parse_rss
    items = parse_rss("<rss><channel><item><title>Hiperbanco lança conta PJ</title><link>https://n.example/1</link>"
                      "<description>&lt;p&gt;texto&lt;/p&gt;</description><pubDate>Sat, 27 Dec 2026 10:00:00 GMT</pubDate>"
                      "</item></channel></rss>")
    assert items[0]["title"] == "Hiperbanco lança conta PJ" and items[0]["link"] == "https://n.example/1"
    assert parse_rss("não é xml") == []
    assert ig_username("https://www.instagram.com/altar_io/") == "altar_io"
    assert ig_username("@pixelmatters") == "pixelmatters"
    assert ig_username("https://www.instagram.com/../etc") is None
    assert ig_username("https://x.com/a") is None and ig_username("https://instagram.com.evil.example/a") is None
    p = _name_pattern("QI Tech")
    assert p.search("A QI Tech anunciou") and not p.search("QI Technologies")
    assert _name_pattern("Phi") is None  # curto demais: falso positivo


def test_instagram_token_goes_in_header_not_url(monkeypatch):
    from types import SimpleNamespace

    from pydantic import SecretStr

    from bx.radar import sources
    seen = {}

    def h(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        seen["url"], seen["auth"] = str(req.url), req.headers.get("authorization")
        return httpx.Response(200, json={"business_discovery": {"followers_count": 1200, "media_count": 40, "media": {"data": [
            {"id": "m1", "caption": "Nova conta PJ", "permalink": "https://instagram.com/p/m1", "timestamp": "2026-12-27T10:00:00+0000",
             "like_count": 10, "comments_count": 2, "media_type": "IMAGE"}]}}})

    monkeypatch.setattr(sources, "get_settings", lambda: SimpleNamespace(radar_ig_user_id="17841", meta_token=SecretStr("segredo-x"),
                                                                       graph_url="https://graph.example/v21.0"))
    stored = []
    monkeypatch.setattr(sources, "_store", lambda db, comp, src, kind, ext, **kw: stored.append((kind, ext, kw)) or True)
    src = SimpleNamespace(url="https://www.instagram.com/rival/", competitor=SimpleNamespace(id=1, workspace_id=1))
    status, n = sources.collect_instagram(None, src, _fetcher(h))
    assert n == 1 and "segredo-x" not in seen["url"] and seen["auth"] == "Bearer segredo-x"
    assert "username(rival)" in seen["url"]
    assert [k for k, *_ in stored] == ["instagram", "ig_profile"] and stored[1][2]["metrics"]["followers"] == 1200
