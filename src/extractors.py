"""Extracción de datos de publicaciones de empleo."""
import json
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup

from .cache import get as cache_get, set as cache_set
from .utils import (
    canonical,
    first_non_empty,
    normalize_job_url,
    safe_text,
)

logger = logging.getLogger(__name__)

REQ_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Dest": "document",
    "Upgrade-Insecure-Requests": "1"
}

FALLBACK_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/17.4 Safari/605.1.15"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# Module-level session for cookie persistence across requests
_session = requests.Session()

GENERIC_COMPANY_NAMES = {
    "careers",
    "career",
    "jobs",
    "job",
    "job search",
    "hiring",
    "home",
    "linkedin",
    "linkedin jobs",
    "indeed",
    "workday",
    "greenhouse",
    "lever",
}

TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503}
REQUIRED_EXTRACTION_FIELDS = ("title", "company", "location", "description")
CLASSIFIED_FAILURE_STATUSES = {"failed", "manual_review"}


def detect_platform(url: str) -> str:
    """Return a user-friendly platform name for known job boards."""
    domain = urlparse(normalize_job_url(url)).netloc.replace("www.", "").lower()
    if "linkedin.com" in domain:
        return "LinkedIn"
    if "indeed.com" in domain:
        return "Indeed"
    if "glassdoor.com" in domain:
        return "Glassdoor"
    if "greenhouse.io" in domain:
        return "Greenhouse"
    if "lever.co" in domain:
        return "Lever"
    if "myworkdayjobs.com" in domain or "workdayjobs.com" in domain:
        return "Workday"
    return domain


def extract_linkedin_job_id(url: str) -> str:
    """Extract LinkedIn's numeric job ID from public job URLs."""
    normalized = normalize_job_url(url)
    parsed = urlparse(normalized)
    if "linkedin.com" not in parsed.netloc.lower():
        return ""
    match = re.search(r"/jobs/view/(?:[^/?#]*?-)??(\d{6,})(?:[/?#]|$)", normalized, re.IGNORECASE)
    if match:
        return match.group(1)
    params = parse_qs(parsed.query)
    for key in ("currentJobId", "jobId", "jobid"):
        value = first_non_empty(*(params.get(key) or []))
        if re.fullmatch(r"\d{6,}", value):
            return value
    return ""


def is_generic_company_name(value: str | None) -> bool:
    return canonical(value) in GENERIC_COMPANY_NAMES


def infer_company_from_domain(url: str) -> str:
    """Infer a company name from the registrable-looking part of a careers domain."""
    host = (urlparse(normalize_job_url(url)).hostname or "").lower()
    if not host:
        return ""
    parts = [part for part in host.split(".") if part]
    if len(parts) < 2:
        return ""
    ignored = {
        "www", "jobs", "careers", "career", "apply", "recruiting", "recruitment",
        "workday", "myworkdayjobs", "greenhouse", "lever",
    }
    candidates = [part for part in parts[:-1] if part not in ignored]
    if not candidates:
        return ""
    return candidates[-1].replace("-", " ").title()


def _base_extraction_result(url: str, *, final_url: str | None = None, status_code: int | None = None) -> dict:
    normalized_url = normalize_job_url(url)
    platform = detect_platform(url)
    external_id = extract_linkedin_job_id(url)
    return {
        "title": "",
        "description": "",
        "company": "",
        "salary": "",
        "remote": "",
        "type": "",
        "location": "",
        "source": platform,
        "platform": platform,
        "url": normalized_url,
        "original_url": url,
        "final_url": final_url,
        "status_code": status_code,
        "external_id": external_id,
        "linkedin_job_id": external_id,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "extraction_status": "failed",
        "extraction_reason": "",
        "extraction_error": "",
        "missing_fields": list(REQUIRED_EXTRACTION_FIELDS),
        "job_summary": "",
        "responsibilities": "",
        "requirements": "",
        "benefits": "",
        "contact": "",
        "apply_link": "",
        "apply_type": "",
    }


def _missing_fields(result: dict) -> list[str]:
    return [field for field in REQUIRED_EXTRACTION_FIELDS if not safe_text(result.get(field, ""))]


def _finalize_extraction_result(result: dict, *, default_status: str = "success") -> dict:
    explicit_status = result.get("extraction_status", "")
    finalized = {**_base_extraction_result(result.get("original_url") or result.get("url", "")), **result}
    missing = _missing_fields(finalized)
    finalized["missing_fields"] = missing
    if explicit_status in CLASSIFIED_FAILURE_STATUSES:
        return finalized
    finalized["extraction_status"] = default_status if not missing else "partial"
    if finalized["extraction_status"] == "partial":
        finalized["extraction_reason"] = _reason_for_missing_fields(missing)
    else:
        finalized["extraction_reason"] = ""
    return finalized


def _reason_for_missing_fields(missing_fields: list[str]) -> str:
    if missing_fields == ["location"]:
        return "missing_location"
    if missing_fields:
        return "missing_fields"
    return ""


def _failed_extraction_result(
    url: str,
    message: str,
    *,
    reason: str = "unknown_structure",
    final_url: str | None = None,
    status_code: int | None = None,
) -> dict:
    result = _base_extraction_result(url, final_url=final_url, status_code=status_code)
    result["extraction_status"] = "failed"
    result["extraction_reason"] = reason
    result["extraction_error"] = message
    return result


