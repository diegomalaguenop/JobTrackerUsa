"""
Job Link to Excel - App principal.
Extrae datos de publicaciones de empleo y los guarda en Excel.
"""

import logging
import re
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox
import tkinter as tk

import customtkinter as ctk

from src.config import load_config
from src.excel_utils import (
    append_row,
    archive_job,
    delete_job_row,
    ensure_excel,
    export_to_csv,
    get_existing_urls,
    open_excel_file,
    read_excel_data,
    restore_job,
    set_job_not_selected,
    update_job_fields,
    update_job_status,
)
from src.excel_migration import is_already_new_format, migrate_old_excel_to_new_format
from src.extractors import fetch_publication_data
from src.history import add_to_history, load_history
from src.job_board import (
    apply_quick_filter,
    calculate_board_analytics,
    detect_actionable_insights,
    detect_duplicate_groups,
    filter_jobs,
    get_active_jobs,
    get_archived_jobs,
    get_not_selected_jobs,
    group_jobs_by_status,
    is_truthy_flag,
    normalize_status,
    prepare_board_rows,
    prepare_job_urls,
    QUICK_FILTER_LABELS,
    SearchState,
    update_search_state,
)
from src.match_engine import (
    calculate_match_percentage,
    extract_text_from_docx,
    extract_text_from_pdf,
    tokenize,
)
from src.utils import extract_urls_from_text, normalize_job_url

# Logging
log_file = Path.home() / ".job_extractor.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

UI_BG = "#0B0D10"
UI_SURFACE = "#12161B"
UI_SURFACE_ALT = "#181D23"
UI_PANEL = "#101419"
UI_PANEL_RAISED = "#171C22"
UI_INPUT = "#20262D"
UI_BORDER = "#29313A"
UI_BORDER_SOFT = "#1E252D"
UI_TEXT = "#F4F7FA"
UI_MUTED = "#9AA6B2"
UI_FAINT = "#5E6A76"
UI_ACCENT = "#38D6C9"
UI_ACCENT_HOVER = "#2BB7AD"
UI_DANGER = "#EF4444"
UI_WARNING = "#F59E0B"
UI_SUCCESS = "#22C55E"

STATUS_COLORS = {
    "To Apply": "#8B95A1",
    "Applied": "#3B82F6",
    "Viewed": "#8B5CF6",
    "Not Selected": "#EF4444",
    "Interviewing": "#F59E0B",
    "Offer": "#22C55E",
}


def status_color(status: str | None) -> str:
    return STATUS_COLORS.get(normalize_status(status), STATUS_COLORS["To Apply"])


class JobCard(ctk.CTkFrame):
    """Componente visual premium para representar una oferta laboral en el Dashboard."""

    def __init__(self, master, data: dict, app_ref=None, **kwargs):
        super().__init__(
            master,
            corner_radius=10,
            border_width=1,
            border_color=UI_BORDER_SOFT,
            fg_color=UI_SURFACE,
            **kwargs,
        )
        self.data = data
        self.app_ref = app_ref
        self._build_compact_card()
        return

        # Color y estado (según status)
        estado = normalize_status(data.get("status", "To Apply"))
        color_dot = status_color(estado)
        ctk.CTkFrame(self, height=3, corner_radius=2, fg_color=color_dot).pack(
            fill="x", padx=10, pady=(10, 2)
        )

        # Top row: Empresa y punto de status
        top_frame = ctk.CTkFrame(self, fg_color="transparent")
        top_frame.pack(fill="x", padx=12, pady=(8, 4))

        empresa = data.get("final company", "") or data.get("company", "Unknown")

        self._lbl_company = ctk.CTkLabel(
            top_frame,
            text=empresa,
            font=("Segoe UI Semibold", 16, "bold"),
            text_color=UI_TEXT,
            wraplength=210,
            anchor="w",
            justify="left",
        )
        self._lbl_company.pack(side="left", fill="x", expand=True)
        ctk.CTkFrame(
            top_frame, width=10, height=10, corner_radius=5, fg_color=color_dot
        ).pack(side="right", pady=7)
        # Remove button
        self._remove_btn = ctk.CTkButton(
            top_frame,
            text="✕",
            width=22,
            height=22,
            corner_radius=4,
            fg_color=UI_SURFACE_ALT,
            hover_color="#7F1D1D",
            text_color=UI_MUTED,
            font=("Consolas", 11, "bold"),
            cursor="hand2",
            command=self._on_remove_click,
        )
        self._remove_btn.pack(side="right", padx=(4, 0))

        # Middle row: Título de trabajo y Match%
        titulo = data.get("job title", "") or data.get("title", "Job Title")

        mid_frame = ctk.CTkFrame(self, fg_color="transparent")
        mid_frame.pack(fill="x", padx=12, pady=(0, 8))

        self._lbl_title = ctk.CTkLabel(
            mid_frame,
            text=titulo,
            font=("Segoe UI", 13),
            text_color=UI_MUTED,
            wraplength=210,
            anchor="w",
            justify="left",
        )
        self._lbl_title.pack(side="left", fill="x", expand=True)

        # Calculate Smart Match% if CV is loaded
        cv_text = getattr(self.app_ref, "cv_text", "")
        if cv_text:
            job_req_text = (
                data.get("requirements", "") + " " + data.get("responsibilities", "")
            ).strip()
            if job_req_text:
                match_pct = (
                    self.app_ref.calculate_match_percentage(job_req_text)
                    if self.app_ref
                    else calculate_match_percentage(cv_text, job_req_text)
                )
                color_match = (
                    UI_SUCCESS
                    if match_pct >= 60
                    else (UI_WARNING if match_pct >= 30 else UI_DANGER)
                )
                ctk.CTkLabel(
                    mid_frame,
                    text=f"{match_pct}%",
                    font=("Consolas", 11, "bold"),
                    text_color=color_match,
                    fg_color=UI_SURFACE_ALT,
                    corner_radius=6,
                    padx=6,
                ).pack(side="right")
            else:
                ctk.CTkLabel(
                    mid_frame,
                    text="–",
                    font=("Consolas", 11, "bold"),
                    text_color="#555555",
                    fg_color="#1A1A1A",
                    corner_radius=4,
                    padx=4,
                ).pack(side="right")

        # Info rows (vertical stack): Salario, Ubicación, Fecha
        info_frame = ctk.CTkFrame(self, fg_color="transparent")
        info_frame.pack(fill="x", padx=12, pady=(0, 10))

        salario = data.get("pay/salary range", "") or data.get("salary", "")
        ubicacion = data.get("location", "")
        fecha = data.get("applied date", "")

        if salario:
            ctk.CTkLabel(
                info_frame,
                text=f"💰 {salario}",
                font=("Consolas", 11, "bold"),
                text_color="#10B981",
                anchor="w",
                wraplength=250,
            ).pack(fill="x")
        else:
            ctk.CTkLabel(
                info_frame,
                text="💰 No salary",
                font=("Segoe UI", 10),
                text_color="#3A3A3A",
                anchor="w",
            ).pack(fill="x")
        if ubicacion:
            ctk.CTkLabel(
                info_frame,
                text=f"📍 {ubicacion}",
                font=("Segoe UI", 10),
                text_color="#737373",
                anchor="w",
                wraplength=250,
            ).pack(fill="x")
        else:
            ctk.CTkLabel(
                info_frame,
                text="📍 No location",
                font=("Segoe UI", 10),
                text_color="#3A3A3A",
                anchor="w",
            ).pack(fill="x")
        if fecha:
            ctk.CTkLabel(
                info_frame,
                text=f"📅 {fecha}",
                font=("Segoe UI", 10),
                text_color="#555555",
                anchor="w",
            ).pack(fill="x")

        # Bottom row: Chips o etiquetas
        bottom_frame = ctk.CTkFrame(self, fg_color="transparent")
        bottom_frame.pack(fill="x", padx=12, pady=(0, 12))

        ctk.CTkLabel(
            bottom_frame,
            text=f"[{estado.upper()}]",
            font=("Consolas", 10, "bold"),
            text_color=color_dot,
        ).pack(side="left", padx=(0, 4))

        remote = data.get("pref", "") or data.get("remote", "")
        if remote:
            ctk.CTkLabel(
                bottom_frame,
                text=remote.upper(),
                corner_radius=4,
                fg_color="#1E3A8A",
                text_color="#60A5FA",
                font=("Segoe UI", 9, "bold"),
                padx=4,
                pady=2,
            ).pack(side="left", padx=(0, 4))

        fuente = data.get("applied website", "") or data.get("source", "")
        if fuente:
            ctk.CTkLabel(
                bottom_frame,
                text=fuente.upper(),
                corner_radius=5,
                fg_color=UI_INPUT,
                text_color=UI_MUTED,
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=2,
            ).pack(side="left")

        extraction_status = data.get("extraction status", "") or data.get(
            "extraction_status", ""
        )
        if extraction_status:
            normalized_extraction_status = extraction_status.lower()
            label = "SCRAPED"
            color = UI_SUCCESS
            if "failed" in normalized_extraction_status:
                label = "FAILED"
                color = UI_DANGER
            elif "partial" in normalized_extraction_status:
                label = "PARTIAL"
                color = UI_WARNING
            elif "manual_review" in normalized_extraction_status:
                label = "NEEDS REVIEW"
                color = UI_WARNING
            ctk.CTkLabel(
                bottom_frame,
                text=label,
                corner_radius=5,
                fg_color="#111827",
                text_color=color,
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=2,
            ).pack(side="left", padx=(4, 0))

        actions_frame = ctk.CTkFrame(self, fg_color="transparent")
        actions_frame.pack(fill="x", padx=12, pady=(0, 12))
        ctk.CTkButton(
            actions_frame,
            text="Edit",
            width=72,
            height=28,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_edit_click,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            actions_frame,
            text="Archive",
            width=86,
            height=28,
            fg_color=UI_WARNING,
            hover_color="#D97706",
            text_color="#111827",
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_archive_click,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            actions_frame,
            text="Not Selected",
            width=100,
            height=28,
            fg_color=UI_DANGER,
            hover_color="#DC2626",
            text_color=UI_TEXT,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_not_selected_click,
        ).pack(side="left")

        # Dynamic wraplength on resize
        self.bind("<Configure>", self._on_card_configure)

        # Drag and drop state
        self._drag_start_x = 0
        self._drag_start_y = 0
        self._drag_window = None

        # Hover effect intenso y Drag & Drop
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

        self.bind("<ButtonPress-1>", self._on_drag_start)
        self.bind("<B1-Motion>", self._on_drag_motion)
        self.bind("<ButtonRelease-1>", self._on_drag_release)

        self.configure(cursor="hand2")

        for child in self.winfo_children():
            if isinstance(child, ctk.CTkButton):
                continue
            child.bind("<Enter>", self._on_enter)
            child.bind("<Leave>", self._on_leave)

            child.bind("<ButtonPress-1>", self._on_drag_start)
            child.bind("<B1-Motion>", self._on_drag_motion)
            child.bind("<ButtonRelease-1>", self._on_drag_release)

            if hasattr(child, "configure"):
                try:
                    child.configure(cursor="hand2")
                except Exception:
                    pass

            if isinstance(child, ctk.CTkFrame):
                for subchild in child.winfo_children():
                    if isinstance(subchild, ctk.CTkButton):
                        continue
                    subchild.bind("<Enter>", self._on_enter)
                    subchild.bind("<Leave>", self._on_leave)

                    subchild.bind("<ButtonPress-1>", self._on_drag_start)
                    subchild.bind("<B1-Motion>", self._on_drag_motion)
                    subchild.bind("<ButtonRelease-1>", self._on_drag_release)

                    if hasattr(subchild, "configure"):
                        try:
                            subchild.configure(cursor="hand2")
                        except Exception:
                            pass

    def _build_compact_card(self):
        """Build a cleaner, denser card while preserving the existing actions."""
        self.configure(
            corner_radius=8, border_color=UI_BORDER_SOFT, fg_color=UI_SURFACE
        )
        estado = normalize_status(self.data.get("status", "To Apply"))
        accent = status_color(estado)
        company = (
            self.data.get("final company", "")
            or self.data.get("company", "")
            or "Unknown company"
        )
        title = (
            self.data.get("job title", "")
            or self.data.get("title", "")
            or "Untitled role"
        )
        salary = self.data.get("pay/salary range", "") or self.data.get("salary", "")
        location = self.data.get("location", "")
        date = self.data.get("applied date", "")
        remote = self.data.get("pref", "") or self.data.get("remote", "")
        source = self.data.get("applied website", "") or self.data.get("source", "")

        ctk.CTkFrame(self, width=3, corner_radius=3, fg_color=accent).pack(
            side="left", fill="y", padx=(0, 0), pady=10
        )
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(side="left", fill="both", expand=True, padx=12, pady=10)

        top_row = ctk.CTkFrame(content, fg_color="transparent")
        top_row.pack(fill="x")
        self._lbl_title = ctk.CTkLabel(
            top_row,
            text=title,
            font=("Segoe UI Semibold", 14, "bold"),
            text_color=UI_TEXT,
            wraplength=230,
            anchor="w",
            justify="left",
        )
        self._lbl_title.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._remove_btn = ctk.CTkButton(
            top_row,
            text="X",
            width=24,
            height=24,
            corner_radius=6,
            fg_color=UI_PANEL_RAISED,
            hover_color="#7F1D1D",
            text_color=UI_MUTED,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_remove_click,
        )
        self._remove_btn.pack(side="right")

        self._lbl_company = ctk.CTkLabel(
            content,
            text=company,
            font=("Segoe UI", 11),
            text_color=UI_MUTED,
            wraplength=250,
            anchor="w",
            justify="left",
        )
        self._lbl_company.pack(fill="x", pady=(2, 0))

        meta_parts = [location or "No location"]
        if remote:
            meta_parts.append(remote)
        if salary:
            meta_parts.append(salary)
        if date:
            meta_parts.append(date)
        ctk.CTkLabel(
            content,
            text="  |  ".join(str(part) for part in meta_parts if part),
            font=("Segoe UI", 10),
            text_color=UI_FAINT if location else UI_MUTED,
            wraplength=260,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(6, 0))

        chips_frame = ctk.CTkFrame(content, fg_color="transparent")
        chips_frame.pack(fill="x", pady=(8, 0))

        def add_chip(
            text: str, text_color: str = UI_MUTED, fg_color: str = UI_PANEL_RAISED
        ):
            if not text:
                return
            ctk.CTkLabel(
                chips_frame,
                text=str(text),
                corner_radius=5,
                fg_color=fg_color,
                text_color=text_color,
                font=("Segoe UI", 9, "bold"),
                padx=6,
                pady=2,
            ).pack(side="left", padx=(0, 5), pady=(0, 4))

        add_chip(estado.upper(), accent, "#111827")
        if source:
            add_chip(str(source).upper()[:18], UI_MUTED, UI_INPUT)

        extraction_status = self.data.get("extraction status", "") or self.data.get(
            "extraction_status", ""
        )
        if extraction_status:
            normalized = str(extraction_status).lower()
            label = "SCRAPED"
            color = UI_SUCCESS
            if "failed" in normalized:
                label = "FAILED"
                color = UI_DANGER
            elif "partial" in normalized:
                label = "PARTIAL"
                color = UI_WARNING
            elif "manual_review" in normalized:
                label = "MANUAL REVIEW"
                color = UI_WARNING
            add_chip(label, color, "#111827")

        cv_text = getattr(self.app_ref, "cv_text", "")
        if cv_text:
            job_req_text = (
                self.data.get("requirements", "")
                + " "
                + self.data.get("responsibilities", "")
            ).strip()
            if job_req_text:
                match_pct = (
                    self.app_ref.calculate_match_percentage(job_req_text)
                    if self.app_ref
                    else calculate_match_percentage(cv_text, job_req_text)
                )
                match_color = (
                    UI_SUCCESS
                    if match_pct >= 60
                    else (UI_WARNING if match_pct >= 30 else UI_DANGER)
                )
                add_chip(f"{match_pct}% MATCH", match_color, UI_PANEL_RAISED)

        # Stale indicator: Applied jobs with no status change for 7+ days
        if estado == "Applied":
            date_str = str(self.data.get("applied date", ""))
            try:
                applied_date = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
                days_ago = (datetime.now().date() - applied_date).days
                if days_ago >= 7:
                    add_chip(f"⏰ {days_ago}d", UI_WARNING, "#1C1208")
            except (ValueError, IndexError, TypeError):
                pass

        # Duplicate indicator
        duplicate_urls = getattr(self.app_ref, "_duplicate_urls", None)
        if duplicate_urls:
            job_url = str(self.data.get("job post", "")).strip()
            if job_url and job_url in duplicate_urls:
                add_chip("⚠ DUPE", UI_DANGER, "#1C0808")

        actions_frame = ctk.CTkFrame(content, fg_color="transparent")
        actions_frame.pack(fill="x", pady=(8, 0))
        ctk.CTkButton(
            actions_frame,
            text="Edit",
            width=74,
            height=28,
            corner_radius=6,
            fg_color=UI_PANEL_RAISED,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_edit_click,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            actions_frame,
            text="Archive",
            width=86,
            height=28,
            corner_radius=6,
            fg_color="transparent",
            hover_color=UI_PANEL_RAISED,
            border_width=1,
            border_color=UI_BORDER,
            text_color=UI_MUTED,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_archive_click,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            actions_frame,
            text="Not Selected",
            width=100,
            height=28,
            corner_radius=6,
            fg_color="transparent",
            hover_color="#7F1D1D",
            border_width=1,
            border_color="#EF4444",
            text_color="#EF4444",
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            command=self._on_not_selected_click,
        ).pack(side="left")

        self.bind("<Configure>", self._on_card_configure)
        self._drag_start_x = 0
        self._drag_start_y = 0
        self._drag_window = None
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_drag_start)
        self.bind("<B1-Motion>", self._on_drag_motion)
        self.bind("<ButtonRelease-1>", self._on_drag_release)
        self.configure(cursor="hand2")

        def bind_recursive(widget):
            for child in widget.winfo_children():
                if isinstance(child, ctk.CTkButton):
                    continue
                child.bind("<Enter>", self._on_enter)
                child.bind("<Leave>", self._on_leave)
                child.bind("<ButtonPress-1>", self._on_drag_start)
                child.bind("<B1-Motion>", self._on_drag_motion)
                child.bind("<ButtonRelease-1>", self._on_drag_release)
                try:
                    child.configure(cursor="hand2")
                except Exception:
                    pass
                if isinstance(child, ctk.CTkFrame):
                    bind_recursive(child)

        bind_recursive(self)

    def _on_remove_click(self):
        job_title = self.data.get("job title", "") or self.data.get("title", "this job")
        confirmed = messagebox.askyesno(
            "Remove Job",
            f"Remove '{job_title}' from the board?\n\nThe row will be permanently deleted from Excel.",
            parent=self.winfo_toplevel(),
        )
        if not confirmed:
            return
        if self.app_ref:
            job_url = self.data.get("job post", "") or self.data.get("url", "")
            if job_url:
                excel_path = self.app_ref.excel_path_var.get().strip()
                headers = self.app_ref.headers

                def on_done(success: bool):
                    if success:
                        self.pack_forget()
                        self.destroy()
                        self.app_ref._refresh_dashboard()
                        messagebox.showinfo(
                            "Removed", "Job removed from Excel.", parent=self.app_ref
                        )
                    else:
                        self.app_ref._refresh_dashboard()
                        messagebox.showerror(
                            "Remove failed",
                            "The job could not be removed. Close the Excel file if it is open and try again.",
                            parent=self.app_ref,
                        )

                def remove_task():
                    try:
                        success = delete_job_row(excel_path, headers, job_url)
                        self.after(0, on_done, success)
                    except Exception as e:
                        logger.error("Error deleting job row: %s", e)
                        self.after(0, on_done, False)

                threading.Thread(target=remove_task, daemon=True).start()

    def _on_archive_click(self):
        if self.app_ref:
            self.app_ref._archive_job(self.data)

    def _on_not_selected_click(self):
        if self.app_ref:
            self.app_ref._mark_not_selected(self.data)

    def _on_edit_click(self):
        JobDetailModal(self.winfo_toplevel(), self.data, app_ref=self.app_ref)

    def _on_drag_start(self, event):
        self._drag_start_x = event.x_root
        self._drag_start_y = event.y_root

    def _on_drag_motion(self, event):
        # Create a floating visual representation if it doesn't exist and we moved enough
        if self._drag_window is None and (
            abs(event.x_root - self._drag_start_x) > 10
            or abs(event.y_root - self._drag_start_y) > 10
        ):
            self._drag_window = tk.Toplevel(self.winfo_toplevel())
            self._drag_window.overrideredirect(True)
            self._drag_window.attributes("-alpha", 0.7)
            self._drag_window.configure(bg="#121212")

            # Copiar título y empresa básicos
            empresa = self.data.get("final company", "") or self.data.get(
                "company", "Unknown"
            )
            titulo = self.data.get("job title", "") or self.data.get(
                "title", "Job Title"
            )
            ctk.CTkLabel(
                self._drag_window,
                text=empresa,
                font=("Segoe UI", 14, "bold"),
                text_color="#FFFFFF",
            ).pack(padx=10, pady=(10, 0))
            ctk.CTkLabel(
                self._drag_window,
                text=titulo,
                font=("Segoe UI", 12),
                text_color="#A0A0A0",
            ).pack(padx=10, pady=(0, 10))

        if self._drag_window:
            x = event.x_root + 10
            y = event.y_root + 10
            self._drag_window.geometry(f"+{x}+{y}")

    def _on_drag_release(self, event):
        if self._drag_window:
            self._drag_window.destroy()
            self._drag_window = None

            # Verificar dónde soltamos el mouse
            if self.app_ref:
                self.app_ref.handle_card_drop(self, event.x_root, event.y_root)
        else:
            # Si no hubo arrastre real, tratar como un click simple
            self._on_click(event)

    def _on_click(self, event):
        JobDetailModal(self.winfo_toplevel(), self.data, app_ref=self.app_ref)

    def _on_card_configure(self, event):
        """Update wraplength of key labels when card is resized."""
        w = event.width - 30
        if w < 60:
            return
        if hasattr(self, "_lbl_company"):
            self._lbl_company.configure(wraplength=w)
        if hasattr(self, "_lbl_title"):
            self._lbl_title.configure(wraplength=w)

    def _on_enter(self, event):
        self.configure(border_color=UI_ACCENT)

    def _on_leave(self, event):
        self.configure(border_color=UI_BORDER_SOFT)


