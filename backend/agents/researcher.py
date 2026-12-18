import os
import re
import html
import time
import logging
import difflib
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # Environment variables can also be configured directly in PowerShell.
    pass


logger = logging.getLogger("researchforge.researcher")

MODEL_NAME = "qwen2.5:1.5b"

EUROPE_PMC_BASE = (
    "https://www.ebi.ac.uk/europepmc/webservices/rest"
)

USER_AGENT = (
    "ResearchForgeAI/1.0 "
    "(Academic research assistant)"
)

# Network settings
EUROPE_PMC_TIMEOUT = httpx.Timeout(
    40.0,
    connect=10.0,
    write=10.0,
    pool=10.0
)

MAX_RETRIES = 1
EUROPE_PMC_METADATA_CACHE: dict[str, dict] = {}
CROSSREF_METADATA_CACHE: dict[str, dict] = {}
OPENALEX_DOI_VERIFICATION_CACHE: dict[str, dict] = {}
CROSSREF_DOI_VERIFICATION_CACHE: dict[str, dict] = {}

BLOCKED_INDICATORS = [
    "checking your browser",
    "verify you are human",
    "captcha",
    "recaptcha",
    "access denied",
    "robot check",
    "unusual traffic",
    "enable javascript and cookies",
    "security verification",
]


# --------------------------------------------------
# 1. EXTRACT PLANNER TASKS
# --------------------------------------------------

def extract_research_tasks(plan: str, topic: str) -> list[str]:
    """Extract planner subtasks while retaining their parent task titles.

    Supports both formats:
      ### Task 1: Task title
      **Title:** Task title
    """
    lines = (plan or "").splitlines()
    task_header = re.compile(r"^\s*###\s*Task\s+(\d+)\s*:\s*(.*?)\s*$", re.I)
    numbered_item = re.compile(r"^\s*(?:[-*+]\s*)?(\d+)[.)]\s+(.+?)\s*$")
    title_field = re.compile(r"^\s*\*\*Title:\*\*\s*(.*?)\s*$", re.I)
    tasks: list[str] = []
    current_number: str | None = None
    current_title = ""
    in_subtasks = False
    subtask_number = 0
    task_titles: list[tuple[str, str]] = []

    def save_title():
        if current_number and current_title:
            task_titles.append((current_number, current_title))

    for line in lines:
        header_match = task_header.match(line)
        if header_match:
            save_title()
            current_number = header_match.group(1)
            current_title = re.sub(r"\s+", " ", header_match.group(2)).strip()
            in_subtasks = False
            subtask_number = 0
            continue

        if current_number and not current_title:
            title_match = title_field.match(line)
            if title_match:
                current_title = re.sub(r"\s+", " ", title_match.group(1)).strip()
                continue

        if current_number and re.match(r"^\s*\*\*Subtasks:?\*\*\s*$", line, re.I):
            in_subtasks = True
            continue

        if re.match(r"^\s*#{1,6}\s+", line):
            in_subtasks = False
            continue

        if re.match(r"^\s*\*\*[^*]+:\*\*", line, re.I):
            if in_subtasks:
                in_subtasks = False
            continue

        if not in_subtasks or not current_title:
            continue

        item_match = numbered_item.match(line)
        if not item_match:
            continue

        value = re.sub(r"\s+", " ", item_match.group(2)).strip()
        # Ignore numbered formatting labels such as "Research Questions:".
        if re.fullmatch(r"\*{0,2}(?:research questions?|questions?|subtasks?)\s*:\*{0,2}", value, re.I):
            continue
        value = re.sub(r"^\*{1,2}Objective:\*{1,2}\s*", "", value, flags=re.I).strip()
        value = re.sub(r"^\*{1,2}|\*{1,2}$", "", value).strip()
        if len(value) < 12:
            continue

        subtask_number += 1
        tasks.append(
            f"Task {current_number}: {current_title} | "
            f"Subtask {subtask_number}: {value}"
        )

    save_title()

    if not tasks:
        tasks = [f"Task {number}: {title}" for number, title in task_titles]

    if not tasks:
        return [topic]

    unique: list[str] = []
    seen: set[str] = set()
    for task in tasks:
        key = task.casefold()
        if key not in seen:
            seen.add(key)
            unique.append(task)
    return unique


# --------------------------------------------------
# 2. GENERAL WEB SEARCH
# --------------------------------------------------

def is_valid_source_url(url: str) -> bool:
    """Return True only for absolute HTTP(S) destination URLs.

    Search-engine redirect wrappers and sponsored click-through links are
    excluded so the research pipeline stores canonical source URLs only.
    """

    if not isinstance(url, str) or not url.strip():
        return False

    parsed = urlparse(url.strip())

    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False

    hostname = parsed.hostname.lower()
    path = parsed.path.lower()

    if hostname.endswith("bing.com") and path.startswith("/aclick"):
        return False

    # Do not accept search-engine redirect wrappers as source pages.
    if hostname.endswith("duckduckgo.com") and path.startswith("/l/"):
        return False

    # Publisher discovery pages must never be treated as individual sources.
    # Nature journal landing pages often use paths such as
    # /npjdigitalmed/reviews-and-analysis?type=news-and-views and can contain
    # dozens of unrelated article summaries in one extraction.
    if hostname == "nature.com" or hostname.endswith(".nature.com"):
        nature_listing_segments = {
            "search", "collections", "collection", "subjects", "subject",
            "topics", "topic", "reviews-and-analysis", "research",
            "news-and-views", "articles-in-press", "latest",
            "most-read", "journal",
        }
        segments = [part for part in path.split("/") if part]
        if not segments:
            return False
        if any(part in nature_listing_segments for part in segments):
            return False
        # Nature article URLs have the stable /articles/<article-id> form.
        if not re.match(r"^/articles/[^/]+(?:\.pdf)?/?$", path):
            return False

    # Common search, listing, category and index endpoints should never become
    # evidence sources, even when the URL has a query string.
    if re.match(
        r"^/(?:search|search-results|advanced-search|"
        r"category|categories|tag|tags|archive|archives)(?:/|$)",
        path
    ):
        return False

    return True


def canonical_source_key(url: str) -> str:
    """Create a conservative identity key to collapse article HTML/PDF variants."""
    try:
        parsed = urlparse((url or "").strip())
        host = (parsed.hostname or "").lower().removeprefix("www.")
        path = re.sub(r"/+", "/", parsed.path or "/").rstrip("/")
        # Nature and several publishers expose the same article as HTML and PDF.
        path = re.sub(r"\.pdf$", "", path, flags=re.I)
        path = re.sub(r"/(?:full|pdf)$", "", path, flags=re.I)
        return f"{host}{path}".casefold()
    except Exception:
        return (url or "").strip().casefold()


def normalize_domains(domains: list[str] | None) -> list[str]:
    """Normalize explicit host/domain restrictions; ignore UI placeholder values."""
    normalized = []
    for value in domains or []:
        domain = str(value or "").strip().lower()
        if not domain or domain in {"general", "all", "any", "web"}:
            continue
        domain = re.sub(r"^https?://", "", domain)
        domain = domain.split("/")[0].split(":")[0].strip(".")
        if domain and re.fullmatch(r"[a-z0-9.-]+", domain):
            if domain not in normalized:
                normalized.append(domain)
    return normalized


def url_matches_domains(url: str, domains: list[str] | None) -> bool:
    """Return True when a URL belongs to one of the requested domains."""
    allowed = normalize_domains(domains)
    if not allowed:
        return True
    try:
        host = (urlparse(url).hostname or "").lower().strip(".")
    except Exception:
        return False
    return any(host == domain or host.endswith("." + domain) for domain in allowed)


def clean_retrieved_text(text: str) -> str:
    """Remove common website chrome while preserving article text on the same line."""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"!\[[^]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)

    # Remove recognizable navigation blocks and contact widgets.
    text = re.sub(
        r"Indian Nationals.*?(?=Foreign Nationals|Home About|#|$)",
        " ", text, flags=re.I
    )
    text = re.sub(
        r"Foreign Nationals.*?(?=Home About|#|$)",
        " ", text, flags=re.I
    )
    text = re.sub(
        r"Home About.*?(?=#|Generative AI|Healthcare|$)",
        " ", text, flags=re.I
    )
    text = re.sub(r"\+?\d[\d ()-]{7,}\d", " ", text)
    text = re.sub(
        r"Director'?s Message|Limited Seats Available|Login|Sign in|Apply now|"
        r"Contact us|Privacy policy|Terms of (?:use|service)|All rights reserved|"
        r"Cookie settings|Share:|Skip to content",
        " ", text, flags=re.I
    )

    cleaned_lines = []
    for line in text.splitlines():
        candidate = re.sub(r"\s+", " ", line).strip()
        if not candidate:
            continue
        lower = candidate.lower()
        if lower in {"home", "about", "programmes", "blogs", "menu", "search"}:
            continue
        if re.fullmatch(r"[+()0-9 .-]{7,}", candidate):
            continue
        cleaned_lines.append(candidate)

    return re.sub(r"[ \t]+", " ", "\n".join(cleaned_lines)).strip()


def search_web(
    query: str,
    max_results: int = 5,
    domains: list[str] | None = None,
    search_depth: str = "basic",
) -> list[dict]:
    """Search the web with Tavily and return source metadata + extracted text.

    Tavily returns destination URLs directly and can include cleaned page
    content through include_raw_content="markdown". Search snippets alone
    are not treated as retrieved evidence.
    """

    api_key = os.getenv("TAVILY_API_KEY", "").strip()

    if not api_key:
        raise RuntimeError(
            "TAVILY_API_KEY is missing. Add it to backend/.env or set it "
            "as an environment variable before starting FastAPI."
        )

    api_url = "https://api.tavily.com/search"
    payload = {
        "query": query,
        "search_depth": "advanced" if search_depth == "advanced" else "basic",
        "topic": "general",
        "max_results": max(1, min(int(max_results), 20)),
        "include_answer": False,
        "include_raw_content": "markdown",
    }

    # Tavily supports an explicit domain allow-list. Do not silently broaden
    # a user-specified domain search to the whole web.
    allowed_domains = normalize_domains(domains)
    if allowed_domains:
        payload["include_domains"] = allowed_domains

    try:
        with httpx.Client(
            timeout=httpx.Timeout(60.0, connect=15.0),
            follow_redirects=True,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        ) as client:
            response = client.post(api_url, json=payload)
            response.raise_for_status()
            data = response.json()

        articles = []
        for item in data.get("results", []):
            url = (item.get("url") or "").strip()
            if not is_valid_source_url(url):
                logger.warning("Tavily returned an unusable URL; skipping: %s", url)
                continue

            raw_content = clean_retrieved_text(item.get("raw_content") or "")
            snippet = clean_retrieved_text(item.get("content") or "")
            articles.append({
                "title": item.get("title") or "Untitled",
                "url": url,
                "snippet": snippet,
                "raw_content": raw_content,
                "provider": "Tavily",
                "publication": None,
                "authors": None,
                "year": item.get("published_date"),
                "doi": None,
                "pmcid": None,
                "full_text_available": False,
                "relevance_score": item.get("score"),
            })

        logger.info(
            "Tavily returned %s usable results for query: %s (response_time=%s)",
            len(articles),
            query,
            data.get("response_time", "unknown"),
        )
        return articles

    except httpx.HTTPStatusError as error:
        status_code = error.response.status_code
        response_text = error.response.text[:500]
        logger.error(
            "Tavily API returned HTTP %s: %s",
            status_code,
            response_text,
        )
        if status_code == 401:
            raise RuntimeError(
                "Tavily authentication failed (401). Check TAVILY_API_KEY."
            ) from error
        if status_code == 429:
            raise RuntimeError(
                "Tavily request was rate-limited or credits are exhausted (429). "
                "Check your Tavily usage and plan."
            ) from error
        raise RuntimeError(
            f"Tavily API request failed with HTTP {status_code}: {response_text}"
        ) from error

    except httpx.TimeoutException as error:
        logger.exception("Tavily search timed out for query: %s", query)
        raise RuntimeError("Tavily search timed out. Please retry.") from error

    except Exception as error:
        logger.exception("Tavily search failed for query: %s", query)
        raise RuntimeError(f"Tavily search failed: {error}") from error