def extract_contact_info(text: str) -> str:
    """Extrae información de contacto (email, teléfono, LinkedIn, recruiter) del texto."""
    results = []

    # 1. Email
    email_match = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", text)
    if email_match:
        results.append(email_match.group(0))

    # 2. Phone (US/international)
    phone_match = re.search(
        r"(?:(?:\+?1[-.\s]?)?\(?[2-9]\d{2}\)?[-.\s]?\d{3}[-.\s]?\d{4}"
        r"|\+\d{1,3}[-.\s]\d{3,4}[-.\s]\d{4,10})",
        text,
    )
    if phone_match and not results:
        results.append(phone_match.group(0).strip())

    # 3. LinkedIn profile URL
    li_match = re.search(r"linkedin\.com/in/([\w-]+)", text)
    if li_match:
        results.append(f"linkedin.com/in/{li_match.group(1)}")

    # 4. Recruiter name
    recruiter_match = re.search(
        r"(?:contact|recruiter|hiring manager|reach out to)\s*:?\s*([A-Z][a-z]+(?:\s[A-Z][a-z]+){1,2})",
        text, re.IGNORECASE,
    )
    if recruiter_match:
        results.append(recruiter_match.group(1))

    return " | ".join(results) if results else ""


def infer_remote(text: str) -> str:
    if re.search(r"\b(hybrid|h[ií]brido|h[ií]brida)\b", text, re.IGNORECASE):
        return "Hybrid"
    if re.search(r"\b(remote|work from home|home office|remoto|remote-only)\b", text, re.IGNORECASE):
        return "Remote"
    if re.search(r"\b(on-site|onsite|presencial|in[-\s]?office)\b", text, re.IGNORECASE):
        return "Onsite"
    return ""


def infer_type(text: str) -> str:
    if re.search(r"\b(contract[-\s]?to[-\s]?hire|c2h)\b", text, re.IGNORECASE):
        return "Contract to Hire"
    if re.search(r"\b(full-time|full time|fulltime|tiempo completo|jornada completa)\b", text, re.IGNORECASE):
        return "Fulltime"
    if re.search(r"\b(part-time|part time|medio tiempo)\b", text, re.IGNORECASE):
        return "Part-time"
    if re.search(r"\b(contract|contractor|freelance|contrato|temporal)\b", text, re.IGNORECASE):
        return "Contract"
    if re.search(r"\b(intern|practicante|pasant[ea]|trainee)\b", text, re.IGNORECASE):
        return "Internship"
    return ""


def extract_apply_link(soup: BeautifulSoup, base_url: str) -> tuple[str, str]:
    """Finds the Apply button href and detects Easy Apply vs regular Apply.
    Returns (apply_url, apply_type)."""
    from urllib.parse import urljoin

    apply_patterns = re.compile(
        r"\b(easy\s*apply|apply\s*now|apply\s*for\s*this\s*job|apply\s*to\s*this\s*job|apply)\b",
        re.IGNORECASE,
    )

    # Check <a> tags (most reliable - has href)
    for tag in soup.find_all("a"):
        text = safe_text(tag.get_text())
        if apply_patterns.search(text):
            href = tag.get("href", "")
            apply_link = ""
            if href and href not in ("#", "javascript:void(0)", ""):
                apply_link = urljoin(base_url, href)
            if re.search(r"easy\s*apply", text, re.IGNORECASE):
                return apply_link, "Easy Apply"
            return apply_link, "Apply"

    # LinkedIn specific: Easy Apply is a button (not an anchor)
    for tag in soup.find_all(["button", "div", "span"]):
        text = safe_text(tag.get_text())
        if re.search(r"easy\s*apply", text, re.IGNORECASE):
            return "", "Easy Apply"
        if re.search(r"\bapply\b", text, re.IGNORECASE) and len(text) < 30:
            return "", "Apply"

    return "", ""


