"""Operaciones con Excel: backup, duplicados, append, export CSV."""

import csv
import os
from collections import deque
from datetime import datetime
from functools import wraps
from pathlib import Path
from threading import RLock

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .utils import safe_text, canonical, is_valid_url

import re


def _linkedin_external_id_from_url(url: str) -> str:
    from urllib.parse import parse_qs, urlparse
    from .utils import normalize_job_url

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


_EXCEL_LOCK = RLock()


def _with_excel_lock(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        with _EXCEL_LOCK:
            return func(*args, **kwargs)

    return wrapper


HEADER_FILL = PatternFill(fill_type="solid", fgColor="1F4E78")
HEADER_FONT = Font(color="FFFFFF", bold=True)
HEADER_ALIGNMENT = Alignment(horizontal="center", vertical="center")

ALT_ROW_FILL = PatternFill(fill_type="solid", fgColor="F2F2F2")
REGULAR_ALIGNMENT = Alignment(vertical="top", wrap_text=True)
LONG_TEXT_ALIGNMENT = Alignment(vertical="top", wrap_text=True)
LINK_FONT = Font(color="0563C1", underline="single")

# Columnas largas: ancho reducido; comentario = tooltip al pasar el cursor. La celda guarda el texto completo (se ve al editar).
COLUMNS_WITH_TOOLTIP = {
    "Job Description",
    "Job Summary",
    "Responsibilities",
    "Requirements",
    "Benefits",
    "Contact",
}
_URL_COLUMNS = {"job post", "apply link", "applied website"}
FORMULA_PREFIXES = ("=", "+", "-", "@")

COLUMN_WIDTHS = {
    # CV, #, Opt, Applied Website, Status, Found, Applied Date, Job Title
    "A": 10,
    "B": 6,
    "C": 8,
    "D": 22,
    "E": 14,
    "F": 12,
    "G": 16,
    "H": 40,
    # Job Description, Job Summary, Responsibilities, Requirements
    "I": 40,
    "J": 40,
    "K": 40,
    "L": 40,
    # Final Company, Pay/Salary Range, Pref, Type, Location, Contact
    "M": 28,
    "N": 20,
    "O": 12,
    "P": 14,
    "Q": 24,
    "R": 24,
    # Job Post, Benefits, User, Password, Expected Salary
    "S": 60,
    "T": 40,
    "U": 16,
    "V": 16,
    "W": 18,
    # Industry, Next Steps, Recruiting Company, Apply Link, Apply Type
    "X": 20,
    "Y": 22,
    "Z": 24,
    "AA": 60,
    "AB": 14,
    # Archived, Not Selected
    "AC": 14,
    "AD": 16,
    # External ID, Extraction Status, Extraction Reason, Extraction Error, Missing Fields, Extracted At
    "AE": 22,
    "AF": 22,
    "AG": 40,
    "AH": 40,
    "AI": 28,
    "AJ": 20,
}


def _canonical_headers(headers: list) -> list[str]:
    return [safe_text(h).lower() for h in headers]


def _safe_cell_value(value):
    if not isinstance(value, str):
        return value
    if value.startswith("'"):
        return value
    return f"'{value}" if value.startswith(FORMULA_PREFIXES) else value


@_with_excel_lock
def get_existing_urls(
    path: str, headers: list, url_header: str = "Job Post"
) -> set[str]:
    """Obtiene todas las URLs ya guardadas en el Excel (para detectar duplicados)."""
    from .utils import normalize_job_url

    urls = set()
    if not Path(path).exists():
        return urls
    try:
        wb = load_workbook(path, read_only=True)
        ws = wb.active
        row1 = [safe_text(c.value) for c in ws[1]]
        row1_lower = [h.lower() for h in row1]
        target = url_header.lower()
        col_idx = row1_lower.index(target) if target in row1_lower else None
        if col_idx is None:
            wb.close()
            return urls
        col_num = col_idx + 1  # 1-based for openpyxl
        for row in ws.iter_rows(min_row=2, min_col=col_num, max_col=col_num):
            val = row[0].value
            if val:
                urls.add(normalize_job_url(str(val)))
        wb.close()
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Error reading existing URLs from Excel")
        raise
    return urls


@_with_excel_lock
def read_excel_data(path: str, headers: list, limit: int = 50) -> list[dict]:
    """Lee las últimas 'limit' filas del Excel y las devuelve como lista de diccionarios, ordenando de más nueva a más vieja."""
    data_list = []
    if not Path(path).exists():
        return data_list

    try:
        wb = load_workbook(path, read_only=True)
        ws = wb.active
        # Obtener mapeo de columnas actual
        row1 = [safe_text(c.value) for c in ws[1]]
        row1_lower = [h.lower() for h in row1]

        # Guardaremos las filas temporalmente para sacar las últimas N
        all_rows = deque(maxlen=limit if limit and limit > 0 else None)
        for row in ws.iter_rows(min_row=2, values_only=True):
            if any(row):  # Ignorar filas completamente vacías
                all_rows.append(row)

        # Tomar solo las últimas 'limit'
        recent_rows = list(all_rows)
        # Invertir para mostrar las más recientes primero
        recent_rows.reverse()

        for row in recent_rows:
            row_dict = {}
            for target_header in headers:
                target_lower = target_header.lower()
                if target_lower in row1_lower:
                    idx = row1_lower.index(target_lower)
                    val = row[idx] if idx < len(row) else ""
                    row_dict[target_lower] = str(val) if val is not None else ""
                else:
                    row_dict[target_lower] = ""
            data_list.append(row_dict)

        wb.close()
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(
            f"Error reading excel data for dashboard: {e}"
        )

    return data_list


@_with_excel_lock
def ensure_excel(path: str, headers: list) -> None:
    """Crea Excel si no existe; si existe, garantiza que las columnas estén en el orden correcto."""
    if Path(path).exists():
        wb = load_workbook(path)
        ws = wb.active
        existing = [safe_text(c.value) for c in ws[1] if c.value]

        required_canonical = _canonical_headers(headers)
        existing_canonical = _canonical_headers(existing)
        existing_set = set(existing_canonical)

        # Check if columns are already complete and in the right order.
        already_correct = (
            all(h in existing_set for h in required_canonical)
            and existing_canonical[: len(required_canonical)] == required_canonical
        )
        if already_correct:
            wb.close()
            return

        # Fast path: existing headers are all valid and in the right relative order —
        # just append the missing ones after the last occupied column.
        required_canonical_set = set(required_canonical)
        existing_in_required_order = [
            h for h in required_canonical if h in existing_set
        ]
        if (
            all(h in required_canonical_set for h in existing_canonical)
            and existing_canonical == existing_in_required_order
        ):
            missing_headers = [
                h for h, c in zip(headers, required_canonical) if c not in existing_set
            ]
            start_col = ws.max_column + 1
            for i, h in enumerate(missing_headers):
                cell = ws.cell(row=1, column=start_col + i, value=h)
                cell.fill = HEADER_FILL
                cell.font = HEADER_FONT
                cell.alignment = HEADER_ALIGNMENT
            apply_presentation(ws)
            try:
                wb.save(path)
            except PermissionError:
                wb.close()
                raise PermissionError(
                    f"Cierra el archivo Excel '{path}' antes de continuar."
                )
            wb.close()
            return

        # Columns are missing or out of order — rebuild the sheet with the canonical order.
        # Read all existing data rows as {canonical_col_name: value} dicts.
        old_col_index = {name: idx for idx, name in enumerate(existing_canonical)}
        data_rows: list[dict] = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if any(v is not None for v in row):
                row_dict = {
                    name: (row[idx] if idx < len(row) else None)
                    for name, idx in old_col_index.items()
                }
                data_rows.append(row_dict)

        # Rewrite header row in the required order.
        # openpyxl cannot reorder columns in-place safely, so delete all rows and
        # rewrite from scratch inside the same workbook/sheet.
        ws.delete_rows(1, ws.max_row + 1)
        for col_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col_idx, value=h)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = HEADER_ALIGNMENT

        # Rewrite data rows using name-based lookup so no values are lost.
        for row_idx, row_dict in enumerate(data_rows, start=2):
            for col_idx, h in enumerate(headers, start=1):
                value = row_dict.get(canonical(h))
                cell = ws.cell(
                    row=row_idx,
                    column=col_idx,
                    value=value if value is not None else "",
                )
                col_lower = h.lower()
                if (
                    col_lower in _URL_COLUMNS
                    and value
                    and isinstance(value, str)
                    and value.startswith("http")
                ):
                    cell.hyperlink = value
                    cell.font = LINK_FONT

        apply_presentation(ws)
        try:
            wb.save(path)
        except PermissionError:
            wb.close()
            raise PermissionError(
                f"Cierra el archivo Excel '{path}' antes de continuar."
            )

        wb.close()
        return

    wb = Workbook()
    ws = wb.active
    ws.title = "Job Applications"
    ws.append(headers)
    apply_presentation(ws)
    try:
        wb.save(path)
    except PermissionError:
        wb.close()
        raise PermissionError(f"Cierra el archivo Excel '{path}' antes de continuar.")
    wb.close()


