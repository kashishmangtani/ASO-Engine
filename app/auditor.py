"""AI-readiness audit: can AI crawlers reach the site, and is the content easy for LLMs to quote?"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import time
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx2 as httpx
from bs4 import BeautifulSoup

# Sent with every fetch. Set CRAWLER_USER_AGENT to name the product and a contact page once the brand is public,
# e.g. "Mozilla/5.0 (compatible; ExampleBot/1.0; +https://example.com/bot)".
UA = os.getenv("CRAWLER_USER_AGENT", "").strip() or "Mozilla/5.0 (compatible; SiteAuditBot/1.0)"
AI_BOTS = {
    "GPTBot": "OpenAI training",
    "OAI-SearchBot": "ChatGPT search",
    "ChatGPT-User": "ChatGPT browsing",
    "ClaudeBot": "Anthropic training",
    "Claude-SearchBot": "Claude search",
    "Claude-User": "Claude browsing",
    "PerplexityBot": "Perplexity search",
    "Google-Extended": "Gemini / AI Overviews training",
    "Bingbot": "Bing / Copilot",
    "Applebot-Extended": "Apple Intelligence",
    "CCBot": "Common Crawl (used by many LLMs)",
}
SEARCH_BOTS = {"OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Bingbot"}
USEFUL_SCHEMA = {"Organization", "LocalBusiness", "Product", "FAQPage", "Article", "BlogPosting",
                 "HowTo", "BreadcrumbList", "Review", "AggregateRating", "Service", "Person", "WebSite"}


class UnsafeURL(Exception):
    pass


# Limits for fetching a customer's site (checklist item 5). An audit makes exactly MAX_FETCHES fetches:
# the page, /robots.txt, /llms.txt and /sitemap.xml.
MAX_FETCHES = 4
MAX_REDIRECTS = 5
MAX_BYTES = 3 * 1024 * 1024          # per response; anything longer is cut off (enough for any real page)
FETCH_SECONDS = 20                   # wall-clock budget per fetch, including redirects and slow trickling bodies
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
PUBLIC_PORTS = {"http": 80, "https": 443}
NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for ordinary internet addresses. IPv6 forms that wrap an IPv4 address are unwrapped first."""
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is None and ip in NAT64:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return _is_public_ip(embedded)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback)


def resolve_public(host: str) -> str:
    """Resolve `host` once and return an address to connect to. Refuses if ANY address is not public, so a name
    that resolves to both a public and a private address can't be used to reach the private one."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as e:
        raise UnsafeURL(f"Could not resolve {host}") from e
    addresses = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if not _is_public_ip(ip):
            raise UnsafeURL("That address is not a public website")
        addresses.append(str(ip))
    if not addresses:
        raise UnsafeURL(f"Could not resolve {host}")
    return addresses[0]


class PinnedPublicTransport(httpx.HTTPTransport):
    """Checks the address of EVERY request (redirects included) and connects to exactly the address it checked.

    Resolving once and connecting to that IP closes the DNS-rebinding gap (a name that answers "public" to the
    check and "127.0.0.1" to the connection). The original host name still goes in the Host header and in TLS SNI,
    so certificates are verified against the real name.
    """

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        scheme, host = request.url.scheme, request.url.host
        if scheme not in PUBLIC_PORTS or (request.url.port or PUBLIC_PORTS[scheme]) != PUBLIC_PORTS[scheme]:
            raise UnsafeURL("Only ordinary http and https websites can be checked")
        ip = resolve_public(host)
        pinned = httpx.Request(request.method, request.url.copy_with(host=ip), headers=request.headers,
                               stream=request.stream, extensions={**request.extensions, "sni_hostname": host})
        return super().handle_request(pinned)


def _client(public: bool) -> httpx.Client:
    transport = PinnedPublicTransport() if public else httpx.HTTPTransport()
    return httpx.Client(headers={"User-Agent": UA}, follow_redirects=False, timeout=TIMEOUT, transport=transport)


def fetch(client: httpx.Client, url: str) -> httpx.Response | None:
    """GET with at most MAX_REDIRECTS redirects (each checked by the transport), at most MAX_BYTES of body and
    FETCH_SECONDS overall. Returns None if the site can't be fetched safely."""
    deadline = time.monotonic() + FETCH_SECONDS
    try:
        for _ in range(MAX_REDIRECTS + 1):
            with client.stream("GET", url) as response:
                if response.is_redirect and response.headers.get("location"):
                    url = urljoin(str(response.url), response.headers["location"])
                    continue
                body = bytearray()
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) >= MAX_BYTES or time.monotonic() > deadline:
                        break
                # The body is already decompressed: drop the headers that describe the wire format.
                headers = [(k, v) for k, v in response.headers.multi_items()
                           if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}]
                return httpx.Response(response.status_code, headers=headers, content=bytes(body[:MAX_BYTES]),
                                      request=response.request)
            if time.monotonic() > deadline:
                return None
        return None                                   # too many redirects
    except (httpx.HTTPError, UnsafeURL):
        return None


