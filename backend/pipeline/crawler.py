"""Async Crawl4AI + public review & business website discovery with provenance logging."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import html
import logging
import os
import re
from typing import Any
from urllib.parse import quote_plus, unquote, urljoin, urlparse

from bs4 import BeautifulSoup
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
import duckdb
import httpx
from rapidfuzz import fuzz

from backend.config import Settings, get_settings
from backend.pipeline.normalize import normalize_city, normalize_legal_name

os.environ.setdefault("CRAWL4AI_NO_CLOUD_NOTICE", "1")
logger = logging.getLogger(__name__)

_SKIP_DOMAINS = {
    "yahoo.com",
    "search.yahoo.com",
    "here.com",
    "brave.com",
    "search.brave.com",
    "google.com",
    "maps.google.com",
    "bing.com",
    "duckduckgo.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "tiktok.com",
    "yelp.com",
    "bbb.org",
    "bbbaihub.org",
    "bbbmarketplacetrust.org",
    "mapquest.com",
    "yellowpages.com",
    "whitepages.com",
    "manta.com",
    "dnb.com",
    "opencorporates.com",
    "bizapedia.com",
    "texascomptroller.gov",
    "comptroller.texas.gov",
    "angi.com",
    "homeadvisor.com",
    "thumbtack.com",
    "nextdoor.com",
    "chamberofcommerce.com",
    "propublica.org",
    "federalpay.org",
    "pppreports.com",
    "pandemicoversight.gov",
    "reddit.com",
    "w3.org",
    "schema.org",
    "cloudfront.net",
    "googleapis.com",
    "gstatic.com",
    "zoominfo.com",
    "rocketreach.co",
    "bloomberg.com",
    "wikipedia.org",
    "porch.com",
    "houzz.com",
}

_INTERNAL_PAGE_KEYWORDS = (
    "about",
    "our-story",
    "story",
    "history",
    "family",
    "team",
    "founder",
    "leadership",
    "management",
    "our-company",
    "company",
    "who-we-are",
    "bio",
    "reviews",
    "testimonials",
)

_HIGH_SIGNAL_KEYWORDS = (
    "founded",
    "since 19",
    "since 18",
    "family",
    "owner",
    "president",
    "founder",
    "generation",
    "retire",
    "retirement",
    "years",
    "serving",
    "history",
    "son",
    "daughter",
    "wife",
    "husband",
    "operated",
    "experience",
    "schedule",
    "delay",
    "callback",
    "wait",
    "busy",
    "staff",
)

_MD_IMG_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_WS_RE = re.compile(r"\s+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = _HTML_TAG_RE.sub(" ", txt)
    txt = _MD_IMG_RE.sub(" ", txt)
    txt = _MD_LINK_RE.sub(r"\1", txt)
    txt = txt.replace("*", "").replace("#", "").replace("`", "")
    return _WS_RE.sub(" ", txt).strip()


def _snippet_hash(entity_id: str, source_type: str, text: str) -> str:
    seed = f"{entity_id}|{source_type}|{text.strip()}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


_NOISE_PHRASES = (
    "cookie policy",
    "these cookies",
    "necessary for the site",
    "personally identifiable information",
    "privacy policy",
    "all rights reserved",
    "terms of service",
    "javascript is disabled",
    "skip to content",
    "accept all cookies",
    "manage consent",
    "consenting to these technologies",
    "technical storage or access",
    "browsing behavior or unique ids",
    "functional always active",
    "select page",
    "file a complaint",
    "leave a review",
    "future home of something quite cool",
    "log in to launch this site",
    "domain is parked",
    "coming soon",
)


def _extract_paragraphs(markdown: str, max_paragraphs: int = 8, *, min_len: int = 75) -> list[str]:
    """Split markdown into clean, non-boilerplate informational paragraphs."""
    if not markdown:
        return []
    # Split on single or double newlines so single-newline WordPress/React sites don't clump
    # cookie banners together with actual company history/about copy.
    raw_lines = re.split(r"\n+", markdown)
    scored: list[tuple[int, str]] = []
    seen: set[str] = set()

    for line in raw_lines:
        stripped = line.lstrip()
        if not stripped or stripped.startswith(("![", "|", "---", "```")):
            continue
        cleaned = _clean_text(line)
        if len(cleaned) < min_len or len(cleaned) > 950:
            continue
        low = cleaned.lower()
        if any(noise in low for noise in _NOISE_PHRASES):
            continue
        sig_key = cleaned[:80].lower()
        if sig_key in seen:
            continue
        seen.add(sig_key)

        kw_hits = sum(1 for kw in _HIGH_SIGNAL_KEYWORDS if kw in low)
        length_bonus = 1 if 120 <= len(cleaned) <= 650 else 0
        scored.append((kw_hits * 3 + length_bonus, cleaned))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [text for _, text in scored[:max_paragraphs]]


def _is_candidate_official_domain(url: str, company_norm_name: str) -> tuple[bool, int]:
    """Check if URL looks like a real company website rather than a directory/aggregator."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False, -1
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, -1
    host = parsed.netloc.lower().lstrip("www.")
    if any(host == d or host.endswith("." + d) for d in _SKIP_DOMAINS):
        return False, -1
    if parsed.path.lower().endswith((".pdf", ".jpg", ".png", ".svg", ".xml")):
        return False, -1

    tokens = [t.lower() for t in company_norm_name.split() if len(t) >= 3]
    host_clean = re.sub(r"[^a-z0-9]", "", host)
    token_hits = sum(1 for t in tokens if t in host_clean)
    return True, token_hits