def apply_presentation(ws) -> None:
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = HEADER_ALIGNMENT
    ws.freeze_panes = "A2"
    last_col = get_column_letter(ws.max_column)
    last_row = max(ws.max_row, 2)
    ws.auto_filter.ref = f"A1:{last_col}{last_row}"
    ws.row_dimensions[1].height = 22
    for col, width in COLUMN_WIDTHS.items():
        ws.column_dimensions[col].width = width


@_with_excel_lock
def append_row(
    path: str,
    data: dict,
    headers: list,
) -> int:
    """Agrega una fila al Excel. Retorna el número de fila."""
    wb = load_workbook(path)
    ws = wb.active
    next_row = ws.max_row + 1
    index_value = max(next_row - 1, 1)
    # Limpiar cadenas de texto grandes (quitar excesos de saltos de línea y espacios numéricos)
    clean_data = {
        k: re.sub(r"\n{3,}", "\n\n", v.strip()) if isinstance(v, str) else v
        for k, v in data.items()
    }

    incoming_url = clean_data.get("url", "")
    incoming_external_id = safe_text(clean_data.get("external_id", ""))
    if incoming_url:
        from .utils import normalize_job_url

        header_row = [safe_text(c.value).lower() for c in ws[1]]
        if "job post" in header_row:
            url_col_idx = header_row.index("job post") + 1
            incoming_norm = normalize_job_url(incoming_url)
            for row in ws.iter_rows(
                min_row=2, min_col=url_col_idx, max_col=url_col_idx
            ):
                val = row[0].value
                if val and normalize_job_url(str(val)) == incoming_norm:
                    wb.close()
                    raise ValueError(
                        "This job link is already saved in the Excel file."
                    )
                if (
                    incoming_external_id
                    and val
                    and _linkedin_external_id_from_url(str(val)) == incoming_external_id
                ):
                    wb.close()
                    raise ValueError(
                        "This external job ID is already saved in the Excel file."
                    )
        if incoming_external_id and "external id" in header_row:
            external_id_col_idx = header_row.index("external id") + 1
            for row in ws.iter_rows(
                min_row=2, min_col=external_id_col_idx, max_col=external_id_col_idx
            ):
                val = safe_text(row[0].value)
                if val and val == incoming_external_id:
                    wb.close()
                    raise ValueError(
                        "This external job ID is already saved in the Excel file."
                    )

    row_data = {
        "CV": "",
        "#": index_value,
        "Opt": "",
        "Applied Website": clean_data.get("source", ""),
        "Status": "To Apply",
        "Found": "Auto",
        "Applied Date": datetime.now().strftime("%Y-%m-%d"),
        "Job Title": clean_data.get("title", ""),
        "Job Description": clean_data.get("description", ""),
        "Job Summary": clean_data.get("job_summary", ""),
        "Responsibilities": clean_data.get("responsibilities", ""),
        "Requirements": clean_data.get("requirements", ""),
        "Final Company": clean_data.get("company", ""),
        "Pay/Salary Range": clean_data.get("salary", ""),
        "Pref": clean_data.get("remote", ""),
        "Type": clean_data.get("type", ""),
        "Location": clean_data.get("location", ""),
        "Contact": clean_data.get("contact", ""),
        "Job Post": clean_data.get("url", ""),
        "Benefits": clean_data.get("benefits", ""),
        "User": clean_data.get("user", ""),
        "Password": clean_data.get("password", ""),
        "Expected Salary": clean_data.get("expected_salary", ""),
        "Industry": "",
        "Next Steps": "",
        "Recruiting Company": "",
        "Apply Link": clean_data.get("apply_link", ""),
        "Apply Type": clean_data.get("apply_type", ""),
        "Archived": "FALSE",
        "Not Selected": "FALSE",
        "External ID": clean_data.get("external_id", ""),
        "Extraction Status": clean_data.get("extraction_status", ""),
        "Extraction Reason": clean_data.get("extraction_reason", ""),
        "Extraction Error": clean_data.get("extraction_error", ""),
        "Missing Fields": ", ".join(clean_data.get("missing_fields", []))
        if isinstance(clean_data.get("missing_fields"), list)
        else clean_data.get("missing_fields", ""),
        "Extracted At": clean_data.get("extracted_at", ""),
    }

    # Encontrar mapeo de columnas actual en la fila 1
    header_col = {}
    for cell in ws[1]:
        if cell.value:
            header_col[canonical(str(cell.value))] = cell.column

    row_num = max(ws.max_row + 1, 2)

    tooltip_columns = {}
    for h in headers:
        c_name = canonical(h)
        if c_name not in header_col:
            continue

        col_idx = header_col[c_name]

        if h == "CV":
            val = ""
        else:
            val = row_data.get(h, "")

        ws.cell(row=row_num, column=col_idx, value=_safe_cell_value(val))

        if h in COLUMNS_WITH_TOOLTIP and val:
            tooltip_columns[col_idx] = val

    # Añadir comentarios (tooltips) a las celdas con texto largo
    COMMENT_MAX_LEN = 32000  # límite aproximado de Excel para comentarios
    for col_idx, full_text in tooltip_columns.items():
        cell = ws.cell(row=row_num, column=col_idx)
        try:
            comment_text = full_text[:COMMENT_MAX_LEN] + (
                "…" if len(full_text) > COMMENT_MAX_LEN else ""
            )
            cell.comment = Comment(comment_text, "Job Link")
            cell.comment.width = 380
            cell.comment.height = 200
        except Exception:
            pass

    # Añadir estilos a la fila
    is_alt_row = row_num % 2 == 0

    # Fijar una altura máxima y uniforme por fila para que se vea ordenado
    ws.row_dimensions[row_num].height = 35

    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=row_num, column=col_idx)

        # Columnas muy largas no hacen wrap_text para no desbordar la altura
        if h in COLUMNS_WITH_TOOLTIP:
            cell.alignment = LONG_TEXT_ALIGNMENT
        else:
            cell.alignment = REGULAR_ALIGNMENT

        if is_alt_row:
            cell.fill = ALT_ROW_FILL

        if (
            h in ("Job Post", "Applied Website", "Apply Link")
            and cell.value
            and isinstance(cell.value, str)
        ):
            val_str = str(cell.value)
            if val_str.startswith("http"):
                cell.hyperlink = val_str
                cell.font = LINK_FONT

    apply_presentation(ws)
    try:
        wb.save(path)
    except PermissionError:
        wb.close()
        raise PermissionError(
            f"Cierra el archivo Excel '{path}' antes de extraer nuevos datos."
        )
    wb.close()
    return next_row