def _schema_types(soup: BeautifulSoup) -> set[str]:
    types: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            t = node.get("@type")
            if isinstance(t, str):
                types.add(t)
            elif isinstance(t, list):
                types.update(x for x in t if isinstance(x, str))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.string or ""))
        except ValueError:
            continue
    return types


# Each check as the plain question a business owner would ask (shown on the free report).
CHECK_QUESTIONS = {
    "AI search bots allowed in robots.txt": "Can AI search assistants crawl your site?",
    "AI training bots allowed": "Can AI models learn about your brand from your site?",
    "llms.txt present": "Do you give AI a summary file (llms.txt)?",
    "XML sitemap": "Can AI find all your pages through a sitemap?",
    "Schema.org JSON-LD present": "Is your business described in structured data?",
    "FAQ schema or Q&A headings": "Do you answer customer questions directly on the page?",
    "Server-rendered text (no JS needed)": "Can AI read your content without running JavaScript?",
    "Single clear H1": "Does the page have one clear main heading?",
    "Logical sub-headings (H2/H3)": "Is your content split into clear sections?",
    "Lists or tables": "Do you use lists or tables that AI can quote?",
    "Statistics & concrete facts": "Do you back your claims with numbers and facts?",
    "Cites external sources": "Do you cite trusted outside sources?",
    "Author / expert attribution": "Does AI know who the expert behind the content is?",
    "Freshness date shown": "Does AI know how recent your content is?",
    "Title tag (30–65 chars)": "Is your page title the right length?",
    "Meta description (70–160 chars)": "Is your page summary (meta description) the right length?",
    "HTTPS": "Is your site served securely over HTTPS?",
}


def summarise(checks: list[dict]) -> list[dict]:
    """Group checks by category (in audit order) with points earned vs available."""
    cats: dict[str, dict] = {}
    for c in checks:
        cat = cats.setdefault(c["category"], {"name": c["category"], "checks": [], "got": 0, "total": 0, "passed": 0})
        cat["checks"].append({**c, "question": CHECK_QUESTIONS.get(c["name"], c["name"])})
        cat["total"] += c["weight"]
        if c["passed"]:
            cat["got"] += c["weight"]
            cat["passed"] += 1
    return list(cats.values())


HIDDEN_STYLE = re.compile(r"(?i)(display\s*:\s*none|visibility\s*:\s*hidden)")


def _strip_hidden(soup: BeautifulSoup) -> None:
    """Remove what a visitor can't see: hidden elements, templates and noscript fallbacks.

    Pages sometimes hide keyword-stuffed text or instructions aimed at AI models; neither should count
    towards a check or be quoted to the report writer. (Hiding by CSS class can't be seen without running
    the page's stylesheets, so inline styles and attributes are what we can catch.)
    """
    for tag in soup(["template", "noscript"]):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.decomposed:
            continue
        if (tag.has_attr("hidden") or str(tag.get("aria-hidden", "")).lower() == "true"
                or HIDDEN_STYLE.search(str(tag.get("style", "")))):
            tag.decompose()


