"""
SitePulse SEO Pro — Offline & Live Technical SEO Crawler, Sitemap/Schema.org Validator & Broken-Link Engine.

Zero external dependencies (100% Python stdlib):
  - Parses HTML5 documents for Title, Meta Description, Robots, Viewport, Canonical,
    OpenGraph, Twitter Cards, H1-H3 hierarchy, Images (missing alt / lazy-load),
    Internal/External links, JSON-LD Schema.org blocks, word count & thin-content checks.
  - Audits static site builds (directories or uploaded `.zip` bundles) + `sitemap.xml` + `robots.txt`:
    detects broken internal links, orphan pages, sitemap ghost URLs, duplicate titles/descriptions.
  - Optional polite live URL crawler with hard timeouts (max 8s/page) and page cap.
  - Exports CSV issue scorecards and auto-generated clean `sitemap.xml`.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict, deque
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple


class _SEOPageParser(HTMLParser):
    """Fast fault-tolerant HTML5 technical SEO extractor."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.in_h_tag: Optional[str] = None
        self.in_jsonld = False
        self.in_skip_text = False
        self.title_parts: List[str] = []
        self.h1s: List[str] = []
        self.h2s: List[str] = []
        self.h3s: List[str] = []
        self.h_buf: List[str] = []
        self.meta_desc: str = ""
        self.meta_robots: str = ""
        self.meta_viewport: str = ""
        self.canonical: str = ""
        self.og_tags: Dict[str, str] = {}
        self.twitter_tags: Dict[str, str] = {}
        self.links: List[Dict[str, str]] = []
        self.images: List[Dict[str, Any]] = []
        self.jsonld_blocks: List[str] = []
        self.jsonld_buf: List[str] = []
        self.text_words: List[str] = []
        self.lang: str = ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "html":
            self.lang = attr_map.get("lang", "").strip()
        elif t == "title":
            self.in_title = True
        elif t in ("h1", "h2", "h3"):
            self.in_h_tag = t
            self.h_buf = []
        elif t == "meta":
            name = attr_map.get("name", "").strip().lower()
            prop = attr_map.get("property", "").strip().lower()
            content = attr_map.get("content", "").strip()
            if name == "description" and not self.meta_desc:
                self.meta_desc = content
            elif name == "robots":
                self.meta_robots = content
            elif name == "viewport":
                self.meta_viewport = content
            if prop.startswith("og:"):
                self.og_tags[prop] = content
            if name.startswith("twitter:"):
                self.twitter_tags[name] = content
        elif t == "link":
            rel = attr_map.get("rel", "").strip().lower()
            href = attr_map.get("href", "").strip()
            if "canonical" in rel.split() and href:
                self.canonical = href
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self.links.append({"href": href, "rel": attr_map.get("rel", "").strip()})
        elif t == "img":
            src = attr_map.get("src", "").strip()
            alt = attr_map.get("alt")
            self.images.append(
                {
                    "src": src,
                    "has_alt": alt is not None and alt.strip() != "",
                    "loading": attr_map.get("loading", "").strip().lower(),
                }
            )
        elif t == "script":
            stype = attr_map.get("type", "").strip().lower()
            if stype == "application/ld+json":
                self.in_jsonld = True
                self.jsonld_buf = []
            self.in_skip_text = True
        elif t in ("style", "noscript", "svg"):
            self.in_skip_text = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self.in_title = False
        elif t == self.in_h_tag:
            txt = re.sub(r"\s+", " ", "".join(self.h_buf)).strip()
            if txt:
                if t == "h1":
                    self.h1s.append(txt)
                elif t == "h2":
                    self.h2s.append(txt)
                elif t == "h3":
                    self.h3s.append(txt)
            self.in_h_tag = None
            self.h_buf = []
        elif t == "script":
            if self.in_jsonld:
                self.jsonld_blocks.append("".join(self.jsonld_buf).strip())
                self.in_jsonld = False
                self.jsonld_buf = []
            self.in_skip_text = False
        elif t in ("style", "noscript", "svg"):
            self.in_skip_text = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_h_tag:
            self.h_buf.append(data)
        if self.in_jsonld:
            self.jsonld_buf.append(data)
        elif not self.in_skip_text and not self.in_title:
            words = re.findall(r"[A-Za-z0-9\u00C0-\u024F\u1E00-\u1EFF]{2,}", data)
            self.text_words.extend(words)


