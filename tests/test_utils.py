"""Tests para src.utils."""
import pytest

from src.utils import (
    canonical,
    extract_urls_from_text,
    first_non_empty,
    is_valid_url,
    normalize_job_url,
    safe_text,
)


def test_safe_text():
    assert safe_text("  hello   world  ") == "hello world"
    assert safe_text(None) == ""
    assert safe_text("") == ""
    # HTML entity decoding
    assert safe_text("Bloomingdale&#39;s") == "Bloomingdale's"
    assert safe_text("AT&amp;T") == "AT&T"
    assert safe_text("100 &gt; 50") == "100 > 50"


def test_canonical():
    assert canonical("Hello") == "hello"
    assert canonical(None) == ""


def test_first_non_empty():
    assert first_non_empty("", None, "a", "b") == "a"
    assert first_non_empty("", "", "") == ""


def test_is_valid_url():
    assert is_valid_url("https://linkedin.com/jobs/123") is True
    assert is_valid_url("http://example.com") is True
    assert is_valid_url("ftp://bad.com") is False
    assert is_valid_url("https://") is False
    assert is_valid_url("https://bad") is False
    assert is_valid_url("https://example .com/job") is False
    assert is_valid_url("not-a-url") is False


def test_normalize_job_url():
    # Trailing slash stripped
    assert normalize_job_url("https://example.com/job/1/") == "https://example.com/job/1"
    # Tracking params stripped
    assert normalize_job_url("https://linkedin.com/jobs/view/123?utm_source=google&trk=abc") == "https://linkedin.com/jobs/view/123"
    # Indeed job ID preserved
    assert "jk=abc123" in normalize_job_url("https://www.indeed.com/viewjob?jk=abc123&utm_source=google")
    # Different Indeed jobs produce different normalized URLs
    url1 = normalize_job_url("https://www.indeed.com/viewjob?jk=abc123")
    url2 = normalize_job_url("https://www.indeed.com/viewjob?jk=xyz789")
    assert url1 != url2
    # Essential params preserved, tracking stripped
    result = normalize_job_url("https://example.com/jobs?jobId=456&ref=homepage&source=email")
    assert "jobId=456" in result or "jobid=456" in result.lower()
    assert "ref=" not in result
    assert "source=" not in result
    assert "midToken=" not in normalize_job_url("https://example.com/jobs/1?midToken=abc")
    assert normalize_job_url("HTTPS://Example.COM/jobs/1?foo=bar") == "https://example.com/jobs/1"


def test_extract_urls_from_text():
    text = "Check https://linkedin.com/job/1 and https://indeed.com/job/2"
    urls = extract_urls_from_text(text)
    assert len(urls) == 2
    assert "linkedin.com" in urls[0]
    assert "indeed.com" in urls[1]