def strip_markup(value: str) -> str:
    """Remove the JATS/HTML tags that Crossref puts in titles and abstracts."""
    text = re.sub(r"<(jats:)?title>.*?</(jats:)?title>", " ", str(value or ""), flags=re.S)
    text = re.sub(r"</?[a-zA-Z][^>]*>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def search_scholarly_papers(query: str, max_results: int = 8) -> list[dict]:
    """Search Crossref separately for journal articles and proceedings papers.

    Crossref treats multiple comma-separated filters as AND, so requesting
    both work types in one filter would exclude valid records. Two targeted
    requests avoid filling a small result window with unrelated record types.
    """
    endpoint = "https://api.crossref.org/works"
    clean_query = re.sub(r"\s+", " ", str(query or "")).strip()[:240]
    if not clean_query:
        return []

    limit = max(1, min(int(max_results), 20))
    headers = {
        "User-Agent": (
            "ResearchForgeAI/1.0 (scholarly literature search; "
            "mailto:researchforge-ai@example.com)"
        )
    }
    items = []
    for work_type in ("journal-article", "proceedings-article"):
        params = {
            "query.bibliographic": clean_query,
            "filter": f"type:{work_type}",
            "rows": limit,
            "select": "DOI,title,type,author,published,published-print,published-online,abstract,container-title,publisher,score",
            "sort": "relevance",
            "order": "desc",
        }
        try:
            response_data = None
            for attempt in range(3):
                response = httpx.get(
                    endpoint, params=params, headers=headers,
                    timeout=httpx.Timeout(20.0, connect=6.0),
                )
                if response.status_code == 429 and attempt < 2:
                    retry_after = response.headers.get("Retry-After", "")
                    try:
                        delay = min(8.0, max(1.0, float(retry_after)))
                    except (TypeError, ValueError):
                        delay = 1.5 * (attempt + 1)
                    logger.warning("Crossref rate limited for %s; retrying in %.1fs", work_type, delay)
                    time.sleep(delay)
                    continue
                response.raise_for_status()
                response_data = response.json()
                break
            if response_data:
                items.extend(response_data.get("message", {}).get("items", []))
        except Exception as error:
            logger.warning("Crossref %s search failed for '%s': %s", work_type, clean_query, error)

    results = []
    seen_dois = set()
    for item in items:
        titles = item.get("title") or []
        title = strip_markup(titles[0] if titles else "")
        doi = str(item.get("DOI") or "").strip().lower()
        work_type = str(item.get("type") or "").lower()
        if not title or not doi or work_type not in {"journal-article", "proceedings-article"}:
            continue
        if doi in seen_dois:
            continue
        seen_dois.add(doi)

        authors = []
        for author in item.get("author", []) or []:
            name = " ".join(
                part for part in (author.get("given"), author.get("family")) if part
            ).strip()
            if name:
                authors.append(name)

        date_parts = (
            item.get("published-print", {}).get("date-parts")
            or item.get("published-online", {}).get("date-parts")
            or item.get("published", {}).get("date-parts")
            or []
        )
        year = str(date_parts[0][0]) if date_parts and date_parts[0] else None
        abstract = clean_retrieved_text(strip_markup(item.get("abstract")))
        container = item.get("container-title") or []
        publication = str(container[0]).strip() if container else None
        paper_type = "Conference Paper" if work_type == "proceedings-article" else "Journal Paper"
        results.append({
            "title": title,
            "url": f"https://doi.org/{doi}",
            "snippet": abstract,
            "raw_content": abstract,
            "provider": "Crossref",
            "publication": publication,
            "publisher": item.get("publisher"),
            "authors": ", ".join(authors) if authors else None,
            "year": year,
            "doi": doi,
            "pmcid": None,
            "pmid": None,
            "work_type": work_type,
            "publication_type": paper_type,
            "type": paper_type,
            "source_type": "conference" if work_type == "proceedings-article" else "journal",
            "relevance_score": item.get("score"),
        })

    results.sort(key=lambda item: float(item.get("relevance_score") or 0), reverse=True)
    results = results[:limit]
    logger.info(
        "Crossref returned %s journal/conference records passing type and DOI checks: %s",
        len(results), clean_query
    )
    return results


def _reconstruct_openalex_abstract(index: dict | None) -> str:
    """Rebuild an abstract from OpenAlex's inverted-index representation."""
    if not isinstance(index, dict) or not index:
        return ""
    positions = {}
    for word, offsets in index.items():
        for offset in offsets or []:
            if isinstance(offset, int) and offset >= 0:
                positions[offset] = str(word)
    return " ".join(positions[i] for i in sorted(positions))


def search_openalex_papers(query: str, max_results: int = 8) -> list[dict]:
    """Search OpenAlex for works published in journals or conference venues.

    Repository-only records, preprints without a journal/conference venue,
    books, datasets and general web pages are excluded.
    """
    endpoint = "https://api.openalex.org/works"
    params = {
        "search": query,
        "per-page": max(1, min(int(max_results), 20)),
        "select": (
            "id,doi,title,publication_year,authorships,primary_location,"
            "locations,abstract_inverted_index,type,open_access"
        ),
    }
    try:
        records = []
        for attempt in range(3):
            response = httpx.get(
                endpoint,
                params=params,
                timeout=httpx.Timeout(22.0, connect=7.0),
                headers={"User-Agent": USER_AGENT},
            )
            if response.status_code == 429 and attempt < 2:
                retry_after = response.headers.get("Retry-After", "")
                try:
                    delay = min(10.0, max(1.0, float(retry_after)))
                except (TypeError, ValueError):
                    delay = 2.0 * (attempt + 1)
                logger.warning("OpenAlex rate limited; retrying in %.1fs", delay)
                time.sleep(delay)
                continue
            response.raise_for_status()
            records = response.json().get("results", [])
            break
    except Exception as error:
        logger.warning("OpenAlex scholarly search failed for '%s': %s", query, error)
        return []

    results = []
    for item in records:
        doi = str(item.get("doi") or "").strip()
        if doi.startswith("https://doi.org/"):
            doi = doi[len("https://doi.org/"):]
        title = strip_markup(item.get("title") or "")
        if not doi or not title:
            continue

        locations = item.get("locations") or []
        primary = item.get("primary_location") or {}
        ordered_locations = [primary] + [loc for loc in locations if loc is not primary]
        venue = None
        venue_type = None
        publisher = None
        for location in ordered_locations:
            source = (location or {}).get("source") or {}
            source_type = str(source.get("type") or "").lower()
            if source_type in {"journal", "conference"}:
                venue = source.get("display_name")
                venue_type = source_type
                publisher = source.get("host_organization_name")
                break
        if not venue or venue_type not in {"journal", "conference"}:
            continue

        authors = []
        for authorship in item.get("authorships") or []:
            author = (authorship or {}).get("author") or {}
            name = str(author.get("display_name") or "").strip()
            if name:
                authors.append(name)

        abstract = _reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
        paper_type = "Conference Paper" if venue_type == "conference" else "Journal Paper"
        work_type = "proceedings-article" if venue_type == "conference" else "journal-article"
        results.append({
            "title": title,
            "url": f"https://doi.org/{doi}",
            "snippet": abstract,
            "raw_content": abstract,
            "provider": "OpenAlex",
            "publication": venue,
            "publisher": publisher,
            "authors": ", ".join(authors) if authors else None,
            "year": str(item.get("publication_year") or "") or None,
            "doi": doi,
            "pmcid": None,
            "pmid": None,
            "work_type": work_type,
            "publication_type": paper_type,
            "type": paper_type,
            "openalex_work_type": str(item.get("type") or "").strip().lower(),
            "source_type": venue_type,
            "relevance_score": None,
        })
    logger.info("OpenAlex returned %s journal/conference papers for: %s", len(results), query)
    return results

# --------------------------------------------------
# 3. EUROPE PMC SEARCH
# --------------------------------------------------

def search_europe_pmc(
    query: str,
    max_results: int = 5
) -> list[dict]:
    """
    Search Europe PMC for biomedical publications.

    Retrieves publication metadata, abstracts,
    DOI, PMCID and open-access information.
    """

    api_url = f"{EUROPE_PMC_BASE}/search"

    params = {
        "query": query,
        "resultType": "core",
        "format": "json",
        "pageSize": max_results,
    }

    try:
        with httpx.Client(
            timeout=EUROPE_PMC_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT}
        ) as client:

            response = client.get(
                api_url,
                params=params
            )

            response.raise_for_status()

            data = response.json()

        records = data.get(
            "resultList", {}
        ).get("result", [])

        articles = []

        for item in records:

            title = item.get(
                "title", ""
            ).strip()

            if not title:
                continue

            source = str(item.get("source", "") or "").upper()
            article_id = str(item.get("id", "") or "")
            pmcid = item.get("pmcid")
            doi = item.get("doi")

            # Keep PMID-backed records on canonical PubMed URLs. Retrieval
            # still uses Europe PMC's API for abstracts and open full text.
            pmid = item.get("pmid")
            if not pmid and source == "MED" and article_id.isdigit():
                pmid = article_id

            if pmid:
                article_url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
            elif pmcid:
                article_url = f"https://europepmc.org/articles/{pmcid}"
            elif doi:
                article_url = f"https://doi.org/{doi}"
            elif source and article_id:
                article_url = f"https://europepmc.org/article/{source}/{article_id}"
            else:
                continue

            full_text_available = (
                item.get("isOpenAccess") == "Y"
                and bool(pmcid)
            )

            articles.append({
                "title": title,
                "url": article_url,
                "snippet": item.get("abstractText", ""),
                "provider": "Europe PMC",
                "publication": item.get("journalTitle")
                or ((item.get("journalInfo") or {}).get("journal") or {}).get("title"),
                "authors": item.get("authorString"),
                "year": item.get("pubYear"),
                "doi": doi,
                "pmcid": pmcid,
                "pmid": str(pmid) if pmid else None,
                "work_type": "journal-article",
                "publication_type": "Journal Paper",
                "type": "Journal Paper",
                "source_type": "journal",
                "full_text_available": full_text_available,
            })

        logger.info(
            "Europe PMC returned %s publications for: %s",
            len(articles),
            query
        )

        return articles

    except Exception as error:
        logger.warning(
            "Europe PMC search failed for '%s': %s",
            query,
            error
        )

        return []


# --------------------------------------------------
# 4. EUROPE PMC FULL-TEXT RETRIEVAL
# --------------------------------------------------

def remove_xml_sections(
    root: ET.Element
) -> None:
    """Remove references and non-research sections safely."""

    excluded_tags = {
        "ref-list",
        "ack",
        "acknowledgments",
        "supplementary-material",
        "permissions",
        "funding-group",
        "fn-group",
        "author-notes",
    }

    parent_map = {
        child: parent
        for parent in root.iter()
        for child in parent
    }

    for element in list(root.iter()):

        tag = element.tag.split("}")[-1].lower()

        if tag in excluded_tags:

            parent = parent_map.get(element)

            if parent is not None:
                parent.remove(element)


def extract_article_xml(
    root: ET.Element
) -> str:
    """
    Extract article text without duplicating paragraphs
    contained inside section elements.
    """

    text_parts = []

    accepted_tags = {
        "article-title",
        "abstract",
        "p",
    }

    for element in root.iter():

        tag = element.tag.split("}")[-1].lower()

        if tag not in accepted_tags:
            continue

        value = " ".join(
            part.strip()
            for part in element.itertext()
            if part.strip()
        )

        if value:
            text_parts.append(value)

    content = " ".join(text_parts)

    content = re.sub(
        r"\s+",
        " ",
        content
    ).strip()

    return content


def retrieve_europe_pmc_full_text(
    pmcid: str
) -> dict:
    """
    Retrieve open-access full text through Europe PMC.

    Features:
    - 60-second read timeout.
    - Automatic retries for temporary network errors.
    - XML parsing and content extraction.
    - Excludes references and supplementary sections.
    """

    if not pmcid or not re.fullmatch(
        r"PMC\d+",
        pmcid
    ):
        return {
            "success": False,
            "content": "",
            "error": "Valid PMCID unavailable"
        }

    url = (
        f"{EUROPE_PMC_BASE}/"
        f"{pmcid}/fullTextXML"
    )

    last_error = None

    for attempt in range(1, MAX_RETRIES + 2):

        try:
            logger.info(
                "Retrieving Europe PMC full text: %s "
                "(attempt %s)",
                pmcid,
                attempt
            )

            with httpx.Client(
                timeout=EUROPE_PMC_TIMEOUT,
                follow_redirects=True,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/xml, text/xml"
                }
            ) as client:

                response = client.get(url)
                response.raise_for_status()

            root = ET.fromstring(response.content)

            # Remove references and supplementary content.
            remove_xml_sections(root)

            # Extract article text.
            content = extract_article_xml(root)

            if len(content) < 500:

                return {
                    "success": False,
                    "content": "",
                    "error": (
                        "Insufficient full-text content"
                    )
                }

            logger.info(
                "Successfully retrieved %s characters "
                "from %s",
                len(content),
                pmcid
            )

            return {
                "success": True,
                "content": content[:7000],
                "url": url,
                "error": None
            }

        except (
            httpx.TimeoutException,
            httpx.ConnectError,
            httpx.RemoteProtocolError
        ) as error:

            last_error = error

            logger.warning(
                "Temporary Europe PMC network failure "
                "for %s (attempt %s): %s",
                pmcid,
                attempt,
                error
            )

            if attempt <= MAX_RETRIES:
                time.sleep(attempt * 2)

        except ET.ParseError as error:

            logger.warning(
                "Europe PMC XML parsing failed for %s: %s",
                pmcid,
                error
            )

            return {
                "success": False,
                "content": "",
                "error": f"XML parsing failed: {error}"
            }

        except httpx.HTTPStatusError as error:

            logger.warning(
                "Europe PMC returned HTTP error for %s: %s",
                pmcid,
                error
            )

            return {
                "success": False,
                "content": "",
                "error": str(error)
            }

        except Exception as error:

            logger.exception(
                "Unexpected full-text retrieval error: %s",
                pmcid
            )

            return {
                "success": False,
                "content": "",
                "error": str(error)
            }

    return {
        "success": False,
        "content": "",
        "error": str(last_error)
    }


# --------------------------------------------------
# 5. GENERAL WEBPAGE EXTRACTION
# --------------------------------------------------

def extract_webpage(
    url: str
) -> dict:
    """Retrieve and validate readable webpage content."""

    parsed = urlparse(url)

    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
    ):
        return {
            "success": False,
            "content": "",
            "error": "Invalid URL"
        }

    try:
        with httpx.Client(
            timeout=httpx.Timeout(
                30.0,
                connect=10.0
            ),
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT}
        ) as client:

            response = client.get(url)
            response.raise_for_status()

            final_url = str(response.url)
            final_parsed = urlparse(final_url)

            if (
                final_parsed.scheme not in ("http", "https")
                or not final_parsed.hostname
            ):
                return {
                    "success": False,
                    "content": "",
                    "error": "Invalid redirect URL"
                }

            content_type = response.headers.get(
                "content-type", ""
            ).lower()

            if "text/html" not in content_type:

                return {
                    "success": False,
                    "content": "",
                    "error": "Not an HTML webpage"
                }

            soup = BeautifulSoup(
                response.text,
                "html.parser"
            )

            title = (
                soup.title.get_text(" ", strip=True)
                if soup.title else ""
            )

            page_text = soup.get_text(
                " ",
                strip=True
            ).lower()

            title_lower = title.lower()

            if any(
                indicator in title_lower
                or indicator in page_text[:2000]
                for indicator in BLOCKED_INDICATORS
            ):
                return {
                    "success": False,
                    "title": title,
                    "url": final_url,
                    "content": "",
                    "error": (
                        "Website blocked automated access"
                    )
                }

            # Remove unnecessary webpage elements.
            for element in soup([
                "script",
                "style",
                "nav",
                "footer",
                "header",
                "noscript",
                "svg",
                "form",
                "aside"
            ]):
                element.decompose()

            main_content = (
                soup.find("article")
                or soup.find("main")
            )

            if main_content:
                paragraph_nodes = main_content.find_all(["p", "li"])
                paragraph_text = [
                    node.get_text(" ", strip=True)
                    for node in paragraph_nodes
                    if node.get_text(" ", strip=True)
                ]
                text_content = (
                    "\n".join(paragraph_text)
                    if paragraph_text
                    else main_content.get_text("\n", strip=True)
                )
            else:
                text_content = (
                    soup.body.get_text("\n", strip=True)
                    if soup.body else ""
                )

            text_content = re.sub(r"[ \t]+", " ", text_content)
            text_content = re.sub(r"\n{2,}", "\n", text_content).strip()

            if len(text_content) < 500:

                return {
                    "success": False,
                    "title": title,
                    "url": final_url,
                    "content": "",
                    "error": (
                        "Insufficient webpage content"
                    )
                }

            return {
                "success": True,
                "title": title,
                "url": final_url,
                "content": text_content[:3500],
                "error": None
            }

    except Exception as error:

        logger.warning(
            "Webpage retrieval failed: %s - %s",
            url,
            error
        )

        return {
            "success": False,
            "content": "",
            "error": str(error)
        }