async def _discover_bbb_api(
    client: httpx.AsyncClient,
    entity: dict[str, Any],
) -> tuple[str | None, list[dict[str, Any]]]:
    """Query BBB public search + customer reviews JSON API for verified reviews."""
    name = str(entity.get("display_name") or "").strip()
    city = str(entity.get("tx_city") or entity.get("ppp_city") or "").strip()
    state = str(entity.get("state") or "TX").strip()
    zip5 = str(entity.get("tx_zip5") or entity.get("ppp_zip5") or "").strip()

    snippets: list[dict[str, Any]] = []
    bbb_url: str | None = None

    try:
        search_resp = await client.get(
            "https://www.bbb.org/api/search",
            params={
                "find_country": "USA",
                "find_text": name,
                "find_loc": f"{city} {state}".strip(),
                "page": "1",
            },
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0.0.0 Safari/537.36"},
            timeout=12.0,
        )
        if search_resp.status_code != 200:
            return None, []
        results = search_resp.json().get("results") or []
    except Exception as exc:
        logger.debug("BBB search failed for %s: %s", name, exc)
        return None, []

    target_norm = normalize_legal_name(name)
    target_city = normalize_city(city)
    best_item: dict[str, Any] | None = None
    best_score = 0.0

    for item in results[:8]:
        if str(item.get("state") or "").upper() != state.upper():
            continue
        bname = _clean_text(str(item.get("businessName") or ""))
        cand_norm = normalize_legal_name(bname)
        sim = fuzz.token_set_ratio(target_norm, cand_norm) / 100.0
        cand_city = normalize_city(str(item.get("city") or ""))
        cand_zip = str(item.get("postalcode") or "")[:5]
        city_match = bool(target_city and cand_city and target_city == cand_city)
        zip_match = bool(zip5 and cand_zip and zip5 == cand_zip)

        if sim >= 0.78 and (city_match or zip_match):
            score = sim + (0.05 if zip_match else 0.0)
            if score > best_score:
                best_score = score
                best_item = item

    if best_item is None:
        return None, []

    report_path = best_item.get("reportUrl") or ""
    if report_path:
        bbb_url = urljoin("https://www.bbb.org", report_path)

    business_id = str(best_item.get("businessId") or "").strip()
    bbb_id = str(best_item.get("bbbId") or "").strip()
    if business_id and bbb_id and bbb_url:
        reviews_url = f"{bbb_url.rstrip('/')}/customer-reviews"
        try:
            rev_resp = await client.get(
                "https://www.bbb.org/api/businessprofile/customerreviews",
                params={
                    "page": "1",
                    "pageSize": "12",
                    "businessId": business_id,
                    "bbbId": bbb_id,
                },
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0.0.0 Safari/537.36"},
                timeout=12.0,
            )
            if rev_resp.status_code == 200:
                for rev in (rev_resp.json().get("items") or []):
                    r_text = _clean_text(str(rev.get("text") or ""))
                    d = rev.get("date") or {}
                    pub_date = (
                        f"{d.get('year')}-{str(d.get('month', '01')).zfill(2)}-{str(d.get('day', '01')).zfill(2)}"
                        if d.get("year")
                        else ""
                    )
                    if len(r_text) >= 40:
                        snippets.append(
                            {
                                "source_type": "bbb_review",
                                "source_url": reviews_url,
                                "author": str(rev.get("displayName") or "Verified Customer"),
                                "published_at": pub_date,
                                "star_rating": float(rev["reviewStarRating"])
                                if rev.get("reviewStarRating") is not None
                                else None,
                                "text": r_text[:950],
                            }
                        )
                    for ext in rev.get("extendedText") or []:
                        if ext.get("isBusiness"):
                            rep_text = _clean_text(str(ext.get("text") or ""))
                            ed = ext.get("date") or {}
                            rep_date = (
                                f"{ed.get('year')}-{str(ed.get('month', '01')).zfill(2)}-{str(ed.get('day', '01')).zfill(2)}"
                                if ed.get("year")
                                else pub_date
                            )
                            if len(rep_text) >= 40:
                                snippets.append(
                                    {
                                        "source_type": "owner_reply",
                                        "source_url": reviews_url,
                                        "author": str(ext.get("title") or "Business Owner Response"),
                                        "published_at": rep_date,
                                        "star_rating": None,
                                        "text": rep_text[:950],
                                    }
                                )
        except Exception as exc:
            logger.debug("BBB customer reviews fetch failed for %s: %s", name, exc)

    return bbb_url, snippets