class HowToUseDialog(ctk.CTkToplevel):
    """User manual modal for explaining features and usage."""

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self.title("How to Use - Job Extractor")
        self.geometry("800x700")
        self.minsize(700, 500)
        self.configure(fg_color=UI_BG)
        self.resizable(True, True)
        self.transient(master)
        self.grab_set()

        # Center in screen
        self.update_idletasks()
        try:
            x = master.winfo_rootx() + (master.winfo_width() - 800) // 2
            y = master.winfo_rooty() + (master.winfo_height() - 700) // 2
            self.geometry(f"+{x}+{y}")
        except Exception:
            pass

        main_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=30, pady=30)

        # Header Area (Neon Glow Box)
        header = ctk.CTkFrame(
            main_frame,
            fg_color="#121212",
            corner_radius=0,
            border_width=2,
            border_color="#00E5FF",
        )
        header.pack(fill="x", pady=(0, 20))

        ctk.CTkLabel(
            header,
            text="USER MANUAL",
            font=("Segoe UI Black", 28, "bold"),
            text_color="#FFFFFF",
        ).pack(anchor="w", padx=24, pady=(24, 0))
        ctk.CTkLabel(
            header,
            text="OPERATION GUIDE // JOB EXTRACTOR",
            font=("Consolas", 14, "bold"),
            text_color="#00E5FF",
        ).pack(anchor="w", padx=24, pady=(4, 20))

        # Intro
        intro = (
            "Welcome to Job Extractor! Here is a guide on how to maximize this tool."
        )
        ctk.CTkLabel(
            main_frame,
            text=intro,
            font=("Segoe UI", 16),
            text_color="#D1D5DB",
            justify="left",
        ).pack(anchor="w", pady=(0, 20))

        # Sections
        self._add_guide_section(
            main_frame,
            "01 // DATABASE (EXCEL)",
            "• Select an existing Excel file or create a new one using 'Create New Excel'.\n"
            "• The application will automatically remember the last file you used.\n"
            "• The Kanban board will instantly load the jobs saved in that file.",
            "#00E5FF",
        )

        self._add_guide_section(
            main_frame,
            "02 // AUTOMATIC EXTRACTION",
            "• Paste one or multiple job offer links into the 'New Job Offers (URLs)' box.\n"
            "• Click 'EXTRACT & SAVE' to silently collect Job Title, Company, Location, Salary, Modality, and the Full Description.\n"
            "• Extracted jobs will rapidly appear in your Excel file and under the 'To Apply' column in the Kanban board.",
            "#F5A623",
        )

        self._add_guide_section(
            main_frame,
            "03 // INTERACTIVE KANBAN BOARD",
            "• Move job cards by dragging and dropping them among the columns (To Apply, Applied, Interviewing, Offer).\n"
            "• Use Archived to restore jobs or mark them as Not Selected.\n"
            "• The background scraper will silently and quickly update the Excel file with the new status without freezing the UI.",
            "#3498DB",
        )

        self._add_guide_section(
            main_frame,
            "04 // UPLOAD CV & SMART MATCH",
            "• Click 'UPLOAD CV' to upload your Resume in PDF or Word (.doc/.docx) formats.\n"
            "• Once uploaded, our engine analyzes your profile's keywords against every job offer's requirements.\n"
            "• A Match Percentage (%) will appear natively on each job card, helping you prioritize best opportunities.",
            "#F39C12",
        )

        self._add_guide_section(
            main_frame,
            "05 // PREVIEW & MANUAL EDIT",
            "• If you prefer to review or clean the extracted information before saving, paste a single link and use 'PREVIEW'.\n"
            "• A modal will open allowing you to manually edit Title, Company, Salary, and Descriptions prior to saving.",
            "#2ECC71",
        )

        self._add_guide_section(
            main_frame,
            "06 // ANALYTICS & PRO TIPS",
            "📊 ANALYTICS: Review your actual progress: total jobs, active interviews, and formal job offers.\n\n"
            "📍 PRO TIPS:\n"
            "- If the Kanban board ever feels slow or you encounter errors, check the 'app.log' file for deep technical insights.\n"
            "- Use 'Export table to CSV' if you quickly need to share your database as plain text.\n"
            "- To prevent getting blocked by websites, the tool uses smart delays between multiple URL extractions.",
            "#FF0055",
        )

        # Close button (Brutalist)
        btn = ctk.CTkButton(
            self,
            text="CLOSE MANUAL",
            font=("Segoe UI Black", 16),
            fg_color="#121212",
            hover_color="#1F1F1F",
            border_width=2,
            border_color="#A0A0A0",
            text_color="#FFFFFF",
            height=50,
            cursor="hand2",
            command=lambda: self.after(100, self.destroy),
        )
        btn.pack(fill="x", padx=30, pady=(0, 30))

    def _add_guide_section(self, parent, title, content, accent_color):
        section = ctk.CTkFrame(
            parent,
            fg_color="#121212",
            corner_radius=8,
            border_width=1,
            border_color="#1F1F1F",
        )
        section.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            section, text=title, font=("Consolas", 14, "bold"), text_color=accent_color
        ).pack(anchor="w", padx=16, pady=(16, 4))

        lines = content.count("\n") + (len(content) // 80) + 1
        dyn_height = min(max(lines * 22, 100), 200)

        tb = ctk.CTkTextbox(
            section,
            fg_color="transparent",
            text_color="#D1D5DB",
            font=("Segoe UI", 14),
            wrap="word",
            height=dyn_height,
        )
        tb.pack(fill="x", padx=12, pady=(0, 12))
        tb.insert("1.0", content.strip())
        tb.configure(state="disabled")


class JobDetailModal(ctk.CTkToplevel):
    """Modal for viewing and editing job offer details."""

    def __init__(self, parent, data: dict, app_ref=None, **kwargs):
        super().__init__(parent, **kwargs)
        self.data = dict(data)
        self.app_ref = app_ref
        self.title("Job Details")
        self.geometry("940x840")
        self.configure(fg_color=UI_BG)
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", lambda: self.after(100, self.destroy))

        main_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=20, pady=20)

        estado = data.get("status", "To Apply")
        color_dot = "#F39C12" if estado.lower() == "interviewing" else "#3498DB"
        if estado.lower() == "offer":
            color_dot = "#2ECC71"

        # Header Area
        header = ctk.CTkFrame(
            main_frame,
            fg_color=UI_SURFACE,
            corner_radius=12,
            border_width=1,
            border_color=UI_ACCENT,
        )
        header.pack(fill="x", pady=(0, 20))

        titulo = data.get("job title", "") or data.get("title", "Job Title")
        empresa = data.get("final company", "") or data.get("company", "Unknown")

        ctk.CTkLabel(
            header,
            text=empresa.upper(),
            font=("Segoe UI Black", 28, "bold"),
            text_color=UI_TEXT,
        ).pack(anchor="w", padx=24, pady=(24, 0))
        ctk.CTkLabel(
            header, text=titulo, font=("Segoe UI", 22), text_color=UI_MUTED
        ).pack(anchor="w", padx=24, pady=(4, 8))
        ctk.CTkLabel(
            header,
            text=normalize_status(estado).upper(),
            font=("Consolas", 11, "bold"),
            text_color=status_color(estado),
            fg_color="#111827",
            corner_radius=6,
            padx=8,
            pady=3,
        ).pack(anchor="w", padx=24, pady=(0, 18))

        # Editable fields section
        edit_frame = ctk.CTkFrame(
            main_frame,
            fg_color=UI_SURFACE,
            corner_radius=10,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        edit_frame.pack(fill="x", pady=(0, 16))
        edit_header = ctk.CTkFrame(edit_frame, fg_color="transparent")
        edit_header.pack(fill="x", padx=16, pady=(16, 8))
        ctk.CTkLabel(
            edit_header,
            text="// EXCEL COLUMNS",
            font=("Consolas", 14, "bold"),
            text_color=UI_ACCENT,
        ).pack(side="left")
        self._fields_visible = True
        self._toggle_fields_btn = ctk.CTkButton(
            edit_header,
            text="Hide fields",
            width=120,
            height=28,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            font=("Segoe UI", 11, "bold"),
            command=self._toggle_edit_fields,
        )
        self._toggle_fields_btn.pack(side="right")

        self._edit_entries = {}
        self._fields_container = ctk.CTkFrame(edit_frame, fg_color="transparent")
        self._fields_container.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkLabel(
            self._fields_container,
            text="Edit any Excel column here. Use Hide fields when you only want to read the job details.",
            font=("Segoe UI", 11),
            text_color=UI_FAINT,
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        self._long_edit_headers = {
            "Job Description",
            "Job Summary",
            "Responsibilities",
            "Requirements",
            "Benefits",
            "Contact",
            "Next Steps",
            "Extraction Error",
            "Missing Fields",
        }
        headers = app_ref.headers if app_ref else []
        for header_name in headers:
            self._add_edit_field(
                self._fields_container, header_name, self._value_for_header(header_name)
            )

        # Save button
        if app_ref:
            self._save_fields_btn = ctk.CTkButton(
                edit_frame,
                text="SAVE ALL COLUMN CHANGES",
                font=("Segoe UI Black", 13),
                fg_color=UI_SUCCESS,
                text_color="#061014",
                hover_color="#16A34A",
                height=40,
                cursor="hand2",
                command=self._save_changes,
            )
            self._save_fields_btn.pack(fill="x", padx=16, pady=(8, 16))

        # Read-only sections
        self._add_section(
            main_frame, "Job Summary", data.get("job_summary", ""), "#FF0055"
        )
        self._add_section(
            main_frame, "Responsibilities", data.get("responsibilities", ""), "#00E5FF"
        )
        self._add_section(
            main_frame, "Requirements", data.get("requirements", ""), "#F5A623"
        )
        self._add_section(main_frame, "Benefits", data.get("benefits", ""), "#2ECC71")
        self._add_section(
            main_frame,
            "Full Description",
            data.get("description", ""),
            "#888888",
            height=300,
        )

        btn = ctk.CTkButton(
            self,
            text="CLOSE DETAILS",
            font=("Segoe UI Black", 15),
            fg_color=UI_SURFACE,
            hover_color=UI_SURFACE_ALT,
            border_width=1,
            border_color=UI_BORDER,
            text_color=UI_TEXT,
            height=48,
            corner_radius=8,
            cursor="hand2",
            command=lambda: self.after(100, self.destroy),
        )
        btn.pack(fill="x", padx=20, pady=(0, 20))

    def _value_for_header(self, header_name: str) -> str:
        key = header_name.lower().strip()
        fallback_by_header = {
            "job title": "title",
            "final company": "company",
            "pay/salary range": "salary",
            "pref": "remote",
            "job post": "url",
            "applied website": "source",
            "job description": "description",
        }
        value = self.data.get(key, "")
        if not value and key in fallback_by_header:
            value = self.data.get(fallback_by_header[key], "")
        return str(value) if value is not None else ""

    def _add_edit_field(self, parent, header_name: str, value: str):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=5)
        ctk.CTkLabel(
            row,
            text=f"{header_name}:",
            width=170,
            anchor="w",
            font=("Segoe UI", 12),
            text_color=UI_MUTED,
        ).pack(side="left", padx=(0, 8), anchor="n")

        if header_name.lower() == "status":
            var = ctk.StringVar(value=value or "To Apply")
            ctk.CTkOptionMenu(
                row,
                values=["To Apply", "Applied", "Interviewing", "Offer"],
                variable=var,
                width=180,
                fg_color=UI_INPUT,
                button_color=UI_ACCENT_HOVER,
                button_hover_color=UI_ACCENT,
            ).pack(side="left", padx=8)
            self._edit_entries[header_name] = var
            return

        if header_name in self._long_edit_headers:
            textbox = ctk.CTkTextbox(
                row,
                font=("Segoe UI", 12),
                height=96,
                wrap="word",
                fg_color=UI_INPUT,
                border_color=UI_BORDER,
                border_width=1,
            )
            textbox.pack(side="left", fill="x", expand=True, padx=8)
            textbox.insert("1.0", value)
            self._edit_entries[header_name] = textbox
            return

        entry = ctk.CTkEntry(
            row,
            font=("Segoe UI", 12),
            height=32,
            fg_color=UI_INPUT,
            border_color=UI_BORDER,
        )
        entry.pack(side="left", fill="x", expand=True, padx=8)
        entry.insert(0, value)
        self._edit_entries[header_name] = entry

    def _toggle_edit_fields(self):
        self._fields_visible = not self._fields_visible
        if self._fields_visible:
            self._fields_container.pack(fill="x", padx=16, pady=(0, 8))
            if hasattr(self, "_save_fields_btn"):
                self._save_fields_btn.pack(fill="x", padx=16, pady=(8, 16))
            self._toggle_fields_btn.configure(text="Hide fields")
        else:
            self._fields_container.pack_forget()
            if hasattr(self, "_save_fields_btn"):
                self._save_fields_btn.pack_forget()
            self._toggle_fields_btn.configure(text="Show fields")

    def _save_changes(self):
        if not self.app_ref:
            return
        job_url = self.data.get("job post", "") or self.data.get("url", "")
        if not job_url:
            messagebox.showwarning(
                "Error", "No job URL found to identify this row.", parent=self
            )
            return

        updates = {}
        for header_name, widget in self._edit_entries.items():
            if isinstance(widget, ctk.CTkTextbox):
                val = widget.get("1.0", "end").strip()
            else:
                val = widget.get().strip()
            updates[header_name] = val

        excel_path = self.app_ref.excel_path_var.get().strip()
        headers = self.app_ref.headers

        def save_task():
            try:
                success = update_job_fields(excel_path, headers, job_url, updates)
                self.after(0, lambda: self._on_save_done(success))
            except Exception:
                logger.exception("Error saving job fields")
                self.after(
                    0, lambda: messagebox.showerror("Error", str(e), parent=self)
                )

        threading.Thread(target=save_task, daemon=True).start()

    def _on_save_done(self, success):
        if success:
            messagebox.showinfo("Saved", "Changes saved to Excel.", parent=self)
            if self.app_ref:
                self.app_ref._refresh_dashboard()
            self.after(100, self.destroy)
        else:
            messagebox.showwarning(
                "Warning",
                "Could not find the job in Excel. File open or URL mismatch?",
                parent=self,
            )

    def _add_section(self, parent, title, content, accent_color, height=180):
        if not content or not content.strip():
            return
        section = ctk.CTkFrame(
            parent,
            fg_color="#121212",
            corner_radius=8,
            border_width=1,
            border_color="#1F1F1F",
        )
        section.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            section,
            text=f"// {title.upper()}",
            font=("Consolas", 14, "bold"),
            text_color=accent_color,
        ).pack(anchor="w", padx=16, pady=(16, 4))

        lines = content.count("\n") + (len(content) // 80) + 1
        dyn_height = min(max(lines * 22, 100), height)

        tb = ctk.CTkTextbox(
            section,
            fg_color="transparent",
            text_color="#D1D5DB",
            font=("Segoe UI", 14),
            wrap="word",
            height=dyn_height,
        )
        tb.pack(fill="x", padx=12, pady=(0, 12))
        tb.insert("1.0", content.strip())
        tb.configure(state="disabled")


class PreviewDialog(ctk.CTkToplevel):
    """Diálogo para previsualizar y editar datos antes de guardar."""

    def __init__(self, parent, data: dict, on_save, **kwargs):
        super().__init__(parent, **kwargs)
        self.data = dict(data)
        self.on_save = on_save
        self.result = None
        self.title("Vista previa - Editar antes de guardar")
        self.geometry("750x680")
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        frame = ctk.CTkFrame(self, corner_radius=8)
        frame.pack(fill="both", expand=True, padx=16, pady=16)

        fields = [
            ("title", "Título"),
            ("company", "Empresa"),
            ("salary", "Salario"),
            ("location", "Ubicación"),
            ("source", "Fuente"),
            ("url", "URL"),
            ("contact", "Contacto"),
            ("expected_salary", "Expected Salary"),
        ]
        self.entries = {}
        for i, (key, label) in enumerate(fields):
            row = ctk.CTkFrame(frame, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=4)
            ctk.CTkLabel(row, text=f"{label}:", width=100, anchor="w").pack(side="left")
            entry = ctk.CTkEntry(row)
            entry.pack(side="left", fill="x", expand=True, padx=8)
            entry.insert(0, self.data.get(key, ""))
            self.entries[key] = entry

        # Pref (Remote/Hybrid/Onsite) dropdown
        pref_row = ctk.CTkFrame(frame, fg_color="transparent")
        pref_row.pack(fill="x", padx=8, pady=4)
        ctk.CTkLabel(pref_row, text="Pref:", width=100, anchor="w").pack(side="left")
        self.pref_var = ctk.StringVar(value=self.data.get("remote", ""))
        ctk.CTkOptionMenu(
            pref_row,
            values=["", "Remote", "Hybrid", "Onsite"],
            variable=self.pref_var,
            width=160,
        ).pack(side="left", padx=8)

        # Type segmented button
        type_row = ctk.CTkFrame(frame, fg_color="transparent")
        type_row.pack(fill="x", padx=8, pady=4)
        ctk.CTkLabel(type_row, text="Type:", width=100, anchor="w").pack(side="left")
        self.type_var = ctk.StringVar(value=self.data.get("type", "Fulltime"))
        ctk.CTkSegmentedButton(
            type_row,
            values=["Fulltime", "Contract to Hire", "Contract"],
            variable=self.type_var,
        ).pack(side="left", fill="x", expand=True, padx=8)

        ctk.CTkLabel(frame, text="Description:", anchor="w").pack(
            anchor="w", padx=8, pady=(8, 2)
        )
        self.desc_text = ctk.CTkTextbox(frame, height=80)
        self.desc_text.pack(fill="x", padx=8, pady=(0, 4))
        self.desc_text.insert("1.0", self.data.get("description", ""))

        ctk.CTkLabel(frame, text="Job Summary:", anchor="w").pack(
            anchor="w", padx=8, pady=(4, 2)
        )
        self.job_summary_text = ctk.CTkTextbox(frame, height=60)
        self.job_summary_text.pack(fill="x", padx=8, pady=(0, 4))
        self.job_summary_text.insert("1.0", self.data.get("job_summary", ""))

        ctk.CTkLabel(frame, text="Responsibilities:", anchor="w").pack(
            anchor="w", padx=8, pady=(4, 2)
        )
        self.responsibilities_text = ctk.CTkTextbox(frame, height=60)
        self.responsibilities_text.pack(fill="x", padx=8, pady=(0, 4))
        self.responsibilities_text.insert("1.0", self.data.get("responsibilities", ""))

        ctk.CTkLabel(frame, text="Benefits:", anchor="w").pack(
            anchor="w", padx=8, pady=(4, 2)
        )
        self.benefits_text = ctk.CTkTextbox(frame, height=60)
        self.benefits_text.pack(fill="x", padx=8, pady=(0, 4))
        self.benefits_text.insert("1.0", self.data.get("benefits", ""))

        ctk.CTkLabel(frame, text="Requirements:", anchor="w").pack(
            anchor="w", padx=8, pady=(4, 2)
        )
        self.requirements_text = ctk.CTkTextbox(frame, height=60)
        self.requirements_text.pack(fill="x", padx=8, pady=(0, 8))
        self.requirements_text.insert("1.0", self.data.get("requirements", ""))

        btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
        btn_frame.pack(fill="x", pady=12)
        ctk.CTkButton(btn_frame, text="Save to Excel", command=self._do_save).pack(
            side="left", padx=4
        )
        ctk.CTkButton(btn_frame, text="Cancel", command=self.destroy).pack(side="left")

    def _do_save(self):
        for key, entry in self.entries.items():
            self.data[key] = entry.get().strip()
        self.data["remote"] = self.pref_var.get()
        self.data["type"] = self.type_var.get()
        self.data["description"] = self.desc_text.get("1.0", "end").strip()
        self.data["job_summary"] = self.job_summary_text.get("1.0", "end").strip()
        self.data["responsibilities"] = self.responsibilities_text.get(
            "1.0", "end"
        ).strip()
        self.data["requirements"] = self.requirements_text.get("1.0", "end").strip()
        self.data["benefits"] = self.benefits_text.get("1.0", "end").strip()
        self.result = self.data
        self.on_save(self.data)
        self.destroy()


class LinksModal(ctk.CTkToplevel):
    """Modal for adding job URLs with code-editor style interface."""

    def __init__(self, master, app_ref, **kwargs):
        super().__init__(master, **kwargs)
        self.app_ref = app_ref
        self.title("Add Job Links")
        self.geometry("700x520")
        self.minsize(500, 400)
        self.configure(fg_color="#0A0A0A")
        self.resizable(True, True)
        self.transient(master)
        self.grab_set()

        # Center on parent
        self.update_idletasks()
        try:
            x = master.winfo_rootx() + (master.winfo_width() - 700) // 2
            y = master.winfo_rooty() + (master.winfo_height() - 520) // 2
            self.geometry(f"+{x}+{y}")
        except Exception:
            pass

        # Header
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(20, 6))
        ctk.CTkLabel(
            hdr,
            text="🔗 ADD JOB LINKS",
            font=("Segoe UI Black", 22),
            text_color="#FFFFFF",
        ).pack(side="left")

        ctk.CTkLabel(
            self,
            text="Paste one URL per line — LinkedIn, Indeed, Glassdoor, etc.",
            font=("Segoe UI", 12),
            text_color="#737373",
        ).pack(anchor="w", padx=24, pady=(0, 10))

        # Editor area with line numbers
        editor_frame = ctk.CTkFrame(
            self,
            fg_color=UI_SURFACE,
            corner_radius=10,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        editor_frame.pack(fill="both", expand=True, padx=24, pady=(0, 8))

        self._line_nums = ctk.CTkTextbox(
            editor_frame,
            width=36,
            font=("Consolas", 12),
            fg_color=UI_BG,
            text_color=UI_FAINT,
            border_width=0,
            activate_scrollbars=False,
        )
        self._line_nums.pack(side="left", fill="y", padx=(4, 0), pady=4)
        self._line_nums.configure(state="disabled")

        self._textbox = ctk.CTkTextbox(
            editor_frame,
            font=("Consolas", 12),
            fg_color=UI_SURFACE,
            text_color=UI_ACCENT,
            border_width=0,
            wrap="none",
        )
        self._textbox.pack(side="left", fill="both", expand=True, padx=(0, 4), pady=4)

        # Load existing content
        if hasattr(app_ref, "url_text_content") and app_ref.url_text_content:
            self._textbox.insert("1.0", app_ref.url_text_content)

        self._textbox.bind("<KeyRelease>", lambda e: self._update_status())
        self._textbox.bind("<MouseWheel>", lambda e: self._sync_scroll())

        # Status bar
        status_frame = ctk.CTkFrame(self, fg_color="transparent")
        status_frame.pack(fill="x", padx=24, pady=(0, 8))
        self._lbl_count = ctk.CTkLabel(
            status_frame,
            text="0 links detected",
            font=("Consolas", 11, "bold"),
            text_color="#A0A0A0",
        )
        self._lbl_count.pack(side="left")

        # Bottom buttons
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", padx=24, pady=(0, 20))

        btn_style = {
            "font": ("Segoe UI Black", 12),
            "height": 38,
            "corner_radius": 8,
            "cursor": "hand2",
        }
        ctk.CTkButton(
            btn_frame,
            text="📋 PASTE",
            width=100,
            fg_color="#1F1F1F",
            hover_color="#2A2A2A",
            text_color="#FFFFFF",
            command=self._paste_clipboard,
            **btn_style,
        ).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            btn_frame,
            text="🗑 CLEAR",
            width=100,
            fg_color="#1F1F1F",
            hover_color="#2A2A2A",
            text_color="#E74C3C",
            command=self._clear_all,
            **btn_style,
        ).pack(side="left")

        ctk.CTkButton(
            btn_frame,
            text="✓ CONFIRM",
            width=140,
            fg_color="#2ECC71",
            hover_color="#27AE60",
            text_color="#000000",
            command=self._confirm,
            **btn_style,
        ).pack(side="right")

        self._update_status()
        self.after(100, self.lift)

    def _get_text(self) -> str:
        return self._textbox.get("1.0", "end").strip()

    def _count_links(self) -> int:
        text = self._get_text()
        if not text:
            return 0
        return len(prepare_job_urls(text).urls)

    def _update_status(self):
        prepared = prepare_job_urls(self._get_text())
        n = len(prepared.urls)
        invalid = len(prepared.invalid)
        duplicates = len(prepared.duplicate_input)
        color = (
            "#2ECC71" if n > 0 and invalid == 0 else ("#F39C12" if n > 0 else "#A0A0A0")
        )
        details = [f"{n} valid link{'s' if n != 1 else ''}"]
        if duplicates:
            details.append(f"{duplicates} duplicate")
        if invalid:
            details.append(f"{invalid} invalid")
        self._lbl_count.configure(text=" | ".join(details), text_color=color)
        self._update_line_numbers()

    def _update_line_numbers(self):
        text = self._get_text()
        lines = text.split("\n") if text else [""]
        nums = "\n".join(str(i + 1) for i in range(len(lines)))
        self._line_nums.configure(state="normal")
        self._line_nums.delete("1.0", "end")
        self._line_nums.insert("1.0", nums)
        self._line_nums.configure(state="disabled")

    def _sync_scroll(self):
        pos = self._textbox.yview()
        self._line_nums.yview_moveto(pos[0])

    def _paste_clipboard(self):
        try:
            clip = self.clipboard_get()
            if clip:
                current = self._get_text()
                if current:
                    self._textbox.insert("end", "\n" + clip)
                else:
                    self._textbox.insert("1.0", clip)
                self._update_status()
        except Exception:
            pass

    def _clear_all(self):
        self._textbox.delete("1.0", "end")
        self._update_status()

    def _confirm(self):
        prepared = prepare_job_urls(self._get_text())
        if not prepared.urls and self._get_text():
            messagebox.showwarning(
                "Invalid links",
                "No valid job links were found. Paste full http(s) links or links that start with www.",
                parent=self,
            )
            return
        self.app_ref.url_text_content = "\n".join(prepared.urls)
        n = len(prepared.urls)
        if n > 0:
            self.app_ref._lbl_links_count.configure(
                text=f"{n} link{'s' if n != 1 else ''}", text_color="#2ECC71"
            )
        else:
            self.app_ref._lbl_links_count.configure(
                text="No links", text_color="#A0A0A0"
            )
        self.destroy()