@_with_excel_lock
def update_job_status(path: str, headers: list, job_url: str, new_status: str) -> bool:
    """Busca una fila por su URL ('Job Post') y actualiza su estado ('Status'). Retorna True si se modificó."""
    from .utils import normalize_job_url

    if not Path(path).exists() or not job_url:
        return False

    try:
        wb = load_workbook(path)
        ws = wb.active

        row1 = [safe_text(c.value) for c in ws[1]]
        row1_lower = [h.lower() for h in row1]

        target_url_header = "job post"
        target_status_header = "status"

        if (
            target_url_header not in row1_lower
            or target_status_header not in row1_lower
        ):
            wb.close()
            return False

        url_col_idx = row1_lower.index(target_url_header) + 1
        status_col_idx = row1_lower.index(target_status_header) + 1

        target_norm_url = normalize_job_url(job_url)

        changed = False
        for row in ws.iter_rows(min_row=2, min_col=url_col_idx, max_col=url_col_idx):
            val = row[0].value
            if val and normalize_job_url(str(val)) == target_norm_url:
                ws.cell(row=row[0].row, column=status_col_idx, value=new_status)
                changed = True
                break

        if changed:
            try:
                wb.save(path)
            except PermissionError:
                wb.close()
                import logging

                logging.getLogger(__name__).error(
                    f"PermissionError saving {path} during status update."
                )
                return False

        wb.close()
        return changed
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Error updating job status: {e}")
        return False