async def _crawl_bbb_profile_with_crawl4ai(
    crawler: AsyncWebCrawler,
    bbb_url: str,
    target_norm_name: str,
) -> tuple[str | None, list[dict[str, Any]]]:
    """Use Crawl4AI Chrome browser on BBB profile to bypass 403 and extract website + profile snippets."""
    run_cfg = CrawlerRunConfig(
        verbose=False,
        page_timeout=18000,
        wait_until="domcontentloaded",
        excluded_tags=["nav", "footer", "script", "style", "noscript"],
    )
    website_url: str | None = None
    snippets: list[dict[str, Any]] = []
    try:
        res = await crawler.arun(bbb_url, config=run_cfg)
        if not res.success:
            return None, []
        ext_links = (res.links or {}).get("external", []) if isinstance(res.links, dict) else []
        best_hits = -1
        for lk in ext_links:
            href = lk.get("href") if isinstance(lk, dict) else str(lk)
            if not href:
                continue
            ok, hits = _is_candidate_official_domain(href, target_norm_name)
            if ok and hits > best_hits:
                best_hits = hits
                website_url = href

        if res.markdown:
            for para in _extract_paragraphs(res.markdown, max_paragraphs=3):
                low = para.lower()
                if any(
                    kw in low
                    for kw in (
                        "business started",
                        "years in business",
                        "management",
                        "incorporated",
                        "owner",
                        "president",
                        "principal",
                        "services",
                        "founded",
                    )
                ):
                    snippets.append(
                        {
                            "source_type": "website_about",
                            "source_url": bbb_url,
                            "author": "BBB Business Profile",
                            "published_at": None,
                            "star_rating": None,
                            "text": para,
                        }
                    )
    except Exception as exc:
        logger.debug("Crawl4AI BBB profile failed for %s: %s", bbb_url, exc)
    return website_url, snippets


async def _discover_google_places(
    client: httpx.AsyncClient,
    entity: dict[str, Any],
    api_key: str,
) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """Optional Google Places API enrichment when GOOGLE_PLACES_API_KEY is configured."""
    name = str(entity.get("display_name") or "").strip()
    city = str(entity.get("tx_city") or entity.get("ppp_city") or "").strip()
    state = str(entity.get("state") or "TX").strip()
    query = f"{name} {city} {state}"
    snippets: list[dict[str, Any]] = []
    website_url: str | None = None
    maps_url: str | None = None

    try:
        search_resp = await client.post(
            "https://places.googleapis.com/v1/places:searchText",
            json={"textQuery": query, "maxResultCount": 1},
            headers={
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": "places.id,places.displayName,places.websiteUri,places.googleMapsUri,places.reviews",
            },
            timeout=15.0,
        )
        if search_resp.status_code != 200:
            return None, None, []
        places = search_resp.json().get("places") or []
        if not places:
            return None, None, []
        place = places[0]
        website_url = place.get("websiteUri")
        maps_url = place.get("googleMapsUri")
        for rev in place.get("reviews") or []:
            txt = _clean_text(((rev.get("text") or {}).get("text")) or "")
            if len(txt) >= 35:
                snippets.append(
                    {
                        "source_type": "google_review",
                        "source_url": maps_url or "https://maps.google.com",
                        "author": ((rev.get("authorAttribution") or {}).get("displayName")) or "Google Reviewer",
                        "published_at": str(rev.get("publishTime") or "")[:10],
                        "star_rating": float(rev["rating"]) if rev.get("rating") is not None else None,
                        "text": txt[:950],
                    }
                )
    except Exception as exc:
        logger.debug("Google Places lookup failed for %s: %s", name, exc)
    return website_url, maps_url, snippets