# --------------------------------------------------
# 6. UNIFIED SOURCE RETRIEVAL
# --------------------------------------------------

def retrieve_source(
    source: dict
) -> dict:
    """Retrieve evidence, preferring Tavily's cleaned page content.

    A search-result snippet is never promoted to verified source content.
    """

    provider = source.get("provider")
    source_url = (source.get("url") or "").strip()

    if not is_valid_source_url(source_url):
        return {
            "success": False,
            "content": "",
            "retrieval_method": None,
            "error": "Invalid or unresolved source URL",
        }

    retrieval_error = None

    if provider == "Tavily":
        tavily_content = clean_retrieved_text(source.get("raw_content") or "")
        if len(tavily_content) >= 500:
            return {
                "success": True,
                "content": tavily_content[:7000],
                "retrieval_method": "Tavily extracted content",
                "error": None,
            }

        # If Tavily did not return enough cleaned content, try the canonical URL.
        result = extract_webpage(source_url)
        if result.get("success"):
            final_url = result.get("url") or source_url
            if not is_valid_source_url(final_url):
                return {
                    "success": False,
                    "content": "",
                    "retrieval_method": None,
                    "error": "Redirected to a publisher listing or invalid source page",
                }
            return {
                "success": True,
                "content": clean_retrieved_text(result["content"]),
                "retrieval_method": "Direct webpage extraction",
                "error": None,
            }

        return {
            "success": False,
            "content": "",
            "retrieval_method": None,
            "error": (
                result.get("error")
                or "Tavily returned no usable extracted content"
            ),
        }

    if provider in {"Crossref", "OpenAlex"}:
        abstract = clean_retrieved_text(source.get("snippet") or "")
        if len(abstract) >= 100:
            return {
                "success": True,
                "content": abstract,
                "retrieval_method": f"{provider} indexed abstract",
                "error": None,
            }

        # Crossref may provide a DOI and venue metadata but no usable abstract.
        # Reuse the exact OpenAlex work's abstract only after its DOI, title and
        # journal/conference venue have passed the existing corroboration check.
        if provider == "Crossref":
            doi = re.sub(
                r"^https?://(?:dx\.)?doi\.org/",
                "",
                str(source.get("doi") or "").strip(),
                flags=re.I,
            ).lower().strip().rstrip("/.,;)")
            cached = OPENALEX_DOI_VERIFICATION_CACHE.get(doi) or {}
            if cached.get("valid") and not cached.get("abstract"):
                _corroborate_crossref_record_with_openalex(source)
                cached = OPENALEX_DOI_VERIFICATION_CACHE.get(doi) or {}

            openalex_abstract = clean_retrieved_text(cached.get("abstract") or "")
            if cached.get("valid") and len(openalex_abstract) >= 100:
                return {
                    "success": True,
                    "content": openalex_abstract,
                    "retrieval_method": "OpenAlex DOI-matched indexed abstract",
                    "error": None,
                }

    if provider == "Europe PMC":
        if source.get("full_text_available"):
            result = retrieve_europe_pmc_full_text(source.get("pmcid"))
            if result.get("success"):
                return {
                    "success": True,
                    "content": result["content"],
                    "retrieval_method": "Europe PMC full text",
                    "error": None,
                }
            retrieval_error = result.get("error")

        # Abstracts are explicitly labelled as abstracts, never full text.
        abstract = (source.get("snippet") or "").strip()
        if len(abstract) >= 100:
            return {
                "success": True,
                "content": abstract,
                "retrieval_method": "Europe PMC abstract",
                "error": None,
            }

    result = extract_webpage(source_url)
    if result.get("success"):
        return {
            "success": True,
            "content": clean_retrieved_text(result["content"]),
            "retrieval_method": "Webpage extraction",
            "error": None,
        }

    return {
        "success": False,
        "content": "",
        "retrieval_method": None,
        "error": retrieval_error or result.get("error", "Retrieval failed"),
    }


# --------------------------------------------------
# 7. GENERATE AI FINDINGS
# --------------------------------------------------

def _citation_tokens(text: str) -> set[str]:
    """Return meaningful terms for conservative sentence-level matching."""
    stopwords = {
        "about", "after", "again", "also", "among", "being", "both",
        "could", "does", "each", "from", "have", "into", "more", "most",
        "other", "over", "such", "than", "that", "their", "them", "there",
        "these", "they", "this", "those", "through", "using", "very",
        "what", "when", "where", "which", "while", "with", "within",
        "would", "your", "can", "may", "might", "will", "should",
        "research", "study", "studies", "source", "sources", "based",
        "show", "shows", "reported", "reports", "found", "findings",
        "generative", "artificial", "intelligence",
    }
    return {
        token for token in re.findall(r"[a-zA-Z]{3,}", text.lower())
        if token not in stopwords
    }


def _split_evidence_sentences(text: str) -> list[str]:
    """Split retrieved content into short evidence units, preserving paragraphs."""
    cleaned = re.sub(r"[ \t]+", " ", text or "").strip()
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?])(?:\s+|\n+)|\n+", cleaned)
        if len(part.strip()) >= 20
    ]


def _sentence_source_matches(
    sentence: str,
    retrieved_sources: list[dict],
) -> list[str]:
    """Return only sources whose single evidence sentence closely matches.

    This intentionally favours false negatives over attaching a citation to
    a sentence containing extra, unsupported detail. It is a citation aid,
    not a semantic fact checker.
    """
    claim_terms = _citation_tokens(sentence)
    if len(claim_terms) < 3:
        return []

    scored = []
    for source in retrieved_sources:
        best_coverage = 0.0
        best_overlap = 0
        best_precision = 0.0

        for evidence_sentence in _split_evidence_sentences(source.get("content", "")):
            evidence_terms = _citation_tokens(evidence_sentence)
            if not evidence_terms:
                continue

            overlap = claim_terms & evidence_terms
            coverage = len(overlap) / len(claim_terms)
            precision = len(overlap) / len(evidence_terms)

            if coverage > best_coverage:
                best_coverage = coverage
                best_overlap = len(overlap)
                best_precision = precision

        # A source must cover almost all meaningful terms in the claim.
        # A broad page-level keyword overlap is deliberately insufficient.
        if (
            best_overlap >= 3
            and best_coverage >= 0.78
            and best_precision >= 0.25
        ):
            scored.append((best_coverage, best_precision, str(source["id"])))

    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [source_id for _, _, source_id in scored[:3]]


def _ensure_inline_citations(
    findings: str,
    sources: list[dict],
    include_references: bool = True,
) -> str:
    """Keep citations only when one retrieved evidence sentence closely matches.

    Claims without a sufficiently close evidence match are left uncited and
    explicitly marked for review. Existing model-generated citations are
    never trusted without this check.
    """
    if not include_references:
        return findings

    retrieved_sources = [
        source for source in sources
        if source.get("retrieved") and source.get("content") and source.get("id")
    ]
    if not retrieved_sources:
        return findings

    output_lines = []
    for line in findings.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            output_lines.append(line)
            continue

        if stripped.startswith(("|", "```", ">")):
            output_lines.append(line)
            continue

        # Remove all model-supplied source tags; re-add only validated ones.
        line_without_citations = re.sub(r"\s*\[(S\d+)\]", "", line).rstrip()
        prefix_match = re.match(r"^(\s*(?:[-*+]\s+|\d+[.)]\s+)?)(.*)$", line_without_citations)
        prefix = prefix_match.group(1)
        body = prefix_match.group(2).strip()

        if not body:
            output_lines.append(line)
            continue

        # Keep clauses together rather than accidentally citing a whole
        # embellished sentence based on one supported phrase.
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(])", body)
        reviewed_sentences = []

        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue

            ids = _sentence_source_matches(sentence, retrieved_sources)
            if ids:
                sentence += " " + " ".join(f"[{source_id}]" for source_id in ids)
            elif len(_citation_tokens(sentence)) >= 3:
                sentence += " [Needs evidence review]"

            reviewed_sentences.append(sentence)

        output_lines.append(prefix + " ".join(reviewed_sentences))

    return "\n".join(output_lines).strip()


def _clean_evidence_text(text: str) -> list[str]:
    """Extract complete research statements while dropping page chrome and metadata."""
    cleaned = str(text or "")
    cleaned = re.sub(r"```.*?```", "\n", cleaned, flags=re.S)
    cleaned = re.sub(r"!\[[^]]*\]\([^)]*\)", " ", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", " ", cleaned)
    # Restore boundaries when a provider flattens Markdown headings into prose.
    cleaned = re.sub(r"\s+#{1,6}\s*", "\n", cleaned)
    cleaned = re.sub(r"(?m)^\s*#{1,6}\s*", "", cleaned)
    cleaned = re.sub(r"(?m)^\s*(?:[-*_]\s*){3,}$", "\n", cleaned)

    noise_patterns = (
        r"\b(?:download|read more|click here|view full text|view article)\b",
        r"\b(?:keywords?|key words|mesh terms?|author information|affiliations?)\b",
        r"\badditional key words and phrases\b",
        r"\b(?:research question|rq\s*\d+)\s*:",
        r"\b(?:chair of|university affiliation|corresponding author|department of)\b",
        r"\b(?:received|accepted|published online|publication history)\b",
        r"\b(?:privacy policy|terms of service|all rights reserved|cookie settings)\b",
        r"\b(?:login|sign in|contact us|skip to content|home about)\b",
        r"\b(?:doi|pmid|issn|isbn)\s*[:：]",
        r"\b(?:impact of generative ai in software development)\s*$",
    )
    results, seen = [], set()
    for raw_line in cleaned.splitlines():
        raw_start = re.sub(r"\s+", " ", raw_line).strip().lower()
        if re.match(r"^\*{0,2}(?:keywords?|authors?|affiliations?|mesh terms?|article information)\*{0,2}(?:\s|$)", raw_start):
            continue
        line = re.sub(r"\s+", " ", raw_line).strip(" \t-•")
        if not line:
            continue
        # Split a flattened paragraph into sentence candidates.
        pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(])", line)
        for sentence in pieces:
            sentence = sentence.strip(" \t-•")
            lower = sentence.lower()
            if len(sentence) < 55 or len(sentence.split()) < 9:
                continue
            # Questions, research-question labels and keyword metadata are not findings.
            if "?" in sentence or re.match(r"^(?:rq\s*\d+|research question|additional key words|keywords?)\s*[:.]", lower, re.I):
                continue
            if any(re.search(pattern, lower, re.I) for pattern in noise_patterns):
                continue
            if re.match(
                r"^(?:abstract|introduction|background|methods?|materials and methods|"
                r"results|discussion|conclusion|references|keywords?|authors?)\b",
                lower
            ):
                continue
            if re.match(
                r"^(?:this|the present) (?:article|paper|review|study)\s+"
                r"(?:aims?|seeks?|investigates?|explores?|examines?|provides?|presents?|"
                r"focuses?|summarizes?|outlines?)\b",
                lower
            ):
                continue
            if re.match(r"^(?:we|the authors)\s+(?:searched|screened|reviewed|selected|included|excluded)\b", lower):
                continue
            if re.search(r"(?:\be\.g\.?|\bi\.e\.?|[,;:]|\b(?:and|or|with|including))\s*$", lower):
                continue
            if lower.endswith(("(", "[", "{", "—", "-", "...")):
                continue
            key = re.sub(r"\W+", " ", lower).strip()
            if key and key not in seen:
                seen.add(key)
                results.append(sentence)
    return results


def _topic_terms(topic: str) -> set[str]:
    """Return topic terms after removing generic research-language words."""
    stopwords = {
        "the", "and", "for", "with", "from", "into", "about", "using",
        "applications", "application", "benefits", "challenges", "future",
        "research", "overview", "analysis", "impact", "current",
        "perspectives", "potential", "evaluation", "assessment",
    }
    terms = {
        token for token in re.findall(r"[a-zA-Z]{3,}", (topic or "").lower())
        if token not in stopwords
    }
    topic_lower = (topic or "").lower()
    if re.search(r"generative\s+(?:artificial\s+)?(?:intelligence|ai)|\bgenai\b", topic_lower):
        terms.update({"gai", "genai", "llm", "llms", "language", "models"})
    return terms


def _is_non_finding_context(sentence: str) -> bool:
    """Reject bibliographic, navigation, review-structure and method-only text."""
    value = re.sub(r"\s+", " ", sentence or "").strip()
    lower = value.lower()

    patterns = (
        r"^\s*(?:authors?|author information|affiliations?|correspondence)\b",
        r"^\s*(?:received|accepted|published|revised)\b.{0,100}\b20\d{2}\b",
        r"^\s*(?:news\s*&\s*views|editorial|commentary|correction|erratum)\b",
        r"^\s*(?:abstract|introduction|background|methods?|materials and methods|"
        r"study design|data sources|search strategy|eligibility criteria|"
        r"data extraction|results|discussion|conclusion)\s*$",
        r"^\s*(?:this|the present) (?:article|paper|review|commentary) "
        r"(?:is organized|is structured|is divided|provides an overview|"
        r"summarizes the literature|reviews the literature)\b",
        r"^\s*(?:the article|the paper|this review) (?:organizes|is organized|"
        r"provides an overview|summarizes|outlines)\b",
        r"^\s*(?:the authors|we) (?:searched|screened|reviewed|identified|"
        r"selected|included|excluded|extracted)\b",
        r"^\s*(?:a total of|in total) \d+ (?:articles|records|studies)\b",
        r"\b(flow diagram|screened for eligibility|records were identified|"
        r"articles were excluded|supplementary material)\b",
        r"\b(citation|bibliography|references|author contributions|"
        r"funding statement|competing interests|conflict of interest)\b",
        r"^\s*(?:keywords?|key words|mesh terms?|abbreviations?)\s*:",
        r"^\s*additional key words and phrases\b",
        r"^\s*(?:rq\s*\d+|research question)\s*:",
        r"\b(?:rq\s*\d+|research question)\s*:",
    )
    return any(re.search(pattern, lower, re.I) for pattern in patterns)