def analyze_html_page(
    html_text: str,
    page_path: str,
    status_code: int = 200,
) -> Dict[str, Any]:
    """Run deep single-page technical SEO, accessibility, OpenGraph, and JSON-LD audit."""
    parser = _SEOPageParser()
    parser.feed(html_text or "")

    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    meta_desc = parser.meta_desc
    word_count = len(parser.text_words)
    issues: List[Dict[str, str]] = []

    def add_issue(severity: str, code: str, detail: str, fix: str) -> None:
        issues.append({"page": page_path, "severity": severity, "code": code, "detail": detail, "fix": fix})

    if status_code >= 400:
        add_issue("CRITICAL", "HTTP_ERROR", f"Page returned HTTP {status_code}.", "Fix route or add 301 redirect.")

    # Title checks
    if not title:
        add_issue("CRITICAL", "MISSING_TITLE", "Missing <title> tag.", "Add a unique 30-60 character title.")
    elif len(title) < 20:
        add_issue("MEDIUM", "SHORT_TITLE", f"Title too short ({len(title)} chars).", "Expand title to 30-60 characters with primary keyword.")
    elif len(title) > 65:
        add_issue("MEDIUM", "LONG_TITLE", f"Title exceeds SERP truncation limit ({len(title)} chars).", "Trim title under 60 characters.")

    # Meta description
    if not meta_desc:
        add_issue("HIGH", "MISSING_META_DESC", "Missing <meta name='description'>.", "Write a compelling 120-155 character meta description.")
    elif len(meta_desc) < 50:
        add_issue("LOW", "SHORT_META_DESC", f"Meta description is short ({len(meta_desc)} chars).", "Expand to 120-155 characters.")
    elif len(meta_desc) > 165:
        add_issue("LOW", "LONG_META_DESC", f"Meta description exceeds 165 chars ({len(meta_desc)}).", "Trim under 155 characters.")

    # Headings
    if len(parser.h1s) == 0:
        add_issue("HIGH", "MISSING_H1", "No <h1> heading found on page.", "Add exactly one primary <h1> matching user search intent.")
    elif len(parser.h1s) > 1:
        add_issue("MEDIUM", "MULTIPLE_H1", f"Found {len(parser.h1s)} <h1> tags.", "Keep a single primary <h1> and demote secondary headings to <h2>.")

    # Canonical / Viewport / Lang
    if not parser.canonical:
        add_issue("HIGH", "MISSING_CANONICAL", "Missing <link rel='canonical'>.", "Add self-referencing canonical URL to prevent duplicate indexing.")
    if not parser.meta_viewport:
        add_issue("HIGH", "MISSING_VIEWPORT", "Missing mobile viewport meta tag.", "Add <meta name='viewport' content='width=device-width, initial-scale=1'>.")
    if not parser.lang:
        add_issue("LOW", "MISSING_HTML_LANG", "Missing lang attribute on <html>.", "Set <html lang='en'> (or target locale).")

    # OpenGraph
    missing_og = [k for k in ("og:title", "og:description", "og:image") if k not in parser.og_tags]
    if missing_og:
        add_issue("MEDIUM", "INCOMPLETE_OPENGRAPH", f"Missing OpenGraph tags: {', '.join(missing_og)}.", "Add og:title, og:description, and og:image for social sharing CTR.")

    # Images alt text
    imgs_missing_alt = [img["src"] for img in parser.images if not img["has_alt"]]
    if imgs_missing_alt:
        add_issue(
            "MEDIUM",
            "IMAGES_MISSING_ALT",
            f"{len(imgs_missing_alt)} of {len(parser.images)} images missing alt text.",
            "Add descriptive alt attributes for accessibility and Google Image indexing.",
        )

    # JSON-LD Schema.org validation
    valid_schemas: List[str] = []
    invalid_jsonld = 0
    for block in parser.jsonld_blocks:
        try:
            obj = json.loads(block)
            if isinstance(obj, dict):
                if "@context" not in obj or "@type" not in obj:
                    add_issue("HIGH", "INCOMPLETE_JSONLD", "JSON-LD block missing @context or @type.", "Include valid Schema.org @context and @type.")
                else:
                    valid_schemas.append(str(obj["@type"]))
            elif isinstance(obj, list):
                valid_schemas.extend(str(x.get("@type", "Thing")) for x in obj if isinstance(x, dict))
        except json.JSONDecodeError as exc:
            invalid_jsonld += 1
            add_issue("CRITICAL", "INVALID_JSONLD", f"Malformed JSON-LD structured data ({exc.msg}).", "Fix JSON syntax in <script type='application/ld+json'>.")

    # Thin content check
    if word_count < 120:
        add_issue("MEDIUM", "THIN_CONTENT", f"Low indexable word count ({word_count} words).", "Expand page with substantive copy (>= 300 words for landing/blog pages).")

    if "noindex" in parser.meta_robots.lower():
        add_issue("INFO", "NOINDEX_DIRECTIVE", f"Robots directive contains noindex ({parser.meta_robots}).", "Verify noindex is intentional for this route.")

    # Page Score (0-100)
    penalties = {"CRITICAL": 22, "HIGH": 12, "MEDIUM": 6, "LOW": 3, "INFO": 0}
    score = max(0, 100 - sum(penalties.get(i["severity"], 0) for i in issues))

    return {
        "page": page_path,
        "status_code": status_code,
        "score": score,
        "title": title,
        "title_len": len(title),
        "meta_description": meta_desc,
        "meta_description_len": len(meta_desc),
        "canonical": parser.canonical,
        "h1_count": len(parser.h1s),
        "h1_primary": parser.h1s[0] if parser.h1s else "",
        "word_count": word_count,
        "image_count": len(parser.images),
        "images_missing_alt": len(imgs_missing_alt),
        "link_count": len(parser.links),
        "links": parser.links,
        "og_tags": parser.og_tags,
        "valid_schemas": valid_schemas,
        "invalid_jsonld": invalid_jsonld,
        "issues": issues,
    }


