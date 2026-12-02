"""
Multi-sheet Excel (.xlsx) exporter for HEG Genève Cisco Exam Grading Reports.
Generates:
  1. 'Synthèse & Notes Suisses' (Class overview, section scores, total, % and Swiss Federal Grade)
  2. 'Matrice Critères' (Cross-tab matrix of all criteria x students)
  3. One detailed feedback sheet per student (Criterion breakdown, CLI evidence, and Subnet table)
"""

import io
import re
from typing import Any, Dict, List
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from core.models import StudentGradingReport, ExamProfile


def export_reports_to_excel(reports: List[StudentGradingReport], exam_profile: ExamProfile) -> bytes:
    wb = Workbook()

    # Palette Cisco / HEG Genève
    header_fill = PatternFill(start_color="314B58", end_color="314B58", fill_type="solid")
    subhdr_fill = PatternFill(start_color="396C85", end_color="396C85", fill_type="solid")
    pass_fill = PatternFill(start_color="D4EFDF", end_color="D4EFDF", fill_type="solid")
    partial_fill = PatternFill(start_color="FCF3CF", end_color="FCF3CF", fill_type="solid")
    fail_fill = PatternFill(start_color="FADBD8", end_color="FADBD8", fill_type="solid")
    zebra_fill = PatternFill(start_color="F4F8FA", end_color="F4F8FA", fill_type="solid")

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=14, bold=True, color="314B58")
    bold_font = Font(name="Calibri", size=11, bold=True)
    pass_font = Font(name="Calibri", size=11, bold=True, color="1E8449")
    fail_font = Font(name="Calibri", size=11, bold=True, color="C0392B")
    regular_font = Font(name="Calibri", size=10)

    thin_side = Side(style="thin", color="D0D7DE")
    border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # ==========================================================================
    # SHEET 1: SYNTHÈSE & NOTES SUISSES
    # ==========================================================================
    ws_summary = wb.active
    ws_summary.title = "Synthèse & Notes Suisses"

    ws_summary["A1"] = f"HEG Genève — {exam_profile.title}"
    ws_summary["A1"].font = title_font
    ws_summary["A2"] = (
        f"Barème fédéral suisse : Note = 1 + 5 × (Points / Max) | Seuil 4.0 : {exam_profile.bareme.pass_threshold_pct}% | Arrondi : {exam_profile.bareme.rounding_step}"
    )
    ws_summary["A2"].font = Font(name="Calibri", size=10, italic=True, color="555555")

    sections = []
    if reports:
        sections = list(reports[0].section_totals.keys())

    headers = (
        ["ID Étudiant", "Nom / Binôme", "Sous-réseaux détectés"]
        + [f"{sec}" for sec in sections]
        + ["Total Points", "Max Points", "Pourcentage (%)", "Note Suisse (1-6)", "Résultat"]
    )

    row_idx = 4
    for col_idx, h_text in enumerate(headers, start=1):
        cell = ws_summary.cell(row=row_idx, column=col_idx, value=h_text)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border_all
    ws_summary.row_dimensions[row_idx].height = 28

    for r_i, rep in enumerate(reports, start=5):
        row_vals = [
            rep.student_id,
            rep.student_name,
            rep.detected_room_or_block or "",
        ]
        for sec in sections:
            st = rep.section_totals.get(sec, {"awarded": 0.0, "max": 0.0})
            row_vals.append(f"{st['awarded']} / {st['max']}")
        row_vals.extend(
            [
                rep.total_points,
                rep.max_points,
                rep.percentage,
                rep.swiss_grade,
                "RÉUSSI (>= 4.0)" if rep.passed else "INSUFFISANT (< 4.0)",
            ]
        )

        for c_i, val in enumerate(row_vals, start=1):
            c = ws_summary.cell(row=r_i, column=c_i, value=val)
            c.font = regular_font
            c.border = border_all
            if r_i % 2 == 1:
                c.fill = zebra_fill
            if c_i >= 4:
                c.alignment = Alignment(horizontal="center", vertical="center")

        # Highlight Swiss Grade & Pass/Fail
        grade_col = len(headers) - 1
        status_col = len(headers)
        for col_t in (grade_col, status_col):
            cell_t = ws_summary.cell(row=r_i, column=col_t)
            cell_t.fill = pass_fill if rep.passed else fail_fill
            cell_t.font = pass_font if rep.passed else fail_font

    # Class statistics footer
    if reports:
        stat_row = 5 + len(reports) + 1
        avg_pts = round(sum(r.total_points for r in reports) / len(reports), 2)
        avg_grade = round(sum(r.swiss_grade for r in reports) / len(reports), 2)
        pass_rate = round(sum(1 for r in reports if r.passed) / len(reports) * 100.0, 1)

        ws_summary.cell(row=stat_row, column=2, value="Moyenne de la classe :").font = bold_font
        ws_summary.cell(row=stat_row, column=len(headers) - 4, value=avg_pts).font = bold_font
        ws_summary.cell(row=stat_row, column=len(headers) - 1, value=avg_grade).font = bold_font
        ws_summary.cell(row=stat_row, column=len(headers), value=f"{pass_rate}% réussite").font = bold_font

    _autofit_columns(ws_summary)

    # ==========================================================================
    # SHEET 2: MATRICE DÉTAILLÉE CRITÈRES
    # ==========================================================================
    ws_matrix = wb.create_sheet(title="Matrice Critères")
    ws_matrix["A1"] = f"Matrice Détaillée par Critère — {exam_profile.title}"
    ws_matrix["A1"].font = title_font

    m_headers = ["Section", "Critère d'évaluation", "Barème Max"] + [r.student_name for r in reports]
    for col_idx, h_text in enumerate(m_headers, start=1):
        cell = ws_matrix.cell(row=3, column=col_idx, value=h_text)
        cell.fill = subhdr_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border_all

    if reports:
        for idx_c, ev_ref in enumerate(reports[0].evaluations, start=4):
            ws_matrix.cell(row=idx_c, column=1, value=ev_ref.section).border = border_all
            ws_matrix.cell(row=idx_c, column=2, value=ev_ref.title).border = border_all
            c_max = ws_matrix.cell(row=idx_c, column=3, value=ev_ref.max_points)
            c_max.border = border_all
            c_max.alignment = Alignment(horizontal="center")

            for s_idx, rep in enumerate(reports, start=4):
                ev_s = next((e for e in rep.evaluations if e.criterion_id == ev_ref.criterion_id), None)
                pts_val = ev_s.awarded_points if ev_s else 0.0
                c_s = ws_matrix.cell(row=idx_c, column=s_idx, value=pts_val)
                c_s.border = border_all
                c_s.alignment = Alignment(horizontal="center")
                if ev_s:
                    if ev_s.status == "pass":
                        c_s.fill = pass_fill
                    elif ev_s.status == "partial":
                        c_s.fill = partial_fill
                    elif ev_s.status == "fail":
                        c_s.fill = fail_fill

    _autofit_columns(ws_matrix)

    # ==========================================================================
    # SHEET 3+: FICHE INDIVIDUELLE PAR ÉTUDIANT
    # ==========================================================================
    for rep in reports:
        safe_title = re.sub(r"[\\/*?:\[\]]", "_", f"Fiche_{rep.student_name}")[:31]
        ws_st = wb.create_sheet(title=safe_title)

        ws_st["A1"] = f"Grille de Correction Individuelle — {rep.student_name} ({rep.student_id})"
        ws_st["A1"].font = title_font
        ws_st["A2"] = (
            f"Total : {rep.total_points} / {rep.max_points} pts ({rep.percentage}%)   |   Note Suisse : {rep.swiss_grade} / 6.0   |   Statut : {'RÉUSSI' if rep.passed else 'INSUFFISANT'}"
        )
        ws_st["A2"].font = pass_font if rep.passed else fail_font

        st_headers = [
            "Section",
            "Critère d'évaluation",
            "Points Obtenus",
            "Max",
            "Statut",
            "Diagnostic Automatique & Erreurs Détectées",
            "Preuves CLI / Lignes",
            "Commentaire Enseignant",
        ]
        for col_idx, h_text in enumerate(st_headers, start=1):
            c = ws_st.cell(row=4, column=col_idx, value=h_text)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border_all

        for idx_e, ev in enumerate(rep.evaluations, start=5):
            vals = [
                ev.section,
                ev.title,
                ev.awarded_points,
                ev.max_points,
                ev.status.upper(),
                "\n".join(ev.feedback),
                "\n".join(ev.evidence_lines),
                ev.teacher_comment or "",
            ]
            for c_i, v in enumerate(vals, start=1):
                cell = ws_st.cell(row=idx_e, column=c_i, value=v)
                cell.font = regular_font
                cell.border = border_all
                cell.alignment = Alignment(
                    horizontal="center" if c_i in (3, 4, 5) else "left",
                    vertical="top",
                    wrap_text=True,
                )
                if c_i == 5:
                    if ev.status == "pass":
                        cell.fill = pass_fill
                    elif ev.status == "partial":
                        cell.fill = partial_fill
                    elif ev.status == "fail":
                        cell.fill = fail_fill

        _autofit_columns(ws_st, max_width=55)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _autofit_columns(ws, max_width: int = 42) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        best = 12
        for cell in col:
            if cell.row <= 2:
                continue
            val_str = str(cell.value or "")
            longest_line = max((len(l) for l in val_str.split("\n")), default=0)
            if longest_line > best:
                best = longest_line
        ws.column_dimensions[col_letter].width = min(max_width, best + 4)