def _is_metadata_or_noise(sentence: str) -> bool:
    """Reject article metadata, study-purpose boilerplate and non-findings."""
    value = re.sub(r"\s+", " ", sentence or "").strip()
    lower = value.lower()
    if _is_non_finding_context(value):
        return True
    if len(value) < 45 or len(value.split()) < 7:
        return True
    if "?" in value or re.match(r"^(?:rq\s*\d+|research question|additional key words|keywords?|key words)\s*[:.]", lower, re.I):
        return True
    if value.startswith(("#", "©", "ISBN", "DOI:", "PMID:", "ISSN")):
        return True

    noise_patterns = (
        r"^\s*(?:keywords?|key words|mesh terms?|abbreviations?)\s*:",
        r"^\s*additional key words and phrases\b",
        r"^\s*(?:rq\s*\d+|research question)\s*:",
        r"\b(?:rq\s*\d+|research question)\s*:",
        r"^\s*(?:background|objective|objectives|methods?|materials and methods|"
        r"introduction|conclusions?)\s*:",
        r"\bpublication type\b", r"\bjournal article\b", r"\bsystematic review\b",
        r"\bcreative commons\b", r"\ball rights reserved\b",
        r"\bsuggested citation\b", r"\bcataloguing-in-publication\b",
        r"\bsales, rights and licensing\b", r"\bsimilar content being viewed\b",
        r"\bsteps to separate\b", r"\bhome\s+about\b", r"\blogin\b",
        r"\bcontact us\b", r"\bprivacy policy\b", r"\bterms of service\b",
        r"\bfigure\s+\d+\b", r"\btable\s+\d+\b",
        r"\badditional key words and phrases\b",
        r"\b(?:rq\s*\d+|research question)\s*:",
        # Article purpose, review scope, and paper-structure descriptions.
        r"^(?:(?:specifically|in particular),?\s*)?(?:this|our|the present)\s+"
        r"(?:narrative\s+|systematic\s+|scoping\s+)?"
        r"(?:review|study|article|paper|commentary|work)\s+"
        r"(?:aims?|seeks?|intends?|attempts?|explores?|investigates?|"
        r"examines?|provides?|presents?|offers?|describes?|focuses?|"
        r"summarizes?|outlines?)\b",
        r"^(?:it|this review|this article|this paper)\s+"
        r"(?:aims?|seeks?|elucidates?|provides?\s+an\s+overview|"
        r"offers?\s+an\s+overview|presents?\s+an\s+overview)\b",
        r"^(?:the\s+)?(?:aim|objective|purpose)\s+of\s+(?:this|the)\s+"
        r"(?:study|review|article|paper|survey|commentary)\b",
        r"^(?:the\s+)?(?:outcome|purpose|scope)\s+of\s+(?:this|the)\s+"
        r"(?:survey|review|article|paper)\b",
        r"^(?:this|our|the present)\s+(?:survey|review|article|paper)\s+"
        r"(?:aims?|seeks?|provides?|offers?|presents?|focuses?|intends?)\b",
        r"^(?:we|this paper|this article|the authors)\s+"
        r"(?:first|then|next)\s+(?:explain|discuss|describe|review|present|"
        r"examine|explore|outline)\b",
        r"^(?:in this (?:review|study|article|paper)|the present "
        r"(?:study|review|article))\b",
        r"^(?:databases?|literature databases?)\s+(?:such as|including)\b",
        r"^(?:we conducted|we performed|we searched|the search was conducted)\b",
        r"^(?:methods?|materials and methods|study design|search strategy|"
        r"data extraction|eligibility criteria)\b",
        r"^(?:the discussion is supported by|the remainder of this paper)\b",
        r"^(?:a total of|in total,?)\s+\d+\s+(?:articles|records|studies)\b",
        r"\b(prisma|preferred reporting items for systematic reviews)\b",
        r"\b(screened|screening)\s+(?:the titles|the abstracts|for eligibility)\b",
        # Generic positioning, literature-scope statements and unsupported
        # promotional language are not empirical findings by themselves.
        r"^(?:our research found|previous research|several studies have identified|"
        r"the emergence of genai tools marks|generative artificial intelligence .* has significantly influenced)\b",
        r"\b(?:invaluable tool|profound transformation|rapidly reshaping|"
        r"significantly transforming|attracted worldwide attention)\b",
        r"\b(?:has explored its potential to|have explored the potential of)\b",
        r"^(?:the capacity of genai|the collaboration between human .* and ai tools)\b",
        # Reject citation-number leakage copied from the source's own bibliography.
        r"\[(?:\d{1,3})(?:\s*,\s*\d{1,3})+\]",
    )
    if any(re.search(pattern, lower) for pattern in noise_patterns):
        return True
    if len(re.findall(r"\b(?:doi|pmid|isbn|issn)\b", lower)) >= 1:
        return True
    # Reject title-like fragments: short colon-led labels or fragments without
    # a finite verb are usually headings rather than evidence statements.
    if ":" in value and len(value.split()) < 14:
        return True
    if re.match(r"^(?:generative ai|artificial intelligence|healthcare|"
                r"machine learning)\s+in\s+", lower) and not re.search(
                    r"\b(?:is|are|was|were|has|have|can|may|enables?|"
                    r"improves?|reduces?|increases?|requires?)\b", lower):
        return True
    return False


def _classify_evidence_category(sentence: str, topic: str = "") -> str:
    """Classify evidence conservatively; healthcare requires explicit health context."""
    lower = sentence.lower()
    topic_lower = (topic or "").lower()
    healthcare_topic = bool(re.search(
        r"\b(health|healthcare|medical|clinical|patient|medicine|disease)\b", topic_lower
    ))
    health_signal = bool(re.search(
        r"\b(healthcare|clinical|patient|medical|medicine|hospital|diagnosis|diagnostic|"
        r"radiology|drug discovery|electronic health record|public health)\b", lower
    ))
    if healthcare_topic and health_signal:
        return "Healthcare Applications"

    risk_signal = bool(re.search(
        r"\b(challenge|bias|privacy|hallucination|liability|explainability|ethical|"
        r"security|inaccurate|regulatory|governance|risk|threat|vulnerability)\b", lower
    ))
    benefit_signal = bool(re.search(
        r"\b(benefit|beneficial|improv\w*|enhanc\w*|accelerat\w*|efficien\w*|"
        r"reduc\w*|increase\w*|productiv\w*|time-saving|cost-effective)\b", lower
    ))
    future_signal = bool(re.search(
        r"\b(future research|future work|future studies|future direction|further research|"
        r"further studies|research should|longitudinal studies are needed)\b", lower
    ))
    software_topic = bool(re.search(
        r"\b(software|programming|code|developer|engineering|devops|testing|"
        r"quality assurance|software development)\b", topic_lower
    ))
    software_signal = bool(re.search(
        r"\b(software|programming|code generation|coding|developer|software engineering|"
        r"debugging|testing|devops|code review|software development life cycle)\b", lower
    ))

    if future_signal:
        return "Future Research"
    if risk_signal and benefit_signal:
        return "Other Relevant Evidence"
    if risk_signal:
        return "Challenges and Risks"
    if benefit_signal:
        return "Benefits"
    if software_topic and software_signal:
        return "Software Development Applications"
    return "Other Relevant Evidence"


def _sentence_relevance(sentence: str, topic: str, task: str = "") -> float:
    """Score sentence-level relevance; generic AI mentions alone score poorly."""
    lower = sentence.lower()
    terms = _topic_terms(topic)
    task_terms = _topic_terms(task)
    words = set(re.findall(r"[a-zA-Z]{3,}", lower))
    score = 0.0
    if terms:
        score += 2.0 * len(words & terms) / max(1, len(terms))
    if task_terms:
        score += 1.0 * len(words & task_terms) / max(1, len(task_terms))

    # Strong domain-specific signals for generative-AI research.
    strong_phrases = (
        "generative ai", "generative artificial intelligence", "genai",
        "large language model", "large language models", "llm", "llms",
        "foundation model", "foundation models", "multimodal model",
        "multimodal models", "medical chatbot", "ai-generated",
        "language model", "language models", "gai models", "gai in healthcare",
        "gai applications", "gai benefits", "gai challenges",
    )
    if any(phrase in lower for phrase in strong_phrases):
        score += 1.5
    elif re.search(r"\bgai\b", lower) and (
        "healthcare" in lower or "health" in lower or "clinical" in lower
    ):
        # GAI is a common abbreviation for generative artificial intelligence
        # in biomedical abstracts. Require a healthcare context to avoid noise.
        score += 1.5

    # Down-rank broad AI/ML content that does not discuss generative systems.
    specific_genai = (
        any(phrase in lower for phrase in strong_phrases)
        or (
            bool(re.search(r"\bgai\b", lower))
            and any(term in lower for term in ("healthcare", "health", "clinical"))
        )
    )
    topic_is_genai = bool(re.search(
        r"\b(?:generative\s+(?:ai|artificial\s+intelligence)|genai)\b",
        (topic or "").lower()
    ))
    if topic_is_genai and not specific_genai:
        return 0.0

    generic_ai = any(term in lower for term in (
        "artificial intelligence", "machine learning", "deep learning"
    ))
    if generic_ai and not specific_genai:
        score *= 0.35

    # Research-process boilerplate is not a substantive finding about the topic.
    if re.match(r"^(?:we conducted|this review aims|this article aims|"
                r"databases? such as|the aim of this study|the objective of this study)",
                lower):
        score *= 0.25
    return score


def _source_evidence_items(
    sources: list[dict],
    topic: str = "",
    limit: int = 5
) -> list[dict]:
    """Select relevant verbatim evidence without using planner labels as proof."""
    candidates = []
    seen = set()
    for source in sources:
        if not source.get("retrieved") or not source.get("content") or not source.get("id"):
            continue
        source_id = str(source["id"])
        task = source.get("task") or ""
        task_ids = list(source.get("task_ids") or ([source.get("task_id")] if source.get("task_id") else []))
        task_labels = list(source.get("tasks") or ([task] if task else []))
        for sentence in _clean_evidence_text(source.get("content", "")):
            if _is_metadata_or_noise(sentence):
                continue
            # The article title may establish the subject of an otherwise
            # context-dependent sentence. Do not include the planner task:
            # doing so can make unrelated source text appear relevant merely
            # because the source was assigned to that task.
            source_context = str(source.get("title") or "")
            score = _sentence_relevance(
                sentence + " " + source_context,
                topic,
                "",
            )
            # Assignment is retained as provenance, not treated as proof.
            # The coverage report later checks each assigned task independently.
            sentence_terms = _coverage_terms(sentence)
            if task_ids and not sentence_terms:
                continue
            # Exclude generic promotional/introductory statements that mention
            # GenAI but report no outcome, observation, mechanism, risk or limit.
            generic_claim_patterns = (
                r"\b(?:rapidly|profoundly|dramatically)\s+(?:reshap|transform)",
                r"\b(?:attracted|garnered)\s+(?:worldwide|global|significant)\s+attention\b",
                r"\bdriving a profound transformation\b",
                r"\b(?:is|are) rapidly transforming\b",
                r"\b(?:has|have) ignited (?:people's|peoples') imaginations\b",
            )
            if any(re.search(pattern, sentence.lower()) for pattern in generic_claim_patterns):
                continue
            # The source itself has already passed the topic-specific metadata
            # gate. Individual sentences may use pronouns or contextual terms
            # without repeating "GenAI"; relevance is assessed using both the
            # sentence and its source title above.
            # Require explicit topic relevance rather than generic AI vocabulary.
            if score < 0.55:
                continue
            normalized = re.sub(r"\W+", " ", sentence.lower()).strip()
            if normalized in seen:
                continue
            seen.add(normalized)
            candidates.append({
                "id": source_id,
                "text": sentence,
                "task": task,
                "task_id": source.get("task_id"),
                "task_ids": task_ids,
                "tasks": task_labels,
                "score": score,
                "source_score": float(source.get("relevance_score") or 0.0),
            })

    # Prefer topical sentences from stronger search results, while retaining
    # source order as a stable tie-breaker.
    candidates.sort(
        key=lambda item: (item["score"], item["source_score"]),
        reverse=True
    )
    per_source = {}
    selected = []
    for item in candidates:
        count = per_source.get(item["id"], 0)
        if count >= limit:
            continue
        selected.append({
            "id": item["id"], "text": item["text"],
            "task": item.get("task", ""), "task_id": item.get("task_id"),
            "task_ids": item.get("task_ids", []), "tasks": item.get("tasks", []),
        })
        per_source[item["id"]] = count + 1
    return selected


def _coverage_terms(text: str) -> set[str]:
    """Return distinctive content terms for conservative task/evidence matching."""
    stop = {
        'the','and','for','with','from','into','that','this','their','they','them',
        'than','then','using','used','use','such','also','which','what','when','where',
        'while','have','has','been','were','was','are','is','can','could','would',
        'should','task','subtask','objective','identify','analyze','assess','evaluate',
        'investigate','compare','determine','measure','impact','various','primary',
        'overall','based','after','before','across','within','between','project','projects',
        'tools','tool','teams','team','software','development','generative','artificial',
        'intelligence','genai','study','studies','research','result','results','show','shows',
        'found','findings','report','paper','article','using','including','related','effect',
        'effects','level','levels','current','different','specific','such','example'
    }
    raw_text = (text or '').lower()
    words = {w for w in re.findall(r'[a-zA-Z]{3,}', raw_text) if w not in stop}
    # Normalize common evidence language and percentage notation so that
    # measured adoption/productivity claims can map to their intended tasks.
    if re.search(r'\b(?:adopt(?:ed|ing|ion)?|us(?:e|ed|ing)|uptake|deployment)\b', raw_text):
        words.add('adoption')
    if re.search(r'\b(?:\d+(?:[.,]\d+)?\s*%|percent(?:age)?)\b', raw_text):
        words.add('rate')
    if re.search(r'\b(?:time|hours?|minutes?|completion time|task duration)\b', raw_text):
        words.add('productivity')
    aliases = {
        'defect': {'defects','bug','bugs','error','errors','fault','faults'},
        'defects': {'defect','bug','bugs','error','errors','fault','faults'},
        'bug': {'bugs','defect','defects','error','errors'},
        'bugs': {'bug','defect','defects','error','errors'},
        'vulnerability': {'vulnerabilities','flaw','flaws','exploit','exploits'},
        'vulnerabilities': {'vulnerability','flaw','flaws','exploit','exploits'},
        'security': {'vulnerability','vulnerabilities','flaw','flaws','secure','insecure'},
        'productivity': {'efficiency','time','throughput','completion','speed'},
        'adoption': {'uptake','usage','adopted','adopting','deployment','implemented'},
        'adopted': {'adoption','uptake','usage','deployment','implemented'},
        'implementation': {'integration','deployment','adoption','workflow'},
        'integration': {'implementation','deployment','compatibility','workflow'},
        'complexity': {'cyclomatic','maintainability','code'},
        'cyclomatic': {'complexity'},
        'coverage': {'tests','testing','test','unit'},
        'quality': {'correctness','maintainability','reliability','performance'},
        'satisfaction': {'experience','feedback','usability','happiness'},
        'experience': {'satisfaction','workflow','usability'},
        'stress': {'wellbeing','wellness','burnout','pressure'},
        'learning': {'training','familiarity','proficiency','onboarding'},
        'rate': {'percentage','percent','proportion','share'},
        'percentage': {'rate','percent','proportion','share'},
        'challenge': {'challenges','barrier','barriers','difficulty'},
        'challenges': {'challenge','barrier','barriers','difficulty'},
    }
    expanded = set(words)
    for word in words:
        expanded.update(aliases.get(word, set()))
    return expanded


