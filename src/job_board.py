"""Pure helpers for the job board UI.

These functions keep search, status grouping, and URL preparation testable
without booting the CustomTkinter interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from collections import Counter
from urllib.parse import parse_qs, urlparse

from .utils import extract_urls_from_text, is_valid_url, normalize_job_url, safe_text


STATUS_TO_APPLY = "To Apply"
STATUS_APPLIED = "Applied"
STATUS_VIEWED = "Viewed"
STATUS_INTERVIEWING = "Interviewing"
STATUS_OFFER = "Offer"

BOARD_STATUSES = (
    STATUS_TO_APPLY,
    STATUS_APPLIED,
    STATUS_VIEWED,
    STATUS_INTERVIEWING,
    STATUS_OFFER,
)


SEARCH_FIELDS = (
    "job title",
    "final company",
    "company",
    "status",
    "job post",
    "url",
    "applied date",
    "applied website",
    "source",
    "job description",
    "description",
    "job summary",
    "responsibilities",
    "requirements",
    "benefits",
    "location",
    "pay/salary range",
    "salary",
    "pref",
    "remote",
    "type",
    "contact",
)


@dataclass(frozen=True)
class PreparedUrls:
    urls: list[str]
    invalid: list[str]
    duplicate_input: list[str]
    duplicate_existing: list[str]


@dataclass(frozen=True)
class SearchState:
    draft_query: str = ""
    applied_query: str = ""


@dataclass(frozen=True)
class Insight:
    filter_key: str
    count: int
    label: str
    description: str


@dataclass(frozen=True)
class BoardAnalytics:
    total: int
    applied: int
    interviewing: int
    offers: int
    not_selected: int
    response_rate: float | None
    salary_min: float | None
    salary_max: float | None
    top_companies: tuple[tuple[str, int], ...]
    this_week: int


def normalize_status(status: str | None) -> str:
    """Map messy Excel status values to the Kanban column names."""
    text = safe_text(status).lower()
    if "interview" in text:
        return STATUS_INTERVIEWING
    if "offer" in text:
        return STATUS_OFFER
    if "viewed" in text or "seen" in text:
        return STATUS_VIEWED
    if "applied" in text or "sent" in text:
        return STATUS_APPLIED
    return STATUS_TO_APPLY


def is_truthy_flag(value: str | bool | int | None) -> bool:
    """Return True for common spreadsheet boolean values."""
    if isinstance(value, bool):
        return value
    text = safe_text(value).lower()
    return text in {"1", "true", "yes", "y", "si", "sí", "checked", "x"}


def normalize_bool_text(value: str | bool | int | None, default: str = "FALSE") -> str:
    if value in (None, ""):
        return default
    return "TRUE" if is_truthy_flag(value) else "FALSE"


def normalize_job_record(row: dict) -> dict:
    """Return a UI-safe row with legacy Not Selected status migrated to flags."""
    status_text = safe_text(row.get("status", ""))
    status_lower = status_text.lower()
    legacy_not_selected = "not selected" in status_lower or "rejected" in status_lower
    archived_value = safe_text(row.get("archived", ""))
    archived = is_truthy_flag(archived_value) or (
        legacy_not_selected and archived_value == ""
    )
    not_selected = is_truthy_flag(row.get("not selected", "")) or legacy_not_selected

    return {
        **row,
        "status": STATUS_TO_APPLY
        if legacy_not_selected
        else normalize_status(status_text),
        "archived": "TRUE" if archived else "FALSE",
        "not selected": "TRUE" if not_selected else "FALSE",
    }


def get_active_jobs(rows: list[dict]) -> list[dict]:
    """Return non-archived, non-rejected jobs as normalized copies."""
    normalized = [normalize_job_record(row) for row in rows]
    return [
        row
        for row in normalized
        if not is_truthy_flag(row.get("archived"))
        and not is_truthy_flag(row.get("not selected"))
    ]


def get_not_selected_jobs(rows: list[dict]) -> list[dict]:
    """Return active jobs marked as not selected."""
    normalized = [normalize_job_record(row) for row in rows]
    return [
        row
        for row in normalized
        if is_truthy_flag(row.get("not selected"))
        and not is_truthy_flag(row.get("archived"))
    ]


def get_archived_jobs(rows: list[dict]) -> list[dict]:
    """Return archived jobs as normalized copies."""
    normalized = [normalize_job_record(row) for row in rows]
    return [row for row in normalized if is_truthy_flag(row.get("archived"))]


def build_search_text(row: dict) -> str:
    """Build the searchable text blob for one job row."""
    return " ".join(safe_text(row.get(field, "")) for field in SEARCH_FIELDS).lower()


def prepare_board_rows(rows: list[dict]) -> list[dict]:
    """Normalize rows once and attach cached search text for faster filtering."""
    prepared = []
    for row in rows:
        normalized = normalize_job_record(row)
        prepared.append({**normalized, "_search_text": build_search_text(normalized)})
    return prepared


def filter_jobs(rows: list[dict], query: str) -> list[dict]:
    """Return rows whose searchable fields contain all query tokens."""
    tokens = [token for token in safe_text(query).lower().split() if token]
    if not tokens:
        return list(rows)

    results = []
    for row in rows:
        searchable = row.get("_search_text") or build_search_text(row)
        if all(token in searchable for token in tokens):
            results.append(row)
    return results


def group_jobs_by_status(rows: list[dict]) -> dict[str, list[dict]]:
    grouped = {status: [] for status in BOARD_STATUSES}
    for row in rows:
        grouped[normalize_status(row.get("status", ""))].append(row)
    return grouped


def calculate_board_analytics(
    rows: list[dict], today: date | None = None
) -> BoardAnalytics:
    current_day = today or datetime.now().date()
    week_ago = current_day - timedelta(days=7)
    applied = interviewing = offers = not_selected = week_count = 0
    salaries: list[float] = []
    companies: list[str] = []

    for row in rows:
        status = safe_text(row.get("status", "")).lower()
        if "interview" in status:
            interviewing += 1
        elif "offer" in status:
            offers += 1
        elif (
            is_truthy_flag(row.get("not selected"))
            or "not selected" in status
            or "rejected" in status
        ):
            not_selected += 1
        elif "applied" in status or "sent" in status:
            applied += 1

        salary = safe_text(row.get("pay/salary range", ""))
        if salary:
            for number in re.findall(r"[\d,]+(?:\.\d+)?", salary.replace(",", "")):
                try:
                    value = float(number)
                except ValueError:
                    continue
                if value > 1000:
                    salaries.append(value)

        company = safe_text(row.get("final company", ""))
        if company:
            companies.append(company)

        date_text = safe_text(row.get("applied date", ""))
        if date_text:
            try:
                applied_date = datetime.strptime(date_text[:10], "%Y-%m-%d").date()
            except (ValueError, IndexError):
                applied_date = None
            if applied_date and applied_date >= week_ago:
                week_count += 1

    acted = applied + interviewing + offers
    response_rate = ((interviewing + offers) / acted * 100) if acted else None
    return BoardAnalytics(
        total=len(rows),
        applied=applied,
        interviewing=interviewing,
        offers=offers,
        not_selected=not_selected,
        response_rate=response_rate,
        salary_min=min(salaries) if salaries else None,
        salary_max=max(salaries) if salaries else None,
        top_companies=tuple(Counter(companies).most_common(3)),
        this_week=week_count,
    )


def _days_since(date_str: str, today: date | None = None) -> int:
    """Days elapsed since date_str (YYYY-MM-DD). Returns -1 if unparseable."""
    current = today or datetime.now().date()
    try:
        d = datetime.strptime(safe_text(date_str)[:10], "%Y-%m-%d").date()
        return (current - d).days
    except (ValueError, IndexError):
        return -1


QUICK_FILTER_LABELS: dict[str, str] = {
    "all": "All",
    "no_salary": "No Salary",
    "no_location": "No Location",
    "applied_7d": "Applied 7d+",
    "needs_review": "Needs Review",
}

_QUICK_FILTER_FNS: dict = {
    "no_salary": lambda row, today: (
        not safe_text(row.get("pay/salary range", "")).strip()
    ),
    "no_location": lambda row, today: not safe_text(row.get("location", "")).strip(),
    "applied_7d": lambda row, today: (
        normalize_status(row.get("status", "")) == STATUS_APPLIED
        and _days_since(safe_text(row.get("applied date", "")), today) >= 7
    ),
    "needs_review": lambda row, today: (
        safe_text(row.get("extraction status", "")).lower()
        in ("partial", "manual_review", "failed")
    ),
}


def apply_quick_filter(
    rows: list[dict], filter_key: str, today: date | None = None
) -> list[dict]:
    """Return rows matching the named quick filter. 'all' returns all rows unchanged."""
    fn = _QUICK_FILTER_FNS.get(filter_key)
    if fn is None:
        return list(rows)
    current = today or datetime.now().date()
    return [row for row in rows if fn(row, current)]


def detect_actionable_insights(
    active_jobs: list[dict],
    today: date | None = None,
    stale_days: int = 7,
) -> list[Insight]:
    """Return actionable insights derived from active job data.

    Each Insight maps to a quick filter key so the UI can activate it on click.
    """
    if not active_jobs:
        return []
    current = today or datetime.now().date()

    no_salary = sum(
        1 for r in active_jobs if not safe_text(r.get("pay/salary range", "")).strip()
    )
    stale_applied = sum(
        1
        for r in active_jobs
        if normalize_status(r.get("status", "")) == STATUS_APPLIED
        and _days_since(safe_text(r.get("applied date", "")), current) >= stale_days
    )
    needs_review = sum(
        1
        for r in active_jobs
        if safe_text(r.get("extraction status", "")).lower()
        in ("partial", "manual_review", "failed")
    )

    insights: list[Insight] = []
    if no_salary:
        insights.append(
            Insight(
                filter_key="no_salary",
                count=no_salary,
                label="No Salary",
                description=f"{no_salary} jobs without salary info",
            )
        )
    if stale_applied:
        insights.append(
            Insight(
                filter_key="applied_7d",
                count=stale_applied,
                label=f"Applied {stale_days}d+",
                description=f"{stale_applied} applied jobs with no update in {stale_days}+ days",
            )
        )
    if needs_review:
        insights.append(
            Insight(
                filter_key="needs_review",
                count=needs_review,
                label="Needs Review",
                description=f"{needs_review} jobs with incomplete extraction data",
            )
        )
    return insights


_TITLE_STOP_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "a",
        "an",
        "of",
        "in",
        "at",
        "for",
        "to",
        "and",
        "or",
        "with",
        "on",
        "as",
        "is",
        "be",
        "by",
        "from",
    }
)


def _title_tokens(title: str) -> frozenset[str]:
    """Normalize a job title to a frozenset of significant tokens."""
    words = re.findall(r"[a-z0-9]+", safe_text(title).lower())
    return frozenset(w for w in words if w not in _TITLE_STOP_WORDS and len(w) > 1)


def detect_duplicate_groups(active_jobs: list[dict]) -> set[str]:
    """Return the set of job URLs whose company+title combination is near-duplicate.

    Two jobs are considered duplicates when they share the same company (case-insensitive)
    and their title tokens overlap by at least 60% of the shorter title's tokens.
    """
    company_groups: dict[str, list[dict]] = {}
    for row in active_jobs:
        company = safe_text(row.get("final company", "")).lower().strip()
        if not company:
            continue
        company_groups.setdefault(company, []).append(row)

    duplicate_urls: set[str] = set()
    for jobs in company_groups.values():
        if len(jobs) < 2:
            continue
        for i, job_a in enumerate(jobs):
            for job_b in jobs[i + 1 :]:
                tokens_a = _title_tokens(job_a.get("job title", ""))
                tokens_b = _title_tokens(job_b.get("job title", ""))
                if not tokens_a or not tokens_b:
                    continue
                overlap = len(tokens_a & tokens_b)
                shorter = min(len(tokens_a), len(tokens_b))
                if shorter > 0 and overlap / shorter >= 0.6:
                    for job in (job_a, job_b):
                        url = safe_text(job.get("job post", "")).strip()
                        if url:
                            duplicate_urls.add(url)
    return duplicate_urls


def update_search_state(
    state: SearchState, draft_query: str | None = None, action: str = "type"
) -> SearchState:
    """Keep typed text separate from the query currently applied to the board."""
    draft = state.draft_query if draft_query is None else safe_text(draft_query)
    if action == "clear":
        return SearchState("", "")
    if action in {"search", "enter"}:
        return SearchState(draft, draft)
    return SearchState(draft, state.applied_query)


def _candidate_tokens(text: str) -> list[str]:
    candidates = extract_urls_from_text(text)
    seen = {normalize_job_url(url) for url in candidates}

    for raw in re.split(r"[\s,;]+", text):
        token = raw.strip().strip("<>()[]{}'\".,;:")
        if not token:
            continue
        if token.lower().startswith("www."):
            token = f"https://{token}"
        if token.lower().startswith(("http://", "https://")):
            normalized = normalize_job_url(token)
            if normalized not in seen:
                candidates.append(token)
                seen.add(normalized)
    return candidates


def _linkedin_external_id(url: str) -> str:
    normalized = normalize_job_url(url)
    if "linkedin.com" not in normalized.lower():
        return ""
    match = re.search(
        r"/jobs/view/(?:[^/?#]*?-)??(\d{6,})(?:[/?#]|$)", normalized, re.IGNORECASE
    )
    if match:
        return match.group(1)
    params = parse_qs(urlparse(normalized).query)
    for key in ("currentJobId", "jobId", "jobid"):
        values = params.get(key) or []
        if values and re.fullmatch(r"\d{6,}", values[0]):
            return values[0]
    return ""


def prepare_job_urls(text: str, existing_urls: set[str] | None = None) -> PreparedUrls:
    """Validate, normalize, and deduplicate pasted job links."""
    existing = existing_urls or set()
    normalized_existing = {normalize_job_url(url) for url in existing if url}
    urls: list[str] = []
    invalid: list[str] = []
    duplicate_input: list[str] = []
    duplicate_existing: list[str] = []
    seen: set[str] = set()
    seen_external_ids: set[str] = set()
    existing_external_ids = {_linkedin_external_id(url) for url in normalized_existing}
    existing_external_ids.discard("")

    for token in _candidate_tokens(text):
        cleaned = token.strip()
        if not is_valid_url(cleaned):
            invalid.append(cleaned)
            continue

        normalized = normalize_job_url(cleaned)
        external_id = _linkedin_external_id(normalized)
        if normalized in seen:
            duplicate_input.append(cleaned)
            continue
        if external_id and external_id in seen_external_ids:
            duplicate_input.append(cleaned)
            continue
        if normalized in normalized_existing:
            duplicate_existing.append(cleaned)
            continue
        if external_id and external_id in existing_external_ids:
            duplicate_existing.append(cleaned)
            continue

        seen.add(normalized)
        if external_id:
            seen_external_ids.add(external_id)
        urls.append(normalized)

    return PreparedUrls(
        urls=urls,
        invalid=invalid,
        duplicate_input=duplicate_input,
        duplicate_existing=duplicate_existing,
    )
