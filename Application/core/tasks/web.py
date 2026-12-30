"""Reads public web pages for background agents.

Addresses come from a model that has read other pages, so a page could try to send
AURON to the user's router or another device at home. Every address, and every
redirect, must lead to the public internet; the connection then goes to the very
address that was checked.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter

_MAX_BYTES = 8_000_000
_MAX_REDIRECTS = 5
_TIMEOUT = (8, 20)
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AURON)", "Accept": "text/html,application/pdf,text/*;q=0.9",
            "Accept-Language": "en,*;q=0.5"}
_CLUTTER = ("script", "style", "noscript", "template", "svg", "form", "nav", "footer", "aside", "iframe", "button")


class Refused(ValueError):
    """This address may not be opened."""


class FetchError(RuntimeError):
    """The page could not be read."""


def _public_address(url: str) -> str:
    """The IP address to connect to. Raises Refused for anything that is not public."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused("only http and https addresses can be opened")
    if parts.username or parts.password:
        raise Refused("the address contains a user name")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        found = {row[4][0].split("%")[0] for row in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)}
    except (OSError, ValueError):
        raise FetchError(f"{parts.hostname} was not found") from None
    for address in found:
        ip = ipaddress.ip_address(address)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise Refused(f"{parts.hostname} is not on the public internet")
    return sorted(found, key=lambda a: ":" in a)[0]        # IPv4 first; many homes have no IPv6


def check_url(url: str) -> str:
    """The address, tidied up. Raises Refused when it may not be opened."""
    url = str(url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    _public_address(url)
    return url.split("#", 1)[0]


class _Pinned(HTTPAdapter):
    """Connects to one IP address, while the certificate is checked for the host name.
    Looking the name up a second time could give another, private address."""

    def __init__(self, host: str, address: str):
        self._host, self._address = host, address
        super().__init__(max_retries=0)

    def get_connection_with_tls_context(self, request, verify, proxies=None, cert=None):
        parts = urlsplit(request.url)
        tls = {}
        if parts.scheme == "https":
            _host, tls = self.build_connection_pool_key_attributes(request, verify, cert)
            tls.update(server_hostname=self._host, assert_hostname=self._host)
        return self.poolmanager.connection_from_host(
            self._address, port=parts.port, scheme=parts.scheme, pool_kwargs=tls)


def _open(url: str):
    """The response after redirects, with each hop checked."""
    import urllib.request
    # Behind a proxy it is the proxy that connects, so there is nothing to pin.
    proxied = bool(urllib.request.getproxies())
    for _ in range(_MAX_REDIRECTS + 1):
        host, address = urlsplit(url).hostname, _public_address(url)
        session = requests.Session()
        if not proxied:
            session.trust_env = False
            session.mount(urlsplit(url).scheme + "://", _Pinned(host, address))
        # The connection is made to an IP address, so the host has to be named here.
        headers = {**_HEADERS, "Host": urlsplit(url).netloc}
        reply = session.get(url, headers=headers, timeout=_TIMEOUT, stream=True, allow_redirects=False)
        if not reply.is_redirect:
            return url, reply
        url = urljoin(url, reply.headers["Location"])
        reply.close()
    raise FetchError("the page keeps redirecting")


def _html(raw: bytes, encoding: str | None) -> tuple[str, str]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(raw, "html.parser", from_encoding=encoding)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for tag in soup(_CLUTTER):
        tag.decompose()
    # The article, when the page marks one and it holds most of what there is to read.
    body = soup.body or soup
    main = max(soup.find_all(["main", "article"]), key=lambda t: len(t.get_text()), default=None)
    if main is not None and len(main.get_text()) > 0.4 * len(body.get_text()):
        body = main
    for tag in body.find_all(["p", "li", "tr", "h1", "h2", "h3", "h4", "br", "div", "section", "blockquote", "pre"]):
        tag.append("\n")
    for cell in body.find_all(["td", "th"]):
        cell.append(" | ")
    lines = (re.sub(r"[ \t\xa0]+", " ", line).strip(" |") for line in body.get_text().splitlines())
    return title, "\n".join(line for line in lines if line)


def _pdf(raw: bytes) -> str:
    from actions.file_processor import pdf_text
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "page.pdf"
        path.write_bytes(raw)
        return pdf_text(path)


def download(url: str) -> tuple[str, bytes, str, str | None]:
    """(final address, content, media type, stated encoding). Raises Refused or FetchError."""
    url = check_url(url)
    try:
        url, reply = _open(url)
        with reply:
            if reply.status_code >= 400:
                raise FetchError(f"the site answered with error {reply.status_code}")
            kind = reply.headers.get("Content-Type", "").split(";")[0].strip().lower()
            raw = b""
            for piece in reply.iter_content(65536):
                raw += piece
                if len(raw) > _MAX_BYTES:
                    raise FetchError("the page is larger than 8 MB")
            encoding = reply.encoding if "charset" in reply.headers.get("Content-Type", "").lower() else None
    except requests.RequestException as error:
        raise FetchError(f"the page could not be reached ({type(error).__name__})") from None
    return url, raw, kind, encoding


def fetch_document(url: str) -> dict:
    """{"url", "title", "text"} of a page or PDF. Raises Refused or FetchError."""
    url, raw, kind, encoding = download(url)
    title = ""
    if kind == "application/pdf" or raw[:5] == b"%PDF-":
        try:
            text = _pdf(raw)
        except Exception as error:
            raise FetchError(f"the PDF could not be read ({type(error).__name__})") from None
    elif kind in ("text/html", "application/xhtml+xml", ""):
        title, text = _html(raw, encoding)
    elif kind.startswith("text/") or kind in ("application/json", "application/xml"):
        text = raw.decode(encoding or "utf-8", errors="replace")
    else:
        raise FetchError(f"it is not a page to read ({kind})")
    if not text.strip():
        raise FetchError("there is no text on the page; it may need a browser or a sign-in")
    return {"url": url, "title": title or url, "text": text.strip()}


def format_page(doc: dict, max_chars: int = 15_000) -> str:
    text = doc["text"]
    more = f"\n[cut: {len(text) - max_chars} more characters]" if len(text) > max_chars else ""
    return f"{doc['title']}\n{doc['url']}\n\n{text[:max_chars]}{more}"


def fetch_page(url: str, max_chars: int = 15_000) -> str:
    return format_page(fetch_document(url), max_chars)