def parse_sitemap_xml(xml_text: str) -> List[str]:
    """Extract normalized paths from standard sitemap.xml."""
    urls: List[str] = []
    try:
        root = ET.fromstring(xml_text.strip())
        for elem in root.iter():
            if elem.tag.endswith("loc") and elem.text:
                urls.append(elem.text.strip())
    except ET.ParseError:
        pass
    return urls


def _normalize_rel_route(path_str: str) -> str:
    clean = path_str.split("#", 1)[0].split("?", 1)[0].strip()
    if not clean or clean == "/":
        return "/index.html"
    if not clean.startswith("/"):
        clean = "/" + clean
    if clean.endswith("/"):
        clean += "index.html"
    return clean


def _resolve_local_href(current_page: str, href: str) -> Optional[str]:
    h = href.strip()
    if not h or h.startswith(("#", "mailto:", "tel:", "javascript:", "http://", "https://", "//")):
        return None
    h = h.split("#", 1)[0].split("?", 1)[0]
    if not h:
        return None
    base_dir = str(Path(current_page).parent).replace("\\", "/")
    if not base_dir.startswith("/"):
        base_dir = "/" + base_dir
    if h.startswith("/"):
        joined = h
    else:
        joined = urllib.parse.urljoin(base_dir.rstrip("/") + "/", h)
    return _normalize_rel_route(joined)


