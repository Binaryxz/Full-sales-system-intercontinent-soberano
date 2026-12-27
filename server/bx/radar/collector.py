"""Coleta de páginas públicas de concorrentes: busca, normaliza para texto, versiona e compara.

Segurança (as URLs vêm de usuários do painel):
- só http/https, portas 80/443; o host é resolvido e QUALQUER IP privado, loopback, link-local,
  reservado ou multicast é recusado (SSRF), inclusive em cada redirecionamento (seguidos à mão, até 3);
- respeita robots.txt do host; corpo limitado a 2 MB e 20 s; identifica-se com um User-Agent genérico;
- nunca envia cookies nem credenciais.
"""
from __future__ import annotations

import difflib
import hashlib
import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "bx-radar/0.1 (+competitive monitoring; respects robots.txt)"
MAX_BYTES = 2_000_000
TIMEOUT = 20.0
MAX_TEXT = 200_000
MAX_DIFF_LINES = 120


class BlockedURL(ValueError):
    pass


def check_url(url: str, resolve: Callable[[str], list[str]] | None = None, dns: bool = True) -> None:
    """`dns=False` (cadastro): valida forma, IP literal e localhost sem resolver; a coleta resolve sempre."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURL("só http/https")
    if not parts.hostname:
        raise BlockedURL("URL sem host")
    if parts.port not in (None, 80, 443):
        raise BlockedURL("porta não permitida")
    if parts.username or parts.password:
        raise BlockedURL("URL com credenciais")
    host = parts.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".internal") or host.endswith(".local"):
        raise BlockedURL("destino em rede interna")
    if not dns:
        try:
            ips = [str(ipaddress.ip_address(host))]
        except ValueError:
            return
    else:
        ips = (resolve or _resolve)(parts.hostname)
    if not ips:
        raise BlockedURL("host não resolve")
    for ip in ips:
        a = ipaddress.ip_address(ip)
        if a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast or a.is_unspecified:
            raise BlockedURL("destino em rede interna")


def _resolve(host: str) -> list[str]:
    try:
        return sorted({ai[4][0] for ai in socket.getaddrinfo(host, None)})
    except socket.gaierror:
        return []


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "iframe"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "br", "section", "article", "header", "footer",
             "td", "th", "dt", "dd", "option", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    lines = (re.sub(r"\s+", " ", ln).strip() for ln in "".join(p.out).splitlines())
    return "\n".join(ln for ln in lines if ln)[:MAX_TEXT]


def text_hash(text: str) -> str:
    # números de versão de build/cache-busting não devem contar como mudança
    norm = re.sub(r"\b[0-9a-f]{16,}\b", "", text)
    return hashlib.sha256(norm.encode()).hexdigest()


@dataclass
class Diff:
    added: int
    removed: int
    text: str


def diff_text(old: str | None, new: str) -> Diff:
    if old is None:
        return Diff(len(new.splitlines()), 0, "")
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0))
    body = [ln for ln in lines if ln and ln[0] in "+-" and not ln.startswith(("+++", "---"))]
    added = sum(1 for ln in body if ln[0] == "+")
    removed = len(body) - added
    shown = body[:MAX_DIFF_LINES]
    if len(body) > MAX_DIFF_LINES:
        shown.append(f"… mais {len(body) - MAX_DIFF_LINES} linhas")
    return Diff(added, removed, "\n".join(shown))


@dataclass
class FetchResult:
    status: int | None
    text: str | None
    error: str | None = None
    final_url: str | None = None


class Fetcher:
    """Busca com checagem de SSRF a cada salto e cache de robots.txt por host durante a rodada."""

    def __init__(self, client: httpx.Client | None = None, resolve=None):
        self.client = client or httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}, follow_redirects=False)
        self.resolve = resolve
        self._robots: dict[str, RobotFileParser | None] = {}

    def _allowed(self, url: str) -> bool:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            try:
                check_url(base + "/robots.txt", self.resolve)
                r = self.client.get(base + "/robots.txt")
                if r.status_code >= 400:
                    rp = None                      # sem robots.txt: permitido
                else:
                    rp.parse(r.text.splitlines())
            except Exception:
                rp = None
            self._robots[base] = rp
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def get(self, url: str, headers: dict | None = None) -> FetchResult:
        try:
            for _ in range(4):
                check_url(url, self.resolve)
                if not self._allowed(url):
                    return FetchResult(None, None, "bloqueado por robots.txt", url)
                with self.client.stream("GET", url, headers=headers) as r:
                    if r.is_redirect and r.headers.get("location"):
                        url = urljoin(url, r.headers["location"])
                        continue
                    ctype = r.headers.get("content-type", "")
                    if r.status_code >= 400:
                        return FetchResult(r.status_code, None, f"HTTP {r.status_code}", url)
                    if not any(t in ctype for t in ("html", "text", "xml", "json", "rss")):
                        return FetchResult(r.status_code, None, f"conteúdo não textual ({ctype.split(';')[0]})", url)
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf += chunk
                        if len(buf) > MAX_BYTES:
                            return FetchResult(r.status_code, None, "página maior que 2 MB", url)
                    body = buf.decode(r.encoding or "utf-8", errors="replace")
                    text = html_to_text(body) if "html" in ctype else body[:MAX_TEXT]
                    return FetchResult(r.status_code, text, None, url)
            return FetchResult(None, None, "redirecionamentos demais", url)
        except BlockedURL as e:
            return FetchResult(None, None, f"bloqueado: {e}", url)
        except httpx.HTTPError as e:
            return FetchResult(None, None, f"falha de rede: {type(e).__name__}", url)