def export_student_rivero_style_excel(report: StudentGradingReport) -> bytes:
    """
    Exports a single student's grading workbook in the exact 'Grille_CC1-Pratique_<Nom>.xlsx'
    format (with 'Rtr' and 'sw' sheets, Columns B & D for CLI configs, Columns F/G, I/J, L/M, O/P, U/V
    for category points, =SUM() formulas, and the 4 x 1.25 + 1.0 = 6.0 final grade block).
    """
    wb = Workbook()
    grid = report.matrix_grid or {}
    rtr_data = grid.get("rtr_sheet", {})
    sw_data = grid.get("sw_sheet", {})

    font_mono = Font(name="Consolas", size=10)
    font_hdr = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_dev = Font(name="Calibri", size=11, bold=True, color="1F2937")
    font_bold = Font(name="Calibri", size=11, bold=True)

    fill_hdr = PatternFill(start_color="314B58", end_color="314B58", fill_type="solid")
    fill_dev = PatternFill(start_color="D6EAF8", end_color="D6EAF8", fill_type="solid")
    fill_ok = PatternFill(start_color="E8F8F5", end_color="E8F8F5", fill_type="solid")
    fill_miss = PatternFill(start_color="FDEDEC", end_color="FDEDEC", fill_type="solid")
    fill_part = PatternFill(start_color="FEF9E7", end_color="FEF9E7", fill_type="solid")
    fill_tot = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")

    thin = Side(style="thin", color="D0D7DE")
    border_cell = Border(left=thin, right=thin, top=thin, bottom=thin)

    def _populate_matrix_sheet(ws, sheet_dict: dict, cat_col_map: dict) -> int:
        # Row 1: Headers
        ws["B1"] = "Attendu (Référence)"
        ws["D1"] = f"Étudiant ({report.student_name})"
        ws["B1"].fill = fill_hdr
        ws["D1"].fill = fill_hdr
        ws["B1"].font = font_hdr
        ws["D1"].font = font_hdr

        for cat_name, (col_max, col_obt) in cat_col_map.items():
            c_m = ws.cell(row=1, column=col_max, value=cat_name)
            c_o = ws.cell(row=1, column=col_obt, value="Obtenu")
            c_m.fill = fill_hdr
            c_o.fill = fill_hdr
            c_m.font = font_hdr
            c_o.font = font_hdr
            c_m.alignment = Alignment(horizontal="center")
            c_o.alignment = Alignment(horizontal="center")

        cur_row = 3
        rows_list = sheet_dict.get("rows", [])
        for r_obj in rows_list:
            rtype = r_obj.get("row_type", "line")
            exp_cli = r_obj.get("expected_cli", "")
            stu_cli = r_obj.get("student_cli", "")
            scores = r_obj.get("scores", {})
            st = r_obj.get("status", "neutral")

            if rtype == "device_header":
                cur_row += 1
                cb = ws.cell(row=cur_row, column=2, value=exp_cli)
                cd = ws.cell(row=cur_row, column=4, value=stu_cli)
                cb.font = font_dev
                cd.font = font_dev
                cb.fill = fill_dev
                cd.fill = fill_dev
                cur_row += 2
                continue

            cb = ws.cell(row=cur_row, column=2, value=exp_cli)
            cd = ws.cell(row=cur_row, column=4, value=stu_cli)
            cb.font = font_mono
            cd.font = font_mono
            cb.border = border_cell
            cd.border = border_cell

            if st == "ok" and scores:
                cd.fill = fill_ok
            elif st == "missing" and scores:
                cd.fill = fill_miss
            elif st == "partial":
                cd.fill = fill_part

            for cat_name, sc_pair in scores.items():
                if cat_name in cat_col_map:
                    c_max_idx, c_obt_idx = cat_col_map[cat_name]
                    cm = ws.cell(row=cur_row, column=c_max_idx, value=sc_pair.get("max", 0))
                    co = ws.cell(row=cur_row, column=c_obt_idx, value=sc_pair.get("obt", 0))
                    cm.alignment = Alignment(horizontal="center")
                    co.alignment = Alignment(horizontal="center")
                    cm.border = border_cell
                    co.border = border_cell
                    co.fill = fill_ok if sc_pair.get("obt", 0) >= sc_pair.get("max", 0) else fill_miss

            cur_row += 1

        # Totals Row with Excel =SUM() and Ratio =Obt/Max
        tot_row = cur_row + 2
        ws.cell(row=tot_row, column=4, value="Totaux :").font = font_bold
        pct_row = tot_row + 2
        lbl_row = tot_row + 4

        for cat_name, (col_max, col_obt) in cat_col_map.items():
            let_m = get_column_letter(col_max)
            let_o = get_column_letter(col_obt)
            cm_tot = ws.cell(row=tot_row, column=col_max, value=f"=SUM({let_m}3:{let_m}{cur_row-1})")
            co_tot = ws.cell(row=tot_row, column=col_obt, value=f"=SUM({let_o}3:{let_o}{cur_row-1})")
            cm_tot.font = font_bold
            co_tot.font = font_bold
            cm_tot.fill = fill_tot
            co_tot.fill = fill_tot
            cm_tot.alignment = Alignment(horizontal="center")
            co_tot.alignment = Alignment(horizontal="center")

            c_pct = ws.cell(row=pct_row, column=col_obt, value=f"=IF({let_m}{tot_row}>0, {let_o}{tot_row}/{let_m}{tot_row}, 0)")
            c_pct.number_format = "0.0%"
            c_pct.font = font_bold

            ws.cell(row=lbl_row, column=col_max, value=f"={let_m}1").font = font_bold

        ws.column_dimensions["A"].width = 3
        ws.column_dimensions["B"].width = 48
        ws.column_dimensions["C"].width = 3
        ws.column_dimensions["D"].width = 48
        ws.column_dimensions["E"].width = 3
        return tot_row

    # 1. Populate 'Rtr' Sheet (Rivero exact columns if CC1 layout, else dynamic spacing)
    ws_rtr = wb.active
    ws_rtr.title = "Rtr"
    rtr_cats: List[str] = rtr_data.get("categories") or ["Base", "Adressage", "Statique", "RIP", "DHCP"]
    if rtr_cats == ["Base", "Adressage", "Statique", "RIP", "DHCP"]:
        rtr_col_map = {
            "Base": (6, 7),
            "Adressage": (9, 10),
            "Statique": (12, 13),
            "RIP": (15, 16),
            "DHCP": (21, 22),
        }
    else:
        rtr_col_map = {cat: (6 + idx * 3, 7 + idx * 3) for idx, cat in enumerate(rtr_cats)}
    rtr_tot_row = _populate_matrix_sheet(ws_rtr, rtr_data, rtr_col_map)

    # 2. Populate 'sw' Sheet
    ws_sw = wb.create_sheet(title="sw")
    sw_cats: List[str] = sw_data.get("categories") or ["Base", "Snooping", "Starvation", "Autres"]
    sw_col_map = {cat: (6 + idx * 3, 7 + idx * 3) for idx, cat in enumerate(sw_cats)}
    _populate_matrix_sheet(ws_sw, sw_data, sw_col_map)

    # 3. Add Final Grade Summary Block at bottom of 'Rtr' Sheet with live SUM formula
    themes = grid.get("theme_breakdown", [])
    base_pt = float(grid.get("base_point", 1.0))
    fin_val = float(grid.get("final_grade_6", report.swiss_grade))
    fin_passed = fin_val >= 4.0

    g_start = rtr_tot_row + 8
    ws_rtr.cell(row=g_start, column=4, value="Synthèse Pondérée (Barème / 6.0) :").font = font_dev
    for idx_t, th in enumerate(themes, start=1):
        r_idx = g_start + idx_t
        ws_rtr.cell(row=r_idx, column=4, value=th.get("title")).font = font_bold
        ws_rtr.cell(row=r_idx, column=6, value=th.get("details"))
        c_aw = ws_rtr.cell(row=r_idx, column=9, value=th.get("awarded"))
        ws_rtr.cell(row=r_idx, column=10, value=th.get("max"))
        c_aw.font = font_bold
        c_aw.fill = fill_tot

    base_r = g_start + len(themes) + 1
    ws_rtr.cell(row=base_r, column=4, value=f"Point de base (+{base_pt}) :").font = font_bold
    ws_rtr.cell(row=base_r, column=9, value=base_pt).font = font_bold
    ws_rtr.cell(row=base_r, column=10, value=base_pt)

    fin_r = base_r + 2
    ws_rtr.cell(row=fin_r, column=4, value="NOTE FINALE (/ 6.0) :").font = font_dev
    if themes:
        c_fin = ws_rtr.cell(row=fin_r, column=9, value=f"=MIN(6, MAX(1, ROUND(SUM(I{g_start+1}:I{base_r}), 2)))")
    else:
        c_fin = ws_rtr.cell(row=fin_r, column=9, value=fin_val)
    c_fin.font = Font(name="Calibri", size=13, bold=True, color="1E8449" if fin_passed else "C0392B")
    c_fin.fill = fill_ok if fin_passed else fill_miss
    ws_rtr.cell(row=fin_r, column=10, value=6.0).font = font_bold

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _safe_sheet_name(name: str, used: set) -> str:
    cleaned = re.sub(r"[\\/*?:\[\]]", "_", name).strip() or "Etudiant"
    candidate = cleaned[:31]
    idx = 2
    while candidate in used:
        suffix = f"_{idx}"
        candidate = cleaned[: 31 - len(suffix)] + suffix
        idx += 1
    used.add(candidate)
    return candidate