@_with_excel_lock
def update_job_fields(path: str, headers: list, job_url: str, updates: dict) -> bool:
    """Updates multiple fields for a job row identified by its 'Job Post' URL.
    updates: dict mapping header names (e.g. 'Status', 'Location') to new values.
    Returns True if the row was found and updated."""
    from .utils import normalize_job_url

    if not Path(path).exists() or not job_url or not updates:
        return False

    sanitized_updates = {}
    for field_name, value in updates.items():
        if field_name.lower() in {"job post", "apply link"} and safe_text(value):
            if not is_valid_url(str(value)):
                raise ValueError(f"{field_name} must be a valid URL.")
        sanitized_updates[field_name] = _safe_cell_value(value)

    try:
        ensure_excel(path, headers)
        wb = load_workbook(path)
        ws = wb.active

        row1 = [safe_text(c.value) for c in ws[1]]
        row1_lower = [h.lower() for h in row1]

        if "job post" not in row1_lower:
            wb.close()
            return False

        url_col_idx = row1_lower.index("job post") + 1
        target_norm = normalize_job_url(job_url)

        if "Job Post" in updates and safe_text(updates["Job Post"]):
            new_norm = normalize_job_url(str(updates["Job Post"]))
            for row in ws.iter_rows(
                min_row=2, min_col=url_col_idx, max_col=url_col_idx
            ):
                val = row[0].value
                if not val:
                    continue
                current_norm = normalize_job_url(str(val))
                if current_norm == new_norm and current_norm != target_norm:
                    wb.close()
                    raise ValueError(
                        "This job link is already saved in the Excel file."
                    )

        # Build column index map for the fields we want to update
        field_cols = {}
        for field_name in sanitized_updates:
            fn_lower = field_name.lower()
            if fn_lower in row1_lower:
                field_cols[field_name] = row1_lower.index(fn_lower) + 1

        if not field_cols:
            wb.close()
            return False

        changed = False
        for row in ws.iter_rows(min_row=2, min_col=url_col_idx, max_col=url_col_idx):
            val = row[0].value
            if val and normalize_job_url(str(val)) == target_norm:
                for field_name, col_idx in field_cols.items():
                    ws.cell(
                        row=row[0].row,
                        column=col_idx,
                        value=sanitized_updates[field_name],
                    )
                changed = True
                break

        if changed:
            try:
                wb.save(path)
            except PermissionError:
                wb.close()
                return False

        wb.close()
        return changed
    except ValueError:
        raise
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Error updating job fields: {e}")
        return False