def _finalize_site_audit(
    site_label: str,
    pages: List[Dict[str, Any]],
    known_routes: Set[str],
    sitemap_urls: List[str],
    has_robots: bool,
    robots_text: str,
) -> Dict[str, Any]:
    """Cross-page audit: broken internal links, duplicate titles/descriptions, orphan pages, sitemap ghosts."""
    site_issues: List[Dict[str, str]] = []
    for p in pages:
        site_issues.extend(p["issues"])

    # Duplicate titles & meta descriptions
    title_map: Dict[str, List[str]] = defaultdict(list)
    desc_map: Dict[str, List[str]] = defaultdict(list)
    for p in pages:
        if p["title"]:
            title_map[p["title"].lower()].append(p["page"])
        if p["meta_description"]:
            desc_map[p["meta_description"].lower()].append(p["page"])

    for t_val, p_list in title_map.items():
        if len(p_list) > 1:
            site_issues.append(
                {
                    "page": ", ".join(p_list),
                    "severity": "HIGH",
                    "code": "DUPLICATE_TITLE",
                    "detail": f"Duplicate <title> shared across {len(p_list)} pages.",
                    "fix": "Write a distinct, keyword-targeted title for each URL.",
                }
            )
    for d_val, p_list in desc_map.items():
        if len(p_list) > 1:
            site_issues.append(
                {
                    "page": ", ".join(p_list),
                    "severity": "MEDIUM",
                    "code": "DUPLICATE_META_DESC",
                    "detail": f"Duplicate meta description shared across {len(p_list)} pages.",
                    "fix": "Differentiate meta descriptions to improve SERP click-through rate.",
                }
            )

    # Internal broken links & inbound link counts
    broken_links: List[Dict[str, str]] = []
    inbound_counts: Counter[str] = Counter()
    for p in pages:
        for lnk in p["links"]:
            target = _resolve_local_href(p["page"], lnk["href"])
            if target is None:
                continue
            alt_target = target + ".html" if not Path(target).suffix else target
            alt_index = target.rstrip("/") + "/index.html"
            if target in known_routes:
                inbound_counts[target] += 1
            elif alt_target in known_routes:
                inbound_counts[alt_target] += 1
            elif alt_index in known_routes:
                inbound_counts[alt_index] += 1
            else:
                broken_links.append({"source": p["page"], "href": lnk["href"], "resolved": target})
                site_issues.append(
                    {
                        "page": p["page"],
                        "severity": "CRITICAL",
                        "code": "BROKEN_INTERNAL_LINK",
                        "detail": f"Broken internal link '{lnk['href']}' -> target '{target}' not found.",
                        "fix": "Update href to a valid route or add a 301 redirect.",
                    }
                )

    # Sitemap cross-check (Orphan pages vs Ghost URLs)
    sitemap_routes: Set[str] = set()
    for u in sitemap_urls:
        parsed = urllib.parse.urlparse(u)
        sitemap_routes.add(_normalize_rel_route(parsed.path))

    orphan_pages: List[str] = []
    sitemap_ghosts: List[str] = []
    if sitemap_routes:
        for r in sorted(known_routes):
            if r.endswith(".html") and r not in sitemap_routes:
                orphan_pages.append(r)
                site_issues.append(
                    {
                        "page": r,
                        "severity": "MEDIUM",
                        "code": "ORPHAN_NOT_IN_SITEMAP",
                        "detail": f"Page '{r}' exists on disk but is missing from sitemap.xml.",
                        "fix": "Add URL to sitemap.xml or mark with noindex if private.",
                    }
                )
        for sr in sorted(sitemap_routes):
            if sr not in known_routes and (sr + ".html") not in known_routes:
                sitemap_ghosts.append(sr)
                site_issues.append(
                    {
                        "page": sr,
                        "severity": "HIGH",
                        "code": "SITEMAP_GHOST_URL",
                        "detail": f"Sitemap lists '{sr}' which does not exist in the site build.",
                        "fix": "Remove dead URL from sitemap.xml to preserve crawl budget.",
                    }
                )
    else:
        site_issues.append(
            {
                "page": "/sitemap.xml",
                "severity": "HIGH",
                "code": "MISSING_SITEMAP",
                "detail": "No sitemap.xml found in site root.",
                "fix": "Generate and submit sitemap.xml to Google Search Console.",
            }
        )

    if not has_robots:
        site_issues.append(
            {
                "page": "/robots.txt",
                "severity": "MEDIUM",
                "code": "MISSING_ROBOTS_TXT",
                "detail": "No robots.txt found in site root.",
                "fix": "Add robots.txt declaring Sitemap location and crawl rules.",
            }
        )
    elif "disallow: /" in robots_text.lower() and "disallow: /admin" not in robots_text.lower():
        for ln in robots_text.splitlines():
            if ln.strip().lower() == "disallow: /":
                site_issues.append(
                    {
                        "page": "/robots.txt",
                        "severity": "CRITICAL",
                        "code": "ROBOTS_BLOCKS_ALL",
                        "detail": "robots.txt contains 'Disallow: /' blocking all search engines!",
                        "fix": "Remove global Disallow: / rule immediately before production launch.",
                    }
                )
                break

    sev_counts = Counter(i["severity"] for i in site_issues)
    avg_page_score = sum(p["score"] for p in pages) / len(pages) if pages else 0.0
    cross_penalty = min(30.0, len(broken_links) * 8.0 + len(sitemap_ghosts) * 5.0 + len(orphan_pages) * 3.0)
    overall_score = round(max(0.0, min(100.0, avg_page_score - cross_penalty)), 1)
    grade = "A" if overall_score >= 90 else "B" if overall_score >= 75 else "C" if overall_score >= 60 else "D"

    # Strip raw links list from summary rows to keep JSON lean
    clean_pages = [{k: v for k, v in p.items() if k != "links"} for p in pages]
    return {
        "site": site_label,
        "pages_audited": len(pages),
        "overall_seo_score": overall_score,
        "grade": grade,
        "severity_counts": dict(sev_counts),
        "total_issues": len(site_issues),
        "broken_internal_links": broken_links,
        "orphan_pages": orphan_pages,
        "sitemap_ghost_urls": sitemap_ghosts,
        "has_robots_txt": has_robots,
        "sitemap_url_count": len(sitemap_urls),
        "pages": clean_pages,
        "issues": site_issues,
    }


