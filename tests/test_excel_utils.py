from src.excel_utils import (
    append_row,
    archive_job,
    ensure_excel,
    get_existing_urls,
    open_excel_file,
    read_excel_data,
    restore_job,
    set_job_not_selected,
    update_job_fields,
    update_job_status,
    delete_job_row,
    export_to_csv,
)
from openpyxl import Workbook, load_workbook
import pytest


HEADERS = [
    "CV",
    "#",
    "Opt",
    "Applied Website",
    "Status",
    "Found",
    "Applied Date",
    "Job Title",
    "Job Description",
    "Job Summary",
    "Responsibilities",
    "Requirements",
    "Final Company",
    "Pay/Salary Range",
    "Pref",
    "Type",
    "Location",
    "Contact",
    "Job Post",
    "Benefits",
    "User",
    "Password",
    "Expected Salary",
    "Industry",
    "Next Steps",
    "Recruiting Company",
    "Apply Link",
    "Apply Type",
    "Archived",
    "Not Selected",
]


def _job(url: str, title: str = "Python Developer", company: str = "Acme") -> dict:
    return {
        "url": url,
        "title": title,
        "company": company,
        "source": "LinkedIn",
        "description": "Build internal tools",
        "requirements": "Python",
    }


def test_excel_crud_flow(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)

    row_number = append_row(str(path), _job("https://example.com/job/1/?utm_source=x"), HEADERS)
    assert row_number == 2
    assert get_existing_urls(str(path), HEADERS) == {"https://example.com/job/1"}

    assert update_job_status(str(path), HEADERS, "https://example.com/job/1", "Applied") is True
    assert update_job_fields(
        str(path),
        HEADERS,
        "https://example.com/job/1/",
        {"Final Company": "Acme Labs", "Location": "Remote"},
    ) is True

    rows = read_excel_data(str(path), HEADERS, limit=10)
    assert rows[0]["status"] == "Applied"
    assert rows[0]["final company"] == "Acme Labs"
    assert rows[0]["location"] == "Remote"
    assert rows[0]["user"] == ""
    assert rows[0]["password"] == ""
    assert rows[0]["archived"] == "FALSE"
    assert rows[0]["not selected"] == "FALSE"

    assert delete_job_row(str(path), HEADERS, "https://example.com/job/1") is True
    assert read_excel_data(str(path), HEADERS, limit=10) == []


def test_archive_restore_and_not_selected_flags_are_persisted(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    append_row(str(path), _job("https://example.com/job/1"), HEADERS)

    assert archive_job(str(path), HEADERS, "https://example.com/job/1") is True
    assert set_job_not_selected(str(path), HEADERS, "https://example.com/job/1", True) is True
    rows = read_excel_data(str(path), HEADERS, limit=10)
    assert rows[0]["archived"] == "TRUE"
    assert rows[0]["not selected"] == "TRUE"


def test_restore_legacy_not_selected_status_moves_back_to_active(tmp_path):
    path = tmp_path / "legacy_restore.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Job Post", "Status", "Job Title", "Archived", "Not Selected"])
    ws.append(["https://example.com/job/1", "Not Selected", "Legacy", "", ""])
    wb.save(path)
    wb.close()

    assert restore_job(str(path), HEADERS, "https://example.com/job/1") is True
    rows = read_excel_data(str(path), HEADERS, limit=10)

    assert rows[0]["status"] == "To Apply"
    assert rows[0]["archived"] == "FALSE"
    assert rows[0]["not selected"] == "TRUE"

    assert restore_job(str(path), HEADERS, "https://example.com/job/1") is True
    rows = read_excel_data(str(path), HEADERS, limit=10)
    assert rows[0]["archived"] == "FALSE"
    assert rows[0]["not selected"] == "TRUE"