def audit(url: str, public: bool = False) -> dict:
    if "://" not in url:
        url = "https://" + url
    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    checks: list[dict] = []

    def add(category, name, passed, weight, detail, fix=""):
        checks.append({"category": category, "name": name, "passed": bool(passed),
                       "weight": weight, "detail": detail, "fix": "" if passed else fix})

    with _client(public) as client:                    # exactly MAX_FETCHES fetches
        page = fetch(client, url)
        robots = fetch(client, origin + "/robots.txt")
        llms = fetch(client, origin + "/llms.txt")
        sitemap = fetch(client, origin + "/sitemap.xml")

    if page is None or page.status_code >= 400:
        return {"url": url, "score": 0, "checks": [], "bots": {}, "page_text": "",
                "error": f"Could not fetch page ({page.status_code if page is not None else 'no response'})"}

    # ---- Crawler access
    bots = {}
    rp = RobotFileParser()
    if robots is not None and robots.status_code == 200:
        rp.parse(robots.text.splitlines())
        for bot in AI_BOTS:
            bots[bot] = rp.can_fetch(bot, url)
    else:
        bots = {bot: True for bot in AI_BOTS}
    blocked_search = [b for b in SEARCH_BOTS if not bots.get(b)]
    blocked_all = [b for b, ok in bots.items() if not ok]
    add("Crawler access", "AI search bots allowed in robots.txt", not blocked_search, 15,
        "Blocked: " + ", ".join(blocked_search) if blocked_search else "All AI search/answer bots can crawl this page",
        "Allow OAI-SearchBot, Claude-SearchBot, PerplexityBot etc. in robots.txt – blocking them removes you from AI answers.")
    blocked_train = [b for b in blocked_all if b not in SEARCH_BOTS]
    add("Crawler access", "AI training bots allowed", not blocked_train, 5,
        "Blocked: " + ", ".join(blocked_train) if blocked_train else "No AI training bots blocked",
        "Consider allowing GPTBot / ClaudeBot / Google-Extended so models learn about the brand (business decision).")
    add("Crawler access", "llms.txt present", llms is not None and llms.status_code == 200 and len(llms.text) > 50, 6,
        "Found /llms.txt" if llms is not None and llms.status_code == 200 else "No /llms.txt",
        "Publish an /llms.txt file (use the generator in this tool) summarising the site for LLMs.")
    add("Crawler access", "XML sitemap", sitemap is not None and sitemap.status_code == 200 and "<" in sitemap.text, 4,
        "Found /sitemap.xml" if sitemap is not None and sitemap.status_code == 200 else "No /sitemap.xml at root",
        "Publish a sitemap.xml and reference it in robots.txt.")

    # ---- Page content
    soup = BeautifulSoup(page.text, "html.parser")
    schema = _schema_types(soup)
    _strip_hidden(soup)       # hidden text must not pass checks or reach the AI report (item 16)
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    meta_desc = soup.find("meta", attrs={"name": "description"})
    meta_desc = (meta_desc.get("content") or "").strip() if meta_desc else ""
    h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    h2s = [h.get_text(" ", strip=True) for h in soup.find_all(["h2", "h3"])]
    question_heads = [h for h in h2s if h.endswith("?") or re.match(r"(?i)^(what|how|why|when|which|who|can|does|is|are)\b", h)]
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
    words = len(text.split())
    stats = len(re.findall(
        r"[$€£₹]\s?\d[\d,.]*|\b\d+(?:\.\d+)?\s?(?:%|percent|x\b|million|billion|k\b|stars?|years?|customers|clients|patients|users|reviews)"
        r"|\b\d{1,3}(?:,\d{3})+\b|\b(?:19|20)\d{2}\b", text, re.I))
    lists_tables = len(soup.find_all(["ul", "ol", "table"]))
    page_host = urlparse(str(page.url)).netloc
    outbound = {urlparse(urljoin(str(page.url), a["href"])).netloc for a in soup.find_all("a", href=True)}
    outbound = {h for h in outbound if h and h != page_host}
    author = soup.find(attrs={"rel": "author"}) or soup.find("meta", attrs={"name": "author"}) or "Person" in schema
    dated = "dateModified" in page.text or "datePublished" in page.text or soup.find("time") or soup.find("meta", attrs={"property": "article:modified_time"}) or \
        re.search(r"(?i)(updated|published)\s*(on)?\s*:?\s*\w+\s+\d{1,2},?\s+20\d\d", text)

    missing = sorted({"Organization", "FAQPage"} - schema) if not schema & {"Organization", "LocalBusiness"} else \
        sorted({"FAQPage"} - schema)
    add("Structured data", "Schema.org JSON-LD present", bool(schema), 10,
        "Types: " + (", ".join(sorted(schema)) or "none") + (f" · consider adding: {', '.join(missing)}" if schema and missing else ""),
        "Add JSON-LD (Organization, Product/Service, FAQPage, Article) so engines can extract facts reliably.")
    add("Structured data", "FAQ schema or Q&A headings", "FAQPage" in schema or len(question_heads) >= 2, 8,
        f"{len(question_heads)} question-style headings" + (", FAQPage schema" if "FAQPage" in schema else ""),
        "Add an FAQ section with real customer questions as headings and direct 40–60 word answers.")
    add("Content", "Server-rendered text (no JS needed)", words >= 300, 10,
        f"{words} words visible in raw HTML",
        "Most AI crawlers don't run JavaScript. Render the main content server-side and aim for 600+ words on key pages.")
    add("Content", "Single clear H1", len(h1s) == 1, 4, f"{len(h1s)} H1 tag(s): {h1s[:2]}",
        "Use exactly one descriptive H1 that states what the page is about.")
    add("Content", "Logical sub-headings (H2/H3)", len(h2s) >= 3, 5, f"{len(h2s)} sub-headings",
        "Break content into sections with descriptive H2/H3 headings – LLMs quote section-level chunks.")
    add("Content", "Lists or tables", lists_tables >= 1, 4, f"{lists_tables} lists/tables",
        "Use bullet lists, comparison tables and step lists – they are heavily quoted in AI answers.")
    add("Content", "Statistics & concrete facts", stats >= 3, 7, f"{stats} numeric facts found",
        "Add specific numbers (prices, years, % results, customer counts). Facts with numbers get cited more.")
    add("Content", "Cites external sources", len(outbound) >= 2, 4, f"{len(outbound)} external domains linked",
        "Link to authoritative sources (studies, standards, press) to signal trustworthiness.")
    add("Trust (E-E-A-T)", "Author / expert attribution", author, 5, "Author signal found" if author else "No author signal",
        "Show the author or expert behind content with a bio and Person schema.")
    add("Trust (E-E-A-T)", "Freshness date shown", dated, 4, "Date signal found" if dated else "No published/updated date",
        "Show 'Last updated' dates; AI engines prefer fresh content.")
    add("Metadata", "Title tag (30–65 chars)", 30 <= len(title) <= 65, 3, f"{len(title)} chars: {title[:80]}",
        "Write a 30–65 character title with the brand and primary topic.")
    add("Metadata", "Meta description (70–160 chars)", 70 <= len(meta_desc) <= 160, 3, f"{len(meta_desc)} chars",
        "Write a 70–160 character meta description summarising the page's answer.")
    add("Metadata", "HTTPS", str(page.url).startswith("https://"), 3, str(page.url), "Serve the site over HTTPS.")

    total = sum(c["weight"] for c in checks)
    got = sum(c["weight"] for c in checks if c["passed"])
    return {
        "url": str(page.url),
        "score": round(100 * got / total),
        "checks": checks,
        "bots": bots,
        "title": title,
        "schema": sorted(schema),
        "page_text": text[:12000],
        "links": sorted({urljoin(str(page.url), a["href"]).split("#")[0]
                         for a in BeautifulSoup(page.text, "html.parser").find_all("a", href=True)
                         if urlparse(urljoin(str(page.url), a["href"])).netloc == page_host})[:60],
        "meta_description": meta_desc,
    }


def generate_llms_txt(brand: str, description: str, audit_data: dict) -> str:
    lines = [f"# {brand}", "", f"> {description or audit_data.get('meta_description') or 'Add a one-paragraph summary of the business.'}", ""]
    lines += ["## Key pages", ""]
    for link in audit_data.get("links", [])[:30]:
        path = urlparse(link).path.strip("/") or "Home"
        label = path.split("/")[-1].replace("-", " ").replace("_", " ").title()
        lines.append(f"- [{label}]({link})")
    lines += ["", "## Optional", "", f"- [Sitemap]({urlparse(audit_data['url']).scheme}://{urlparse(audit_data['url']).netloc}/sitemap.xml)"]
    return "\n".join(lines) + "\n"
