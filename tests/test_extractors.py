"""Tests para src.extractors."""
import logging

import pytest

from src.extractors import (
    clean_title,
    detect_platform,
    extract_salary,
    extract_linkedin_job_id,
    fetch_publication_data,
    infer_company_from_domain,
    infer_remote,
    infer_type,
    is_generic_company_name,
    parse_linkedin_from_meta,
    _parse_html,
)


def test_infer_remote():
    assert infer_remote("Remote work") == "Remote"
    assert infer_remote("Hybrid position") == "Hybrid"
    assert infer_remote("On-site only") == "Onsite"
    assert infer_remote("Remoto desde casa") == "Remote"
    assert infer_remote("in-office role") == "Onsite"
    assert infer_remote("") == ""


def test_infer_type():
    assert infer_type("Full-time position") == "Fulltime"
    assert infer_type("fulltime role") == "Fulltime"
    assert infer_type("Part time job") == "Part-time"
    assert infer_type("Contract role") == "Contract"
    assert infer_type("Contract to Hire opportunity") == "Contract to Hire"
    assert infer_type("") == ""


def test_extract_salary():
    result = extract_salary("Salary: $100,000 - $120,000 USD")
    assert "100" in result or "$" in result
    result2 = extract_salary("50,000 USD per year")
    assert "50" in result2 or "USD" in result2
    assert extract_salary("No salary info here") == ""
    # Evitar falsos positivos como ".K"
    assert extract_salary("Some random .K text") == ""
    assert ".K" not in (extract_salary("Pay: 50K") or "")
    # Reject applicant counts
    assert extract_salary("1,000+ applicants have applied") == ""
    assert extract_salary("7,000+ Senior PM jobs") == ""
    # Valid salaries still work
    assert "$40,000" in extract_salary("Salary: $40,000 - $60,000")


def test_clean_title():
    assert "Engineer" in clean_title("Engineer | LinkedIn", "LinkedIn")
    assert clean_title("", "Acme") == ""
    # Strip applicant count prefixes
    assert clean_title("7,000+ Senior PM jobs in US", "") == "Senior PM"
    assert clean_title("11,000+ Technical Program Manager jobs in United States", "") == "Technical Program Manager"
    # Normal titles unchanged
    assert clean_title("Software Engineer", "Google") == "Software Engineer"


def test_parse_linkedin_from_meta_company():
    result = parse_linkedin_from_meta("Google hiring Senior Engineer in NYC", "Some description")
    assert result["company"] == "Google"
    assert result["title"] == "Senior Engineer"


def test_parse_linkedin_from_meta_applicant_count():
    result = parse_linkedin_from_meta("7,000+ Senior PM jobs in United States", "Some description")
    assert result["title"] == "Senior PM"


def test_extract_linkedin_job_id_from_url():
    assert extract_linkedin_job_id("https://www.linkedin.com/jobs/view/4385347875/?trackingId=x") == "4385347875"
    assert extract_linkedin_job_id("https://linkedin.com/jobs/view/software-engineer-4385347875") == "4385347875"
    assert extract_linkedin_job_id("https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4385347875") == "4385347875"
    assert extract_linkedin_job_id("https://example.com/jobs/view/4385347875") == ""


def test_detect_platform_linkedin():
    assert detect_platform("https://www.linkedin.com/jobs/view/4385347875") == "LinkedIn"


def test_linkedin_redirect_returns_manual_review_without_destructive_exception():
    html = """
    <html>
      <head><title>7,000+ Product Manager jobs in United States</title></head>
      <body>Leverage your professional network to find jobs in United States</body>
    </html>
    """

    result = _parse_html(html, "https://www.linkedin.com/jobs/view/4385347875", final_url="https://www.linkedin.com/jobs/search")

    assert result["platform"] == "LinkedIn"
    assert result["external_id"] == "4385347875"
    assert result["extraction_status"] == "manual_review"
    assert result["extraction_reason"] == "linkedin_generic_redirect"
    assert result["extraction_error"] == "LinkedIn redirected to generic search page"
    assert result["missing_fields"] == ["title", "company", "location", "description"]