def archive_job(path: str, headers: list, job_url: str) -> bool:
    """Marks a job as archived without deleting its Excel row."""
    return update_job_fields(path, headers, job_url, {"Archived": "TRUE"})


def restore_job(path: str, headers: list, job_url: str) -> bool:
    """Moves an archived job back to the active board."""
    updates = {"Archived": "FALSE", "Status": "To Apply"}
    for row in read_excel_data(path, headers, limit=0):
        row_url = row.get("job post", "") or row.get("url", "")
        from .utils import normalize_job_url

        if row_url and normalize_job_url(row_url) == normalize_job_url(job_url):
            status = safe_text(row.get("status", "")).lower()
            if ("not selected" in status or "rejected" in status) and not safe_text(
                row.get("not selected", "")
            ):
                updates["Not Selected"] = "TRUE"
            break
    return update_job_fields(path, headers, job_url, updates)


def set_job_not_selected(
    path: str, headers: list, job_url: str, selected: bool
) -> bool:
    """Persists the Not Selected marker independently of the status column."""
    return update_job_fields(
        path, headers, job_url, {"Not Selected": "TRUE" if selected else "FALSE"}
    )


def open_excel_file(path: str, opener=None) -> bool:
    """Open the Excel file with the OS default application."""
    if not path or not Path(path).exists():
        raise FileNotFoundError("Excel file does not exist.")
    open_with = opener or os.startfile
    open_with(str(path))
    return True


@_with_excel_lock
def delete_job_row(path: str, headers: list, job_url: str) -> bool:
    """Finds a row by its 'Job Post' URL and permanently deletes it. Returns True if deleted."""
    from .utils import normalize_job_url

    if not Path(path).exists() or not job_url:
        return False

    try:
        wb = load_workbook(path)
        ws = wb.active

        row1 = [safe_text(c.value) for c in ws[1]]
        row1_lower = [h.lower() for h in row1]

        if "job post" not in row1_lower:
            wb.close()
            return False

        url_col_idx = row1_lower.index("job post") + 1
        target_norm = normalize_job_url(job_url)

        deleted = False
        for row in ws.iter_rows(min_row=2, min_col=url_col_idx, max_col=url_col_idx):
            val = row[0].value
            if val and normalize_job_url(str(val)) == target_norm:
                ws.delete_rows(row[0].row)
                deleted = True
                break

        if deleted:
            try:
                wb.save(path)
            except PermissionError:
                wb.close()
                return False

        wb.close()
        return deleted
    except Exception as e:
        import logging

        logging.getLogger(__name__).error(f"Error deleting job row: {e}")
        return False


@_with_excel_lock
def export_to_csv(excel_path: str, csv_path: str) -> None:
    """Exporta la hoja activa del Excel a CSV."""
    wb = load_workbook(excel_path, read_only=True)
    ws = wb.active
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for row in ws.iter_rows(values_only=True):
            writer.writerow(
                [_safe_cell_value(str(c)) if c is not None else "" for c in row]
            )
    wb.close()