def audit_local_directory(site_dir: Path | str) -> Dict[str, Any]:
    """Audit a complete static website build folder (HTML + sitemap.xml + robots.txt)."""
    root = Path(site_dir).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {root}")

    pages: List[Dict[str, Any]] = []
    known_routes: Set[str] = set()
    sitemap_urls: List[str] = []
    has_robots = False
    robots_text = ""

    for f in sorted(root.rglob("*")):
        if not f.is_file():
            continue
        rel = "/" + f.relative_to(root).as_posix()
        known_routes.add(rel)
        if f.name.lower() == "sitemap.xml":
            sitemap_urls.extend(parse_sitemap_xml(f.read_text(encoding="utf-8", errors="replace")))
        elif f.name.lower() == "robots.txt":
            has_robots = True
            robots_text = f.read_text(encoding="utf-8", errors="replace")
        elif f.suffix.lower() in (".html", ".htm"):
            html_txt = f.read_text(encoding="utf-8", errors="replace")
            pages.append(analyze_html_page(html_txt, rel))

    return _finalize_site_audit(root.name, pages, known_routes, sitemap_urls, has_robots, robots_text)


def audit_zip_bundle_bytes(raw_zip: bytes, bundle_name: str = "site.zip") -> Dict[str, Any]:
    """Audit an uploaded `.zip` archive of HTML files, sitemap.xml, and robots.txt in memory."""
    pages: List[Dict[str, Any]] = []
    known_routes: Set[str] = set()
    sitemap_urls: List[str] = []
    has_robots = False
    robots_text = ""

    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        names = [n for n in zf.namelist() if not n.endswith("/") and "__MACOSX" not in n]
        # Strip single top-level wrapper folder if present
        top_dirs = {n.split("/")[0] for n in names if "/" in n}
        strip_prefix = (next(iter(top_dirs)) + "/") if len(top_dirs) == 1 and all(n.startswith(next(iter(top_dirs)) + "/") for n in names) else ""

        for name in sorted(names):
            norm = name[len(strip_prefix) :] if strip_prefix else name
            rel = "/" + norm.lstrip("/")
            known_routes.add(rel)
            base_low = Path(norm).name.lower()
            if base_low == "sitemap.xml":
                sitemap_urls.extend(parse_sitemap_xml(zf.read(name).decode("utf-8", errors="replace")))
            elif base_low == "robots.txt":
                has_robots = True
                robots_text = zf.read(name).decode("utf-8", errors="replace")
            elif Path(norm).suffix.lower() in (".html", ".htm"):
                html_txt = zf.read(name).decode("utf-8", errors="replace")
                pages.append(analyze_html_page(html_txt, rel))

    return _finalize_site_audit(bundle_name, pages, known_routes, sitemap_urls, has_robots, robots_text)


