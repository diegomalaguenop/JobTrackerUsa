"""Migración de archivos Excel con formato antiguo al formato nuevo de la aplicación."""
import os
from pathlib import Path

from openpyxl import Workbook, load_workbook

from .excel_utils import (
    ALT_ROW_FILL,
    COLUMNS_WITH_TOOLTIP,
    HEADER_FILL,
    HEADER_FONT,
    HEADER_ALIGNMENT,
    LINK_FONT,
    LONG_TEXT_ALIGNMENT,
    REGULAR_ALIGNMENT,
    apply_presentation,
)
from .utils import safe_text, is_valid_url

# Columnas completas del formato nuevo (29 base + 7 metadata de extracción)
FULL_NEW_HEADERS: list[str] = [
    "CV", "#", "Opt", "Applied Website", "Status", "Found", "Applied Date",
    "Job Title", "Job Description", "Job Summary", "Responsibilities", "Requirements",
    "Final Company", "Pay/Salary Range", "Pref", "Type", "Location", "Contact",
    "Job Post", "Benefits", "User", "Password", "Expected Salary",
    "Industry", "Next Steps", "Recruiting Company", "Apply Link", "Apply Type",
    "Archived", "Not Selected",
    "External ID", "Extraction Status", "Extraction Reason",
    "Extraction Error", "Missing Fields", "Extracted At",
]

# Mapeo de columnas renombradas: {nombre_antiguo_lower: nombre_nuevo}.
# Añadir entradas aquí si alguna versión antigua usó un nombre diferente.
COLUMN_MAPPING: dict[str, str] = {}

# Valores por defecto para columnas que no existen en el archivo antiguo
COLUMN_DEFAULTS: dict[str, str] = {
    "Found": "",
    "External ID": "",
    "Extraction Status": "",
    "Extraction Reason": "",
    "Extraction Error": "",
    "Missing Fields": "",
    "Extracted At": "",
}

_URL_COLUMNS = {"job post", "apply link", "applied website"}


def is_already_new_format(path: str, new_headers: list[str]) -> bool:
    """Retorna True si el archivo ya tiene todas las columnas del nuevo formato EN EL ORDEN CORRECTO.

    Raises FileNotFoundError / PermissionError si el archivo no es accesible.
    Retorna False si el archivo no puede leerse como Excel válido.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if not os.access(path, os.R_OK):
        raise PermissionError(f"Cannot read file: {path}")

    try:
        wb = load_workbook(path, read_only=True)
        ws = wb.active
        existing = [safe_text(c.value).lower().strip() for c in ws[1] if c.value]
        wb.close()
    except Exception:
        return False

    required = [h.lower().strip() for h in new_headers]
    # All required headers must be present AND in the correct positional order.
    return existing[: len(required)] == required


def migrate_old_excel_to_new_format(
    old_path: str,
    output_path: str,
    new_headers: list[str],
) -> dict:
    """Migra un Excel antiguo al nuevo formato sin modificar el original.

    Args:
        old_path: Ruta al archivo Excel antiguo.
        output_path: Ruta donde guardar el archivo migrado.
        new_headers: Lista de columnas del nuevo formato (desde config).

    Returns:
        dict con claves: rows_migrated, columns_added, warnings.

    Raises:
        ValueError: Si el archivo no es un .xlsx válido.
        FileNotFoundError: Si el archivo antiguo no existe.
        PermissionError: Si el archivo de salida está abierto en otro proceso.
        RuntimeError: Para errores inesperados al leer el archivo de origen.
    """
    old_path = str(old_path)
    output_path = str(output_path)

    if not old_path.lower().endswith(".xlsx"):
        raise ValueError("The selected file is not a valid .xlsx file.")

    if not Path(old_path).exists():
        raise FileNotFoundError(f"Source file not found: {old_path}")

    try:
        old_wb = load_workbook(old_path, read_only=True)
    except Exception as exc:
        raise RuntimeError(
            f"Could not open '{Path(old_path).name}' as Excel.\n"
            "Make sure the file is a valid .xlsx and is not corrupted."
        ) from exc

    try:
        old_ws = old_wb.active

        if old_ws is None or old_ws.max_row < 1:
            raise ValueError(
                "The source file has no active sheet or contains no data."
            )

        # Construir mapa {nombre_columna_lower: índice_columna (1-based)}
        old_col_map: dict[str, int] = {}
        for cell in old_ws[1]:
            if cell.value is not None:
                key = safe_text(cell.value).lower().strip()
                old_col_map[key] = cell.column

        # Aplicar COLUMN_MAPPING: si existe una columna con nombre antiguo,
        # tratarla como si tuviera el nombre nuevo correspondiente
        if COLUMN_MAPPING:
            for old_name, new_name in COLUMN_MAPPING.items():
                if old_name in old_col_map and new_name.lower() not in old_col_map:
                    old_col_map[new_name.lower()] = old_col_map[old_name]

        columns_added = [
            h for h in new_headers
            if h.lower().strip() not in old_col_map
        ]

        new_wb = Workbook()
        new_ws = new_wb.active
        new_ws.title = "Job Applications"

        for col_idx, header in enumerate(new_headers, start=1):
            cell = new_ws.cell(row=1, column=col_idx, value=header)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = HEADER_ALIGNMENT

        rows_migrated = 0
        warnings: list[str] = []

        for old_row in old_ws.iter_rows(min_row=2, values_only=True):
            if all(v is None for v in old_row):
                continue

            new_row_idx = rows_migrated + 2
            is_alt_row = (new_row_idx % 2 == 0)
            new_ws.row_dimensions[new_row_idx].height = 35

            for col_idx, header in enumerate(new_headers, start=1):
                col_key = header.lower().strip()
                old_col_idx = old_col_map.get(col_key)

                if old_col_idx is not None and old_col_idx <= len(old_row):
                    value = old_row[old_col_idx - 1]
                else:
                    value = COLUMN_DEFAULTS.get(header, "")

                cell = new_ws.cell(row=new_row_idx, column=col_idx)

                if value is None:
                    cell.value = ""
                elif isinstance(value, str) and col_key in _URL_COLUMNS and is_valid_url(value):
                    cell.value = value
                    cell.hyperlink = value
                    cell.font = LINK_FONT
                else:
                    cell.value = value

                # Per-row formatting — matches append_row style
                if is_alt_row:
                    cell.fill = ALT_ROW_FILL
                cell.alignment = (
                    LONG_TEXT_ALIGNMENT if header in COLUMNS_WITH_TOOLTIP
                    else REGULAR_ALIGNMENT
                )

            rows_migrated += 1

    finally:
        old_wb.close()

    if rows_migrated == 0:
        warnings.append("The source file had no data rows.")

    apply_presentation(new_ws)

    try:
        new_wb.save(output_path)
    except PermissionError:
        raise PermissionError(
            f"Could not save '{Path(output_path).name}'.\n"
            "Close the file if it is open in Excel and try again."
        )
    finally:
        new_wb.close()

    return {
        "rows_migrated": rows_migrated,
        "columns_added": columns_added,
        "warnings": warnings,
    }