def extract_salary(text: str) -> str:
    """Extrae salario del texto. Evita falsos positivos como '.K' o conteos de aplicantes."""
    patterns = [
        # Range with currency symbol: $100K/yr - $200K/yr or 121,2 US$K/yr - 225,2 US$K/yr
        r"\b\d[\d,.]*\s*(?:US\$|USD|€|£|\$)\s*[kK]?(?:[/\\](?:yr|mo|hr|year|month|hour))?\s*[-–]\s*\d[\d,.]*\s*(?:US\$|USD|€|£|\$)?\s*[kK]?(?:[/\\](?:yr|mo|hr|year|month|hour))?\b",
        # Range with K/unit suffix: 100K/yr - 200K/yr
        r"\b\d[\d,.]*\s*[kK](?:[/\\](?:yr|mo|hr|year|month|hour))\s*[-–]\s*\d[\d,.]*\s*[kK]?(?:[/\\](?:yr|mo|hr|year|month|hour))?\b",
        # $100,000 - $120,000 o $50K
        r"(?:USD|US\$|\$)\s?\d[\d,.]*(?:\s?[-–]\s?(?:USD|US\$|\$)?\s?\d[\d,.]*)?",
        # 50,000 USD o 100.000 EUR
        r"\b\d{1,3}(?:[.,]\d{3})*(?:\s?[-–]\s?\d{1,3}(?:[.,]\d{3})*)?\s?(?:USD|EUR|MXN|COP|ARS|PEN|BRL|CLP)\b",
        # R$ 5.000 o BRL 10,000
        r"(?:R\$|BRL)\s?\d[\d.,]*(?:\s?[-–]\s?\d[\d.,]*)?",
        # 50K o 100k USD - requiere al menos un dígito antes de K
        r"\b\d[\d.,]*(?:\s?[kK])(?:\s?(?:USD|EUR|MXN))?\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            result = safe_text(match.group(0))
            # Rechazar resultados basura: debe tener al menos un dígito y longitud mínima
            if result and any(c.isdigit() for c in result) and len(result) >= 4:
                # Reject applicant counts like "1,000+" or "7,000+"
                end_pos = match.end()
                if end_pos < len(text) and text[end_pos] == '+':
                    continue
                return result
    return ""


def clean_title(raw_title: str, company: str) -> str:
    title = safe_text(raw_title)
    if not title:
        return ""
    # Strip leading applicant counts like "7,000+ " or "11,000+ "
    title = re.sub(r"^\d[\d,]*\+?\s+", "", title)
    # Strip trailing "jobs in [Location]"
    title = re.sub(r"\s+jobs?\s+in\s+.*$", "", title, flags=re.IGNORECASE)
    separators = [" | ", " - ", " — ", " – "]
    for sep in separators:
        if sep in title:
            pieces = [safe_text(p) for p in title.split(sep) if safe_text(p)]
            filtered = [p for p in pieces if p.lower() not in {"linkedin", "jobs", "empleos"}]
            if company:
                filtered = [p for p in filtered if canonical(p) != canonical(company)]
            if filtered:
                return filtered[0]
    return title


def parse_linkedin_from_meta(title: str, description: str) -> dict:
    parsed = {"title": "", "company": "", "location": "", "type": "", "remote": "", "description": ""}
    t = safe_text(title)
    d = safe_text(description)
    d = re.sub(r"([a-z\)])(Location\s*:)", r"\1 \2", d, flags=re.IGNORECASE)
    d = re.sub(r"([a-z\)])(Job Title\s*:)", r"\1 \2", d, flags=re.IGNORECASE)
    d = re.sub(r"([a-z\)])(Role\s*:?)", r"\1 \2", d, flags=re.IGNORECASE)

    m_company = re.search(r"^(.*?)\s+hiring\s+", t, flags=re.IGNORECASE)
    if m_company:
        parsed["company"] = safe_text(m_company.group(1))

    m_title = re.search(r"hiring\s+(.*?)\s+in\s+", t, flags=re.IGNORECASE)
    if m_title:
        parsed["title"] = safe_text(m_title.group(1))

    # Handle "N+ [Title] jobs in [Location]" format
    if not parsed["title"]:
        m_count_title = re.search(r"^\d[\d,]*\+?\s+(.*?)\s+jobs?\s+in\s+", t, flags=re.IGNORECASE)
        if m_count_title:
            parsed["title"] = safe_text(m_count_title.group(1))

    m_job_title = re.search(r"Job Title\s*:\s*(.+?)(?=Location\s*:|Role\s*:|$)", d, flags=re.IGNORECASE)
    if m_job_title:
        parsed["title"] = safe_text(m_job_title.group(1))

    m_location = re.search(r"Location\s*:\s*(.+?)(?=\bRole\b|See this and similar jobs|$)", d, flags=re.IGNORECASE)
    if m_location:
        loc_text = safe_text(m_location.group(1))
        parsed["location"] = re.sub(r"\((?:hybrid|remote|on-?site)\)", "", loc_text, flags=re.IGNORECASE).strip()
        parsed["remote"] = infer_remote(loc_text)

    parsed["type"] = infer_type(d)
    cleaned_desc = re.sub(r"^Posted\s+\d{1,2}:\d{2}:\d{2}\s*(?:AM|PM)\.\s*", "", d, flags=re.IGNORECASE)
    cleaned_desc = re.sub(r"See this and similar jobs on LinkedIn\.?$", "", cleaned_desc, flags=re.IGNORECASE)
    parsed["description"] = safe_text(cleaned_desc)
    return parsed


def _flatten_json_candidates(payload: object) -> list[dict]:
    stack = [payload]
    out: list[dict] = []
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            out.append(current)
            graph = current.get("@graph")
            if isinstance(graph, list):
                stack.extend(graph)
            for value in current.values():
                if isinstance(value, dict):
                    stack.append(value)
                elif isinstance(value, list):
                    stack.extend(value)
        elif isinstance(current, list):
            stack.extend(current)
    return out


def _parse_json_ld_jobs(soup: BeautifulSoup) -> dict:
    job_data = {
        "title": "", "description": "", "company": "", "location": "",
        "employment_type": "", "salary": "",
    }
    scripts = soup.find_all("script", attrs={"type": "application/ld+json"})
    for script in scripts:
        raw_json = script.string or script.get_text() or ""
        raw_json = safe_text(raw_json)
        if not raw_json:
            continue
        try:
            payload = json.loads(raw_json)
        except Exception:
            continue

        items = _flatten_json_candidates(payload)
        for item in items:
            if not isinstance(item, dict):
                continue
            type_value = item.get("@type", "")
            if isinstance(type_value, list):
                type_value = " ".join(type_value)
            if "JobPosting" not in safe_text(type_value):
                continue

            hiring_org = item.get("hiringOrganization", {}) if isinstance(item.get("hiringOrganization"), dict) else {}
            location_obj = item.get("jobLocation", {})
            if isinstance(location_obj, list) and location_obj:
                location_obj = location_obj[0]
            if not isinstance(location_obj, dict):
                location_obj = {}
            place = location_obj.get("address", {}) if isinstance(location_obj.get("address"), dict) else {}

            salary_obj = item.get("baseSalary", {}) if isinstance(item.get("baseSalary"), dict) else {}
            value_obj = salary_obj.get("value", {}) if isinstance(salary_obj.get("value"), dict) else {}
            min_val = value_obj.get("minValue")
            max_val = value_obj.get("maxValue")
            currency = value_obj.get("currency") or salary_obj.get("currency")

            salary = ""
            if min_val and max_val and currency:
                salary = f"{currency} {min_val}-{max_val}"
            elif min_val and currency:
                salary = f"{currency} {min_val}"

            job_data["title"] = first_non_empty(job_data["title"], item.get("title"))
            job_data["description"] = first_non_empty(job_data["description"], item.get("description"))
            job_data["company"] = first_non_empty(job_data["company"], hiring_org.get("name"))
            job_data["location"] = first_non_empty(
                job_data["location"],
                place.get("addressLocality"),
                place.get("addressRegion"),
                place.get("addressCountry"),
            )
            job_data["employment_type"] = first_non_empty(job_data["employment_type"], item.get("employmentType"))
            job_data["salary"] = first_non_empty(job_data["salary"], salary)

    return job_data


def _extract_linkedin_full_description(soup: BeautifulSoup) -> str:
    """
    Extrae la descripción completa del puesto desde el cuerpo HTML de LinkedIn.
    """
    # 1. Estrategia principal: Usar clases CSS nativas de LinkedIn
    desc_div = soup.find("div", class_="show-more-less-html__markup")
    if desc_div:
        return safe_text(desc_div.get_text(" ", strip=True))
        
    core_sections = soup.find_all("div", class_="core-section-container__content")
    for section in core_sections:
        text = section.get_text(" ", strip=True)
        if len(text) > 250:  # Heurística: la descripción suele ser sustancial
            return safe_text(text)

    # 2. Estrategia Fallback: Buscar marcadores de texto en el Body
    body = soup.get_text(" ", strip=True)
    # Marcadores de inicio de la descripción del puesto
    start_markers = ["About the job", "Job Title:", "Role Summary", "Role summary", "About this role"]
    # Marcadores de fin (contenido que ya no es descripción)
    end_markers = [
        "Show more Show less",
        "Seniority level",
        "Employment type",
        "Job function",
        "Industries",
        "Similar jobs",
        "Featured Benefits",
        "People also viewed",
        "Referrals increase",
    ]
    start_idx = -1
    for marker in start_markers:
        pos = body.find(marker)
        if pos != -1:
            start_idx = pos
            break
    if start_idx == -1:
        return ""

    # Buscar el primer marcador de fin después del inicio
    search_region = body[start_idx:]
    end_idx = len(search_region)
    for marker in end_markers:
        pos = search_region.find(marker)
        if pos != -1 and pos < end_idx:
            end_idx = pos

    chunk = search_region[:end_idx]
    # Limpiar: quitar "Show more", saltos múltiples, etc.
    chunk = re.sub(r"\s+", " ", chunk)
    chunk = re.sub(r"See this and similar jobs on LinkedIn\.?", "", chunk, flags=re.IGNORECASE)
    return safe_text(chunk)


def _parse_description_sections(full_description: str) -> dict[str, str]:
    """
    Extrae Job Summary, Responsibilities, Requirements y Benefits de la descripción completa.
    Basado en la estructura típica de LinkedIn y portales similares.
    """
    result = {"job_summary": "", "responsibilities": "", "requirements": "", "benefits": ""}
    if not full_description or len(full_description) < 20:
        return result

    text = full_description

    def find_first(patterns, text_to_search, start_pos=0):
        min_pos = -1
        for p in patterns:
            match = re.search(p, text_to_search[start_pos:], re.IGNORECASE)
            if match:
                pos = match.start() + start_pos
                if min_pos == -1 or pos < min_pos:
                    min_pos = pos
        return min_pos

    summary_markers = [r"\brole summary\b", r"\bjob summary\b", r"\bsummary\b", r"\boverview\b", r"\bacerca del puesto\b", r"\bdescripci[oó]n\b"]
    resp_start = [r"\bkey responsibilities\b", r"\bresponsibilities\b", r"\bresponsabilidades\b", r"\bwhat you'll do\b"]
    req_start = [r"\bminimum qualifications\b", r"\brequirements\b", r"\brequisitos\b", r"\bqualifications\b", r"\bpreferred qualifications\b"]
    
    ben_start_markers = [r"\bwhat we offer\b", r"\bbenefits\b", r"\bperks\b", r"\blo que ofrecemos\b", r"\bbeneficios\b"]
    req_end_markers = ben_start_markers + [r"\bequal employment\b", r"\beeo\b", r"\bdiversity\b", r"\bshow more\b", r"\bshow less\b", r"\bsimilar jobs\b"]
    ben_end_markers = [r"\bequal employment\b", r"\beeo\b", r"\bdiversity\b", r"\bshow more\b", r"\bshow less\b", r"\bsimilar jobs\b", r"\babout us\b"]

    # Job Summary
    summary_end = len(text)
    pos = find_first(resp_start, text)
    if pos != -1: summary_end = pos
    
    pos = find_first(summary_markers, text)
    if pos != -1:
        chunk = text[pos:summary_end]
        chunk = re.sub(r"^[\w\s]+[:]?\s*", "", chunk, count=1, flags=re.IGNORECASE)
        result["job_summary"] = safe_text(re.sub(r"\s+", " ", chunk))

    # Responsibilities
    resp_end = len(text)
    pos = find_first(req_start, text)
    if pos != -1 and pos < resp_end: resp_end = pos

    pos = find_first(resp_start, text)
    if pos != -1:
        chunk = text[pos:resp_end]
        chunk = re.sub(r"^[\w\s]+[:]?\s*", "", chunk, count=1, flags=re.IGNORECASE)
        result["responsibilities"] = safe_text(re.sub(r"\s+", " ", chunk))

    # Requirements
    req_end = len(text)
    pos = find_first(req_end_markers, text)
    if pos != -1 and pos < req_end: req_end = pos
    
    pos = find_first(req_start, text)
    if pos != -1:
        chunk = text[pos:req_end]
        chunk = re.sub(r"^[\w\s]+[:]?\s*", "", chunk, count=1, flags=re.IGNORECASE)
        result["requirements"] = safe_text(re.sub(r"\s+", " ", chunk))
        
    # Benefits
    ben_start = find_first(ben_start_markers, text)
    if ben_start != -1:
        ben_end = len(text)
        pos = find_first(ben_end_markers, text, start_pos=ben_start + 10)
        if pos != -1 and pos < ben_end:
            ben_end = pos
            
        chunk = text[ben_start:ben_end]
        chunk = re.sub(r"^[\w\s]+[:]?\s*", "", chunk, count=1, flags=re.IGNORECASE)
        result["benefits"] = safe_text(re.sub(r"\s+", " ", chunk))

    return result


def _parse_indeed(soup: BeautifulSoup, url: str) -> dict | None:
    """Extract structured data from Indeed viewjob pages."""
    # Indeed uses JSON-LD heavily; also has specific selectors
    json_ld = _parse_json_ld_jobs(soup)
    if json_ld.get("title"):
        return json_ld  # JSON-LD is reliable on Indeed

    # Fallback: Indeed-specific selectors
    title_el = soup.find("h1", class_=re.compile(r"jobTitle|job-title", re.IGNORECASE))
    company_el = soup.find(attrs={"data-company-name": True}) or soup.find(class_=re.compile(r"companyName|company-name", re.IGNORECASE))
    location_el = soup.find(class_=re.compile(r"companyLocation|company-location", re.IGNORECASE))
    desc_el = soup.find("div", id="jobDescriptionText") or soup.find("div", class_="jobsearch-jobDescriptionText")

    if not title_el:
        return None

    return {
        "title": safe_text(title_el.get_text()) if title_el else "",
        "company": safe_text(company_el.get_text()) if company_el else "",
        "location": safe_text(location_el.get_text()) if location_el else "",
        "description": safe_text(desc_el.get_text(" ", strip=True)) if desc_el else "",
        "salary": "", "employment_type": "",
    }


def _parse_greenhouse_lever(soup: BeautifulSoup, url: str) -> dict | None:
    """Extract structured data from Greenhouse and Lever ATS pages."""
    domain = urlparse(url).netloc

    # Greenhouse: boards.greenhouse.io or jobs.lever.co
    if "greenhouse.io" in domain:
        title_el = soup.find("h1", class_="app-title") or soup.find("h1")
        company_el = soup.find("span", class_="company-name")
        location_el = soup.find("div", class_="location")
        desc_el = soup.find("div", id="content")

        if title_el:
            return {
                "title": safe_text(title_el.get_text()),
                "company": safe_text(company_el.get_text()) if company_el else "",
                "location": safe_text(location_el.get_text()) if location_el else "",
                "description": safe_text(desc_el.get_text(" ", strip=True)) if desc_el else "",
                "salary": "", "employment_type": "",
            }

    if "lever.co" in domain:
        title_el = soup.find("h2") or soup.find("h1")
        location_el = soup.find("div", class_="posting-categories")
        desc_el = soup.find("div", class_=re.compile(r"posting-page|section-wrapper"))

        # Company from page title: "Job Title - Company"
        company = ""
        page_title = soup.title.get_text() if soup.title else ""
        if " - " in page_title:
            parts = page_title.split(" - ")
            company = safe_text(parts[-1]) if len(parts) > 1 else ""

        if title_el:
            return {
                "title": safe_text(title_el.get_text()),
                "company": company,
                "location": safe_text(location_el.get_text()) if location_el else "",
                "description": safe_text(desc_el.get_text(" ", strip=True)) if desc_el else "",
                "salary": "", "employment_type": "",
            }

    return None


def _is_linkedin_generic_search(title: str, soup: BeautifulSoup, final_url: str = "") -> bool:
    body_start = soup.get_text(" ", strip=True)[:500]
    final_path = urlparse(final_url or "").path.lower()
    return (
        "/jobs/search" in final_path
        or "Top 23" in title
        or "Leverage your professional network" in body_start
        or re.search(r"\d+([,+]\d+)*\s+.*jobs\s+in", title, re.IGNORECASE) is not None
    )


def _link_partial_result(url: str, reason: str, message: str, *, final_url: str | None = None, status_code: int | None = None) -> dict:
    result = _base_extraction_result(url, final_url=final_url, status_code=status_code)
    result["extraction_status"] = "manual_review"
    result["extraction_reason"] = "linkedin_generic_redirect" if reason == "generic_search_redirect" else "linkedin_auth_wall"
    result["extraction_error"] = message
    result["missing_fields"] = list(REQUIRED_EXTRACTION_FIELDS)
    logger.warning(
        "Expected LinkedIn extraction issue url=%s platform=%s final_url=%s status_code=%s reason=%s external_id=%s",
        url,
        result["platform"],
        final_url,
        status_code,
        reason,
        result["external_id"],
    )
    return result


def _linkedin_company_candidates(soup: BeautifulSoup, title: str, og_desc_raw: str, json_ld: dict) -> list[str]:
    candidates = [json_ld.get("company", "")]
    for attrs in (
        {"property": "og:site_name"},
        {"property": "og:title"},
        {"name": "twitter:title"},
        {"name": "description"},
    ):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            candidates.append(tag.get("content"))

    parsed = parse_linkedin_from_meta(title, og_desc_raw)
    candidates.append(parsed.get("company", ""))

    for selector in [".topcard__org-name-link", ".topcard__flavor", ".sub-nav-cta__optional-url", "a[href*='/company/']"]:
        for tag in soup.select(selector):
            candidates.append(tag.get_text(" ", strip=True))

    text = soup.get_text(" ", strip=True)
    match = re.search(r"([A-Z][\w&.,' -]{2,80})\s+hiring\s+", text)
    if match:
        candidates.append(match.group(1))
    return candidates


def _select_company(candidates: list[str], url: str, *, allow_domain_fallback: bool = True) -> str:
    for candidate in candidates:
        cleaned = safe_text(candidate)
        cleaned = re.sub(r"\s+hiring\s+.*$", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s+\|\s+LinkedIn$", "", cleaned, flags=re.IGNORECASE)
        if cleaned and not is_generic_company_name(cleaned):
            return cleaned
    return infer_company_from_domain(url) if allow_domain_fallback else ""


def _extract_location_from_meta(soup: BeautifulSoup) -> str:
    for attrs in (
        {"property": "job:location"},
        {"name": "job:location"},
        {"name": "location"},
        {"property": "og:description"},
        {"name": "description"},
    ):
        tag = soup.find("meta", attrs=attrs)
        if not tag or not tag.get("content"):
            continue
        location = _extract_location_from_text(tag.get("content", ""))
        if location:
            return location
    return ""


def _extract_location_from_text(text: str) -> str:
    cleaned = safe_text(text)
    if not cleaned:
        return ""
    for known_location in ("Santiago, Chile", "United States", "Santiago", "Chile", "Remote", "Hybrid", "On-site", "Onsite"):
        if re.search(rf"\b{re.escape(known_location)}\b", cleaned, flags=re.IGNORECASE):
            return known_location
    patterns = [
        r"(?:Location|Ubicaci[oó]n)\s*[:\-]\s*([A-ZÁÉÍÓÚÑ][^|.;\n]{2,80})",
        r"\b(Santiago,\s*Chile)\b",
        r"\b(Santiago)\b",
        r"\b(Chile)\b",
        r"\b(United States)\b",
        r"\b(Remote|Hybrid|On-site|Onsite)\b",
        r"\b([A-Z][a-z][\w\s]{2,30},\s?[A-Z]{2})\b",
    ]
    stop_words = {
        "clear", "apply", "filter", "click", "show", "search", "browse",
        "submit", "reset", "enter", "type", "none", "select", "choose",
        "view", "see", "sign", "login", "register", "close", "open",
    }
    for pattern in patterns:
        match = re.search(pattern, cleaned, flags=re.IGNORECASE)
        if not match:
            continue
        candidate = safe_text(match.group(1))
        candidate = re.sub(r"\((?:hybrid|remote|on-?site)\)", "", candidate, flags=re.IGNORECASE).strip()
        candidate = candidate.rstrip(" ,")
        words = candidate.lower().split()
        if candidate and len(candidate) <= 80 and not any(word in stop_words for word in words):
            return candidate
    return ""


def _parse_html(html: str, url: str, *, final_url: str | None = None, status_code: int | None = None) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    normalized_url = normalize_job_url(url)
    domain = urlparse(normalized_url).netloc.replace("www.", "")
    platform = detect_platform(url)

    # Board-specific parsers (fast path)
    board_data = None
    if "indeed.com" in domain:
        board_data = _parse_indeed(soup, url)
    elif "greenhouse.io" in domain or "lever.co" in domain:
        board_data = _parse_greenhouse_lever(soup, url)

    if board_data and board_data.get("title"):
        desc = board_data.get("description", "")
        sections = _parse_description_sections(desc)
        body_text = safe_text(soup.get_text(" ", strip=True))
        mixed_text = f"{board_data.get('title', '')} {desc} {body_text[:5000]}"
        apply_link, apply_type = extract_apply_link(soup, url)
        result = {
            "title": clean_title(board_data.get("title", ""), board_data.get("company", "")),
            "description": desc,
            "company": _select_company([board_data.get("company", "")], url),
            "salary": first_non_empty(board_data.get("salary"), extract_salary(mixed_text)),
            "remote": infer_remote(mixed_text),
            "type": first_non_empty(board_data.get("employment_type"), infer_type(mixed_text)),
            "location": board_data.get("location", ""),
            "source": platform, "platform": platform, "url": normalized_url,
            "original_url": url, "final_url": final_url,
            "status_code": status_code,
            "job_summary": sections.get("job_summary", ""),
            "responsibilities": sections.get("responsibilities", ""),
            "requirements": sections.get("requirements", ""),
            "benefits": sections.get("benefits", ""),
            "contact": extract_contact_info(mixed_text),
            "apply_link": apply_link, "apply_type": apply_type,
        }
        return _finalize_extraction_result(result)

    json_ld = _parse_json_ld_jobs(soup)

    title = ""
    og_title = soup.find("meta", attrs={"property": "og:title"})
    if og_title and og_title.get("content"):
        title = safe_text(og_title.get("content"))
    if not title and soup.title:
        title = safe_text(soup.title.get_text())
    title = first_non_empty(json_ld.get("title"), title)
    
    # Auth Wall / Search Redirect Detection
    if "linkedin.com" in domain:
        if title.lower() in ["linkedin", "linkedin login, sign in", "sign up | linkedin"] or "sign in" in title.lower():
            return _link_partial_result(
                url,
                "auth_wall",
                "LinkedIn blocked extraction with auth wall or captcha",
                final_url=final_url,
                status_code=status_code,
            )
        if _is_linkedin_generic_search(title, soup, final_url):
            return _link_partial_result(
                url,
                "generic_search_redirect",
                "LinkedIn redirected to generic search page",
                final_url=final_url,
                status_code=status_code,
            )

    # Descripción: priorizar la más completa (más larga y con mejor contenido)
    candidates = []
    json_desc = json_ld.get("description", "")
    if json_desc:
        candidates.append(("json_ld", safe_text(BeautifulSoup(json_desc, "html.parser").get_text(" ", strip=True))))

    og_desc = soup.find("meta", attrs={"property": "og:description"})
    if og_desc and og_desc.get("content"):
        candidates.append(("og", safe_text(og_desc.get("content"))))

    if "linkedin.com" in domain:
        linkedin_full = _extract_linkedin_full_description(soup)
        if linkedin_full:
            candidates.append(("linkedin_body", linkedin_full))

    if not candidates:
        p_tags = [safe_text(p.get_text()) for p in soup.find_all("p")]
        p_tags = [p for p in p_tags if len(p) > 40]
        desc_fallback = " ".join(p_tags[:5])
        if desc_fallback:
            candidates.append(("p_tags", desc_fallback))

    # Elegir la descripción más larga que tenga contenido útil (evitar las muy cortas)
    description = ""
    for _, cand in sorted(candidates, key=lambda x: -len(x[1])):
        if len(cand) > 100:  # Preferir descripciones sustanciales
            description = cand
            break
    if not description and candidates:
        description = max((c[1] for c in candidates), key=len)

    body_text = safe_text(soup.get_text(" ", strip=True))
    mixed_text = f"{title} {description} {body_text[:5000]}"

    company = ""
    og_site = soup.find("meta", attrs={"property": "og:site_name"})
    if og_site and og_site.get("content"):
        company = safe_text(og_site.get("content"))

    domain = urlparse(normalized_url).netloc.replace("www.", "")
    source = platform
    company = _select_company([json_ld.get("company"), company], url)

    salary = first_non_empty(json_ld.get("salary"), extract_salary(mixed_text))
    remote = infer_remote(mixed_text)
    job_type = first_non_empty(json_ld.get("employment_type"), infer_type(mixed_text))

    location = ""
    _LOCATION_STOP_WORDS = {
        "clear", "apply", "filter", "click", "show", "search", "browse",
        "submit", "reset", "enter", "type", "none", "select", "choose",
        "view", "see", "sign", "login", "register", "close", "open",
    }
    if not json_ld.get("location"):
        location_patterns = [
            r"(?:Location|Ubicaci[oó]n)\s*[:\-]\s*([^|.,;\n]{3,60})",
            r"\b([A-Z][a-z][\w\s]{2,30},\s?[A-Z]{2})\b",
        ]
        for pattern in location_patterns:
            match = re.search(pattern, mixed_text, flags=re.IGNORECASE)
            if match:
                candidate = safe_text(match.group(1))
                words = candidate.lower().split()
                if len(candidate) <= 60 \
                        and not re.search(r"\b(are|is|we|you|our|the|and|for|with)\b", candidate, re.IGNORECASE) \
                        and not any(w in _LOCATION_STOP_WORDS for w in words) \
                        and re.search(r"[A-Z]", candidate):
                    location = candidate
                    break
    location = first_non_empty(json_ld.get("location"), _extract_location_from_meta(soup), _extract_location_from_text(mixed_text), location)

    if "linkedin.com" in domain:
        og_desc_raw = og_desc.get("content", "") if og_desc else ""
        li = parse_linkedin_from_meta(title, og_desc_raw)
        title = first_non_empty(li.get("title"), title)
        company = _select_company(
            _linkedin_company_candidates(soup, title, og_desc_raw, json_ld),
            url,
            allow_domain_fallback=False,
        )
        visible_location = ""
        for selector in [".topcard__flavor--bullet", ".job-search-card__location", ".sub-nav-cta__meta-text"]:
            for tag in soup.select(selector):
                visible_location = first_non_empty(visible_location, _extract_location_from_text(tag.get_text(" ", strip=True)))
        location = first_non_empty(json_ld.get("location"), li.get("location"), visible_location, location)
        job_type = first_non_empty(json_ld.get("employment_type"), li.get("type"), job_type)
        remote = first_non_empty(li.get("remote"), remote)
        # Mantener nuestra descripción completa; solo usar la de meta si está vacía
        description = first_non_empty(description, li.get("description"))

    title = clean_title(title, company)
    description = safe_text(BeautifulSoup(description, "html.parser").get_text(" ", strip=True))

    # Extraer Job Summary, Responsibilities, Requirements y Benefits de la descripción
    sections = _parse_description_sections(description)
    job_summary = sections.get("job_summary", "")
    responsibilities = sections.get("responsibilities", "")
    requirements = sections.get("requirements", "")
    benefits = sections.get("benefits", "")

    contact = extract_contact_info(mixed_text)
    apply_link, apply_type = extract_apply_link(soup, url)

    # Only clear company if it's a generic platform name (not extracted from meta hiring pattern)
    if is_generic_company_name(company):
        company = ""

    result = {
        "title": title, "description": description, "company": company, "salary": salary,
        "remote": remote, "type": job_type, "location": location,
        "source": source, "platform": platform, "url": normalized_url,
        "original_url": url, "final_url": final_url,
        "status_code": status_code,
        "external_id": extract_linkedin_job_id(url), "linkedin_job_id": extract_linkedin_job_id(url),
        "job_summary": job_summary, "responsibilities": responsibilities, "requirements": requirements,
        "benefits": benefits, "contact": contact,
        "apply_link": apply_link, "apply_type": apply_type,
    }
    return _finalize_extraction_result(result)


def _validate_extraction(result: dict, url: str) -> None:
    """Logs warnings for suspicious or low-quality extraction results."""
    title = result.get("title", "")
    company = result.get("company", "")
    salary = result.get("salary", "")
    domain = urlparse(url).netloc.replace("www.", "")
    platform = result.get("platform") or detect_platform(url)
    missing_fields = result.get("missing_fields", [])

    logger.info(
        "Extraction result url=%s platform=%s final_url=%s status_code=%s status=%s extracted_fields=%s missing_fields=%s error=%s",
        url,
        platform,
        result.get("final_url"),
        result.get("status_code"),
        result.get("extraction_status", ""),
        [field for field in REQUIRED_EXTRACTION_FIELDS if result.get(field)],
        missing_fields,
        result.get("extraction_error", ""),
    )

    if result.get("extraction_status") in CLASSIFIED_FAILURE_STATUSES and result.get("extraction_reason"):
        return

    if not title:
        logger.warning("Empty title extracted from %s", url)
    elif len(title) > 100:
        logger.warning("Unusually long title (%d chars) from %s: %.60s...", len(title), url, title)

    if not company:
        logger.warning("Missing company field from %s (platform=%s, status=%s)", url, platform, result.get("extraction_status", ""))
    elif is_generic_company_name(company):
        logger.warning("Generic company '%s' rejected from %s", company, url)
    elif canonical(company) == domain.split(".")[0].lower():
        logger.warning("Company '%s' matches domain name for %s — may be a fallback", company, url)

    if salary and re.search(r"\d{10}", salary.replace(",", "").replace(".", "")):
        logger.warning("Salary '%s' looks like a phone number from %s", salary, url)

    if not result.get("description"):
        logger.warning("Empty description extracted from %s", url)


def fetch_publication_data(
    url: str,
    *,
    timeout: int = 20,
    max_retries: int = 3,
    retry_delay: float = 2,
    cache_enabled: bool = True,
    cache_ttl_hours: float = 24,
    rate_limit_delay: float = 0,
) -> dict:
    """
    Extrae datos de una publicación de empleo.
    Incluye reintentos, caché y rate limiting.
    """
    if rate_limit_delay > 0:
        time.sleep(rate_limit_delay)

    html: str | None = None
    final_url = None
    status_code: int | None = None
    fetched_from_network = False
    if cache_enabled:
        html = cache_get(url, ttl_hours=cache_ttl_hours)

    if html is None:
        last_error: Exception | None = None
        for attempt in range(max_retries):
            try:
                # Rotar headers si falló por 403
                headers = REQ_HEADERS if attempt % 2 == 0 else FALLBACK_HEADERS
                response = _session.get(url, timeout=timeout, headers=headers)
                final_url = getattr(response, "url", "") or ""
                status_code = getattr(response, "status_code", None)
                logger.info(
                    "Fetch attempt url=%s platform=%s attempt=%d status_code=%s final_url=%s redirected=%s",
                    url,
                    detect_platform(url),
                    attempt + 1,
                    status_code,
                    final_url,
                    bool(final_url and normalize_job_url(final_url) != normalize_job_url(url)),
                )
                response.raise_for_status()
                html = response.text
                fetched_from_network = True
                break
            except requests.exceptions.HTTPError as e:
                status = e.response.status_code if e.response is not None else 0
                final_url = getattr(e.response, "url", None) if e.response is not None else final_url
                status_code = status or status_code
                if status == 404:
                    result = _failed_extraction_result(url, "Error 404: The page does not exist or the job posting was removed.", reason="not_found", final_url=final_url, status_code=status_code)
                    _validate_extraction(result, url)
                    return result
                if status in (401, 403):
                    # Sometimes the HTML is still in the body
                    body = e.response.text if e.response is not None else ""
                    if body and "<title>" in body and "cloudflare" not in body.lower():
                        html = body
                        break
                    result = _failed_extraction_result(
                        url,
                        "This site blocked the request. Try again in a few minutes or complete manually.",
                        reason="blocked",
                        final_url=final_url,
                        status_code=status_code,
                    )
                    _validate_extraction(result, url)
                    return result
                last_error = e
                logger.warning("Attempt %d failed for %s: %s", attempt + 1, url, e)
                if status in TRANSIENT_HTTP_STATUSES and attempt < max_retries - 1:
                    time.sleep(retry_delay)
                    continue
                result = _failed_extraction_result(url, f"HTTP {status}: Could not extract job data.", reason=f"http_{status}" if status else "http_error", final_url=final_url, status_code=status_code)
                _validate_extraction(result, url)
                return result
            except requests.exceptions.Timeout:
                last_error = requests.exceptions.Timeout(f"Timeout for {url}")
                logger.warning("Attempt %d timed out for %s", attempt + 1, url)
                if attempt == max_retries - 1:
                    result = _failed_extraction_result(url, "The page took too long to respond. Try again later.", reason="timeout")
                    _validate_extraction(result, url)
                    return result
                time.sleep(retry_delay)
            except requests.exceptions.ConnectionError as e:
                last_error = e
                logger.warning("Connection error for %s: %s", url, e)
                if attempt == max_retries - 1:
                    result = _failed_extraction_result(url, "Could not connect to the site. Check your internet connection.", reason="connection_error")
                    _validate_extraction(result, url)
                    return result
                time.sleep(retry_delay)
            except Exception as e:
                last_error = e
                logger.warning("Attempt %d failed for %s: %s", attempt + 1, url, e)
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
        if html is None:
            message = str(last_error) if last_error else "Could not extract job data. The page might require login."
            result = _failed_extraction_result(url, message, final_url=final_url, status_code=status_code)
            _validate_extraction(result, url)
            return result

    try:
        result = _parse_html(html, url, final_url=final_url, status_code=status_code)
    except Exception as e:
        logger.exception("Unexpected parser error for %s", url)
        result = _failed_extraction_result(url, "Unexpected parser error. The link was saved for manual review.", final_url=final_url, status_code=status_code)
    if cache_enabled and fetched_from_network and result.get("extraction_status") == "success":
        cache_set(url, html)
    _validate_extraction(result, url)
    return result