async def _discover_yahoo_urls(
    client: httpx.AsyncClient,
    entity: dict[str, Any],
) -> tuple[str | None, list[str], list[str]]:
    """Discover official website + direct subpages + public review URLs via Yahoo Search HTML."""
    name = str(entity.get("display_name") or "").strip()
    city = str(entity.get("tx_city") or entity.get("ppp_city") or "").strip()
    state = str(entity.get("state") or "TX").strip()
    target_norm = normalize_legal_name(name)

    query = quote_plus(f"{name} {city} {state}")
    try:
        resp = await client.get(
            f"https://search.yahoo.com/search?p={query}",
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            },
            timeout=15.0,
        )
        if resp.status_code != 200:
            return None, [], []
        encoded_urls = re.findall(r'RU=(https?%3a%2f%2f[^/&"\']+)', resp.text, re.IGNORECASE)
    except Exception as exc:
        logger.debug("Yahoo search failed for %s: %s", name, exc)
        return None, [], []

    candidates: list[tuple[int, str, str]] = []  # (token_hits, root_url, full_url)
    extra_review_urls: list[str] = []
    all_decoded: list[str] = []

    for raw in encoded_urls:
        u_clean = unquote(raw).strip()
        all_decoded.append(u_clean)
        if any(d in u_clean.lower() for d in ("trustanalytica.org", "birdeye.com", "buildzoom.com")):
            if u_clean not in extra_review_urls and len(extra_review_urls) < 2:
                extra_review_urls.append(u_clean)
            continue
        ok, hits = _is_candidate_official_domain(u_clean, target_norm)
        if not ok:
            continue
        parsed = urlparse(u_clean)
        root_url = f"{parsed.scheme}://{parsed.netloc}/"
        candidates.append((hits, root_url, u_clean))

    best_site: str | None = None
    best_host: str = ""
    best_hits = 0
    for hits, root_url, _full in candidates:
        if hits > best_hits:
            best_hits = hits
            best_site = root_url
            best_host = urlparse(root_url).netloc.lower()

    direct_subpages: list[str] = []
    if best_site and best_host:
        for u in all_decoded:
            parsed = urlparse(u)
            if parsed.netloc.lower() != best_host:
                continue
            low_path = parsed.path.lower()
            if any(kw in low_path for kw in _INTERNAL_PAGE_KEYWORDS) and u not in direct_subpages:
                direct_subpages.append(u)
                if len(direct_subpages) >= 3:
                    break

    return best_site, direct_subpages, extra_review_urls


async def _fetch_page_text_and_links(
    crawler: AsyncWebCrawler,
    http_client: httpx.AsyncClient,
    url: str,
    run_cfg: CrawlerRunConfig,
) -> tuple[str, list[str]]:
    """Crawl URL via Crawl4AI, falling back to plain httpx+BeautifulSoup if headless fails."""
    markdown = ""
    internal_urls: list[str] = []
    base_host = urlparse(url).netloc.lower()

    try:
        res = await crawler.arun(url, config=run_cfg)
        if res.success and res.markdown:
            markdown = res.markdown
            links = (res.links or {}).get("internal", []) if isinstance(res.links, dict) else []
            for lk in links:
                href = lk.get("href") if isinstance(lk, dict) else str(lk)
                if href:
                    internal_urls.append(urljoin(url, href).split("#")[0])
            return markdown, internal_urls
    except Exception as exc:
        logger.debug("Crawl4AI failed on %s: %s", url, exc)

    # HTTP fallback for sites with strict bot/TLS quirks against headless Chrome
    try:
        resp = await http_client.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0.0.0 Safari/537.36"},
            timeout=12.0,
        )
        if resp.status_code == 200 and "text/html" in (resp.headers.get("content-type") or ""):
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                full = urljoin(url, a["href"]).split("#")[0]
                if urlparse(full).netloc.lower() == base_host:
                    internal_urls.append(full)
            for tag in soup(["script", "style", "noscript", "nav", "footer", "form"]):
                tag.decompose()
            parts = [el.get_text(" ", strip=True) for el in soup.find_all(["p", "h1", "h2", "h3", "li"])]
            markdown = "\n".join(p for p in parts if len(p) >= 40)
    except Exception as exc:
        logger.debug("HTTP fallback failed on %s: %s", url, exc)

    return markdown, internal_urls