class ArchivedJobsModal(ctk.CTkToplevel):
    """Shows archived jobs and lets the user restore or mark them."""

    def __init__(self, parent, app_ref, **kwargs):
        super().__init__(parent, **kwargs)
        self.app_ref = app_ref
        self.title("Archived Jobs")
        self.geometry("1120x720")
        self.configure(fg_color=UI_BG)
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        header = ctk.CTkFrame(
            self,
            fg_color=UI_SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        header.pack(fill="x", padx=18, pady=(18, 10))
        ctk.CTkLabel(
            header,
            text="Archived",
            font=("Segoe UI Black", 22, "bold"),
            text_color=UI_TEXT,
        ).pack(side="left", padx=14, pady=14)
        ctk.CTkButton(
            header,
            text="Back",
            width=84,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            command=self.destroy,
        ).pack(side="right", padx=14, pady=14)

        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self._render()

    def _render(self):
        for widget in self.body.winfo_children():
            widget.destroy()

        rows = self.app_ref._load_archived_jobs()
        if not rows:
            ctk.CTkLabel(
                self.body,
                text="No archived posts found",
                font=("Segoe UI", 15, "bold"),
                text_color=UI_MUTED,
            ).pack(anchor="center", pady=40)
            return

        columns = [
            "Company",
            "Role",
            "Status",
            "Date",
            "Comments",
            "Link",
            "Not Selected",
            "Actions",
        ]
        widths = [160, 180, 110, 100, 210, 220, 120, 170]
        header_row = ctk.CTkFrame(self.body, fg_color=UI_SURFACE_ALT, corner_radius=6)
        header_row.pack(fill="x", pady=(0, 6))
        for label, width in zip(columns, widths):
            ctk.CTkLabel(
                header_row,
                text=label,
                width=width,
                anchor="w",
                font=("Segoe UI", 11, "bold"),
                text_color=UI_MUTED,
            ).pack(side="left", padx=5, pady=8)

        for row in rows:
            self._add_row(row, widths)

    def _add_row(self, row: dict, widths: list[int]):
        line = ctk.CTkFrame(
            self.body,
            fg_color=UI_SURFACE,
            corner_radius=6,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        line.pack(fill="x", pady=4)

        values = [
            row.get("final company", "") or row.get("company", ""),
            row.get("job title", "") or row.get("title", ""),
            row.get("status", ""),
            row.get("applied date", ""),
            row.get("next steps", "")
            or row.get("contact", "")
            or row.get("job summary", ""),
            row.get("job post", "") or row.get("url", ""),
        ]
        for value, width in zip(values, widths[:6]):
            ctk.CTkLabel(
                line,
                text=value or "-",
                width=width,
                anchor="w",
                wraplength=max(width - 12, 60),
                font=("Segoe UI", 10),
                text_color=UI_TEXT if value else UI_FAINT,
            ).pack(side="left", padx=5, pady=8)

        var = ctk.BooleanVar(value=is_truthy_flag(row.get("not selected")))
        checkbox = ctk.CTkCheckBox(
            line,
            text="",
            width=widths[6],
            variable=var,
            fg_color=UI_DANGER,
            hover_color="#B91C1C",
            command=lambda r=row, v=var: self._toggle_not_selected(r, v.get()),
        )
        checkbox.pack(side="left", padx=5, pady=8)

        action_frame = ctk.CTkFrame(line, fg_color="transparent", width=widths[7])
        action_frame.pack(side="left", padx=5, pady=8)
        ctk.CTkButton(
            action_frame,
            text="Edit",
            width=70,
            height=28,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            command=lambda r=row: JobDetailModal(self, r, app_ref=self.app_ref),
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            action_frame,
            text="Restore",
            width=82,
            height=28,
            fg_color=UI_SUCCESS,
            hover_color="#16A34A",
            text_color="#061014",
            command=lambda r=row: self._restore(r),
        ).pack(side="left")

    def _toggle_not_selected(self, row: dict, selected: bool):
        self.app_ref._set_not_selected(row, selected, refresh_archived=self)

    def _restore(self, row: dict):
        self.app_ref._restore_job(row, refresh_archived=self)


class NotSelectedJobsModal(ctk.CTkToplevel):
    """Shows jobs marked as Not Selected and lets the user restore them."""

    def __init__(self, parent, app_ref, **kwargs):
        super().__init__(parent, **kwargs)
        self.app_ref = app_ref
        self.title("Not Selected Jobs")
        self.geometry("1120x720")
        self.configure(fg_color=UI_BG)
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        header = ctk.CTkFrame(
            self,
            fg_color=UI_SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        header.pack(fill="x", padx=18, pady=(18, 10))
        ctk.CTkLabel(
            header,
            text="Not Selected",
            font=("Segoe UI Black", 22, "bold"),
            text_color="#EF4444",
        ).pack(side="left", padx=14, pady=14)
        ctk.CTkButton(
            header,
            text="Refresh",
            width=80,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_ACCENT,
            command=self._render,
        ).pack(side="right", padx=(0, 8), pady=14)
        ctk.CTkButton(
            header,
            text="Back",
            width=84,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            command=self.destroy,
        ).pack(side="right", padx=14, pady=14)

        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self._render()

    def _render(self):
        for widget in self.body.winfo_children():
            widget.destroy()

        rows = self.app_ref._load_not_selected_jobs()
        if not rows:
            ctk.CTkLabel(
                self.body,
                text="No not-selected jobs found",
                font=("Segoe UI", 15, "bold"),
                text_color=UI_MUTED,
            ).pack(anchor="center", pady=40)
            return

        columns = ["Company", "Role", "Status", "Date", "Comments", "Link", "Actions"]
        widths = [160, 180, 110, 100, 210, 220, 160]
        header_row = ctk.CTkFrame(self.body, fg_color=UI_SURFACE_ALT, corner_radius=6)
        header_row.pack(fill="x", pady=(0, 6))
        for label, width in zip(columns, widths):
            ctk.CTkLabel(
                header_row,
                text=label,
                width=width,
                anchor="w",
                font=("Segoe UI", 11, "bold"),
                text_color=UI_MUTED,
            ).pack(side="left", padx=5, pady=8)

        for row in rows:
            self._add_row(row, widths)

    def _add_row(self, row: dict, widths: list[int]):
        line = ctk.CTkFrame(
            self.body,
            fg_color=UI_SURFACE,
            corner_radius=6,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        line.pack(fill="x", pady=4)

        values = [
            row.get("final company", "") or row.get("company", ""),
            row.get("job title", "") or row.get("title", ""),
            row.get("status", ""),
            row.get("applied date", ""),
            row.get("next steps", "")
            or row.get("contact", "")
            or row.get("job summary", ""),
            row.get("job post", "") or row.get("url", ""),
        ]
        for value, width in zip(values, widths[:6]):
            ctk.CTkLabel(
                line,
                text=value or "-",
                width=width,
                anchor="w",
                wraplength=max(width - 12, 60),
                font=("Segoe UI", 10),
                text_color=UI_TEXT if value else UI_FAINT,
            ).pack(side="left", padx=5, pady=8)

        action_frame = ctk.CTkFrame(line, fg_color="transparent", width=widths[6])
        action_frame.pack(side="left", padx=5, pady=8)
        ctk.CTkButton(
            action_frame,
            text="Edit",
            width=70,
            height=28,
            fg_color=UI_SURFACE_ALT,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            command=lambda r=row: JobDetailModal(self, r, app_ref=self.app_ref),
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            action_frame,
            text="Restore",
            width=82,
            height=28,
            fg_color=UI_SUCCESS,
            hover_color="#16A34A",
            text_color="#061014",
            command=lambda r=row: self._reactivate(r),
        ).pack(side="left")

    def _reactivate(self, row: dict):
        self.app_ref._set_not_selected(row, False, refresh_archived=self)


class KanbanColumn(ctk.CTkFrame):
    """Bandeja apilable de tarjetas para el tablero Kanban."""

    def __init__(self, master, title, color_accent, page_size: int = 30, **kwargs):
        super().__init__(
            master,
            fg_color=UI_PANEL,
            corner_radius=8,
            border_width=1,
            border_color=UI_BORDER_SOFT,
            **kwargs,
        )
        self.title = title
        self.color_accent = color_accent
        self.page_size = page_size
        self._items: list[dict] = []
        self._rendered_count = 0
        self._card_class = None
        self._app_ref = None
        self._load_more_btn = None
        self._empty_label = None
        # Header
        self.header = ctk.CTkFrame(self, fg_color="transparent", height=38)
        self.header.pack(fill="x", padx=12, pady=(12, 4))
        title_group = ctk.CTkFrame(self.header, fg_color="transparent")
        title_group.pack(side="left", fill="x", expand=True)
        ctk.CTkFrame(
            title_group, height=3, width=28, corner_radius=2, fg_color=color_accent
        ).pack(anchor="w", pady=(0, 5))
        ctk.CTkLabel(
            title_group,
            text=title,
            font=("Segoe UI Semibold", 13, "bold"),
            text_color=UI_TEXT,
        ).pack(anchor="w")
        self.count_label = ctk.CTkLabel(
            self.header,
            text="0",
            font=("Segoe UI", 12, "bold"),
            text_color=UI_MUTED,
            fg_color=UI_PANEL_RAISED,
            corner_radius=7,
            padx=8,
        )
        self.count_label.pack(side="right")
        # Scroll area
        self.scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll.pack(fill="both", expand=True, padx=6, pady=(4, 6))

    def add_card(self, card_class, data, app_ref=None):
        card = card_class(self.scroll, data=data, app_ref=app_ref)
        card.pack(fill="x", padx=4, pady=6)
        return card

    def set_items(self, card_class, items: list[dict], app_ref=None):
        self.clear()
        self._items = list(items)
        self._card_class = card_class
        self._app_ref = app_ref
        self.set_count(len(self._items))
        if not self._items:
            self._show_empty_state()
            return
        self.render_next_page()

    def render_next_page(self):
        if not self._card_class:
            return
        self._remove_load_more_button()
        start = self._rendered_count
        end = min(start + self.page_size, len(self._items))
        for row in self._items[start:end]:
            self.add_card(self._card_class, row, app_ref=self._app_ref)
        self._rendered_count = end
        if self._rendered_count < len(self._items):
            remaining = len(self._items) - self._rendered_count
            self._load_more_btn = ctk.CTkButton(
                self.scroll,
                text=f"Load {min(self.page_size, remaining)} more",
                height=32,
                corner_radius=7,
                fg_color=UI_PANEL_RAISED,
                hover_color=UI_INPUT,
                text_color=UI_MUTED,
                font=("Segoe UI", 10, "bold"),
                command=self.render_next_page,
            )
            self._load_more_btn.pack(fill="x", padx=4, pady=(4, 8))

    def _remove_load_more_button(self):
        if self._load_more_btn is not None:
            try:
                self._load_more_btn.destroy()
            except Exception:
                pass
            self._load_more_btn = None

    def _show_empty_state(self):
        self._empty_label = ctk.CTkLabel(
            self.scroll,
            text="No jobs here",
            font=("Segoe UI", 11),
            text_color=UI_FAINT,
            fg_color="transparent",
        )
        self._empty_label.pack(fill="x", padx=8, pady=22)

    def set_count(self, count):
        self.count_label.configure(text=str(count))

    def clear(self):
        for w in self.scroll.winfo_children():
            w.destroy()
        self._items = []
        self._rendered_count = 0
        self._load_more_btn = None
        self._empty_label = None
        self.set_count(0)


class AnalyticsModal(ctk.CTkToplevel):
    """Full-detail analytics popup for the active board."""

    def __init__(self, parent, analytics, **kwargs):
        super().__init__(parent, **kwargs)
        self.title("Analytics")
        self.geometry("520x600")
        self.resizable(True, True)
        self.configure(fg_color=UI_BG)
        self.transient(parent)
        self.grab_set()

        self.update_idletasks()
        try:
            x = parent.winfo_rootx() + (parent.winfo_width() - 520) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - 600) // 2
            self.geometry(f"+{x}+{y}")
        except Exception:
            pass

        self._build(analytics)

    def _build(self, a):
        # Header
        hdr = ctk.CTkFrame(self, fg_color=UI_SURFACE, corner_radius=0)
        hdr.pack(fill="x")
        ctk.CTkLabel(
            hdr,
            text="📊  Analytics",
            font=("Segoe UI Black", 16, "bold"),
            text_color=UI_TEXT,
        ).pack(side="left", padx=18, pady=14)
        ctk.CTkButton(
            hdr,
            text="×",
            width=32,
            height=32,
            corner_radius=6,
            fg_color="transparent",
            hover_color=UI_PANEL_RAISED,
            text_color=UI_MUTED,
            font=("Segoe UI", 16, "bold"),
            cursor="hand2",
            command=self.destroy,
        ).pack(side="right", padx=12, pady=10)

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=14)

        # — Overview —
        self._section(body, "OVERVIEW")
        ov = ctk.CTkFrame(body, fg_color="transparent")
        ov.pack(fill="x", pady=(4, 14))
        for label, value, color in [
            ("Total", str(a.total), UI_TEXT),
            ("Applied", str(a.applied), "#3B82F6"),
            ("Interviews", str(a.interviewing), UI_WARNING),
            ("Offers", str(a.offers), UI_SUCCESS),
        ]:
            tile = ctk.CTkFrame(
                ov,
                fg_color=UI_SURFACE,
                corner_radius=8,
                border_width=1,
                border_color=UI_BORDER_SOFT,
            )
            tile.pack(side="left", fill="x", expand=True, padx=(0, 8))
            ctk.CTkLabel(
                tile, text=value, font=("Segoe UI Black", 26, "bold"), text_color=color
            ).pack(pady=(12, 2))
            ctk.CTkLabel(
                tile, text=label, font=("Segoe UI", 9), text_color=UI_FAINT
            ).pack(pady=(0, 10))

        # — Response rate —
        self._section(body, "RESPONSE RATE")
        rate_box = ctk.CTkFrame(
            body,
            fg_color=UI_SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        rate_box.pack(fill="x", pady=(4, 14))
        ri = ctk.CTkFrame(rate_box, fg_color="transparent")
        ri.pack(fill="x", padx=14, pady=(12, 6))
        if a.response_rate is not None:
            rate_color = (
                UI_SUCCESS
                if a.response_rate >= 30
                else (UI_WARNING if a.response_rate >= 15 else UI_MUTED)
            )
            ctk.CTkLabel(
                ri,
                text=f"{a.response_rate:.1f}%",
                font=("Segoe UI Black", 22, "bold"),
                text_color=rate_color,
            ).pack(side="left")
            ctk.CTkLabel(
                ri,
                text="  interviews + offers / applied",
                font=("Segoe UI", 10),
                text_color=UI_FAINT,
            ).pack(side="left")
            bar = ctk.CTkProgressBar(
                rate_box, progress_color=rate_color, height=6, corner_radius=3
            )
            bar.pack(fill="x", padx=14, pady=(0, 12))
            bar.set(min(a.response_rate / 100, 1.0))
        else:
            ctk.CTkLabel(
                ri, text="–  No data yet", font=("Segoe UI", 11), text_color=UI_FAINT
            ).pack(side="left")
            ctk.CTkFrame(rate_box, height=6, fg_color="transparent").pack()

        # — Not Selected / This Week —
        tiles_row = ctk.CTkFrame(body, fg_color="transparent")
        tiles_row.pack(fill="x", pady=(0, 14))
        tiles_row.grid_columnconfigure(0, weight=1)
        tiles_row.grid_columnconfigure(1, weight=1)
        for col, (lbl, val, color) in enumerate(
            [
                ("NOT SELECTED", str(a.not_selected), UI_DANGER),
                ("APPLIED THIS WEEK", str(a.this_week), "#3B82F6"),
            ]
        ):
            f = ctk.CTkFrame(
                tiles_row,
                fg_color=UI_SURFACE,
                corner_radius=8,
                border_width=1,
                border_color=UI_BORDER_SOFT,
            )
            f.grid(row=0, column=col, sticky="ew", padx=(0, 8) if col == 0 else 0)
            ctk.CTkLabel(f, text=lbl, font=("Segoe UI", 9), text_color=UI_FAINT).pack(
                anchor="w", padx=12, pady=(10, 2)
            )
            ctk.CTkLabel(
                f, text=val, font=("Segoe UI Semibold", 18, "bold"), text_color=color
            ).pack(anchor="w", padx=12, pady=(0, 10))

        # — Salary Range —
        self._section(body, "SALARY RANGE")
        sal_box = ctk.CTkFrame(
            body,
            fg_color=UI_SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        sal_box.pack(fill="x", pady=(4, 14))
        if a.salary_min is not None and a.salary_max is not None:
            sal_text = (
                f"${a.salary_min:,.0f}"
                if a.salary_min == a.salary_max
                else f"${a.salary_min:,.0f}  —  ${a.salary_max:,.0f}"
            )
            sal_color = UI_TEXT
        else:
            sal_text = "No salary data available"
            sal_color = UI_FAINT
        ctk.CTkLabel(
            sal_box,
            text=sal_text,
            font=("Segoe UI Semibold", 14, "bold"),
            text_color=sal_color,
        ).pack(anchor="w", padx=14, pady=12)

        # — Top Companies —
        if a.top_companies:
            self._section(body, "TOP COMPANIES")
            for i, (company, count) in enumerate(a.top_companies):
                row_bg = UI_SURFACE if i % 2 == 0 else UI_SURFACE_ALT
                r = ctk.CTkFrame(
                    body, fg_color=row_bg, corner_radius=6 if i == 0 else 0
                )
                r.pack(fill="x", pady=(4 if i == 0 else 1, 0))
                ctk.CTkLabel(
                    r,
                    text=f"#{i + 1}",
                    font=("Consolas", 10, "bold"),
                    text_color=UI_FAINT,
                    width=28,
                ).pack(side="left", padx=(12, 0), pady=8)
                ctk.CTkLabel(
                    r, text=company, font=("Segoe UI", 11), text_color=UI_TEXT
                ).pack(side="left", padx=8, pady=8)
                ctk.CTkLabel(
                    r, text=f"{count} jobs", font=("Segoe UI", 10), text_color=UI_MUTED
                ).pack(side="right", padx=12, pady=8)

        ctk.CTkFrame(body, height=8, fg_color="transparent").pack()

        ctk.CTkButton(
            self,
            text="Close",
            height=36,
            corner_radius=8,
            fg_color=UI_PANEL_RAISED,
            hover_color=UI_INPUT,
            text_color=UI_TEXT,
            font=("Segoe UI", 11, "bold"),
            cursor="hand2",
            command=self.destroy,
        ).pack(fill="x", padx=18, pady=(0, 18))

    def _section(self, parent, text: str):
        ctk.CTkLabel(
            parent, text=text, font=("Consolas", 9, "bold"), text_color=UI_FAINT
        ).pack(anchor="w")


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.config = load_config()
        self.app_cfg = self.config["app"]
        self.headers = self.config["headers"]
        self.req_headers_canonical = [h.lower().strip() for h in self.headers]

        self.title(self.app_cfg.get("title", "Job Link to Excel - Kanban Edition"))
        self.geometry("1400x900")
        self.minsize(1050, 720)

        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")

        self.excel_path_var = ctk.StringVar(value=self._get_last_excel())
        self.url_var = ctk.StringVar()
        self.theme_var = ctk.StringVar(value="Dark")
        self.cv_text = ""
        self._cv_tokens: set[str] = set()
        self._all_cards_data: list[dict] = []
        self._active_cards_data: list[dict] = []
        self._last_filtered_data: list[dict] = []
        self._last_rendered_query = None
        self._last_filter_result: tuple[str, list[dict]] | None = None
        self._analytics_cache_key = None
        self._refresh_generation = 0
        self._is_loading_dashboard = False
        self._not_selected_modal: NotSelectedJobsModal | None = None
        self._search_state = SearchState()
        self._active_quick_filter: str = "all"
        self._chip_buttons: dict[str, ctk.CTkButton] = {}
        self._insights_dismissed: bool = False
        self._duplicate_urls: set[str] = set()

        self._history = load_history(self.app_cfg.get("history_size", 20))
        self._build_ui()
        self._refresh_dashboard()

        try:
            self.state("zoomed")
        except Exception:
            pass

    def _get_last_excel(self) -> str:
        cache_file = Path.home() / ".job_extractor_last.txt"
        if cache_file.exists():
            return cache_file.read_text(encoding="utf-8").strip()
        return str(
            Path.cwd() / self.app_cfg.get("default_excel", "job_applications.xlsx")
        )

    def _save_last_excel(self, path: str):
        try:
            (Path.home() / ".job_extractor_last.txt").write_text(
                str(path), encoding="utf-8"
            )
        except Exception:
            pass

    def calculate_match_percentage(self, job_requirements: str) -> int:
        if not self._cv_tokens or not job_requirements:
            return 0
        req_tokens = tokenize(job_requirements)
        if not req_tokens:
            return 0
        req_counts = Counter(req_tokens)
        total_req_weight = sum(req_counts.values())
        if total_req_weight == 0:
            return 0
        match_weight = sum(
            count for word, count in req_counts.items() if word in self._cv_tokens
        )
        score = (match_weight / total_req_weight) * 100
        if len(req_tokens) < 10:
            score *= 0.8
        return int(min(100, score * 1.3))

    def _perf_log(self, label: str, start: float, **fields):
        elapsed_ms = (time.perf_counter() - start) * 1000
        detail = " ".join(f"{key}={value}" for key, value in fields.items())
        logger.info("PERF %s elapsed_ms=%.1f %s", label, elapsed_ms, detail)

    def _build_ui(self):
        self.grid_rowconfigure(0, weight=0)  # header
        self.grid_rowconfigure(1, weight=0)  # insights banner (collapses when hidden)
        self.grid_rowconfigure(2, weight=1)  # kanban
        self.grid_columnconfigure(0, weight=1)

        # ---------------- HEADER (replaces sidebar) ---------------- #
        header = ctk.CTkFrame(
            self,
            corner_radius=0,
            fg_color=UI_BG,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=0)  # left zone fixed
        header.grid_columnconfigure(1, weight=1)  # center zone expand
        header.grid_columnconfigure(2, weight=0)  # right zone fixed

        # ---- LEFT ZONE: Logo + DB + Secondary buttons ---- #
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nw", padx=(18, 10), pady=10)

        logo_row = ctk.CTkFrame(left, fg_color="transparent")
        logo_row.pack(fill="x")
        ctk.CTkLabel(
            logo_row,
            text="Job Search Board",
            font=("Segoe UI Semibold", 20, "bold"),
            text_color=UI_TEXT,
        ).pack(side="left")
        ctk.CTkLabel(
            logo_row,
            text="Workspace",
            font=("Segoe UI", 10, "bold"),
            text_color=UI_ACCENT,
        ).pack(side="left", padx=(10, 0))

        ctk.CTkLabel(
            left,
            text="Current Excel",
            font=("Segoe UI", 11, "bold"),
            text_color=UI_MUTED,
        ).pack(anchor="w", pady=(8, 2))
        ex_frame = ctk.CTkFrame(left, fg_color="transparent")
        ex_frame.pack(fill="x")
        ctk.CTkEntry(
            ex_frame,
            textvariable=self.excel_path_var,
            font=("Segoe UI", 10),
            width=260,
            fg_color=UI_INPUT,
            border_color=UI_BORDER,
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            ex_frame,
            text="📁",
            width=32,
            font=("Segoe UI", 12),
            fg_color="#1F1F1F",
            hover_color="#2A2A2A",
            command=self._pick_excel,
        ).pack(side="right")

        sec_row = ctk.CTkFrame(left, fg_color="transparent")
        sec_row.pack(fill="x", pady=(6, 0))
        sec_args = {
            "font": ("Segoe UI", 10, "bold"),
            "height": 28,
            "corner_radius": 6,
            "cursor": "hand2",
            "fg_color": UI_PANEL_RAISED,
            "text_color": UI_MUTED,
            "hover_color": UI_INPUT,
        }
        ctk.CTkButton(
            sec_row, text="Open", command=self._open_excel, width=62, **sec_args
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            sec_row,
            text="Archived",
            command=self._open_archived_modal,
            width=82,
            **sec_args,
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            sec_row,
            text="Not Selected",
            command=self._open_not_selected_modal,
            width=100,
            **sec_args,
        ).pack(side="left", padx=(0, 5))
        ctk.CTkButton(
            sec_row, text="Stats", command=self._open_stats_modal, width=58, **sec_args
        ).pack(side="left", padx=(0, 5))
        self._more_btn = ctk.CTkButton(
            sec_row, text="···", command=self._show_more_menu, width=42, **sec_args
        )
        self._more_btn.pack(side="left")

        # ---- CENTER ZONE: Buttons + Search + Progress ---- #
        center = ctk.CTkFrame(header, fg_color="transparent")
        center.grid(row=0, column=1, sticky="new", padx=10, pady=10)

        self.url_text_content = ""  # stores URLs from LinksModal

        # Buttons row
        btn_row = ctk.CTkFrame(center, fg_color="transparent")
        btn_row.pack(fill="x")
        btn_args = {
            "font": ("Segoe UI Semibold", 12, "bold"),
            "height": 36,
            "corner_radius": 8,
            "cursor": "hand2",
        }
        ctk.CTkButton(
            btn_row,
            text="🔗 LINKS",
            fg_color="#6C5CE7",
            text_color="#FFFFFF",
            hover_color="#5A4BD1",
            command=self._open_links_modal,
            width=100,
            **btn_args,
        ).pack(side="left", padx=(0, 4))
        self._lbl_links_count = ctk.CTkLabel(
            btn_row, text="No links", font=("Consolas", 10, "bold"), text_color=UI_MUTED
        )
        self._lbl_links_count.pack(side="left", padx=(0, 12))
        self.btn_extract = ctk.CTkButton(
            btn_row,
            text="Extract & Save",
            fg_color=UI_ACCENT,
            text_color="#061014",
            hover_color=UI_ACCENT_HOVER,
            command=self._extract_and_save_direct,
            width=146,
            **btn_args,
        )
        self.btn_extract.pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            btn_row,
            text="Preview",
            fg_color=UI_PANEL_RAISED,
            text_color=UI_MUTED,
            hover_color=UI_INPUT,
            command=self._extract_and_preview,
            width=82,
            height=36,
            corner_radius=8,
            font=("Segoe UI", 11, "bold"),
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        self.lbl_cv_status = ctk.CTkLabel(
            btn_row, text="❌ CV", font=("Segoe UI", 11, "bold"), text_color="#E74C3C"
        )
        self.lbl_cv_status.pack(side="left", padx=(4, 0))

        # Search + Progress row
        bottom_row = ctk.CTkFrame(center, fg_color="transparent")
        bottom_row.pack(fill="x", pady=(6, 0))
        self.search_var = ctk.StringVar()
        self.search_entry = ctk.CTkEntry(
            bottom_row,
            textvariable=self.search_var,
            font=("Segoe UI", 11),
            placeholder_text="Search jobs, companies, locations...",
            height=34,
            fg_color=UI_INPUT,
            border_color=UI_BORDER,
        )
        self.search_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.search_entry.bind("<Return>", self._apply_search_filter)
        ctk.CTkButton(
            bottom_row,
            text="✕",
            width=30,
            height=30,
            font=("Segoe UI", 10, "bold"),
            fg_color=UI_PANEL_RAISED,
            hover_color="#7F1D1D",
            text_color=UI_MUTED,
            corner_radius=6,
            cursor="hand2",
            command=self._clear_search,
        ).pack(side="left", padx=(0, 8))
        self.search_status_label = ctk.CTkLabel(
            bottom_row,
            text="Showing all jobs",
            font=("Segoe UI", 10),
            text_color=UI_FAINT,
        )
        self.search_status_label.pack(side="left", padx=(0, 8))
        self.progress_frame = ctk.CTkFrame(bottom_row, fg_color="transparent")
        self.progress_label = ctk.CTkLabel(
            self.progress_frame,
            text="Ready.",
            font=("Segoe UI", 10),
            text_color=UI_MUTED,
        )
        self.progress_label.pack(side="left", padx=(0, 6))
        self.progress_bar = ctk.CTkProgressBar(
            self.progress_frame, progress_color=UI_ACCENT, width=120, height=10
        )
        self.progress_bar.pack(side="left")
        self.progress_bar.set(0)

        # Quick filter chips
        filter_row = ctk.CTkFrame(center, fg_color="transparent")
        filter_row.pack(fill="x", pady=(5, 0))
        _chip_defs = [
            ("all", "All"),
            ("no_salary", "No Salary"),
            ("no_location", "No Location"),
            ("applied_7d", "Applied 7d+"),
            ("needs_review", "⚠ Needs Review"),
        ]
        for key, label in _chip_defs:
            is_active = key == "all"
            btn = ctk.CTkButton(
                filter_row,
                text=label,
                height=22,
                corner_radius=11,
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
                fg_color=UI_ACCENT if is_active else UI_PANEL_RAISED,
                text_color="#061014" if is_active else UI_MUTED,
                hover_color=UI_ACCENT_HOVER if is_active else UI_INPUT,
                command=lambda k=key: self._set_quick_filter(k),
            )
            btn.pack(side="left", padx=(0, 6))
            self._chip_buttons[key] = btn

        # ---- RIGHT ZONE: Analytics (hidden in Phase 1 — labels kept in memory) ---- #
        right = ctk.CTkFrame(
            header,
            fg_color=UI_PANEL,
            corner_radius=8,
            border_width=1,
            border_color=UI_BORDER_SOFT,
        )
        # right.grid(row=0, column=2, sticky="new", padx=(8, 16), pady=6)

        ctk.CTkLabel(
            right,
            text="📊 ANALYTICS",
            font=("Segoe UI Black", 11),
            text_color="#FFFFFF",
        ).pack(anchor="w", padx=10, pady=(8, 4))

        stats_grid = ctk.CTkFrame(right, fg_color="transparent")
        stats_grid.pack(fill="x", padx=10, pady=(0, 8))
        stats_grid.grid_columnconfigure(0, weight=1)
        stats_grid.grid_columnconfigure(1, weight=1)

        lbl_s = {"font": ("Segoe UI", 10), "anchor": "w"}
        self.lbl_total = ctk.CTkLabel(
            stats_grid, text="Total: 0", text_color=UI_MUTED, **lbl_s
        )
        self.lbl_total.grid(row=0, column=0, sticky="w", pady=1)
        self.lbl_response_rate = ctk.CTkLabel(
            stats_grid, text="Rate: –", text_color="#A0A0A0", **lbl_s
        )
        self.lbl_response_rate.grid(row=0, column=1, sticky="w", padx=(8, 0), pady=1)

        self.lbl_interviews = ctk.CTkLabel(
            stats_grid, text="Interviews: 0", text_color=UI_WARNING, **lbl_s
        )
        self.lbl_interviews.grid(row=1, column=0, sticky="w", pady=1)
        self.lbl_salary_range = ctk.CTkLabel(
            stats_grid, text="Salary: –", text_color="#A0A0A0", **lbl_s
        )
        self.lbl_salary_range.grid(row=1, column=1, sticky="w", padx=(8, 0), pady=1)

        self.lbl_not_selected = ctk.CTkLabel(
            stats_grid, text="Not selected: 0", text_color=UI_DANGER, **lbl_s
        )
        self.lbl_not_selected.grid(row=2, column=0, sticky="w", pady=1)
        self.lbl_top_companies = ctk.CTkLabel(
            stats_grid,
            text="Top: –",
            text_color="#A0A0A0",
            wraplength=140,
            justify="left",
            **lbl_s,
        )
        self.lbl_top_companies.grid(row=2, column=1, sticky="w", padx=(8, 0), pady=1)

        self.lbl_offers = ctk.CTkLabel(
            stats_grid, text="Offers: 0", text_color=UI_SUCCESS, **lbl_s
        )
        self.lbl_offers.grid(row=3, column=0, sticky="w", pady=1)
        self.lbl_this_week = ctk.CTkLabel(
            stats_grid, text="Week: –", text_color="#A0A0A0", **lbl_s
        )
        self.lbl_this_week.grid(row=3, column=1, sticky="w", padx=(8, 0), pady=1)

        # ---------------- INSIGHTS BANNER (row 1, hidden by default) ---------------- #
        self._insights_banner = ctk.CTkFrame(
            self,
            fg_color="#0E0A04",
            corner_radius=0,
            border_width=1,
            border_color="#3A2206",
        )
        self._insights_banner.grid(row=1, column=0, sticky="ew")
        self._insights_banner.grid_remove()

        self._insights_content = ctk.CTkFrame(
            self._insights_banner, fg_color="transparent"
        )
        self._insights_content.pack(
            side="left", fill="both", expand=True, padx=(12, 4), pady=6
        )

        ctk.CTkButton(
            self._insights_banner,
            text="×",
            width=28,
            height=28,
            fg_color="transparent",
            hover_color="#2A1608",
            text_color=UI_FAINT,
            font=("Segoe UI", 15, "bold"),
            cursor="hand2",
            command=self._dismiss_insights_banner,
        ).pack(side="right", padx=(0, 10), pady=5)

        # ---------------- MAIN KANBAN AREA ---------------- #
        kanban_container = ctk.CTkFrame(self, fg_color="transparent")
        kanban_container.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        kanban_container.grid_rowconfigure(0, weight=1)
        kanban_container.grid_columnconfigure((0, 1, 2, 3, 4), weight=1, uniform="col")

        page_size = int(self.app_cfg.get("board_page_size", 30))
        self.cols = {
            "To Apply": KanbanColumn(
                kanban_container, "To Apply", "#888888", page_size=page_size
            ),
            "Applied": KanbanColumn(
                kanban_container, "Applied", "#3498DB", page_size=page_size
            ),
            "Viewed": KanbanColumn(
                kanban_container, "Viewed", "#8B5CF6", page_size=page_size
            ),
            "Interviewing": KanbanColumn(
                kanban_container, "Interviewing", "#F39C12", page_size=page_size
            ),
            "Offer": KanbanColumn(
                kanban_container, "Offer", "#2ECC71", page_size=page_size
            ),
        }

        self.cols["To Apply"].grid(row=0, column=0, sticky="nsew", padx=4)
        self.cols["Applied"].grid(row=0, column=1, sticky="nsew", padx=4)
        self.cols["Viewed"].grid(row=0, column=2, sticky="nsew", padx=4)
        self.cols["Interviewing"].grid(row=0, column=3, sticky="nsew", padx=4)
        self.cols["Offer"].grid(row=0, column=4, sticky="nsew", padx=4)

    def _on_theme_change(self, value: str):
        ctk.set_appearance_mode(value)

    def _update_history_menu(self):
        if hasattr(self, "hist_menu"):
            opts = ["(ninguno)"] + self._history
            self.hist_menu.configure(values=opts)

    def _on_history_select(self, value: str):
        if value and value != "(ninguno)":
            self.url_text_content = value
            n_links = len(extract_urls_from_text(value))
            self._lbl_links_count.configure(
                text=f"{n_links} link{'s' if n_links != 1 else ''}"
                if n_links > 0
                else "No links",
                text_color="#2ECC71" if n_links > 0 else "#A0A0A0",
            )

    def _show_guide(self):
        HowToUseDialog(self)

    def _show_more_menu(self):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="New Excel", command=self._create_new_excel)
        menu.add_separator()
        menu.add_command(label="Export CSV", command=self._export_csv)
        menu.add_separator()
        menu.add_command(label="Upload CV", command=self._load_cv)
        menu.add_separator()
        menu.add_command(label="⬆ Migrate Old Excel", command=self._migrate_excel)
        menu.add_separator()
        menu.add_command(label="📖 Guide", command=self._show_guide)
        btn = self._more_btn
        x = btn.winfo_rootx()
        y = btn.winfo_rooty() + btn.winfo_height()
        try:
            menu.post(x, y)
        finally:
            menu.grab_release()

    def _migrate_excel(self):
        old_path = filedialog.askopenfilename(
            title="Select old Excel to migrate",
            filetypes=[("Excel files", "*.xlsx")],
            initialdir=Path.cwd(),
        )
        if not old_path:
            return

        if is_already_new_format(old_path, self.headers):
            messagebox.showinfo(
                "Migrate",
                "This file already has the current structure.\nNo migration needed.",
            )
            return

        old_p = Path(old_path)
        default_output = str(old_p.parent / f"{old_p.stem}_migrated.xlsx")
        output_path = filedialog.asksaveasfilename(
            title="Save migrated Excel as",
            defaultextension=".xlsx",
            filetypes=[("Excel files", "*.xlsx")],
            initialfile=f"{old_p.stem}_migrated.xlsx",
            initialdir=str(old_p.parent),
        )
        if not output_path:
            return

        if Path(output_path).resolve() == Path(old_path).resolve():
            messagebox.showwarning(
                "Migrate",
                "The output file cannot be the same as the source file.\n"
                "Please choose a different name or location.",
            )
            return

        if Path(output_path).exists():
            if not messagebox.askyesno(
                "Overwrite?",
                f"'{Path(output_path).name}' already exists.\nOverwrite it?",
            ):
                return

        self._show_progress(True, 0, 1, "Migrating Excel...")

        def migration_task():
            start = time.perf_counter()
            try:
                result = migrate_old_excel_to_new_format(
                    old_path, output_path, self.headers
                )
                elapsed = time.perf_counter() - start
                self.after(0, self._on_migrate_done, output_path, result, None, elapsed)
            except Exception as exc:
                elapsed = time.perf_counter() - start
                logger.exception("Error migrating Excel")
                self.after(0, self._on_migrate_done, output_path, None, exc, elapsed)

        threading.Thread(target=migration_task, daemon=True).start()

    def _on_migrate_done(
        self,
        output_path: str,
        result: dict | None,
        error: Exception | None,
        elapsed: float,
    ):
        self._show_progress(False)
        logger.info(
            "PERF excel_migrate elapsed_ms=%.1f path=%s", elapsed * 1000, output_path
        )

        if error:
            if isinstance(
                error, (FileNotFoundError, PermissionError, ValueError, RuntimeError)
            ):
                msg = str(error)
            else:
                msg = "An unexpected error occurred during migration.\nCheck the log for details."
            messagebox.showerror("Migration Error", msg)
            return

        rows = result["rows_migrated"]
        added = result["columns_added"]
        warnings = result["warnings"]

        summary = f"Migration complete!\n\nRows migrated: {rows}"
        if added:
            summary += f"\nNew columns added: {len(added)}\n  • " + "\n  • ".join(added)
        if warnings:
            summary += "\n\nWarnings:\n  • " + "\n  • ".join(warnings)
        summary += f"\n\nSaved to:\n{output_path}"

        messagebox.showinfo("Migration Done", summary)

        if messagebox.askyesno(
            "Open migrated file?",
            "Do you want to load the migrated file in the application?",
        ):
            self.excel_path_var.set(output_path)
            self._save_last_excel(output_path)
            self._refresh_dashboard()

    def _dismiss_insights_banner(self):
        self._insights_dismissed = True
        self._insights_banner.grid_remove()

    def _update_insights_banner(self, active_jobs: list[dict]) -> None:
        if self._insights_dismissed:
            return

        insights = detect_actionable_insights(active_jobs)
        for widget in self._insights_content.winfo_children():
            widget.destroy()

        if not insights:
            self._insights_banner.grid_remove()
            return

        for insight in insights:

            def make_handler(key: str):
                def _handler():
                    self._set_quick_filter(key)

                return _handler

            ctk.CTkButton(
                self._insights_content,
                text=f"  {insight.description}  →",
                height=26,
                corner_radius=5,
                fg_color="#1C1208",
                hover_color="#2A1C0E",
                border_width=1,
                border_color="#3A2206",
                text_color=UI_WARNING,
                font=("Segoe UI", 10, "bold"),
                cursor="hand2",
                command=make_handler(insight.filter_key),
                anchor="w",
            ).pack(side="left", padx=(0, 8))

        self._insights_banner.grid()

    def _pick_excel(self):
        path = filedialog.askopenfilename(
            title="Select Excel",
            filetypes=[("Excel files", "*.xlsx")],
            initialdir=Path.cwd(),
        )
        if path:
            self.excel_path_var.set(path)
            self._save_last_excel(path)
            self._refresh_dashboard()

    def _create_new_excel(self):
        path = filedialog.asksaveasfilename(
            title="Create New Excel",
            defaultextension=".xlsx",
            filetypes=[("Excel files", "*.xlsx")],
            initialfile=self.app_cfg.get("default_excel", "job_applications.xlsx"),
            initialdir=Path.cwd(),
        )
        if not path:
            return

        self._show_progress(True, 0, 1, "Creating Excel...")

        def create_task():
            start = time.perf_counter()
            try:
                ensure_excel(path, self.headers)
                elapsed = time.perf_counter() - start
                self.after(0, self._on_create_excel_done, path, None, elapsed)
            except Exception as e:
                elapsed = time.perf_counter() - start
                logger.exception("Error creating Excel")
                self.after(0, self._on_create_excel_done, path, e, elapsed)

        threading.Thread(target=create_task, daemon=True).start()

    def _on_create_excel_done(self, path: str, error: Exception | None, elapsed: float):
        self._show_progress(False)
        logger.info("PERF excel_create elapsed_ms=%.1f path=%s", elapsed * 1000, path)
        if error:
            messagebox.showerror("Error", str(error))
            return
        self.excel_path_var.set(path)
        self._save_last_excel(path)
        self._refresh_dashboard()
        messagebox.showinfo("Done", f"Excel created:\n{path}")

    def _export_csv(self):
        excel_path = self.excel_path_var.get().strip()
        if not excel_path or not Path(excel_path).exists():
            messagebox.showwarning("Excel", "Select an existing Excel file.")
            return
        path = filedialog.asksaveasfilename(
            title="Export CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialdir=Path(excel_path).parent,
        )
        if not path:
            return

        self._show_progress(True, 0, 1, "Exporting CSV...")

        def export_task():
            start = time.perf_counter()
            try:
                export_to_csv(excel_path, path)
                elapsed = time.perf_counter() - start
                self.after(0, self._on_export_csv_done, path, None, elapsed)
            except Exception as e:
                elapsed = time.perf_counter() - start
                logger.exception("Error exporting CSV")
                self.after(0, self._on_export_csv_done, path, e, elapsed)

        threading.Thread(target=export_task, daemon=True).start()

    def _on_export_csv_done(self, path: str, error: Exception | None, elapsed: float):
        self._show_progress(False)
        logger.info("PERF csv_export elapsed_ms=%.1f path=%s", elapsed * 1000, path)
        if error:
            messagebox.showerror("Error", str(error))
        else:
            messagebox.showinfo("Done", f"Exported to:\n{path}")

    def _open_excel(self):
        excel_path = self.excel_path_var.get().strip()
        if not excel_path or not Path(excel_path).exists():
            messagebox.showwarning(
                "Excel", "The Excel file does not exist. Select or create one first."
            )
            return
        try:
            ensure_excel(excel_path, self.headers)
            open_excel_file(excel_path)
        except FileNotFoundError:
            messagebox.showwarning(
                "Excel", "The Excel file does not exist. Select or create one first."
            )
        except PermissionError as e:
            messagebox.showwarning("Excel", str(e))
        except Exception as e:
            messagebox.showerror("Error", f"Could not open Excel:\n{e}")
            logger.exception("Error opening Excel")

    def _open_archived_modal(self):
        excel_path = self.excel_path_var.get().strip()
        if excel_path and Path(excel_path).exists():
            self._refresh_dashboard()
        ArchivedJobsModal(self, self)

    def _open_not_selected_modal(self):
        if self._not_selected_modal and self._not_selected_modal.winfo_exists():
            self._not_selected_modal.lift()
            self._not_selected_modal._render()
            return
        self._not_selected_modal = NotSelectedJobsModal(self, self)

    def _load_not_selected_jobs(self) -> list[dict]:
        excel_path = self.excel_path_var.get().strip()
        if not excel_path or not Path(excel_path).exists():
            return []
        try:
            ensure_excel(excel_path, self.headers)
            rows = read_excel_data(excel_path, self.headers, limit=0)
        except Exception as e:
            logger.exception("Error loading not-selected jobs")
            messagebox.showerror(
                "Not Selected", f"Could not load not-selected jobs:\n{e}", parent=self
            )
            return []
        return get_not_selected_jobs(rows)

    def _load_archived_jobs(self) -> list[dict]:
        excel_path = self.excel_path_var.get().strip()
        if not excel_path or not Path(excel_path).exists():
            return []
        try:
            ensure_excel(excel_path, self.headers)
            rows = read_excel_data(excel_path, self.headers, limit=0)
        except Exception as e:
            logger.exception("Error loading archived jobs")
            messagebox.showerror(
                "Archived", f"Could not load archived jobs:\n{e}", parent=self
            )
            return []
        return get_archived_jobs(rows)

    def _archive_job(self, row: dict):
        job_url = row.get("job post", "") or row.get("url", "")
        if not job_url:
            messagebox.showwarning("Archive", "No job URL found to identify this post.")
            return

        excel_path = self.excel_path_var.get().strip()

        def task():
            try:
                success = archive_job(excel_path, self.headers, job_url)
                self.after(0, self._on_archive_done, success)
            except Exception:
                logger.exception("Error archiving job")
                self.after(
                    0, lambda: messagebox.showerror("Archive", str(e), parent=self)
                )

        threading.Thread(target=task, daemon=True).start()

    def _on_archive_done(self, success: bool):
        self._refresh_dashboard()
        if not success:
            messagebox.showwarning(
                "Archive",
                "The post could not be archived. Close Excel if it is open and try again.",
                parent=self,
            )

    def _restore_job(self, row: dict, refresh_archived=None):
        job_url = row.get("job post", "") or row.get("url", "")
        excel_path = self.excel_path_var.get().strip()

        def task():
            try:
                success = restore_job(excel_path, self.headers, job_url)
                self.after(0, self._on_restore_done, success, refresh_archived)
            except Exception as e:
                logger.exception("Error restoring job")
                msg = str(e)
                self.after(
                    0, lambda: messagebox.showerror("Archived", msg, parent=self)
                )

        threading.Thread(target=task, daemon=True).start()

    def _on_restore_done(self, success: bool, refresh_archived=None):
        self._refresh_dashboard()
        if refresh_archived and refresh_archived.winfo_exists():
            refresh_archived._render()
        if not success:
            messagebox.showwarning(
                "Archived",
                "The post could not be restored. Close Excel if it is open and try again.",
                parent=self,
            )

    def _mark_not_selected(self, row: dict):
        job_url = row.get("job post", "") or row.get("url", "")
        if not job_url:
            messagebox.showwarning(
                "Not Selected", "No job URL found to identify this post.", parent=self
            )
            return
        self._set_not_selected(row, selected=True)

    def _set_not_selected(self, row: dict, selected: bool, refresh_archived=None):
        job_url = row.get("job post", "") or row.get("url", "")
        excel_path = self.excel_path_var.get().strip()

        def task():
            try:
                success = set_job_not_selected(
                    excel_path, self.headers, job_url, selected
                )
                self.after(0, self._on_not_selected_done, success, refresh_archived)
            except Exception as e:
                logger.exception("Error updating Not Selected")
                msg = str(e)
                self.after(
                    0, lambda: messagebox.showerror("Not Selected", msg, parent=self)
                )

        threading.Thread(target=task, daemon=True).start()

    def _on_not_selected_done(self, success: bool, refresh_archived=None):
        self._refresh_dashboard()
        if refresh_archived and refresh_archived.winfo_exists():
            refresh_archived._render()
        if self._not_selected_modal and self._not_selected_modal.winfo_exists():
            self._not_selected_modal._render()
        if not success:
            messagebox.showwarning(
                "Not Selected", "The Not Selected flag could not be saved.", parent=self
            )

    def _reset_dashboard_summary(self, message: str = "No jobs yet"):
        self.lbl_total.configure(text="Total: 0")
        self.lbl_interviews.configure(text="Interviews: 0")
        self.lbl_not_selected.configure(text="Not selected: 0")
        self.lbl_offers.configure(text="Offers: 0")
        self._update_analytics([])
        if hasattr(self, "search_status_label"):
            self.search_status_label.configure(text=message)

    def _refresh_dashboard(self):
        """Lee el Excel actual y repuebla la cuadrícula de tarjetas."""
        for col in self.cols.values():
            col.clear()

        excel_path = self.excel_path_var.get().strip()
        if not excel_path or not Path(excel_path).exists():
            self._all_cards_data = []
            self._last_rendered_query = None
            self._reset_dashboard_summary("Select an Excel file")
            return

        # Obtener últimas filas (max 100 para Kanban visualmente robusto)
        try:
            ensure_excel(excel_path, self.headers)
        except PermissionError as e:
            messagebox.showwarning("Excel", str(e), parent=self)

        recent_data = read_excel_data(
            excel_path, self.headers, limit=self.app_cfg.get("dashboard_limit", 250)
        )
        self._all_cards_data = recent_data
        self._last_rendered_query = None

        if not recent_data:
            self._reset_dashboard_summary("No jobs in this Excel file")
            return

        self._filter_dashboard()
        return

    def _refresh_dashboard(self):
        """Load Excel data in the background, then render the current board snapshot."""
        excel_path = self.excel_path_var.get().strip()
        if not excel_path or not Path(excel_path).exists():
            self._all_cards_data = []
            self._active_cards_data = []
            self._last_filtered_data = []
            self._last_filter_result = None
            self._last_rendered_query = None
            for col in self.cols.values():
                col.clear()
            self._reset_dashboard_summary("Select an Excel file")
            return

        self._refresh_generation += 1
        generation = self._refresh_generation
        self._is_loading_dashboard = True
        self._show_progress(True, 0, 1, "Loading Excel...")

        def load_task():
            start = time.perf_counter()
            try:
                ensure_excel(excel_path, self.headers)
                rows = read_excel_data(
                    excel_path,
                    self.headers,
                    limit=self.app_cfg.get("dashboard_limit", 250),
                )
                elapsed = time.perf_counter() - start
                self.after(
                    0, self._on_dashboard_loaded, generation, rows, None, elapsed
                )
            except Exception as e:
                elapsed = time.perf_counter() - start
                logger.exception("Error loading dashboard data")
                self.after(0, self._on_dashboard_loaded, generation, [], e, elapsed)

        threading.Thread(target=load_task, daemon=True).start()

    def _on_dashboard_loaded(
        self, generation: int, rows: list[dict], error: Exception | None, elapsed: float
    ):
        if generation != self._refresh_generation:
            return
        self._is_loading_dashboard = False
        self._show_progress(False)
        logger.info(
            "PERF excel_load elapsed_ms=%.1f rows=%d", elapsed * 1000, len(rows)
        )

        if error:
            for col in self.cols.values():
                col.clear()
            self._all_cards_data = []
            self._active_cards_data = []
            self._last_filtered_data = []
            self._last_filter_result = None
            self._last_rendered_query = None
            messagebox.showerror(
                "Excel", f"Could not load Excel:\n{error}", parent=self
            )
            self._reset_dashboard_summary("Could not load Excel")
            return

        prepare_start = time.perf_counter()
        self._all_cards_data = prepare_board_rows(rows)
        self._active_cards_data = get_active_jobs(self._all_cards_data)
        self._last_filtered_data = []
        self._last_filter_result = None
        self._analytics_cache_key = None
        self._last_rendered_query = None
        self._perf_log(
            "prepare_board_rows",
            prepare_start,
            rows=len(rows),
            active=len(self._active_cards_data),
        )

        if not self._all_cards_data:
            for col in self.cols.values():
                col.clear()
            self._reset_dashboard_summary("No jobs in this Excel file")
            return

        self._duplicate_urls = detect_duplicate_groups(self._active_cards_data)
        self._insights_dismissed = False
        self._filter_dashboard()
        self._update_insights_banner(self._active_cards_data)

    def _load_cv(self):
        path = filedialog.askopenfilename(
            title="Select your CV",
            filetypes=[("PDF/Word", "*.pdf *.docx *.doc")],
            initialdir=Path.cwd(),
        )
        if not path:
            return

        try:
            p = Path(path)
            if p.suffix.lower() == ".pdf":
                self.cv_text = extract_text_from_pdf(path)
            elif p.suffix.lower() in [".docx", ".doc"]:
                self.cv_text = extract_text_from_docx(path)
            else:
                self.cv_text = ""

            if self.cv_text:
                self.lbl_cv_status.configure(text="✅ CV", text_color="#2ECC71")
                self._refresh_dashboard()  # Re-render cards to show Match%
            else:
                messagebox.showwarning("Warning", "Could not extract text from the CV.")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to read CV:\n{e}")
            logger.exception("Error CV")

    def _load_cv(self):
        path = filedialog.askopenfilename(
            title="Select your CV",
            filetypes=[("PDF/Word", "*.pdf *.docx *.doc")],
            initialdir=Path.cwd(),
        )
        if not path:
            return

        self.lbl_cv_status.configure(text="Loading CV...", text_color=UI_WARNING)
        self._show_progress(True, 0, 1, "Loading CV...")

        def load_task():
            start = time.perf_counter()
            try:
                p = Path(path)
                if p.suffix.lower() == ".pdf":
                    text = extract_text_from_pdf(path)
                elif p.suffix.lower() in [".docx", ".doc"]:
                    text = extract_text_from_docx(path)
                else:
                    text = ""
                tokens = set(tokenize(text)) if text else set()
                elapsed = time.perf_counter() - start
                self.after(0, self._on_cv_loaded, text, tokens, None, elapsed)
            except Exception as e:
                elapsed = time.perf_counter() - start
                logger.exception("Error loading CV")
                self.after(0, self._on_cv_loaded, "", set(), e, elapsed)

        threading.Thread(target=load_task, daemon=True).start()

    def _on_cv_loaded(
        self, text: str, tokens: set[str], error: Exception | None, elapsed: float
    ):
        self._show_progress(False)
        logger.info(
            "PERF cv_load elapsed_ms=%.1f chars=%d tokens=%d",
            elapsed * 1000,
            len(text),
            len(tokens),
        )
        if error:
            self.lbl_cv_status.configure(text="CV error", text_color=UI_DANGER)
            messagebox.showerror("Error", f"Failed to read CV:\n{error}")
            return
        self.cv_text = text
        self._cv_tokens = tokens
        if self.cv_text:
            self.lbl_cv_status.configure(text="✅ CV", text_color="#2ECC71")
            self._last_rendered_query = None
            self._filter_dashboard()
        else:
            self.lbl_cv_status.configure(text="❌ CV", text_color="#E74C3C")
            messagebox.showwarning("Warning", "Could not extract text from the CV.")

    def handle_card_drop(self, card, root_x, root_y):
        """Metodo invocado por JobCard al soltar el drag & drop."""
        job_url = card.data.get("job post", "") or card.data.get("url", "")
        if not job_url:
            return

        target_status = None
        # Detectar la columna encima
        for status_name, col_widget in self.cols.items():
            # Obtener las coordenadas en pantalla de cada columna
            col_x = col_widget.winfo_rootx()
            col_y = col_widget.winfo_rooty()
            col_w = col_widget.winfo_width()
            col_h = col_widget.winfo_height()

            # Verificar colisión
            if (col_x <= root_x <= col_x + col_w) and (
                col_y <= root_y <= col_y + col_h
            ):
                target_status = status_name
                break

        old_status = normalize_status(card.data.get("status", "To Apply"))

        if target_status and target_status != old_status:
            # Actualización Ultra-Rápida de la UI (sin leer Excel)
            updated_data = {**card.data, "status": target_status}
            card.pack_forget()

            # Añadir a la nueva columna y destruir instancia original
            if old_status in self.cols:
                self.cols[old_status]._items = [
                    row
                    for row in self.cols[old_status]._items
                    if (row.get("job post", "") or row.get("url", "")) != job_url
                ]
                self.cols[old_status].set_count(len(self.cols[old_status]._items))
            self.cols[target_status]._items = [
                *self.cols[target_status]._items,
                updated_data,
            ]
            self.cols[target_status].add_card(JobCard, updated_data, app_ref=self)
            self.cols[target_status].set_count(len(self.cols[target_status]._items))
            card.destroy()
            self._all_cards_data = [
                (
                    {**row, "status": target_status}
                    if (row.get("job post", "") or row.get("url", "")) == job_url
                    else row
                )
                for row in self._all_cards_data
            ]
            self._active_cards_data = [
                (
                    {**row, "status": target_status}
                    if (row.get("job post", "") or row.get("url", "")) == job_url
                    else row
                )
                for row in self._active_cards_data
            ]
            self._last_filter_result = None
            self._analytics_cache_key = None

            # Recalcular contadores (rápido visualmente)
            counts = {"To Apply": 0, "Applied": 0, "Interviewing": 0, "Offer": 0}
            for k, col in self.cols.items():
                c = len(col._items)
                counts[k] = c
                col.set_count(c)

            self.lbl_interviews.configure(text=f"Intrv: {counts['Interviewing']}")
            self.lbl_not_selected.configure(
                text=f"Not Sel: {sum(1 for row in self._all_cards_data if is_truthy_flag(row.get('not selected')))}"
            )
            self.lbl_offers.configure(text=f"Offers: {counts['Offer']}")

            # Actualizar Excel en Background
            excel_path = self.excel_path_var.get().strip()

            def update_task():
                try:
                    success = update_job_status(
                        excel_path, self.headers, job_url, target_status
                    )
                    if not success:
                        self.after(0, self._refresh_dashboard)
                        self.after(
                            0,
                            lambda: messagebox.showerror(
                                "Warning",
                                "Status not changed in Excel. File open or URL mismatch?",
                            ),
                        )
                except Exception:
                    logger.exception("Error en D&D update")
                    self.after(0, self._refresh_dashboard)
                    self.after(
                        0, lambda: messagebox.showerror("Error", f"D&D Failed: {e}")
                    )

            import threading

            threading.Thread(target=update_task, daemon=True).start()
        elif target_status:
            pass  # Soltó en la misma columna, no hacer nada

    def _recount_columns(self):
        """Recalculates and updates the count badge on each Kanban column."""
        counts = {}
        total = 0
        for k, col in self.cols.items():
            c = len(col._items)
            counts[k] = c
            col.set_count(c)
            total += c
        self.lbl_total.configure(text=f"Total: {total}")
        self.lbl_interviews.configure(text=f"Intrv: {counts.get('Interviewing', 0)}")
        self.lbl_not_selected.configure(
            text=f"Not Sel: {sum(1 for row in self._all_cards_data if is_truthy_flag(row.get('not selected')))}"
        )
        self.lbl_offers.configure(text=f"Offers: {counts.get('Offer', 0)}")

    def _update_analytics(self, data_list: list[dict] | None = None):
        """Computes and updates the analytics labels from cached data."""
        data = data_list if data_list is not None else self._all_cards_data
        if not data:
            self.lbl_response_rate.configure(text="Response Rate: –")
            self.lbl_salary_range.configure(text="Salary Range: –")
            self.lbl_top_companies.configure(text="Top Companies: –")
            self.lbl_this_week.configure(text="This Week: –")
            return

        # Count statuses
        applied = interviewing = offers = not_selected = 0
        salaries = []
        companies = []
        week_count = 0
        today = datetime.now().date()
        week_ago = today - timedelta(days=7)

        for row in data:
            st = row.get("status", "").lower()
            if "interview" in st:
                interviewing += 1
            elif "offer" in st:
                offers += 1
            elif (
                is_truthy_flag(row.get("not selected"))
                or "not selected" in st
                or "rejected" in st
            ):
                not_selected += 1
            elif "applied" in st or "sent" in st:
                applied += 1

            # Parse salary numbers
            sal = row.get("pay/salary range", "")
            if sal:
                nums = re.findall(r"[\d,]+(?:\.\d+)?", sal.replace(",", ""))
                for n in nums:
                    try:
                        v = float(n)
                        if v > 1000:
                            salaries.append(v)
                    except ValueError:
                        pass

            # Companies
            comp = row.get("final company", "").strip()
            if comp:
                companies.append(comp)

            # This week
            date_str = row.get("applied date", "").strip()
            if date_str:
                try:
                    d = datetime.strptime(date_str[:10], "%Y-%m-%d").date()
                    if d >= week_ago:
                        week_count += 1
                except (ValueError, IndexError):
                    pass

        # Response rate
        total_acted = applied + interviewing + offers
        if total_acted > 0:
            rate = (interviewing + offers) / total_acted * 100
            self.lbl_response_rate.configure(text=f"Response Rate: {rate:.0f}%")
        else:
            self.lbl_response_rate.configure(text="Response Rate: –")

        # Salary range
        if salaries:
            lo, hi = min(salaries), max(salaries)
            self.lbl_salary_range.configure(
                text=f"Salary Range: ${lo:,.0f} – ${hi:,.0f}"
            )
        else:
            self.lbl_salary_range.configure(text="Salary Range: –")

        # Top 3 companies
        if companies:
            top3 = Counter(companies).most_common(3)
            top_str = ", ".join(f"{name} ({c})" for name, c in top3)
            self.lbl_top_companies.configure(text=f"Top: {top_str}")
        else:
            self.lbl_top_companies.configure(text="Top Companies: –")

        # This week
        self.lbl_this_week.configure(text=f"This Week: {week_count}")

    def _update_analytics(self, data_list: list[dict] | None = None):
        """Update analytics labels using cached pure calculations."""
        data = data_list if data_list is not None else self._all_cards_data
        cache_key = (id(data), len(data))
        start = time.perf_counter()
        if not data:
            self.lbl_response_rate.configure(text="Response Rate: -")
            self.lbl_salary_range.configure(text="Salary Range: -")
            self.lbl_top_companies.configure(text="Top Companies: -")
            self.lbl_this_week.configure(text="This Week: -")
            self._analytics_cache_key = cache_key
            return

        if self._analytics_cache_key == cache_key and hasattr(
            self, "_analytics_summary"
        ):
            analytics = self._analytics_summary
        else:
            analytics = calculate_board_analytics(data)
            self._analytics_summary = analytics
            self._analytics_cache_key = cache_key

        if analytics.response_rate is not None:
            self.lbl_response_rate.configure(
                text=f"Response Rate: {analytics.response_rate:.0f}%"
            )
        else:
            self.lbl_response_rate.configure(text="Response Rate: -")

        if analytics.salary_min is not None and analytics.salary_max is not None:
            self.lbl_salary_range.configure(
                text=f"Salary Range: ${analytics.salary_min:,.0f} - ${analytics.salary_max:,.0f}"
            )
        else:
            self.lbl_salary_range.configure(text="Salary Range: -")

        if analytics.top_companies:
            top_str = ", ".join(
                f"{name} ({count})" for name, count in analytics.top_companies
            )
            self.lbl_top_companies.configure(text=f"Top: {top_str}")
        else:
            self.lbl_top_companies.configure(text="Top Companies: -")

        self.lbl_this_week.configure(text=f"This Week: {analytics.this_week}")
        self._perf_log("analytics", start, rows=len(data))

    def _set_quick_filter(self, key: str) -> None:
        """Activate a quick filter chip and re-render the board."""
        self._active_quick_filter = key
        for k, btn in self._chip_buttons.items():
            active = k == key
            btn.configure(
                fg_color=UI_ACCENT if active else UI_PANEL_RAISED,
                text_color="#061014" if active else UI_MUTED,
                hover_color=UI_ACCENT_HOVER if active else UI_INPUT,
            )
        self._last_rendered_query = None
        self._last_filter_result = None
        self._filter_dashboard()

    def _build_status_label(
        self, visible: int, total_active: int, quick_filter: str, query: str
    ) -> str:
        """Build the search status label text reflecting active filters."""
        if not total_active:
            return "No jobs yet"
        if visible == 0:
            return "No results"
        parts: list[str] = []
        if quick_filter != "all":
            parts.append(QUICK_FILTER_LABELS.get(quick_filter, quick_filter))
        if query:
            parts.append(f'"{query}"')
        if parts:
            return f"{visible} of {total_active}  ·  " + "  ·  ".join(parts)
        return f"Showing all {total_active} jobs"

    def _clear_search(self):
        """Clears the search box and shows all cards."""
        self._search_state = update_search_state(self._search_state, action="clear")
        self.search_var.set(self._search_state.draft_query)
        self._last_rendered_query = None
        self._filter_dashboard()

    def _apply_search_filter(self, _event=None):
        """Applies the typed search text only when the user requests it."""
        self._search_state = update_search_state(
            self._search_state,
            draft_query=self.search_var.get(),
            action="search",
        )
        self._filter_dashboard()

    def _filter_dashboard(self):
        """Filters Kanban cards based on search query against cached data."""
        query = self._search_state.applied_query.strip().lower()
        if query == self._last_rendered_query:
            return
        self._last_rendered_query = query

        # Clear all columns
        for col in self.cols.values():
            col.clear()

        source = get_active_jobs(self._all_cards_data) if self._all_cards_data else []

        counts = {"To Apply": 0, "Applied": 0, "Interviewing": 0, "Offer": 0}
        filtered_data = filter_jobs(source, query)

        for row_dict in filtered_data:
            canonical_status = normalize_status(row_dict.get("status", "To Apply"))

            self.cols[canonical_status].add_card(JobCard, row_dict, app_ref=self)
            counts[canonical_status] += 1

        for k, col in self.cols.items():
            col.set_count(counts[k])

        total = sum(counts.values())
        self.lbl_total.configure(text=f"Total: {total}")
        self.lbl_interviews.configure(text=f"Interviews: {counts['Interviewing']}")
        self.lbl_not_selected.configure(
            text=f"Not selected: {sum(1 for row in self._all_cards_data if is_truthy_flag(row.get('not selected')))}"
        )
        self.lbl_offers.configure(text=f"Offers: {counts['Offer']}")
        self._update_analytics(filtered_data)
        if hasattr(self, "search_status_label"):
            if query:
                if total:
                    self.search_status_label.configure(text=f"{total} result(s)")
                else:
                    self.search_status_label.configure(text="No results found")
            elif source:
                self.search_status_label.configure(text=f"Showing {total} jobs")
            else:
                self.search_status_label.configure(text="No jobs yet")

    def _filter_dashboard(self):
        """Filters cached rows by quick filter + text query and renders the board."""
        start = time.perf_counter()
        query = self._search_state.applied_query.strip().lower()
        quick_filter = getattr(self, "_active_quick_filter", "all")
        filter_key = (query, quick_filter)

        if filter_key == self._last_rendered_query and self._last_filtered_data:
            return
        self._last_rendered_query = filter_key

        source = self._active_cards_data if self._active_cards_data else []
        quick_filtered = apply_quick_filter(source, quick_filter)

        if self._last_filter_result and self._last_filter_result[0] == filter_key:
            filtered_data = self._last_filter_result[1]
        else:
            filtered_data = filter_jobs(quick_filtered, query)
            self._last_filter_result = (filter_key, filtered_data)
        self._last_filtered_data = filtered_data
        self._perf_log(
            "search_filter",
            start,
            rows=len(source),
            results=len(filtered_data),
            query=bool(query),
        )

        render_start = time.perf_counter()
        grouped = group_jobs_by_status(filtered_data)
        for status, col in self.cols.items():
            col.set_items(JobCard, grouped.get(status, []), app_ref=self)

        total = len(filtered_data)
        self.lbl_total.configure(text=f"Total: {total}")
        self.lbl_interviews.configure(
            text=f"Interviews: {len(grouped.get('Interviewing', []))}"
        )
        self.lbl_not_selected.configure(
            text=f"Not selected: {sum(1 for row in self._all_cards_data if is_truthy_flag(row.get('not selected')))}"
        )
        self.lbl_offers.configure(text=f"Offers: {len(grouped.get('Offer', []))}")
        self._update_analytics(filtered_data)
        self._perf_log(
            "board_render",
            render_start,
            rendered=sum(
                min(len(rows), self.cols[status].page_size)
                for status, rows in grouped.items()
            ),
            total=total,
        )

        if hasattr(self, "search_status_label"):
            self.search_status_label.configure(
                text=self._build_status_label(total, len(source), quick_filter, query)
            )

    def _open_links_modal(self):
        LinksModal(self, app_ref=self)

    def _open_stats_modal(self):
        active = getattr(self, "_active_cards_data", [])
        if not active:
            messagebox.showinfo(
                "Analytics", "No jobs loaded yet.\nOpen an Excel file first."
            )
            return
        analytics = getattr(
            self, "_analytics_summary", None
        ) or calculate_board_analytics(active)
        AnalyticsModal(self, analytics)

    def _get_urls_input(self) -> list[str]:
        text = self.url_text_content.strip()
        return prepare_job_urls(text).urls

    def _prepare_urls_for_excel(self, existing_urls: set[str] | None = None):
        prepared = prepare_job_urls(self.url_text_content.strip(), existing_urls)
        if prepared.invalid:
            sample = "\n".join(prepared.invalid[:5])
            messagebox.showwarning(
                "Invalid links",
                f"Some links look incomplete or invalid and will be skipped:\n\n{sample}",
            )
        return prepared

    def _show_progress(
        self, show: bool, current: int = 0, total: int = 1, msg: str = ""
    ):
        if show:
            self.progress_frame.pack(fill="x", padx=16, pady=4)
            if total > 0:
                self.progress_bar.set(current / total)
            self.progress_label.configure(text=msg)
        else:
            self.progress_frame.pack_forget()
            self.progress_bar.set(0)

    def _extract_and_save_direct(self):
        excel_path = self.excel_path_var.get().strip()

        if not excel_path:
            messagebox.showwarning(
                "Excel", "Choose or create an Excel file before saving jobs."
            )
            return

        try:
            ensure_excel(excel_path, self.headers)
            existing_urls = get_existing_urls(excel_path, self.headers)
        except Exception as e:
            messagebox.showerror("Error", f"Error accessing Excel:\n{e}")
            return

        prepared = self._prepare_urls_for_excel(existing_urls)
        urls = prepared.urls
        if not urls:
            if prepared.duplicate_existing:
                messagebox.showinfo(
                    "No new links",
                    "All pasted links are already saved in this Excel file.",
                )
            else:
                messagebox.showwarning(
                    "Links needed", "Paste at least one valid job link."
                )
            return

        if hasattr(self, "btn_extract"):
            self.btn_extract.configure(state="disabled", text="Extracting...")

        # Desactivamos temporalmente el boton de extraer (opcional, pero buena practica)
        # Aquí iniciaremos el hilo
        def extraction_task():
            timeout = self.app_cfg.get("request_timeout", 20)
            max_retries = self.app_cfg.get("max_retries", 3)
            retry_delay = self.app_cfg.get("retry_delay", 2)
            cache_enabled = self.app_cfg.get("cache_enabled", True)
            cache_ttl = self.app_cfg.get("cache_ttl_hours", 24)
            rate_delay = self.app_cfg.get("rate_limit_delay", 1.0)

            added = 0
            successful = 0
            skipped = 0
            errors = []
            partials = 0
            failed = 0
            total = len(urls)

            for i, url in enumerate(urls):
                self.after(
                    0,
                    self._show_progress,
                    True,
                    i,
                    total,
                    f"{i + 1}/{total} {url[:50]}...",
                )

                norm_url = normalize_job_url(url)
                if norm_url in existing_urls:
                    skipped += 1
                    continue

                try:
                    data = fetch_publication_data(
                        url,
                        timeout=timeout,
                        max_retries=max_retries,
                        retry_delay=retry_delay,
                        cache_enabled=cache_enabled,
                        cache_ttl_hours=cache_ttl,
                        rate_limit_delay=rate_delay if i > 0 else 0,
                    )

                    # Llamar a UI de forma segura para append_row (ya que usa openpyxl, no afecta tkinter, pero mejor aislar si hay logs print)
                    row_num = append_row(excel_path, data, self.headers)
                    existing_urls.add(data["url"])
                    self._history = add_to_history(
                        url,
                        self._history,
                        self.app_cfg.get("history_size", 20),
                    )
                    added += 1
                    extraction_status = (data.get("extraction_status") or "").lower()
                    if "failed" in extraction_status:
                        failed += 1
                        if data.get("extraction_error"):
                            errors.append(f"{url}: {data.get('extraction_error')}")
                    elif (
                        "partial" in extraction_status
                        or "manual_review" in extraction_status
                    ):
                        partials += 1
                    else:
                        successful += 1
                    self.after(0, self._show_result, data, excel_path, row_num)
                except Exception as e:
                    errors.append(f"{url}: {e}")
                    logger.exception("Error extrayendo %s", url)

            # Fin de tarea
            self.after(
                0,
                _on_extraction_complete,
                added,
                successful,
                skipped,
                partials,
                failed,
                errors,
            )

        def _on_extraction_complete(
            added, successful, skipped, partials, failed, errors
        ):
            self._show_progress(False)
            if hasattr(self, "btn_extract"):
                self.btn_extract.configure(state="normal", text="Extract and save")
            self._update_history_menu()
            self._refresh_dashboard()
            # Clear links after extraction
            self.url_text_content = ""
            self._lbl_links_count.configure(text="No links", text_color="#A0A0A0")

            parts = [f"Saved: {added}", f"Scraped: {successful}"]
            if partials:
                parts.append(f"Needs manual review: {partials}")
            if failed:
                parts.append(f"Saved as failed: {failed}")
            duplicates = (
                skipped
                + len(prepared.duplicate_input)
                + len(prepared.duplicate_existing)
            )
            if duplicates:
                parts.append(f"Duplicates skipped: {duplicates}")
            if errors:
                parts.append(f"Failed: {len(errors)}")
            msg = " | ".join(parts)
            messagebox.showinfo("Result", msg)
            if errors:
                # Show friendly error messages (truncate URLs for readability)
                error_lines = []
                for err in errors[:5]:
                    if ": " in err:
                        err_url, err_msg = err.split(": ", 1)
                        short_url = (
                            err_url[:60] + "..." if len(err_url) > 60 else err_url
                        )
                        error_lines.append(f"{short_url}\n  -> {err_msg}")
                    else:
                        error_lines.append(err)
                error_msg = "\n\n".join(error_lines)
                if len(errors) > 5:
                    error_msg += f"\n\n...and {len(errors) - 5} more errors."
                messagebox.showwarning("Errors", error_msg)

        # Iniciar Hilo
        threading.Thread(target=extraction_task, daemon=True).start()

    def _extract_and_save_direct(self):
        excel_path = self.excel_path_var.get().strip()
        if not excel_path:
            messagebox.showwarning(
                "Excel", "Choose or create an Excel file before saving jobs."
            )
            return
        if hasattr(self, "btn_extract"):
            self.btn_extract.configure(state="disabled", text="Extracting...")
        self._show_progress(True, 0, 1, "Preparing Excel...")

        def extraction_task():
            start = time.perf_counter()
            try:
                ensure_excel(excel_path, self.headers)
                existing_urls = get_existing_urls(excel_path, self.headers)
                prepared = prepare_job_urls(
                    self.url_text_content.strip(), existing_urls
                )
            except Exception as e:
                logger.exception("Error preparing Excel for extraction")
                self.after(0, _on_prepare_error, e)
                return

            urls = prepared.urls
            if not urls:
                self.after(0, _on_no_urls, prepared)
                return

            timeout = self.app_cfg.get("request_timeout", 20)
            max_retries = self.app_cfg.get("max_retries", 3)
            retry_delay = self.app_cfg.get("retry_delay", 2)
            cache_enabled = self.app_cfg.get("cache_enabled", True)
            cache_ttl = self.app_cfg.get("cache_ttl_hours", 24)
            rate_delay = self.app_cfg.get("rate_limit_delay", 1.0)

            added = successful = skipped = partials = failed = 0
            errors = []
            total = len(urls)

            for i, url in enumerate(urls):
                self.after(
                    0,
                    self._show_progress,
                    True,
                    i,
                    total,
                    f"{i + 1}/{total} {url[:50]}...",
                )
                norm_url = normalize_job_url(url)
                if norm_url in existing_urls:
                    skipped += 1
                    continue
                try:
                    data = fetch_publication_data(
                        url,
                        timeout=timeout,
                        max_retries=max_retries,
                        retry_delay=retry_delay,
                        cache_enabled=cache_enabled,
                        cache_ttl_hours=cache_ttl,
                        rate_limit_delay=rate_delay if i > 0 else 0,
                    )
                    append_row(excel_path, data, self.headers)
                    existing_urls.add(data["url"])
                    self._history = add_to_history(
                        url, self._history, self.app_cfg.get("history_size", 20)
                    )
                    added += 1
                    extraction_status = (data.get("extraction_status") or "").lower()
                    if "failed" in extraction_status:
                        failed += 1
                        if data.get("extraction_error"):
                            errors.append(f"{url}: {data.get('extraction_error')}")
                    elif (
                        "partial" in extraction_status
                        or "manual_review" in extraction_status
                    ):
                        partials += 1
                    else:
                        successful += 1
                except Exception as e:
                    errors.append(f"{url}: {e}")
                    logger.exception("Error extracting %s", url)

            elapsed = time.perf_counter() - start
            self.after(
                0,
                _on_extraction_complete,
                prepared,
                added,
                successful,
                skipped,
                partials,
                failed,
                errors,
                elapsed,
            )

        def _restore_extract_button():
            if hasattr(self, "btn_extract"):
                self.btn_extract.configure(state="normal", text="Extract and save")

        def _on_prepare_error(error: Exception):
            self._show_progress(False)
            _restore_extract_button()
            messagebox.showerror("Error", f"Error accessing Excel:\n{error}")

        def _on_no_urls(prepared):
            self._show_progress(False)
            _restore_extract_button()
            if prepared.duplicate_existing:
                messagebox.showinfo(
                    "No new links",
                    "All pasted links are already saved in this Excel file.",
                )
            else:
                messagebox.showwarning(
                    "Links needed", "Paste at least one valid job link."
                )

        def _on_extraction_complete(
            prepared, added, successful, skipped, partials, failed, errors, elapsed
        ):
            self._show_progress(False)
            _restore_extract_button()
            logger.info(
                "PERF extract_batch elapsed_ms=%.1f urls=%d saved=%d",
                elapsed * 1000,
                len(prepared.urls),
                added,
            )
            self._update_history_menu()
            self._refresh_dashboard()
            self.url_text_content = ""
            self._lbl_links_count.configure(text="No links", text_color="#A0A0A0")
            if prepared.invalid:
                logger.warning(
                    "Skipped invalid links during extraction: %s", prepared.invalid[:5]
                )

            parts = [f"Saved: {added}", f"Scraped: {successful}"]
            if partials:
                parts.append(f"Needs manual review: {partials}")
            if failed:
                parts.append(f"Saved as failed: {failed}")
            duplicates = (
                skipped
                + len(prepared.duplicate_input)
                + len(prepared.duplicate_existing)
            )
            if duplicates:
                parts.append(f"Duplicates skipped: {duplicates}")
            if errors:
                parts.append(f"Failed: {len(errors)}")
            messagebox.showinfo("Result", " | ".join(parts))
            if errors:
                error_lines = []
                for err in errors[:5]:
                    if ": " in err:
                        err_url, err_msg = err.split(": ", 1)
                        short_url = (
                            err_url[:60] + "..." if len(err_url) > 60 else err_url
                        )
                        error_lines.append(f"{short_url}\n  -> {err_msg}")
                    else:
                        error_lines.append(err)
                error_msg = "\n\n".join(error_lines)
                if len(errors) > 5:
                    error_msg += f"\n\n...and {len(errors) - 5} more errors."
                messagebox.showwarning("Errors", error_msg)

        threading.Thread(target=extraction_task, daemon=True).start()

    def _extract_and_preview(self):
        excel_path = self.excel_path_var.get().strip()
        if not excel_path:
            messagebox.showwarning(
                "Excel", "Choose or create an Excel file before previewing a job."
            )
            return

        try:
            ensure_excel(excel_path, self.headers)
            existing_urls = get_existing_urls(excel_path, self.headers)
            prepared = self._prepare_urls_for_excel(existing_urls)
            if not prepared.urls:
                if prepared.duplicate_existing:
                    messagebox.showinfo(
                        "Duplicate", "This job link is already saved in the Excel file."
                    )
                else:
                    messagebox.showwarning(
                        "Links needed", "Paste one valid job link to preview."
                    )
                return
            url = prepared.urls[0]

            def do_save(edited: dict):
                try:
                    row_num = append_row(excel_path, edited, self.headers)
                    self._history = add_to_history(
                        url, self._history, self.app_cfg.get("history_size", 20)
                    )
                    self._update_history_menu()
                    self._refresh_dashboard()
                    messagebox.showinfo("Saved", f"Added to row {row_num}.")
                except Exception as e:
                    messagebox.showerror("Error", str(e))

            def on_preview_success(data: dict):
                self._show_progress(False)
                status = (data.get("extraction_status") or "").lower()
                if "manual_review" in status:
                    messagebox.showinfo(
                        "Needs manual review",
                        "LinkedIn did not allow extracting this job. The link was kept so you can complete it manually.",
                    )
                elif "partial" in status or "failed" in status:
                    messagebox.showinfo(
                        "Partial extraction",
                        "Some fields could not be extracted. You can complete them manually before saving.",
                    )
                PreviewDialog(self, data, do_save)

            def on_preview_error(error: Exception):
                self._show_progress(False)
                messagebox.showerror("Error", str(error))

            def preview_task():
                try:
                    data = fetch_publication_data(
                        url,
                        timeout=self.app_cfg.get("request_timeout", 20),
                        max_retries=self.app_cfg.get("max_retries", 3),
                        cache_enabled=self.app_cfg.get("cache_enabled", True),
                    )
                    self.after(0, on_preview_success, data)
                except Exception as e:
                    logger.exception("Error en preview")
                    self.after(0, on_preview_error, e)

            self._show_progress(True, 0, 1, "Extracting preview...")
            threading.Thread(target=preview_task, daemon=True).start()
        except Exception as e:
            self._show_progress(False)
            messagebox.showerror("Error", str(e))
            logger.exception("Error en preview")

    def _extract_batch(self):
        self._extract_and_save_direct()

    def _show_result(self, data: dict, excel_path: str, row_number: int):
        # Esta función originalmente imprimía un Log masivo. Ahora que usamos Refresh Dashboard, la podemos vaciar
        # O podrémos usarla solo para invocar un refresh inmediato si se inserta una tarjeta suelta.
        pass


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