def _task_specific_terms(text: str) -> set[str]:
    """Keep meaningful task concepts, including software/GenAI domain terms."""
    stop = {
        "the", "and", "for", "with", "from", "into", "that", "this", "their",
        "they", "them", "than", "then", "using", "used", "use", "such", "also",
        "which", "what", "when", "where", "while", "have", "has", "been", "were",
        "was", "are", "is", "can", "could", "would", "should", "task", "subtask",
        "objective", "identify", "analyze", "assess", "evaluate", "investigate",
        "compare", "determine", "measure", "various", "primary", "overall",
        "based", "after", "before", "across", "within", "between", "top",
    }
    words = {
        word for word in re.findall(r"[a-zA-Z]{3,}", (text or "").lower())
        if word not in stop
    }
    aliases = {
        "applications": {"application", "code", "coding", "testing", "documentation"},
        "application": {"applications", "code", "coding", "testing", "documentation"},
        "productivity": {"efficiency", "time", "throughput", "speed", "savings"},
        "efficiency": {"productivity", "time", "throughput", "speed", "savings"},
        "challenges": {"challenge", "barriers", "barrier", "risks", "risk", "limitations"},
        "challenge": {"challenges", "barriers", "barrier", "risks", "risk", "limitations"},
        "risks": {"risk", "security", "privacy", "ethical", "vulnerabilities"},
        "risk": {"risks", "security", "privacy", "ethical", "vulnerabilities"},
        "ethical": {"ethics", "privacy", "bias", "responsible"},
        "ethics": {"ethical", "privacy", "bias", "responsible"},
        "testing": {"tests", "test", "quality", "qa"},
        "quality": {"testing", "tests", "reliability", "accuracy"},
        "benefits": {"benefit", "improvement", "improvements", "productivity"},
        "impact": {"effect", "effects", "outcomes", "productivity"},
    }
    expanded = set(words)
    for word in words:
        expanded.update(aliases.get(word, set()))
    return expanded


def _strict_research_terms(text: str) -> set[str]:
    """Extract content-bearing terms without broad semantic alias expansion."""
    stop = {
        "the", "and", "for", "with", "from", "into", "that", "this", "their",
        "they", "them", "than", "then", "using", "used", "use", "such", "also",
        "which", "what", "when", "where", "while", "have", "has", "been", "were",
        "was", "are", "is", "can", "could", "would", "should", "task", "subtask",
        "objective", "identify", "analyze", "assess", "evaluate", "investigate",
        "compare", "determine", "measure", "various", "primary", "overall", "based",
        "after", "before", "across", "within", "between", "how", "why", "does",
        "did", "about", "paper", "papers", "study", "studies", "research", "article",
        "articles", "impact", "effect", "effects", "benefit", "benefits", "role",
        "challenge", "challenges", "approach", "approaches", "method", "methods",
        "model", "models", "algorithm", "algorithms", "system", "systems",
        "machine", "machines", "learning", "education", "educational", "student",
        "students", "academic", "performance", "data", "mining", "using", "based",
    }
    result = set()
    for word in re.findall(r"[a-z]{3,}", (text or "").lower()):
        if word in stop:
            continue
        # Light morphological normalization only; no semantic synonym expansion.
        if word.endswith("ies") and len(word) > 4:
            word = word[:-3] + "y"
        elif word.endswith("ing") and len(word) > 5:
            word = word[:-3]
        elif word.endswith("ed") and len(word) > 4:
            word = word[:-2]
        elif word.endswith("s") and not word.endswith("ss") and len(word) > 4:
            word = word[:-1]
        result.add(word)
    return result


def _match_related_research_tasks(
    source: dict,
    planner_tasks: list[str],
    max_matches: int = 3,
) -> list[dict]:
    """Attach only planner questions supported by distinctive title/abstract terms.

    Search-query provenance and scraped full text are deliberately excluded.
    A paper is left unassigned when its bibliographic metadata does not support
    a sufficiently specific match.
    """
    title_text = str(source.get("title") or "")
    abstract_text = str(source.get("snippet") or source.get("abstract") or "")
    paper_text = " ".join(part for part in (title_text, abstract_text) if part.strip())
    paper_terms = _strict_research_terms(paper_text)
    if len(paper_terms) < 2:
        return []

    # Only phrases that represent a concrete research construct are eligible.
    concept_phrases = (
        # Education-domain concepts retained for existing research topics.
        "student academic performance", "academic performance prediction",
        "student performance prediction", "academic achievement prediction",
        "student achievement prediction", "student grade prediction",
        "learner performance prediction", "educational data mining",
        "learning analytics", "personalized learning pathways",
        "adaptive learning", "mathematics test scores",
        # Software engineering and developer-outcome concepts.
        "developer productivity", "software productivity", "developer performance",
        "developer experience", "software quality", "code quality",
        "code generation", "ai code assistant", "ai coding assistant",
        "coding assistant", "ai assisted coding", "ai assisted programming",
        "cognitive load", "mental effort", "debugging time",
        "task completion time", "development time", "coding speed",
        "software maintenance", "code review", "sprint velocity",
        "defect rate", "programming performance", "lines of code",
    )
    paper_lower = re.sub(r"[^a-z0-9]+", " ", paper_text.lower()).strip()
    paper_phrases = {phrase for phrase in concept_phrases if phrase in paper_lower}

    ranked = []
    for task_id, task in enumerate(planner_tasks or [], start=1):
        task_terms = _strict_research_terms(task)
        if not task_terms:
            continue
        task_lower = re.sub(r"[^a-z0-9]+", " ", task.lower()).strip()
        task_phrases = {phrase for phrase in concept_phrases if phrase in task_lower}
        overlap = task_terms & paper_terms
        phrase_overlap = task_phrases & paper_phrases

        # Phrase matches are evidence of a shared construct, but do not count
        # again when their words already appear in the token overlap.
        phrase_only = {phrase for phrase in phrase_overlap
                       if not set(phrase.split()).issubset(overlap)}
        distinct_concepts = len(overlap) + len(phrase_only)
        if distinct_concepts < 2:
            continue

        precision = len(overlap) / max(1, len(task_terms))
        phrase_bonus = min(0.25, 0.08 * len(phrase_overlap))
        score = min(1.0, precision + phrase_bonus)
        # A concrete shared research construct can be more informative than
        # token overlap diluted by long, highly specified planner questions.
        minimum_score = 0.20 if phrase_overlap else 0.24
        if score < minimum_score:
            continue

        ranked.append({
            "task_id": task_id,
            "question": task,
            "matched_terms": sorted(overlap | phrase_overlap),
            "relevance_score": round(score, 3),
        })

    ranked.sort(key=lambda item: (item["relevance_score"], len(item["matched_terms"])), reverse=True)
    return ranked[:max_matches]


def _task_coverage_report(tasks: list[str], evidence_items: list[dict]) -> list[dict]:
    """Report task-level evidence only when a sentence is tied to that task."""
    report = []
    for index, task in enumerate(tasks or [], start=1):
        task_terms = _task_specific_terms(task)
        matched = []
        assigned = [item for item in evidence_items
                    if index in (item.get("task_ids") or ([item.get("task_id")] if item.get("task_id") else []))]
        for item in assigned:
            evidence_terms = _task_specific_terms(str(item.get("text", "")))
            overlap = task_terms & evidence_terms
            # Require two distinctive concepts. Numeric evidence also needs
            # task-specific terms; a percentage alone is never coverage.
            has_outcome = bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|percentage|times|x|hours?|minutes?|days?)?\b", str(item.get("text", "")), re.I))
            if len(overlap) >= 2 and (len(overlap) >= 3 or has_outcome or len(evidence_terms) >= 12):
                matched.append(item)
        source_ids = list(dict.fromkeys(str(x.get("id")) for x in matched if x.get("id")))
        report.append({
            "task_id": index,
            "task": task,
            "status": "evidence_found" if matched else "insufficient_evidence",
            "evidence_count": len(matched),
            "source_ids": source_ids,
            "assigned_sources": len({str(x.get("id")) for x in assigned if x.get("id")}),
            "coverage_method": "task-specific source association plus distinctive sentence-level terms; manual semantic review required",
        })
    return report


def _task_coverage_gaps(tasks: list[str], evidence_items: list[dict], sources: list[dict], topic: str) -> list[str]:
    """Return subtasks without enough traceable topical evidence."""
    return [x['task'] for x in _task_coverage_report(tasks,evidence_items) if x['status']=='insufficient_evidence']


def generate_findings(
    topic: str,
    sources: list[dict],
    include_analysis: bool = True,
    include_references: bool = True,
    requested_domains: list[str] | None = None,
    domain_coverage: dict | None = None,
    planner_tasks: list[str] | None = None
) -> str:
    """Organize relevant verbatim evidence without inventing research claims."""
    evidence_items = _source_evidence_items(sources, topic=topic, limit=5)
    task_gaps = _task_coverage_gaps(
        planner_tasks or [], evidence_items, sources, topic
    )
    if not evidence_items:
        no_evidence_report = (
            "## Research Findings\n\n"
            "No source content could be retrieved successfully. Research findings "
            "were not generated because there is insufficient evidence."
        )
        if include_analysis and task_gaps:
            no_evidence_report += (
                "\n\n## Coverage Gaps\n"
                + "\n".join(
                    f"- No sufficiently relevant retrieved evidence was identified for planner task: {task}."
                    for task in task_gaps
                )
            )
        return no_evidence_report

    def citation(source_id: str) -> str:
        return f" [{source_id}]" if include_references else ""

    topic_lower = (topic or "").lower()
    categories = []
    if re.search(r"\b(software|programming|coding|developer|engineering|devops)\b", topic_lower):
        categories.append("Software Development Applications")
    if re.search(r"\b(health|healthcare|medical|clinical|patient|medicine|disease)\b", topic_lower):
        categories.append("Healthcare Applications")
    categories.extend([
        "Benefits", "Challenges and Risks", "Future Research", "Other Relevant Evidence"
    ])
    grouped = {category: [] for category in categories}
    for item in evidence_items:
        category = _classify_evidence_category(item["text"], topic)
        grouped[category].append(item)

    lines = ["## Research Findings"]
    for category in categories:
        items = grouped[category]
        if not items:
            continue
        lines.extend(["", f"### {category}"])
        for item in items:
            lines.append(f"- {item['text']}{citation(item['id'])}")

    lines.extend(["", "## Key Insights"])
    source_ids = list(dict.fromkeys(item["id"] for item in evidence_items))
    lines.append(
        "- Findings are grouped by topic using explicit terms in the retrieved "
        "source sentences. The grouping is organizational; it does not add "
        "interpretations beyond the quoted evidence."
    )
    if include_references:
        lines[-1] += " " + " ".join(f"[{sid}]" for sid in source_ids)

    coverage_report = _task_coverage_report(planner_tasks or [], evidence_items)
    covered_count = sum(1 for item in coverage_report if item["status"] == "evidence_found")
    lines.extend(["", "## Evidence Coverage"])
    lines.append(f"- Distinct evidence statements selected: {len(evidence_items)}.")
    lines.append(f"- Sources contributing evidence: {len(source_ids)} of {sum(1 for source in sources if source.get('retrieved'))} successfully retrieved sources.")
    lines.append(f"- Planner subtasks with traceable topical evidence: {covered_count} of {len(coverage_report)}.")
    lines.append("- Coverage status requires sentence-level overlap with the assigned subtask; it is a screening signal only, not semantic or factual verification.")
    for item in coverage_report:
        label = "Evidence found" if item["status"] == "evidence_found" else "Insufficient evidence"
        ids = ", ".join(item["source_ids"]) if item["source_ids"] else "none"
        lines.append(f"- {label}: {item['task']} (sources: {ids}; statements: {item['evidence_count']}).")
    lines.append("- Each statement is shown once above; source IDs link it to the reference list.")
    if planner_tasks:
        lines.extend(["", "## Objective Coverage"])
        for task in planner_tasks:
            covered = task not in task_gaps
            status = "Evidence located" if covered else "Insufficient evidence"
            lines.append(f"- {task}: {status}.")


    if include_analysis:
        lines.extend([
            "",
            "## Coverage Gaps",
            # Only planner-task gaps are meaningful coverage gaps. Empty
            # presentation buckets (e.g. Healthcare for a coding topic) are
            # not missing research objectives.
            *[
                f"- No source was retrieved from the requested domain: {domain}."
                for domain in (requested_domains or [])
                if domain_coverage is not None and not domain_coverage.get(domain, False)
            ],
            *[
                f"- No sufficiently relevant retrieved evidence was identified for planner task: {task}."
                for task in task_gaps
            ],
            "",
            "## Limitations",
            "- Findings are selected excerpts from retrieved source text, not independently established facts.",
            "- Category assignment is rule-based and may require human review.",
            "- Citation matching and verbatim extraction establish traceability to retrieved text; they do not prove factual accuracy, source quality, or semantic correctness.",
            "- Search results may not represent the full body of research. Missing "
            "evidence in this report does not prove that research does not exist.",
        ])

    return "\n".join(lines).strip()