async def _crawl_website_with_crawl4ai(
    crawler: AsyncWebCrawler,
    http_client: httpx.AsyncClient,
    website_url: str,
    seed_subpages: list[str],
    extra_review_urls: list[str],
) -> list[dict[str, Any]]:
    """Crawl company homepage, About/History/Leadership pages, and review pages with Crawl4AI."""
    snippets: list[dict[str, Any]] = []
    run_cfg = CrawlerRunConfig(
        verbose=False,
        page_timeout=20000,
        wait_until="domcontentloaded",
        excluded_tags=["nav", "footer", "script", "style", "noscript", "form"],
    )

    visited: set[str] = set()
    to_visit: list[tuple[str, str]] = []
    for sp in seed_subpages:
        low_p = urlparse(sp).path.lower()
        stype = "website_review" if ("review" in low_p or "testimonial" in low_p) else "website_about"
        to_visit.append((sp, stype))

    home_md, internal_links = await _fetch_page_text_and_links(crawler, http_client, website_url, run_cfg)
    visited.add(website_url.rstrip("/"))
    if home_md:
        for para in _extract_paragraphs(home_md, max_paragraphs=4):
            snippets.append(
                {
                    "source_type": "website_about",
                    "source_url": website_url,
                    "author": None,
                    "published_at": None,
                    "star_rating": None,
                    "text": para,
                }
            )
        base_host = urlparse(website_url).netloc.lower()
        for full in internal_links:
            parsed = urlparse(full)
            if parsed.netloc.lower() != base_host:
                continue
            norm_u = full.rstrip("/")
            if norm_u in visited or any(norm_u == existing.rstrip("/") for existing, _ in to_visit):
                continue
            low_path = parsed.path.lower()
            if any(kw in low_path for kw in _INTERNAL_PAGE_KEYWORDS):
                stype = "website_review" if ("review" in low_path or "testimonial" in low_path) else "website_about"
                to_visit.append((full, stype))
                if len(to_visit) >= 4:
                    break

    for u in extra_review_urls[:1]:
        if u.rstrip("/") not in visited:
            to_visit.append((u, "website_review"))

    for page_url, stype in to_visit[:4]:
        norm_u = page_url.rstrip("/")
        if norm_u in visited:
            continue
        visited.add(norm_u)
        sub_md, _ = await _fetch_page_text_and_links(crawler, http_client, page_url, run_cfg)
        if sub_md:
            for para in _extract_paragraphs(sub_md, max_paragraphs=4):
                snippets.append(
                    {
                        "source_type": stype,
                        "source_url": page_url,
                        "author": None,
                        "published_at": None,
                        "star_rating": None,
                        "text": para,
                    }
                )

    return snippets