def export_fast_all_in_one_excel(
    reports: List[StudentGradingReport],
    exam_profile: ExamProfile,
) -> bytes:
    """
    Fast Consolidated All-in-One Excel Export (_TOUT_Correction_<id>.xlsx):
      1. 'Notes & Synthèse': Class gradebook with live Excel formulas (=AVERAGE, =MEDIAN, =COUNTIF) + theme columns
      2. 'Erreurs Classe': Ranked class failure hotspots per config line so teacher spots recurring errors
      3. One compact combined sheet per student with Rtr + sw line-by-line matrices & =SUM() totals
    """
    wb = Workbook()

    hdr_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    sub_fill = PatternFill(start_color="314B58", end_color="314B58", fill_type="solid")
    ok_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    warn_fill = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    fail_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    dev_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    tot_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    font_title = Font(name="Calibri", size=14, bold=True, color="1E293B")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=10, bold=True, color="111827")
    font_mono = Font(name="Consolas", size=9)
    font_ok = Font(name="Calibri", size=10, bold=True, color="166534")
    font_fail = Font(name="Calibri", size=10, bold=True, color="991B1B")
    thin = Side(style="thin", color="CBD5E1")
    border_all = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ==========================================================================
    # SHEET 1: NOTES & SYNTHÈSE (COPY-PASTE READY + LIVE EXCEL FORMULAS)
    # ==========================================================================
    ws_notes = wb.active
    ws_notes.title = "Notes & Synthèse"
    ws_notes["A1"] = f"HEG Genève — Synthèse Rapide : {exam_profile.title}"
    ws_notes["A1"].font = font_title
    ws_notes["A2"] = f"Examen ID : {exam_profile.id} | Étudiants corrigés : {len(reports)}"

    sample_themes = (reports[0].matrix_grid or {}).get("theme_breakdown", []) if reports else []
    headers = (
        ["Étudiant / Binôme", "ID", "Rtr Pts", "sw Pts", "Grille (%)"]
        + [str(th.get("title", f"T{i+1}"))[:28] for i, th in enumerate(sample_themes)]
        + ["Note Grille (/6.0)", "Note Barème (/6.0)", "Statut"]
    )

    hdr_row = 4
    for c_i, h_txt in enumerate(headers, start=1):
        c = ws_notes.cell(row=hdr_row, column=c_i, value=h_txt)
        c.fill = hdr_fill
        c.font = font_hdr
        c.border = border_all
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws_notes.row_dimensions[hdr_row].height = 28

    for idx_r, rep in enumerate(reports, start=5):
        mg = rep.matrix_grid or {}
        rtr_t = mg.get("rtr_sheet", {}).get("totals", {})
        sw_t = mg.get("sw_sheet", {}).get("totals", {})
        rtr_obt = round(sum(float(v.get("obt", 0.0)) for v in rtr_t.values()), 1)
        rtr_max = round(sum(float(v.get("max", 0.0)) for v in rtr_t.values()), 1)
        sw_obt = round(sum(float(v.get("obt", 0.0)) for v in sw_t.values()), 1)
        sw_max = round(sum(float(v.get("max", 0.0)) for v in sw_t.values()), 1)
        tot_max = rtr_max + sw_max
        pct_grid = round(((rtr_obt + sw_obt) / tot_max * 100.0), 1) if tot_max > 0 else rep.percentage
        grade_grid = float(mg.get("final_grade_6", rep.swiss_grade))
        th_vals = [float(th.get("awarded", 0.0)) for th in mg.get("theme_breakdown", [])]
        while len(th_vals) < len(sample_themes):
            th_vals.append(0.0)

        row_vals = [
            rep.student_name,
            rep.student_id,
            f"{rtr_obt:.0f}/{rtr_max:.0f}",
            f"{sw_obt:.0f}/{sw_max:.0f}",
            pct_grid / 100.0,
        ] + th_vals[: len(sample_themes)] + [
            grade_grid,
            rep.swiss_grade,
            "RÉUSSI" if grade_grid >= 4.0 else "INSUFFISANT",
        ]

        for c_i, val in enumerate(row_vals, start=1):
            c = ws_notes.cell(row=idx_r, column=c_i, value=val)
            c.border = border_all
            if c_i == 5:
                c.number_format = "0.0%"
            if c_i >= 3:
                c.alignment = Alignment(horizontal="center", vertical="center")
        grade_col = len(headers) - 2
        stat_col = len(headers)
        for gc in (grade_col, stat_col):
            cell_g = ws_notes.cell(row=idx_r, column=gc)
            cell_g.fill = ok_fill if grade_grid >= 4.0 else fail_fill
            cell_g.font = font_ok if grade_grid >= 4.0 else font_fail

    if reports:
        first_r = 5
        last_r = 4 + len(reports)
        grade_col_idx = len(headers) - 2
        grade_let = get_column_letter(grade_col_idx)
        pct_let = get_column_letter(5)
        f_row = last_r + 2

        stats = [
            ("Moyenne Classe", f"=AVERAGE({pct_let}{first_r}:{pct_let}{last_r})", f"=AVERAGE({grade_let}{first_r}:{grade_let}{last_r})", "0.0%", "0.00"),
            ("Médiane Classe", f"=MEDIAN({pct_let}{first_r}:{pct_let}{last_r})", f"=MEDIAN({grade_let}{first_r}:{grade_let}{last_r})", "0.0%", "0.00"),
            ("Minimum / Maximum", f"=MIN({grade_let}{first_r}:{grade_let}{last_r})", f"=MAX({grade_let}{first_r}:{grade_let}{last_r})", "0.00", "0.00"),
            ("Taux de réussite (>= 4.0)", None, f'=COUNTIF({grade_let}{first_r}:{grade_let}{last_r}, ">=4")/COUNTA({grade_let}{first_r}:{grade_let}{last_r})', None, "0.0%"),
        ]
        for s_off, (lbl, f_pct, f_grd, fmt1, fmt2) in enumerate(stats):
            r_cur = f_row + s_off
            c_lbl = ws_notes.cell(row=r_cur, column=1, value=lbl)
            c_lbl.font = font_bold
            if f_pct is not None:
                c1 = ws_notes.cell(row=r_cur, column=5, value=f_pct)
                c1.font = font_bold
                c1.fill = tot_fill
                if fmt1:
                    c1.number_format = fmt1
            c2 = ws_notes.cell(row=r_cur, column=grade_col_idx, value=f_grd)
            c2.font = font_bold
            c2.fill = tot_fill
            if fmt2:
                c2.number_format = fmt2

    _autofit_columns(ws_notes, max_width=36)

    # ==========================================================================
    # SHEET 2: ERREURS CLASSE (FAILURE HOTSPOTS RANKED BY MISS RATE)
    # ==========================================================================
    ws_err = wb.create_sheet(title="Erreurs Classe")
    ws_err["A1"] = "Analyse des Erreurs Fréquentes de la Classe"
    ws_err["A1"].font = font_title

    hotspot_map: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for rep in reports:
        mg = rep.matrix_grid or {}
        for sh_key, sh_label in (("rtr_sheet", "Rtr"), ("sw_sheet", "sw")):
            for row in mg.get(sh_key, {}).get("rows", []):
                if row.get("row_type", "line") != "line":
                    continue
                scores = row.get("scores", {})
                if not scores:
                    continue
                r_max = sum(float(v.get("max", 0.0)) for v in scores.values())
                r_obt = sum(float(v.get("obt", 0.0)) for v in scores.values())
                if r_max <= 0:
                    continue
                cat = next(iter(scores.keys()), "")
                sig = (sh_label, str(row.get("device", "")), str(row.get("expected_cli", "")).strip())
                entry = hotspot_map.setdefault(sig, {
                    "category": cat, "total": 0, "ok": 0, "failed_students": []
                })
                entry["total"] += 1
                if r_obt >= r_max:
                    entry["ok"] += 1
                else:
                    entry["failed_students"].append(rep.student_name)

    err_headers = ["Feuille", "Équipement", "Catégorie", "Commande Attendue", "Échecs", "Total", "Taux d'échec", "Étudiants en difficulté"]
    for c_i, h_txt in enumerate(err_headers, start=1):
        c = ws_err.cell(row=3, column=c_i, value=h_txt)
        c.fill = sub_fill
        c.font = font_hdr
        c.border = border_all

    ranked = sorted(
        hotspot_map.items(),
        key=lambda item: (len(item[1]["failed_students"]) / max(item[1]["total"], 1), len(item[1]["failed_students"])),
        reverse=True,
    )
    for r_idx, ((sh_lbl, dev_n, cli_txt), info) in enumerate(ranked, start=4):
        n_fail = len(info["failed_students"])
        n_tot = info["total"]
        fail_pct = n_fail / max(n_tot, 1)
        vals = [sh_lbl, dev_n, info["category"], cli_txt, n_fail, n_tot, fail_pct, ", ".join(info["failed_students"])]
        for c_i, val in enumerate(vals, start=1):
            c = ws_err.cell(row=r_idx, column=c_i, value=val)
            c.border = border_all
            if c_i == 4:
                c.font = font_mono
            if c_i == 7:
                c.number_format = "0.0%"
                c.fill = fail_fill if fail_pct >= 0.5 else (warn_fill if fail_pct >= 0.25 else ok_fill)

    _autofit_columns(ws_err, max_width=52)

    # ==========================================================================
    # SHEETS 3+: ONE COMPACT COMBINED MATRIX SHEET PER STUDENT
    # ==========================================================================
    used_sheet_names = {"Notes & Synthèse", "Erreurs Classe"}
    for rep in reports:
        sh_name = _safe_sheet_name(rep.student_name, used_sheet_names)
        ws = wb.create_sheet(title=sh_name)
        mg = rep.matrix_grid or {}
        grade_grid = float(mg.get("final_grade_6", rep.swiss_grade))

        ws["A1"] = f"Correction Détaillée — {rep.student_name} ({rep.student_id})"
        ws["A1"].font = font_title
        ws["A2"] = f"Note Grille : {grade_grid:.2f} / 6.0  |  {'RÉUSSI' if grade_grid >= 4.0 else 'INSUFFISANT'}"
        ws["A2"].font = font_ok if grade_grid >= 4.0 else font_fail

        st_hdrs = ["Feuille", "Équipement", "Attendu (Référence)", "Rendu Étudiant", "Catégorie", "Max", "Obtenu", "Remarque"]
        for c_i, h_txt in enumerate(st_hdrs, start=1):
            c = ws.cell(row=4, column=c_i, value=h_txt)
            c.fill = hdr_fill
            c.font = font_hdr
            c.border = border_all

        cur_r = 5
        for sh_key, sh_label in (("rtr_sheet", "Rtr"), ("sw_sheet", "sw")):
            for row in mg.get(sh_key, {}).get("rows", []):
                rtype = row.get("row_type", "line")
                if rtype == "device_header":
                    c_d = ws.cell(row=cur_r, column=1, value=sh_label)
                    c_e = ws.cell(row=cur_r, column=2, value=row.get("device", ""))
                    c_x = ws.cell(row=cur_r, column=3, value=row.get("expected_cli", ""))
                    c_s = ws.cell(row=cur_r, column=4, value=row.get("student_cli", ""))
                    for cell in (c_d, c_e, c_x, c_s):
                        cell.fill = dev_fill
                        cell.font = font_bold
                    cur_r += 1
                    continue

                scores = row.get("scores", {})
                cat = next(iter(scores.keys()), "")
                sc_max = float(scores[cat].get("max", 0.0)) if cat else 0.0
                sc_obt = float(scores[cat].get("obt", 0.0)) if cat else 0.0
                st = row.get("status", "neutral")

                vals = [
                    sh_label,
                    row.get("device", ""),
                    row.get("expected_cli", ""),
                    row.get("student_cli", ""),
                    cat,
                    sc_max if cat else "",
                    sc_obt if cat else "",
                    row.get("comment", ""),
                ]
                for c_i, val in enumerate(vals, start=1):
                    cell = ws.cell(row=cur_r, column=c_i, value=val)
                    cell.border = border_all
                    if c_i in (3, 4):
                        cell.font = font_mono
                    if c_i in (6, 7):
                        cell.alignment = Alignment(horizontal="center")
                if st == "ok" and scores:
                    ws.cell(row=cur_r, column=4).fill = ok_fill
                    ws.cell(row=cur_r, column=7).fill = ok_fill
                elif st == "partial":
                    ws.cell(row=cur_r, column=4).fill = warn_fill
                    ws.cell(row=cur_r, column=7).fill = warn_fill
                elif st == "missing" and scores:
                    ws.cell(row=cur_r, column=4).fill = fail_fill
                    ws.cell(row=cur_r, column=7).fill = fail_fill
                cur_r += 1

        if cur_r > 5:
            tot_r = cur_r + 1
            ws.cell(row=tot_r, column=5, value="Total Grille :").font = font_bold
            cm = ws.cell(row=tot_r, column=6, value=f"=SUM(F5:F{cur_r-1})")
            co = ws.cell(row=tot_r, column=7, value=f"=SUM(G5:G{cur_r-1})")
            cm.font = font_bold
            co.font = font_bold
            cm.fill = tot_fill
            co.fill = tot_fill

        _autofit_columns(ws, max_width=46)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()