def audit_live_url(start_url: str, max_pages: int = 10, timeout: float = 8.0) -> Dict[str, Any]:
    """Politely crawl up to `max_pages` same-origin HTML pages with hard per-request timeout."""
    parsed_start = urllib.parse.urlparse(start_url)
    if parsed_start.scheme not in ("http", "https") or not parsed_start.netloc:
        raise ValueError("start_url must be a valid http(s):// URL")
    origin = f"{parsed_start.scheme}://{parsed_start.netloc}"
    ua = {"User-Agent": "SitePulseSEOPro/1.0 (+technical-audit)"}

    def _fetch(u: str) -> Tuple[int, str]:
        req = urllib.request.Request(u, headers=ua, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return int(r.status), r.read(1_500_000).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return int(e.code), ""
        except Exception:
            return 0, ""

    rb_code, rb_txt = _fetch(f"{origin}/robots.txt")
    sm_code, sm_txt = _fetch(f"{origin}/sitemap.xml")
    sitemap_urls = parse_sitemap_xml(sm_txt) if sm_code == 200 else []

    queue: deque[str] = deque([start_url])
    visited: Set[str] = set()
    pages: List[Dict[str, Any]] = []
    known_routes: Set[str] = set()

    while queue and len(visited) < max_pages:
        curr = queue.popleft()
        if curr in visited:
            continue
        visited.add(curr)
        code, body = _fetch(curr)
        rel = _normalize_rel_route(urllib.parse.urlparse(curr).path)
        known_routes.add(rel)
        page_rep = analyze_html_page(body, rel, status_code=code if code else 599)
        pages.append(page_rep)
        for lnk in page_rep["links"]:
            joined = urllib.parse.urljoin(curr, lnk["href"]).split("#", 1)[0]
            jp = urllib.parse.urlparse(joined)
            if jp.netloc == parsed_start.netloc and joined not in visited and len(visited) + len(queue) < max_pages * 2:
                if not re.search(r"\.(png|jpg|jpeg|gif|svg|webp|pdf|css|js|zip)$", jp.path, re.I):
                    queue.append(joined)

    return _finalize_site_audit(origin, pages, known_routes, sitemap_urls, rb_code == 200, rb_txt)


def generate_clean_sitemap_xml(base_url: str, audit_result: Dict[str, Any]) -> str:
    """Generate a valid Google-compliant sitemap.xml from all 200-OK audited pages."""
    root_url = base_url.rstrip("/")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for p in audit_result.get("pages", []):
        if int(p.get("status_code", 200)) == 200:
            route = p["page"]
            if route == "/index.html":
                route = "/"
            lines.append(f"  <url><loc>{root_url}{route}</loc></url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def export_issues_csv_bytes(audit_result: Dict[str, Any]) -> bytes:
    buf = io.StringIO()
    fields = ["severity", "code", "page", "detail", "fix"]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for iss in audit_result.get("issues", []):
        writer.writerow(iss)
    return buf.getvalue().encode("utf-8")