async def crawl_entities_batch(
    conn: duckdb.DuckDBPyConnection,
    entity_ids: list[str],
    *,
    settings: Settings | None = None,
) -> dict[str, int]:
    """Crawl public reviews and official sites for selected canonical entities and persist snippets."""
    cfg = settings or get_settings()
    if not entity_ids:
        return {"crawled": 0, "new_snippets": 0}

    placeholders = ",".join(["?"] * len(entity_ids))
    rows = conn.execute(
        f"""
        SELECT canonical_entity_id, display_name, state, tx_city, ppp_city, tx_zip5, ppp_zip5,
               website_url, bbb_url, google_maps_url
        FROM canonical_entities
        WHERE canonical_entity_id IN ({placeholders})
        """,
        entity_ids,
    ).fetchall()
    cols = [d[0] for d in conn.description]
    entities = [dict(zip(cols, r)) for r in rows]

    existing_hashes = set(
        r[0]
        for r in conn.execute(
            f"SELECT content_hash FROM evidence_snippets WHERE canonical_entity_id IN ({placeholders})",
            entity_ids,
        ).fetchall()
    )

    browser_cfg = BrowserConfig(
        headless=True,
        browser_type="chromium",
        chrome_channel="chrome",
        verbose=False,
    )

    crawled_count = 0
    new_snippets_count = 0

    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as http_client:
        async with AsyncWebCrawler(config=browser_cfg) as crawler:
            for idx, ent in enumerate(entities):
                eid = ent["canonical_entity_id"]
                website_url = ent.get("website_url")
                bbb_url = ent.get("bbb_url")
                maps_url = ent.get("google_maps_url")
                collected: list[dict[str, Any]] = []
                seed_subpages: list[str] = []
                extra_review_urls: list[str] = []
                target_norm = normalize_legal_name(str(ent.get("display_name") or ""))

                if cfg.google_places_api_key:
                    gp_site, gp_maps, gp_snips = await _discover_google_places(
                        http_client, ent, cfg.google_places_api_key
                    )
                    website_url = website_url or gp_site
                    maps_url = maps_url or gp_maps
                    collected.extend(gp_snips)

                bbb_found_url, bbb_snips = await _discover_bbb_api(http_client, ent)
                bbb_url = bbb_url or bbb_found_url
                collected.extend(bbb_snips)

                if bbb_url:
                    bbb_site, bbb_profile_snips = await _crawl_bbb_profile_with_crawl4ai(
                        crawler, bbb_url, target_norm
                    )
                    website_url = website_url or bbb_site
                    collected.extend(bbb_profile_snips)

                # Always check Yahoo Search when website_url or subpages still needed
                yahoo_site, yahoo_subs, yahoo_reviews = await _discover_yahoo_urls(http_client, ent)
                website_url = website_url or yahoo_site
                seed_subpages.extend(yahoo_subs)
                extra_review_urls.extend(yahoo_reviews)
                if idx < len(entities) - 1:
                    await asyncio.sleep(0.8)

                if website_url:
                    site_snips = await _crawl_website_with_crawl4ai(
                        crawler, http_client, website_url, seed_subpages, extra_review_urls
                    )
                    collected.extend(site_snips)
                elif extra_review_urls:
                    site_snips = await _crawl_website_with_crawl4ai(
                        crawler, http_client, extra_review_urls[0], [], []
                    )
                    collected.extend(site_snips)

                inserted_for_entity = 0
                for snip in collected:
                    txt = snip["text"].strip()
                    if not txt:
                        continue
                    chash = _snippet_hash(eid, snip["source_type"], txt)
                    if chash in existing_hashes:
                        continue
                    existing_hashes.add(chash)
                    snip_id = f"snp_{chash[:16]}"
                    conn.execute(
                        """
                        INSERT INTO evidence_snippets (
                            snippet_id, canonical_entity_id, source_type, source_url,
                            author, published_at, star_rating, text, content_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            snip_id,
                            eid,
                            snip["source_type"],
                            snip["source_url"],
                            snip.get("author"),
                            snip.get("published_at"),
                            snip.get("star_rating"),
                            txt,
                            chash,
                        ],
                    )
                    inserted_for_entity += 1
                    new_snippets_count += 1

                total_snips = conn.execute(
                    "SELECT COUNT(*) FROM evidence_snippets WHERE canonical_entity_id = ?",
                    [eid],
                ).fetchone()[0]
                review_cnt = conn.execute(
                    """
                    SELECT COUNT(*) FROM evidence_snippets
                    WHERE canonical_entity_id = ?
                      AND source_type IN ('google_review', 'bbb_review', 'owner_reply', 'website_review')
                    """,
                    [eid],
                ).fetchone()[0]

                conn.execute(
                    """
                    UPDATE canonical_entities
                    SET website_url = ?,
                        bbb_url = ?,
                        google_maps_url = ?,
                        review_count = ?,
                        snippet_count = ?,
                        last_crawled_at = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE canonical_entity_id = ?
                    """,
                    [
                        website_url,
                        bbb_url,
                        maps_url,
                        int(review_cnt),
                        int(total_snips),
                        datetime.now(timezone.utc).replace(tzinfo=None),
                        eid,
                    ],
                )
                crawled_count += 1
                logger.info(
                    "[%d/%d] Crawled %s | site=%s | bbb=%s | new_snippets=%d (total=%d)",
                    idx + 1,
                    len(entities),
                    ent["display_name"],
                    website_url or "-",
                    "yes" if bbb_url else "no",
                    inserted_for_entity,
                    total_snips,
                )

    return {"crawled": crawled_count, "new_snippets": new_snippets_count}