def test_update_job_fields_rejects_invalid_link(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    append_row(str(path), _job("https://example.com/job/1"), HEADERS)

    with pytest.raises(ValueError, match="valid URL"):
        update_job_fields(
            str(path),
            HEADERS,
            "https://example.com/job/1",
            {"Job Post": "not-a-url"},
        )


def test_update_job_fields_rejects_duplicate_job_post(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    append_row(str(path), _job("https://example.com/job/1"), HEADERS)
    append_row(str(path), _job("https://example.com/job/2"), HEADERS)

    with pytest.raises(ValueError, match="already saved"):
        update_job_fields(
            str(path),
            HEADERS,
            "https://example.com/job/2",
            {"Job Post": "https://example.com/job/1/?utm_source=x"},
        )


def test_update_job_fields_sanitizes_formula_values(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    append_row(str(path), _job("https://example.com/job/1"), HEADERS)

    assert update_job_fields(
        str(path),
        HEADERS,
        "https://example.com/job/1",
        {"Job Title": "=HYPERLINK(\"https://evil\")"},
    ) is True

    wb = load_workbook(path, data_only=False)
    ws = wb.active
    header_row = [cell.value for cell in ws[1]]
    title_col = header_row.index("Job Title") + 1
    assert ws.cell(row=2, column=title_col).value == "'=HYPERLINK(\"https://evil\")"
    wb.close()


def test_ensure_excel_adds_archive_columns_to_legacy_file(tmp_path):
    path = tmp_path / "legacy.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Job Post", "Status", "Job Title"])
    ws.append(["https://example.com/job/1", "Not Selected", "Legacy"])
    wb.save(path)
    wb.close()

    ensure_excel(str(path), HEADERS)
    rows = read_excel_data(str(path), HEADERS, limit=10)

    assert "archived" in rows[0]
    assert "not selected" in rows[0]
    assert rows[0]["archived"] == ""
    assert rows[0]["not selected"] == ""


def test_open_excel_file_checks_existence_and_uses_opener(tmp_path):
    path = tmp_path / "jobs.xlsx"
    path.write_text("placeholder", encoding="utf-8")
    opened = []

    assert open_excel_file(str(path), opener=opened.append) is True
    assert opened == [str(path)]

    with pytest.raises(FileNotFoundError):
        open_excel_file(str(tmp_path / "missing.xlsx"), opener=opened.append)


def test_read_excel_data_returns_latest_rows_first(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    append_row(str(path), _job("https://example.com/job/1", "First"), HEADERS)
    append_row(str(path), _job("https://example.com/job/2", "Second"), HEADERS)
    append_row(str(path), _job("https://example.com/job/3", "Third"), HEADERS)

    rows = read_excel_data(str(path), HEADERS, limit=2)

    assert [row["job title"] for row in rows] == ["Third", "Second"]


def test_ensure_excel_appends_missing_headers_after_sparse_existing_headers(tmp_path):
    path = tmp_path / "sparse.xlsx"
    wb = Workbook()
    ws = wb.active
    ws["A1"] = "Job Post"
    ws["C1"] = "Status"
    wb.save(path)
    wb.close()

    ensure_excel(str(path), ["Job Post", "Status", "Final Company"])

    wb = load_workbook(path)
    ws = wb.active
    assert ws["C1"].value == "Status"
    assert ws["D1"].value == "Final Company"
    wb.close()


def test_append_row_rejects_duplicate_urls_atomically(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    append_row(str(path), _job("https://example.com/job/1?utm_source=x"), HEADERS)

    with pytest.raises(ValueError, match="already saved"):
        append_row(str(path), _job("https://example.com/job/1"), HEADERS)


def test_append_row_rejects_duplicate_external_id_when_column_exists(tmp_path):
    headers = HEADERS + ["External ID", "Extraction Status", "Extraction Error", "Missing Fields"]
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), headers)

    first = _job("https://www.linkedin.com/jobs/view/4385347875?trk=public_jobs")
    first["external_id"] = "4385347875"
    append_row(str(path), first, headers)

    duplicate = _job("https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4385347875")
    duplicate["external_id"] = "4385347875"
    with pytest.raises(ValueError, match="external job ID"):
        append_row(str(path), duplicate, headers)


def test_append_row_rejects_duplicate_external_id_from_legacy_job_post(tmp_path):
    headers = HEADERS + ["External ID"]
    path = tmp_path / "legacy_external_id.xlsx"
    ensure_excel(str(path), headers)
    append_row(str(path), _job("https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4385347875"), headers)

    incoming = _job("https://www.linkedin.com/jobs/view/4385347875")
    incoming["external_id"] = "4385347875"

    with pytest.raises(ValueError, match="external job ID"):
        append_row(str(path), incoming, headers)


def test_append_row_sanitizes_formula_values_and_does_not_mutate_input(tmp_path):
    path = tmp_path / "jobs.xlsx"
    ensure_excel(str(path), HEADERS)
    payload = _job("https://example.com/job/1", title="=HYPERLINK(\"bad\")")
    original = payload.copy()

    append_row(str(path), payload, HEADERS)

    assert payload == original
    wb = load_workbook(path, data_only=False)
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    title_col = headers.index("Job Title") + 1
    assert ws.cell(row=2, column=title_col).value == "'=HYPERLINK(\"bad\")"
    assert ws.column_dimensions["H"].width == 40
    wb.close()


def test_export_to_csv_sanitizes_formula_values(tmp_path):
    xlsx_path = tmp_path / "jobs.xlsx"
    csv_path = tmp_path / "jobs.csv"
    ensure_excel(str(xlsx_path), HEADERS)
    append_row(str(xlsx_path), _job("https://example.com/job/1", title="@bad"), HEADERS)

    export_to_csv(str(xlsx_path), str(csv_path))

    assert "'@bad" in csv_path.read_text(encoding="utf-8")