def test_fetch_publication_data_always_returns_consistent_structure_when_linkedin_redirects(monkeypatch, caplog):
    class Response:
        status_code = 200
        url = "https://www.linkedin.com/jobs/search"
        text = "<html><head><title>Top 23 Engineer jobs in Remote</title></head><body>Leverage your professional network</body></html>"

        def raise_for_status(self):
            return None

    monkeypatch.setattr("src.extractors.cache_get", lambda *args, **kwargs: None)
    cached = []
    monkeypatch.setattr("src.extractors.cache_set", lambda *args, **kwargs: cached.append(args))
    monkeypatch.setattr("src.extractors._session.get", lambda *args, **kwargs: Response())

    with caplog.at_level(logging.WARNING, logger="src.extractors"):
        result = fetch_publication_data("https://www.linkedin.com/jobs/view/4385347875", cache_enabled=True)

    expected_keys = {
        "url", "platform", "title", "company", "location", "description", "external_id",
        "extraction_status", "extraction_reason", "extraction_error", "missing_fields",
    }
    assert expected_keys.issubset(result)
    assert result["extraction_status"] == "manual_review"
    assert result["extraction_reason"] == "linkedin_generic_redirect"
    assert cached == []
    messages = [record.getMessage() for record in caplog.records]
    assert any("Expected LinkedIn extraction issue" in message for message in messages)
    assert not any("Empty title" in message for message in messages)
    assert not any("Missing company" in message for message in messages)
    assert not any("Empty description" in message for message in messages)


def test_missing_final_url_and_status_code_are_explicit_none():
    result = _parse_html(
        "<html><head><title>Engineer</title></head><body><p>Build APIs for product teams.</p></body></html>",
        "https://jobs.example.invalid/engineer",
    )

    assert result["final_url"] is None
    assert result["status_code"] is None


def test_generic_company_names_are_rejected_and_wipro_is_inferred_from_domain():
    assert is_generic_company_name("Careers") is True
    assert is_generic_company_name("Wipro") is False
    assert infer_company_from_domain("https://careers.wipro.com/job/Program-Manager/134373-en_US") == "Wipro"


def test_non_linkedin_careers_company_falls_back_to_domain_company():
    html = """
    <html>
      <head><title>Program Manager - Careers</title><meta property="og:site_name" content="Careers"></head>
      <body><h1>Program Manager</h1><p>Lead transformation programs for enterprise clients.</p></body>
    </html>
    """

    result = _parse_html(html, "https://careers.wipro.com/job/Program-Manager/134373-en_US")

    assert result["company"] == "Wipro"
    assert result["extraction_status"] in {"partial", "success"}


def test_missing_company_is_tracked_as_missing_field():
    html = """
    <html>
      <head><title>Backend Engineer | LinkedIn</title></head>
      <body><h1>Backend Engineer</h1><p>Build APIs for a distributed product team.</p></body>
    </html>
    """

    result = _parse_html(html, "https://www.linkedin.com/jobs/view/4385347875")

    assert result["company"] == ""
    assert "company" in result["missing_fields"]
    assert result["extraction_status"] == "partial"


def test_record_with_title_company_description_but_no_location_is_partial():
    html = """
    <html>
      <head>
        <title>Backend Engineer - Acme</title>
        <meta property="og:site_name" content="Acme">
        <meta property="og:description" content="Build reliable APIs for product teams and own service quality across the platform.">
      </head>
      <body><h1>Backend Engineer</h1><p>Build reliable APIs for product teams and own service quality across the platform.</p></body>
    </html>
    """

    result = _parse_html(html, "https://careers.acme.com/jobs/backend-engineer")

    assert result["title"]
    assert result["company"] == "Acme"
    assert result["description"]
    assert result["location"] == ""
    assert result["extraction_status"] == "partial"
    assert result["extraction_reason"] == "missing_location"
    assert result["missing_fields"] == ["location"]


def test_complete_record_is_success():
    html = """
    <html>
      <head>
        <title>Backend Engineer - Acme</title>
        <meta property="og:site_name" content="Acme">
        <meta property="og:description" content="Build reliable APIs for product teams and own service quality across the platform.">
      </head>
      <body><h1>Backend Engineer</h1><p>Location: Santiago, Chile</p><p>Build reliable APIs for product teams and own service quality across the platform.</p></body>
    </html>
    """

    result = _parse_html(html, "https://careers.acme.com/jobs/backend-engineer")

    assert result["location"] == "Santiago, Chile"
    assert result["extraction_status"] == "success"
    assert result["extraction_reason"] == ""
    assert result["missing_fields"] == []
