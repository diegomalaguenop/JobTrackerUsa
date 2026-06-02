from src.job_board import (
    calculate_board_analytics,
    filter_jobs,
    get_active_jobs,
    get_archived_jobs,
    get_not_selected_jobs,
    group_jobs_by_status,
    normalize_job_record,
    normalize_status,
    prepare_board_rows,
    prepare_job_urls,
    SearchState,
    update_search_state,
)
from datetime import date


def test_normalize_status_groups_common_values():
    assert normalize_status("Interview scheduled") == "Interviewing"
    assert normalize_status("rejected") == "To Apply"
    assert normalize_status("sent application") == "Applied"
    assert normalize_status("offer received") == "Offer"
    assert normalize_status("") == "To Apply"


def test_normalize_job_record_migrates_old_not_selected_status():
    row = {
        "job title": "Python Developer",
        "status": "Not Selected",
        "archived": "",
        "not selected": "",
    }

    normalized = normalize_job_record(row)

    assert normalized["status"] == "To Apply"
    assert normalized["archived"] == "TRUE"
    assert normalized["not selected"] == "TRUE"


def test_active_and_archived_jobs_are_split_without_mutating_rows():
    active = {"job title": "Active", "status": "Applied", "archived": "FALSE"}
    archived = {"job title": "Archived", "status": "Applied", "archived": "yes"}
    old_rejected = {"job title": "Rejected", "status": "rejected"}
    rows = [active, archived, old_rejected]

    assert [row["job title"] for row in get_active_jobs(rows)] == ["Active"]
    assert [row["job title"] for row in get_archived_jobs(rows)] == [
        "Archived",
        "Rejected",
    ]
    assert old_rejected == {"job title": "Rejected", "status": "rejected"}


def test_not_selected_job_excluded_from_active_board():
    # Jobs marked as not-selected are hidden from the active board and
    # shown in the Not Selected modal instead (analogous to Archived).
    row = {
        "job title": "Legacy",
        "status": "Not Selected",
        "archived": "FALSE",
        "not selected": "TRUE",
    }

    assert get_active_jobs([row]) == []
    assert get_archived_jobs([row]) == []
    assert [item["job title"] for item in get_not_selected_jobs([row])] == ["Legacy"]


def test_filter_jobs_searches_important_fields():
    rows = [
        {
            "job title": "Python Developer",
            "final company": "Acme",
            "status": "Applied",
            "job post": "https://example.com/python",
            "job description": "Backend automation role",
            "applied website": "LinkedIn",
        },
        {
            "job title": "Designer",
            "final company": "Beta",
            "status": "To Apply",
            "job post": "https://example.com/design",
            "job description": "Visual systems",
            "applied website": "Indeed",
        },
    ]

    assert filter_jobs(rows, "python applied linkedin") == [rows[0]]
    assert filter_jobs(rows, "visual") == [rows[1]]
    assert filter_jobs(rows, "missing") == []
    assert filter_jobs(rows, "") == rows


def test_prepare_board_rows_caches_search_text_and_preserves_legacy_normalization():
    rows = [
        {"job title": "Python Developer", "final company": "Acme", "status": "rejected"}
    ]

    prepared = prepare_board_rows(rows)

    assert prepared[0]["status"] == "To Apply"
    assert prepared[0]["archived"] == "TRUE"
    assert "python developer" in prepared[0]["_search_text"]
    assert filter_jobs(prepared, "acme python") == prepared


def test_group_jobs_by_status_counts_columns_without_ui():
    rows = prepare_board_rows(
        [
            {"job title": "A", "status": "Applied"},
            {"job title": "B", "status": "Interview scheduled"},
            {"job title": "C", "status": "Offer"},
            {"job title": "D", "status": ""},
        ]
    )

    grouped = group_jobs_by_status(rows)

    assert [row["job title"] for row in grouped["Applied"]] == ["A"]
    assert [row["job title"] for row in grouped["Interviewing"]] == ["B"]
    assert [row["job title"] for row in grouped["Offer"]] == ["C"]
    assert [row["job title"] for row in grouped["To Apply"]] == ["D"]


def test_calculate_board_analytics_uses_prepared_rows():
    rows = prepare_board_rows(
        [
            {
                "status": "Applied",
                "final company": "Acme",
                "pay/salary range": "$100000",
                "applied date": "2026-05-13",
            },
            {
                "status": "Interviewing",
                "final company": "Acme",
                "pay/salary range": "$120000",
                "applied date": "2026-05-10",
            },
            {"status": "Offer", "final company": "Beta", "applied date": "2026-04-01"},
            {"status": "Not Selected", "final company": "Beta"},
        ]
    )

    analytics = calculate_board_analytics(rows, today=date(2026, 5, 13))

    assert analytics.total == 4
    assert analytics.interviewing == 1
    assert analytics.offers == 1
    assert analytics.not_selected == 1
    assert round(analytics.response_rate) == 67
    assert analytics.salary_min == 100000
    assert analytics.salary_max == 120000
    assert analytics.top_companies[0] == ("Acme", 2)
    assert analytics.this_week == 2


def test_typing_search_text_does_not_change_applied_query():
    state = SearchState(draft_query="", applied_query="")

    next_state = update_search_state(state, draft_query="python", action="type")

    assert next_state.draft_query == "python"
    assert next_state.applied_query == ""


def test_search_and_enter_apply_current_text():
    typed = SearchState(draft_query="python", applied_query="")

    assert update_search_state(typed, action="search").applied_query == "python"
    assert update_search_state(typed, action="enter").applied_query == "python"


def test_clear_search_resets_draft_and_applied_query():
    state = SearchState(draft_query="python", applied_query="python")

    assert update_search_state(state, action="clear") == SearchState("", "")


def test_prepare_job_urls_normalizes_and_deduplicates_input():
    prepared = prepare_job_urls(
        """
        https://linkedin.com/jobs/view/123/?utm_source=x
        https://linkedin.com/jobs/view/123
        www.indeed.com/viewjob?jk=abc&utm_campaign=y
        https://bad
        """
    )

    assert prepared.urls == [
        "https://linkedin.com/jobs/view/123",
        "https://www.indeed.com/viewjob?jk=abc",
    ]
    assert prepared.duplicate_input == ["https://linkedin.com/jobs/view/123"]
    assert prepared.invalid == ["https://bad"]


def test_prepare_job_urls_deduplicates_linkedin_by_external_id():
    prepared = prepare_job_urls(
        """
        https://www.linkedin.com/jobs/view/software-engineer-4385347875?trackingId=abc
        https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4385347875
        """
    )

    assert prepared.urls == [
        "https://www.linkedin.com/jobs/view/software-engineer-4385347875"
    ]
    assert prepared.duplicate_input == [
        "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4385347875"
    ]


def test_prepare_job_urls_skips_existing_urls():
    prepared = prepare_job_urls(
        "https://example.com/job/1 https://example.com/job/2",
        existing_urls={"https://example.com/job/1/"},
    )

    assert prepared.urls == ["https://example.com/job/2"]
    assert prepared.duplicate_existing == ["https://example.com/job/1"]


def test_prepare_job_urls_skips_existing_linkedin_external_id_from_legacy_url():
    prepared = prepare_job_urls(
        "https://www.linkedin.com/jobs/view/4385347875",
        existing_urls={
            "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4385347875"
        },
    )

    assert prepared.urls == []
    assert prepared.duplicate_existing == [
        "https://www.linkedin.com/jobs/view/4385347875"
    ]