def _lookup_europe_pmc_metadata(pmid: str) -> dict:
    """Fetch authoritative bibliographic fields for a known PubMed identifier."""
    pmid = str(pmid or "").strip()
    if not re.fullmatch(r"\d{6,10}", pmid):
        return {}
    if pmid in EUROPE_PMC_METADATA_CACHE:
        return dict(EUROPE_PMC_METADATA_CACHE[pmid])

    try:
        response = httpx.get(
            f"{EUROPE_PMC_BASE}/search",
            params={
                "query": f"EXT_ID:{pmid}",
                "resultType": "core",
                "format": "json",
                "pageSize": 1,
            },
            timeout=httpx.Timeout(8.0, connect=4.0),
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
        records = response.json().get("resultList", {}).get("result", [])
        if not records:
            EUROPE_PMC_METADATA_CACHE[pmid] = {}
            return {}

        record = records[0]
        metadata = {
            "authors": record.get("authorString"),
            "publication": record.get("journalTitle")
            or ((record.get("journalInfo") or {}).get("journal") or {}).get("title"),
            "year": record.get("pubYear"),
            "doi": record.get("doi"),
            "pmcid": record.get("pmcid"),
            "pmid": record.get("pmid") or pmid,
        }
        EUROPE_PMC_METADATA_CACHE[pmid] = {
            key: value for key, value in metadata.items() if value
        }
        return dict(EUROPE_PMC_METADATA_CACHE[pmid])
    except Exception as error:
        logger.debug("Europe PMC metadata lookup failed for PMID %s: %s", pmid, error)
        EUROPE_PMC_METADATA_CACHE[pmid] = {}
        return {}



def _lookup_crossref_metadata(title: str, doi: str = "") -> dict:
    """Look up bibliographic metadata from Crossref using DOI or an exact title match.

    Crossref is used only to fill missing metadata. Title-based matches must be
    very close to the requested title to avoid attaching another work's authors.
    """
    title = re.sub(r"\s+", " ", str(title or "")).strip()
    doi = str(doi or "").strip()
    cache_key = f"doi:{doi.lower()}" if doi else f"title:{title.casefold()}"
    if not doi and not title:
        return {}
    if cache_key in CROSSREF_METADATA_CACHE:
        return dict(CROSSREF_METADATA_CACHE[cache_key])

    try:
        headers = {
            "User-Agent": (
                "ResearchForgeAI/1.0 (bibliographic metadata lookup; "
                "mailto:researchforge-ai@example.com)"
            )
        }
        with httpx.Client(
            timeout=httpx.Timeout(6.0, connect=3.0),
            follow_redirects=True,
            headers=headers,
        ) as client:
            if doi:
                response = client.get(f"https://api.crossref.org/works/{doi}")
                response.raise_for_status()
                item = response.json().get("message", {})
            else:
                response = client.get(
                    "https://api.crossref.org/works",
                    params={"query.title": title, "rows": 3},
                )
                response.raise_for_status()
                items = response.json().get("message", {}).get("items", [])
                target = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
                best_item = None
                best_ratio = 0.0
                for candidate in items:
                    candidate_titles = candidate.get("title") or []
                    candidate_title = str(candidate_titles[0] if candidate_titles else "")
                    normalized = re.sub(r"[^a-z0-9]+", " ", candidate_title.lower()).strip()
                    ratio = difflib.SequenceMatcher(None, target, normalized).ratio()
                    if ratio > best_ratio:
                        best_ratio, best_item = ratio, candidate
                if best_item is None or best_ratio < 0.88:
                    CROSSREF_METADATA_CACHE[cache_key] = {}
                    return {}
                item = best_item

        authors = []
        for author in item.get("author", []) or []:
            name = " ".join(
                part for part in (author.get("given"), author.get("family")) if part
            ).strip()
            if name:
                authors.append(name)

        date_parts = (
            item.get("published-print", {}).get("date-parts")
            or item.get("published-online", {}).get("date-parts")
            or item.get("issued", {}).get("date-parts")
            or []
        )
        year = str(date_parts[0][0]) if date_parts and date_parts[0] else None
        metadata = {
            "authors": ", ".join(authors) if authors else None,
            "publication": (item.get("container-title") or [None])[0],
            "publisher": item.get("publisher"),
            "year": year,
            "doi": item.get("DOI"),
        }
        metadata = {key: value for key, value in metadata.items() if value}
        CROSSREF_METADATA_CACHE[cache_key] = metadata
        return dict(metadata)
    except Exception as error:
        logger.debug("Crossref metadata lookup failed for '%s': %s", title or doi, error)
        CROSSREF_METADATA_CACHE[cache_key] = {}
        return {}

def _enrich_source_metadata(source: dict, content: str = "") -> dict:
    """Fill only metadata that can be extracted conservatively from source data."""
    combined = " ".join([
        str(source.get("url") or ""),
        str(source.get("title") or ""),
        str(source.get("raw_content") or ""),
        str(source.get("snippet") or ""),
        str(content or ""),
    ])

    doi_match = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Z0-9]*[A-Z0-9])(?=[\s\"<>]|$)", combined, flags=re.I)
    if not source.get("doi") and doi_match:
        source["doi"] = doi_match.group(1).rstrip(".,;)")

    pmcid_match = re.search(r"\b(PMC\d+)\b", combined, flags=re.I)
    if not source.get("pmcid") and pmcid_match:
        source["pmcid"] = pmcid_match.group(1).upper()

    if not source.get("pmid"):
        pmid_match = re.search(
            r"(?:pubmed\.ncbi\.nlm\.nih\.gov/|\bPMID\s*:?\s*)(\d{6,10})",
            combined, flags=re.I
        )
        if pmid_match:
            source["pmid"] = pmid_match.group(1)

    # If a PubMed page exposes only partial bibliographic text, use the PMID
    # to retrieve structured metadata from Europe PMC rather than guessing.
    host = (urlparse(str(source.get("url") or "")).hostname or "").lower()
    if host == "pubmed.ncbi.nlm.nih.gov" and source.get("pmid"):
        doi_value = str(source.get("doi") or "")
        doi_is_complete = bool(re.fullmatch(
            r"10\.\d{4,9}/[-._;()/:A-Z0-9]*[A-Z0-9]",
            doi_value, flags=re.I
        ))
        if (
            not source.get("authors")
            or not source.get("publication")
            or not source.get("year")
            or not doi_is_complete
        ):
            metadata = _lookup_europe_pmc_metadata(source["pmid"])
            for field in ("authors", "publication", "year", "doi", "pmcid", "pmid"):
                if metadata.get(field) and (
                    not source.get(field)
                    or (field == "doi" and not doi_is_complete)
                ):
                    source[field] = metadata[field]

    # Crossref is a scholarly metadata registry. Avoid title-only lookups for
    # ordinary company/service pages: they can return unrelated publications.
    # Use DOI lookups whenever a DOI is present; otherwise limit title matching
    # to recognizable scholarly/repository sources.
    scholarly_hosts = (
        "pubmed.ncbi.nlm.nih.gov", "europepmc.org", "arxiv.org",
        "doi.org", "acm.org", "ieeexplore.ieee.org", "springer.com",
        "link.springer.com", "sciencedirect.com", "nature.com",
        "wiley.com", "tandfonline.com", "frontiersin.org",
        "journals.plos.org", "biorxiv.org", "medrxiv.org",
    )
    is_scholarly_source = any(
        host == domain or host.endswith("." + domain)
        for domain in scholarly_hosts
    )
    if source.get("doi") or (is_scholarly_source and source.get("title")):
        crossref = _lookup_crossref_metadata(
            str(source.get("title") or ""),
            str(source.get("doi") or ""),
        )
        for field in ("authors", "publication", "publisher", "year", "doi"):
            if not source.get(field) and crossref.get(field):
                source[field] = crossref[field]

    if not source.get("year"):
        date_value = str(source.get("published_date") or "")
        year_match = re.search(r"\b(19\d{2}|20\d{2})\b", date_value)
        if year_match:
            source["year"] = year_match.group(1)

    # For ordinary webpages, identify the website/organization from its host
    # rather than leaving publication and publisher blank. This is a site
    # label only; it does not invent an individual author or publication date.
    if host and host not in {"pubmed.ncbi.nlm.nih.gov", "europepmc.org", "doi.org"}:
        clean_host = host.removeprefix("www.")
        domain_root = clean_host.split(":", 1)[0].split(".")[0]
        if domain_root:
            if domain_root.lower().startswith("ai") and len(domain_root) > 2:
                site_name = "AI " + domain_root[2:].replace("-", " ").replace("_", " ").title()
            else:
                site_name = domain_root.replace("-", " ").replace("_", " ").title()
            if not source.get("publication"):
                source["publication"] = f"{site_name} website"
            if not source.get("publisher"):
                source["publisher"] = site_name

    # Parse explicit labels and recognizable PubMed citation-header structure.
    # Do not guess metadata from arbitrary article prose.
    raw = str(source.get("raw_content") or "")
    if not source.get("authors"):
        match = re.search(
            r"(?:^|\n)\s*(?:authors?|author information)\s*:\s*([^\n]{5,220})",
            raw, flags=re.I
        )
        if match:
            source["authors"] = match.group(1).strip()

    if not source.get("publication"):
        match = re.search(
            r"(?:^|\n)\s*(?:journal|published in|publication)\s*:\s*([^\n]{3,180})",
            raw, flags=re.I
        )
        if match:
            source["publication"] = match.group(1).strip()

    # PubMed/Tavily commonly exposes a citation header as:
    # "# Title. Author One, Author Two Journal Name · · volume..."
    # Parse only a recognized journal boundary from this bibliographic header.
    if (urlparse(str(source.get("url") or "")).hostname or "").lower() == "pubmed.ncbi.nlm.nih.gov":
        header_text = re.sub(r"\s+", " ", str(content or source.get("raw_content") or "")).strip()
        title = str(source.get("title") or "").strip().rstrip(".")
        if title and title.lower() in header_text.lower() and re.search(r"\b(?:DOI|PMID):", header_text, re.I):
            after_title = re.split(re.escape(title), header_text, maxsplit=1, flags=re.I)[-1].strip(" .")
            citation_part = re.split(r"\s+·", after_title, maxsplit=1)[0].strip()
            known_journal = re.search(
                r"\b((?:International journal of medical informatics|Computers in biology and medicine|"
                r"NPJ digital medicine|Nature medicine|BMC medical informatics and decision making))\b",
                citation_part, flags=re.I
            )
            if known_journal:
                journal = known_journal.group(1).strip()
                author_text = citation_part[:known_journal.start()].strip(" ,")
                if not source.get("publication"):
                    source["publication"] = journal
                if not source.get("authors") and author_text and "," in author_text:
                    source["authors"] = author_text

    return source


# --------------------------------------------------
# 8. COMPLETE RESEARCHER AGENT
# --------------------------------------------------

def _is_excluded_publication(source: dict) -> bool:
    """Reject editorial material and non-research publication types."""
    title = re.sub(r"\s+", " ", str(source.get("title") or "")).strip().lower()
    work_type = str(source.get("openalex_work_type") or "").strip().lower()
    excluded_types = {
        "editorial", "letter", "erratum", "correction", "retraction",
        "paratext", "front-matter", "book-chapter", "dataset", "other",
    }
    if work_type in excluded_types:
        return True
    editorial_patterns = (
        r"^editorial\s*[:—-]",
        r"^commentary\s*[:—-]",
        r"^news\s*(?:&|and)\s*views\s*[:—-]",
        r"^letter\s+to\s+the\s+editor\b",
        r"^correction\s*[:—-]",
        r"^retraction\s*[:—-]",
    )
    return any(re.search(pattern, title, re.I) for pattern in editorial_patterns)


def _source_matches_topic(source: dict, topic: str, task: str = "") -> bool:
    """Filter scholarly records for direct topical and outcome relevance."""
    if _is_excluded_publication(source):
        logger.info("Skipping editorial/non-research publication: %s", source.get("title"))
        return False

    parsed_host = (
        urlparse(str(source.get("url") or "")).hostname or ""
    ).lower().removeprefix("www.")
    low_trust_hosts = (
        "linkedin.com", "researcher.life", "medium.com", "quora.com",
        "reddit.com", "facebook.com", "x.com", "twitter.com", "researchgate.net",
    )
    if any(parsed_host == host or parsed_host.endswith("." + host) for host in low_trust_hosts):
        logger.info("Skipping user-generated/discovery source: %s", source.get("url"))
        return False

    title = re.sub(
        r"[^a-z0-9]+", " ",
        str(source.get("title") or "").lower()
    ).strip()
    abstract = re.sub(
        r"[^a-z0-9]+", " ",
        str(source.get("snippet") or source.get("raw_content") or source.get("content") or "").lower()
    ).strip()
    metadata_text = f" {title} {abstract} "
    topic_lower = (topic or "").lower()

    is_genai_topic = bool(re.search(
        r"\b(?:generative\s+(?:artificial\s+)?(?:intelligence|ai)|genai)\b",
        topic_lower
    ))
    software_topic = bool(re.search(
        r"\b(software|programming|coding|developer|engineering|devops)\b",
        topic_lower
    ))

    if is_genai_topic and software_topic:
        # A GenAI mention alone is not enough: the paper must concern software
        # work AND a developer/productivity/quality outcome.
        genai_signals = (
            "generative ai", "generative artificial intelligence", "genai",
            "large language model", "large language models", "llm", "llms",
            "foundation model", "foundation models", "chatgpt",
            "ai coding assistant", "ai code assistant", "coding assistant",
            "code assistant", "code generation", "ai-assisted programming",
            "ai assisted programming", "ai-assisted coding", "ai assisted coding",
            "copilot", "codex",
        )
        software_signals = (
            "software", "software engineering", "software development",
            "programming", "programmer", "programmers", "coding", "code generation",
            "source code", "code review", "debugging", "developer", "developers",
            "software maintenance", "pull request", "ide",
        )
        outcome_signals = (
            "productivity", "developer performance", "developer experience",
            "development time", "coding speed", "programming speed",
            "task completion", "completion time", "time to completion",
            "efficiency", "throughput", "code quality", "software quality",
            "code correctness", "defect", "bug", "debugging time",
            "cognitive load", "mental effort", "developer satisfaction",
            "maintainability", "software reliability", "workflow",
            "skill development", "performance improvement", "work performance",
        )
        has_genai = any(signal in metadata_text for signal in genai_signals)
        has_software = any(signal in metadata_text for signal in software_signals)
        has_outcome = any(signal in metadata_text for signal in outcome_signals)

        # "AI" or a platform that merely generates an application is not
        # sufficient evidence for a productivity/developer-performance review.
        if not (has_genai and has_software and has_outcome):
            logger.info(
                "Skipping GenAI/software record without direct developer or "
                "productivity outcome evidence: %s (genai=%s software=%s outcome=%s)",
                source.get("title"), has_genai, has_software, has_outcome
            )
            return False
        return True

    if is_genai_topic:
        genai_signals = (
            "generative ai", "generative artificial intelligence", "genai",
            "large language model", "large language models", "llm", "llms",
            "foundation model", "foundation models", "chatgpt", "gpt",
            "ai-generated",
        )
        if not any(signal in metadata_text for signal in genai_signals):
            return False
        healthcare_topic = bool(re.search(
            r"\b(health|healthcare|medical|clinical|patient|medicine|disease|biomedical)\b",
            topic_lower
        ))
        if healthcare_topic:
            healthcare_signals = (
                "healthcare", "health care", "medical", "medicine", "clinical",
                "patient", "hospital", "diagnosis", "diagnostic", "therapeutic",
                "physician", "nursing", "biomedical", "public health",
            )
            if not any(signal in metadata_text for signal in healthcare_signals):
                return False
        return True

    # Machine learning in education: accept established academic terminology.
    is_ml_education = bool(
        re.search(r"\b(machine learning|machine-learning|ml)\b", topic_lower)
        and re.search(r"\b(education|educational|student|school|classroom|teaching|learning)\b", topic_lower)
    )
    if is_ml_education:
        title_domain_signals = (
            "education", "educational", "student", "students", "school", "classroom",
            "teaching", "academic achievement", "academic performance", "achievement",
            "e-learning", "online learning", "learner", "learners", "learning analytics",
            "student grades", "student grade", "school grades",
        )
        title_method_signals = (
            "machine learning", "machine-learning", "educational data mining",
            "learning analytics", "predictive analytics", "prediction", "predicting",
            "classification", "regression", "neural network", "deep learning",
            "random forest", "decision tree", "support vector", "tabpfn",
            "xgboost", "lightgbm", "data mining", "predictive model",
            "predicting student", "predicting academic", "grade prediction",
            "achievement prediction", "performance prediction",
        )
        ml_abstract_signals = (
            "machine learning", "machine-learning", "educational data mining",
            "learning analytics", "predictive model", "predictive analytics",
            "deep learning", "neural network", "random forest", "decision tree",
            "support vector", "classification", "regression", "xgboost", "lightgbm",
            "tabpfn", "artificial intelligence", "supervised learning",
            "gradient boosting", "feature selection",
        )
        education_abstract_signals = (
            "education", "educational", "student", "students", "school", "classroom",
            "teaching", "learning", "academic achievement", "academic performance",
            "learner", "tutoring", "curriculum", "higher education", "e-learning",
            "online learning", "student grades", "dropout", "academic success",
        )
        title_has_domain = any(term in title for term in title_domain_signals)
        title_has_method = any(term in title for term in title_method_signals)
        abstract_has_ml = any(term in abstract for term in ml_abstract_signals)
        abstract_has_education = any(term in abstract for term in education_abstract_signals)
        if not title_has_domain or not (title_has_method or (abstract_has_ml and abstract_has_education)):
            logger.info("Skipping paper without direct ML-in-education relevance: %s", source.get("title"))
            return False
        return True

    # General topic relevance: require title overlap and supporting abstract overlap.
    stop_words = {
        "the", "and", "for", "with", "from", "into", "about", "impact", "effect",
        "effects", "analysis", "analyze", "study", "studies", "research", "review",
        "role", "using", "based", "across", "toward", "towards", "of", "in", "on",
        "to", "a", "an", "is", "are", "how", "what", "by", "at", "as", "its",
    }
    terms = {
        word for word in re.findall(r"[a-z0-9]+", topic_lower)
        if len(word) > 2 and word not in stop_words
    }
    if not terms:
        return True
    title_terms = set(title.split())
    all_terms = set((title + " " + abstract).split())
    title_hits = terms & title_terms
    all_hits = terms & all_terms
    minimum_hits = 1 if len(terms) <= 2 else 2
    if not title_hits or len(all_hits) < minimum_hits:
        logger.info("Skipping low-topic-overlap academic paper: %s", source.get("title"))
        return False
    return True



def _corroborate_crossref_record_with_crossref(source: dict) -> bool:
    """Verify a Crossref search result against Crossref's DOI endpoint.

    This fallback is used only when OpenAlex cannot corroborate the DOI.
    It requires an exact DOI, a close title match, a supported scholarly
    work type, a named journal/proceedings venue, and a compatible year.
    It confirms registry metadata consistency, not peer review or venue quality.
    """
    doi = re.sub(
        r"^https?://(?:dx\.)?doi\.org/",
        "",
        str(source.get("doi") or "").strip(),
        flags=re.I,
    ).lower().strip().rstrip(".,;)")
    if not re.fullmatch(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", doi, flags=re.I):
        return False

    cached = CROSSREF_DOI_VERIFICATION_CACHE.get(doi)
    if cached is None:
        try:
            response = httpx.get(
                f"https://api.crossref.org/works/{doi}",
                timeout=httpx.Timeout(12.0, connect=5.0),
                headers={
                    "User-Agent": (
                        "ResearchForgeAI/1.0 (DOI metadata verification; "
                        "mailto:researchforge-ai@example.com)"
                    )
                },
            )
            response.raise_for_status()
            record = response.json().get("message", {})
            record_doi = str(record.get("DOI") or "").strip().lower().rstrip("/")
            titles = record.get("title") or []
            record_title = strip_markup(titles[0] if titles else "")
            source_title = strip_markup(source.get("title") or "")
            title_similarity = difflib.SequenceMatcher(
                None,
                re.sub(r"[^a-z0-9]+", " ", source_title.lower()).strip(),
                re.sub(r"[^a-z0-9]+", " ", record_title.lower()).strip(),
            ).ratio()
            work_type = str(record.get("type") or "").lower()
            venue_values = record.get("container-title") or []
            venue = str(venue_values[0]).strip() if venue_values else ""
            date_parts = (
                record.get("published-print", {}).get("date-parts")
                or record.get("published-online", {}).get("date-parts")
                or record.get("issued", {}).get("date-parts")
                or []
            )
            year = str(date_parts[0][0]) if date_parts and date_parts[0] else None
            source_year = str(source.get("year") or "").strip()
            valid = (
                record_doi == doi
                and title_similarity >= 0.90
                and work_type in {"journal-article", "proceedings-article"}
                and bool(venue)
                and (not source_year or not year or source_year == year)
            )
            cached = {
                "valid": valid,
                "title": record_title,
                "title_similarity": title_similarity,
                "work_type": work_type,
                "venue": venue or None,
                "publisher": record.get("publisher"),
                "year": year,
                "authors": record.get("author") or [],
            }
        except Exception as error:
            logger.warning(
                "Crossref DOI endpoint could not verify %s: %s", doi, error
            )
            cached = {"valid": False, "error": str(error)}
        CROSSREF_DOI_VERIFICATION_CACHE[doi] = cached

    if not cached.get("valid"):
        return False

    source["publication"] = cached.get("venue") or source.get("publication")
    source["source_type"] = (
        "conference" if cached.get("work_type") == "proceedings-article" else "journal"
    )
    source["publication_type"] = (
        "Conference Paper" if source["source_type"] == "conference" else "Journal Paper"
    )
    source["type"] = source["publication_type"]
    source["publisher"] = cached.get("publisher") or source.get("publisher")
    source["year"] = cached.get("year") or source.get("year")
    if not source.get("authors") and cached.get("authors"):
        names = []
        for author in cached["authors"]:
            name = " ".join(
                part for part in (author.get("given"), author.get("family")) if part
            ).strip()
            if name:
                names.append(name)
        source["authors"] = ", ".join(names) if names else None
    source["crossref_doi_corroborated"] = True
    source["crossref_title_similarity"] = cached.get("title_similarity")
    source["metadata_verification_provider"] = "Crossref DOI endpoint"
    return True


def _corroborate_crossref_record_with_openalex(source: dict) -> bool:
    """Require an independent OpenAlex journal/conference venue match for Crossref records.

    Crossref's work type alone is not proof that a record belongs to a scholarly
    journal or conference. This check confirms the DOI, a close title match, and
    an indexed journal/conference venue. It does not claim that the venue is
    prestigious or that peer review has been independently audited.
    """
    doi = re.sub(
        r"^https?://(?:dx\.)?doi\.org/",
        "",
        str(source.get("doi") or "").strip(),
        flags=re.I,
    ).lower().strip().rstrip(".,;)")
    if not re.fullmatch(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", doi, flags=re.I):
        return False

    cached = OPENALEX_DOI_VERIFICATION_CACHE.get(doi)
    if cached is None:
        endpoint = f"https://api.openalex.org/works/https://doi.org/{doi}"
        try:
            response = httpx.get(
                endpoint,
                timeout=httpx.Timeout(18.0, connect=7.0),
                headers={"User-Agent": USER_AGENT},
            )
            if response.status_code == 404:
                OPENALEX_DOI_VERIFICATION_CACHE[doi] = {"valid": False}
                return False
            response.raise_for_status()
            record = response.json()

            record_doi = re.sub(
                r"^https?://(?:dx\.)?doi\.org/",
                "",
                str(record.get("doi") or ""),
                flags=re.I,
            ).lower().rstrip("/")
            locations = record.get("locations") or []
            primary = record.get("primary_location") or {}
            ordered_locations = [primary] + [
                loc for loc in locations if loc is not primary
            ]

            venue = None
            venue_type = None
            publisher = None
            for location in ordered_locations:
                venue_data = (location or {}).get("source") or {}
                candidate_type = str(venue_data.get("type") or "").lower()
                candidate_name = str(venue_data.get("display_name") or "").strip()
                if candidate_type in {"journal", "conference"} and candidate_name:
                    venue = candidate_name
                    venue_type = candidate_type
                    publisher = venue_data.get("host_organization_name")
                    break

            record_title = strip_markup(record.get("title") or "")
            source_title = strip_markup(source.get("title") or "")
            title_similarity = difflib.SequenceMatcher(
                None,
                re.sub(r"[^a-z0-9]+", " ", source_title.lower()).strip(),
                re.sub(r"[^a-z0-9]+", " ", record_title.lower()).strip(),
            ).ratio()

            normalized_record_doi = record_doi.rstrip("/")
            valid = (
                normalized_record_doi == doi
                and bool(venue)
                and venue_type in {"journal", "conference"}
                and title_similarity >= 0.82
            )
            cached = {
                "valid": valid,
                "venue": venue,
                "venue_type": venue_type,
                "publisher": publisher,
                "title": record_title,
                "title_similarity": title_similarity,
                "openalex_work_type": str(record.get("type") or "").strip().lower(),
                "abstract": _reconstruct_openalex_abstract(
                    record.get("abstract_inverted_index")
                ),
            }
            OPENALEX_DOI_VERIFICATION_CACHE[doi] = cached
        except Exception as error:
            logger.warning(
                "Could not independently corroborate Crossref DOI %s through OpenAlex: %s",
                doi,
                error,
            )
            # Fail closed: do not silently treat an unverified Crossref-only
            # record as a confirmed journal/conference paper.
            OPENALEX_DOI_VERIFICATION_CACHE[doi] = {"valid": False, "error": str(error)}
            return False

    if not cached.get("valid"):
        # OpenAlex coverage is incomplete. Do not discard a potentially valid
        # journal/proceedings record solely because its DOI is not indexed there.
        # Verify it directly against Crossref's DOI metadata endpoint instead.
        if _corroborate_crossref_record_with_crossref(source):
            logger.info(
                "Crossref record verified through DOI endpoint after OpenAlex "
                "could not corroborate it: %s (%s)",
                source.get("title"),
                doi,
            )
            return True
        logger.info(
            "Skipping Crossref record: neither OpenAlex nor the Crossref DOI "
            "endpoint could corroborate journal/conference metadata: %s (%s)",
            source.get("title"),
            doi,
        )
        return False

    source["publication"] = cached.get("venue") or source.get("publication")
    source["source_type"] = cached.get("venue_type")
    source["publication_type"] = (
        "Conference Paper"
        if cached.get("venue_type") == "conference"
        else "Journal Paper"
    )
    source["type"] = source["publication_type"]
    source["publisher"] = cached.get("publisher") or source.get("publisher")
    source["openalex_corroborated"] = True
    source["openalex_work_type"] = cached.get("openalex_work_type") or ""
    source["openalex_title_similarity"] = cached.get("title_similarity")
    return True


def _classify_source_quality(source: dict) -> str:
    """Describe the bibliographic record without claiming peer review."""
    url = (source.get("url") or "").lower()
    host = (urlparse(url).hostname or "").lower()
    work_type = str(source.get("work_type") or "").lower()
    source_type = str(source.get("source_type") or "").lower()

    if any(x in host for x in ("arxiv.org", "biorxiv.org", "medrxiv.org", "preprints.org")):
        return "Preprint / peer-review status not established"
    if work_type == "journal-article" or source_type == "journal":
        return "Journal article record / peer-review status not independently verified"
    if work_type == "proceedings-article" or source_type == "conference":
        return "Conference proceedings record / review status not independently verified"
    if any(x in host for x in (".gov", "who.int", "europa.eu", "nist.gov", "microsoft.com", "github.com")):
        return "Official or primary technical source"
    if any(x in host for x in ("blog", "news", "medium.com", "substack.com")):
        return "Secondary article / commentary"
    if "academia.edu" in host:
        return "Repository copy / publisher and review status require confirmation"
    return "Unclassified / publication type requires verification"


def run_researcher(
    topic: str,
    plan: str,
    domains: list[str] | None = None,
    source_count: int = 10,
    include_references: bool = True,
    include_analysis: bool = True,
    depth: str = "standard",
) -> dict:
    """Execute the complete Researcher Agent workflow.

    quick uses a smaller search pass; standard and deep search all planner
    tasks, with deep using Tavily's advanced search mode.
    """

    start_time = time.perf_counter()

    if not topic or len(topic.strip()) < 3:

        raise ValueError(
            "Research topic must contain at least "
            "3 characters."
        )

    if depth not in {"quick", "standard", "deep"}:
        raise ValueError("Research depth must be quick, standard, or deep.")

    if (
        not isinstance(source_count, int)
        or not 1 <= source_count <= 30
    ):

        raise ValueError(
            "Source count must be between 1 and 30."
        )

    # These values are research categories selected in the UI or supplied by
    # callers; they are not website hostnames. Preserve recognized categories
    # instead of silently converting valid subject areas to General.
    valid_categories = {
        "Technology", "Healthcare", "Academic", "Business", "Science",
        "General", "Computer Science", "Artificial Intelligence",
    }
    category_lookup = {value.casefold(): value for value in valid_categories}
    requested_categories = domains if domains is not None else ["General"]
    categories = []
    for raw_value in requested_categories:
        value = str(raw_value or "").strip()
        canonical = category_lookup.get(value.casefold())
        if canonical and canonical not in categories:
            categories.append(canonical)
    categories = categories or ["General"]

    category_guidance = {
        "Technology": "technology industry, engineering, software, computing and technical research",
        "Computer Science": "computer science, software engineering, algorithms, programming languages and computing research",
        "Artificial Intelligence": "artificial intelligence, machine learning, deep learning, generative AI and intelligent systems research",
        "Healthcare": "healthcare, medicine, public health, clinical research and health technology",
        "Academic": "peer-reviewed research, scholarly publications, universities and academic studies",
        "Business": "business strategy, markets, organizations, economics and industry analysis",
        "Science": "scientific studies, experiments, scientific evidence and research institutions",
        "General": "reliable and relevant information from a broad range of sources",
    }
    category_context = "; ".join(category_guidance[item] for item in categories)

    tasks = extract_research_tasks(plan, topic)
    # Respect the exact source limit selected in the UI.
    # Planner task count must never silently increase the user's requested cap.
    requested_source_count = source_count
    target_source_count = source_count
    search_mode = "advanced" if depth in {"standard", "deep"} else "basic"
    per_task_results = {
        "quick": 5,
        "standard": 7,
        "deep": 10,
    }[depth]
    collected = []
    seen_urls = set()

    def add_sources(results: list[dict], task: str, limit: int | None = None):
        """Add relevant unique sources, preserving the objective that found each one."""
        added = 0
        for item in results:
            if len(collected) >= target_source_count or (limit is not None and added >= limit):
                break
            url = (item.get("url") or "").strip()
            source_key = canonical_source_key(url)
            host = (urlparse(url).hostname or "").lower()
            if (
                not is_valid_source_url(url)
                or item.get("provider") not in {"Crossref", "OpenAlex", "Europe PMC"}
                or not item.get("doi") and item.get("provider") != "Europe PMC"
                or _is_excluded_publication(item)
                or not _source_matches_topic(item, topic, task)
            ):
                continue

            # Crossref's broad work type (journal-article/proceedings-article)
            # is not enough on its own. Corroborate the exact DOI, title and
            # venue against OpenAlex before admitting the record.
            if item.get("provider") == "Crossref":
                if not _corroborate_crossref_record_with_openalex(item):
                    continue
                # OpenAlex's publication subtype is available only after DOI
                # corroboration; use it to exclude editorial/letter records.
                if _is_excluded_publication(item):
                    continue

            # OpenAlex records must explicitly identify a journal or conference
            # venue; repository-only and unclassified works are not accepted.
            if item.get("provider") == "OpenAlex":
                if (
                    item.get("source_type") not in {"journal", "conference"}
                    or not str(item.get("publication") or "").strip()
                ):
                    continue
            task_id = next((i for i, value in enumerate(tasks, 1) if value == task), None)
            if source_key in seen_urls:
                # One source can legitimately support multiple subtasks. Keep
                # all query/task associations instead of silently assigning it
                # only to the first subtask that discovered the URL.
                existing = next((source for source in collected
                                 if canonical_source_key(source.get("url", "")) == source_key), None)
                if existing is not None and task_id is not None:
                    ids = existing.setdefault("task_ids", [])
                    if task_id not in ids:
                        ids.append(task_id)
                    assigned_tasks = existing.setdefault("tasks", [])
                    if task and task not in assigned_tasks:
                        assigned_tasks.append(task)
                    query_text = item.get("_research_query") or ""
                    assigned_queries = existing.setdefault("search_queries", [])
                    if query_text and query_text not in assigned_queries:
                        assigned_queries.append(query_text)
                continue
            seen_urls.add(source_key)
            collected.append({
                **item,
                "task": task,
                "task_id": task_id,
                "task_ids": [task_id] if task_id is not None else [],
                "tasks": [task] if task else [],
                "search_query": item.get("_research_query") or "",
                "search_queries": [item.get("_research_query") or ""] if item.get("_research_query") else [],
            })
            added += 1
        return added

    logger.info(
        "Researcher started: topic=%s requested_source_limit=%s tasks=%s categories=%s",
        topic, target_source_count, len(tasks), categories
    )

    # Search the topic and the planner's actual research questions. Keep the
    # number of registry queries bounded to avoid provider rate limits while
    # improving coverage across distinct objectives.
    # Group planner subtasks under their parent task so each major objective
    # gets a search opportunity. Searching only the first five subtasks can
    # systematically miss later objectives such as ROI or governance.
    grouped_tasks = {}
    for task in tasks:
        match = re.match(
            r"^Task\s+(\d+)\s*:\s*(.*?)\s*\|\s*Subtask\s+\d+\s*:\s*(.*)$",
            str(task),
            re.I,
        )
        if match:
            task_number, parent_title, question = match.groups()
            group = grouped_tasks.setdefault(
                task_number, {"title": parent_title, "questions": [], "tasks": []}
            )
            group["questions"].append(question)
            group["tasks"].append(task)
        else:
            key = str(len(grouped_tasks) + 1)
            grouped_tasks[key] = {"title": str(task), "questions": [], "tasks": [task]}

    query_tasks = []
    for group in grouped_tasks.values():
        query_text = " ".join([group["title"], *group["questions"]])
        query_text = re.sub(r"\s+", " ", query_text).strip()
        task_context = group["tasks"][0]
        if query_text:
            query_tasks.append((query_text[:240], task_context))

    # Search each parent objective before the broad topic query.
    search_queries = query_tasks + [(topic.strip(), "")]

    all_results = []
    query_limit = max(1, (target_source_count + len(search_queries) - 1) // len(search_queries))

    for query_index, (query, task_context) in enumerate(search_queries):
        if len(collected) >= target_source_count:
            break
        logger.info(
            "Scholarly discovery query %s/%s (task=%s): %s",
            query_index + 1, len(search_queries), bool(task_context), query
        )
        try:
            crossref_results = search_scholarly_papers(
                query=query,
                max_results=per_task_results,
            )
        except Exception as error:
            logger.warning("Crossref search failed for query '%s': %s", query, error)
            crossref_results = []

        if query_index:
            time.sleep(1.0)
        try:
            openalex_results = search_openalex_papers(
                query=query,
                max_results=per_task_results,
            )
        except Exception as error:
            logger.warning("OpenAlex search failed for query '%s': %s", query, error)
            openalex_results = []

        query_results = []
        for result_index in range(max(len(crossref_results), len(openalex_results))):
            if result_index < len(crossref_results):
                result = crossref_results[result_index]
                result["_research_query"] = query
                query_results.append(result)
            if result_index < len(openalex_results):
                result = openalex_results[result_index]
                result["_research_query"] = query
                query_results.append(result)

        def _search_quality_rank(result):
            host = (urlparse(result.get("url") or "").hostname or "").lower()
            if any(token in host for token in (
                ".gov", ".edu", "acm.org", "ieee.org", "springer.com",
                "sciencedirect.com", "nature.com", "pubmed", "europa.eu"
            )):
                return 0
            return 1

        query_results.sort(key=_search_quality_rank)
        add_sources(query_results, task_context, limit=query_limit)

    task_search_results = []

    # Task associations above record discovery provenance. The later
    # paper-content matcher independently determines supported research questions.

    # Europe PMC supplements Crossref with biomedical journal papers.
    remaining = target_source_count - len(collected)
    topic_has_biomedical_signal = bool(re.search(
        r"\b(health|healthcare|medical|clinical|patient|medicine|disease|biomedical)\b",
        topic,
        re.I,
    ))
    if remaining > 0 and (
        any(c in categories for c in ("Healthcare", "Academic", "Science"))
        or topic_has_biomedical_signal
    ):
        try:
            pmc_results = search_europe_pmc(
                query=topic,
                max_results=min(remaining, 5),
            )
            add_sources(pmc_results, "Supplemental scholarly literature")
        except Exception as error:
            logger.info("Optional Europe PMC search skipped: %s", error)

    # If planner tasks returned too few results, broaden once using the topic.
    remaining = target_source_count - len(collected)
    if remaining > 0:
        try:
            broad_results = search_scholarly_papers(
                query=topic,
                max_results=min(max(remaining + 3, per_task_results), 10),
            )
            add_sources(broad_results, "Broader scholarly literature search")
        except Exception as error:
            logger.warning("Broader fallback search failed: %s", error)

    # Stage 2: Retrieve actual evidence.
    # Log each source separately so retrieval failures can be diagnosed
    # without weakening the evidence checks used by the Verifier.
    sources = []

    for index, item in enumerate(collected, start=1):
        source_id = f"S{index}"
        source_title = item.get("title", "Untitled")
        source_url = item.get("url", "")
        source_provider = item.get("provider", "Unknown")

        logger.info(
            "Retrieving %s: provider=%s title=%s url=%s",
            source_id,
            source_provider,
            source_title,
            source_url,
        )

        retrieval = retrieve_source(item)

        retrieval_success = bool(retrieval.get("success"))
        retrieval_content = retrieval.get("content") or ""
        retrieval_method = retrieval.get("retrieval_method")
        retrieval_error = retrieval.get("error")

        logger.info(
            "%s retrieval result: success=%s method=%s content_chars=%s error=%s",
            source_id,
            retrieval_success,
            retrieval_method or "None",
            len(retrieval_content),
            retrieval_error or "None",
        )

        item = _enrich_source_metadata(item, retrieval_content)

        # Keep discovery provenance separate from the research questions that
        # the paper actually appears to address. The latter is matched against
        # the paper's own title and abstract/content, not its search query.
        retrieval_task_ids = list(item.get("task_ids") or ([item.get("task_id")] if item.get("task_id") else []))
        retrieval_tasks = list(item.get("tasks") or ([item.get("task")] if item.get("task") else []))
        related_matches = _match_related_research_tasks(item, tasks)
        related_task_ids = [match["task_id"] for match in related_matches]
        related_questions = [match["question"] for match in related_matches]
        item["retrieval_task_ids"] = retrieval_task_ids
        item["retrieval_tasks"] = retrieval_tasks
        item["related_research_questions"] = related_questions
        item["related_question_matches"] = related_matches
        item["task_ids"] = related_task_ids
        item["tasks"] = related_questions
        item["task_id"] = related_task_ids[0] if related_task_ids else None
        item["task"] = related_questions[0] if related_questions else ""

        sources.append({
            "id": source_id,
            "title": source_title,
            "url": source_url,
            "provider": source_provider,
            "publication": item.get("publication"),
            "publisher": item.get("publisher"),
            "work_type": item.get("work_type"),
            "publication_type": item.get("publication_type") or item.get("type"),
            "type": item.get("type") or item.get("publication_type"),
            "source_type": item.get("source_type"),
            "authors": item.get("authors"),
            "year": item.get("year"),
            "doi": item.get("doi"),
            "pmcid": item.get("pmcid"),
            "pmid": item.get("pmid"),
            "snippet": item.get("snippet", ""),
            "raw_content": item.get("raw_content", ""),
            "relevance_score": item.get("relevance_score"),
            "task": item.get("task"),
            "task_id": item.get("task_id"),
            "task_ids": item.get("task_ids", []),
            "tasks": item.get("tasks", []),
            "related_research_questions": item.get("related_research_questions", []),
            "related_question_matches": item.get("related_question_matches", []),
            "retrieval_task_ids": item.get("retrieval_task_ids", []),
            "retrieval_tasks": item.get("retrieval_tasks", []),
            "search_query": item.get("search_query"),
            "search_queries": item.get("search_queries", []),
            "retrieved": retrieval_success,
            "content": retrieval_content,
            "retrieval_method": retrieval_method,
            "error": retrieval_error,
        })

    # UI categories guide the search query; they are not hostnames, so no
    # domain-coverage/allow-list report is generated for them.
    requested_domain_list = []
    domain_coverage = {}
    actual_domains = sorted({
        (urlparse(source["url"]).hostname or "").lower()
        for source in sources
        if source.get("url") and source.get("retrieved")
    })

    # Stage 3: Generate evidence-based findings and report domain-level gaps.
    findings = generate_findings(
        topic=topic,
        sources=sources,
        include_analysis=include_analysis,
        include_references=include_references,
        requested_domains=requested_domain_list,
        domain_coverage=domain_coverage,
        planner_tasks=tasks
    )

    elapsed = round(
        time.perf_counter() - start_time,
        2
    )

    retrieved_count = sum(
        1 for source in sources
        if source["retrieved"]
    )

    failed_count = (
        len(sources) - retrieved_count
    )

    if failed_count:
        logger.warning(
            "Retrieval failures: %s",
            [
                {
                    "id": source["id"],
                    "provider": source["provider"],
                    "url": source["url"],
                    "error": source["error"],
                }
                for source in sources
                if not source["retrieved"]
            ],
        )

    full_text_count = sum(
        1 for source in sources
        if source["retrieval_method"]
        == "Europe PMC full text"
    )

    abstract_count = sum(
        1 for source in sources
        if source["retrieval_method"]
        == "Europe PMC abstract"
    )

    logger.info(
        "Researcher completed: found=%s "
        "retrieved=%s failed=%s "
        "full_text=%s abstracts=%s time=%s",
        len(sources),
        retrieved_count,
        failed_count,
        full_text_count,
        abstract_count,
        elapsed
    )

    return {
        "status": "success",
        "agent": "Researcher Agent",
        "topic": topic,
        "model": MODEL_NAME,
        "domains": categories,
        "research_categories": categories,
        "requested_domains": requested_domain_list,
        "retrieved_source_domains": actual_domains,
        "domain_coverage": domain_coverage,
        "depth": depth,
        "target_sources": target_source_count,
        "requested_source_count": requested_source_count,
        "source_budget_note": "Requested source target retained; no additional sources are added beyond the UI limit.",
        "sources_found": len(sources),
        "sources_retrieved": retrieved_count,
        "sources_failed": failed_count,
        "evidence_statements": len(_source_evidence_items(sources, topic=topic, limit=5)),
        "source_quality_summary": {
            label: sum(1 for source in sources if _classify_source_quality(source) == label)
            for label in sorted({_classify_source_quality(source) for source in sources})
        },
        "evidence_sources": len({item["id"] for item in _source_evidence_items(sources, topic=topic, limit=5)}),
        "planner_tasks": tasks,
        "objective_coverage": _task_coverage_report(
            tasks, _source_evidence_items(sources, topic=topic, limit=5)
        ),
        "objective_coverage_gaps": _task_coverage_gaps(
            tasks, _source_evidence_items(sources, topic=topic, limit=5), sources, topic
        ),
        "full_text_sources": full_text_count,
        "abstract_sources": abstract_count,
        "execution_time_seconds": elapsed,
        "findings": findings,
        "sources": [
            {
                "id": source["id"],
                "title": source["title"],
                "url": source["url"],
                "provider": source["provider"],
                "publication": source["publication"],
                "publisher": source.get("publisher"),
                "work_type": source.get("work_type"),
                "publication_type": source.get("publication_type") or source.get("type"),
                "type": source.get("type") or source.get("publication_type"),
                "source_type": source.get("source_type"),
                "authors": source["authors"],
                "year": source["year"],
                "doi": source["doi"],
                "pmcid": source["pmcid"],
                "pmid": source.get("pmid"),
                "snippet": source["snippet"],
                "task": source["task"],
                "task_id": source.get("task_id"),
                "task_ids": source.get("task_ids", []),
                "tasks": source.get("tasks", []),
                "related_research_questions": source.get("related_research_questions", []),
                "related_question_matches": source.get("related_question_matches", []),
                "retrieval_task_ids": source.get("retrieval_task_ids", []),
                "retrieval_tasks": source.get("retrieval_tasks", []),
                "search_query": source.get("search_query"),
                "search_queries": source.get("search_queries", []),
                "source_quality": _classify_source_quality(source),
                "relevance_score": source.get("relevance_score"),
                "retrieved": source["retrieved"],
                "content": source["content"],
                "retrieval_method": source["retrieval_method"],
                "error": source["error"],
            }
            for source in sources
        ],
        "references_included": include_references,
        "analysis_included": include_analysis,
    }
    