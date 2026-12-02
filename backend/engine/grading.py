"""
Grading Orchestrator & Swiss Federal Barème Calculator.
"""

import math
from typing import Any, Dict, List, Tuple
from core.models import (
    ExamProfile,
    SwissBaremeConfig,
    StudentGradingReport,
    CriterionEvaluation,
    ParsedDevice,
)
from parsers.cisco_parser import split_submission_into_device_chunks, parse_device_text
from engine.dynamic_addressing import analyze_student_subnets
from engine.topology_builder import build_reconstructed_topology
from engine.rule_evaluator import evaluate_criterion
from engine.config_generator import generate_expected_configs_for_submission
from engine.line_comparator import build_device_line_comparisons
from engine.matrix_grid_builder import (
    build_student_matrix_grid,
    recompute_matrix_grid_ponderation,
)


def _canonicalize_device_hostname(raw_name: str, exam_profile: ExamProfile) -> str:
    """
    Maps student device hostnames or filenames (e.g. 'EDGE', 'RTR-3', 'tr-3', 'sw-41', 'Rtr-5_running-config')
    to the canonical ExpectedDeviceSpec hostname in the ExamProfile.
    """
    cleaned = raw_name.strip()
    for suffix in ("_running-config", "-running-config", "_startup-config", "-config", "_config", "_pkt"):
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[: -len(suffix)].strip()

    low = cleaned.lower()
    # Direct case-insensitive match with expected devices
    for exp in exam_profile.expected_devices:
        if exp.hostname.lower() == low:
            return exp.hostname

    # Normalized alphanumeric match (e.g. 'rtr3' -> 'Rtr-3', 'sw41' -> 'Sw-41', 'tr-3' -> 'Rtr-3')
    norm = low.replace("-", "").replace("_", "").replace(" ", "")
    if norm == "tr3":
        norm = "rtr3"
    for exp in exam_profile.expected_devices:
        exp_norm = exp.hostname.lower().replace("-", "").replace("_", "").replace(" ", "")
        if norm == exp_norm:
            return exp.hostname

    return cleaned


def compute_swiss_grade(points: float, max_points: float, bareme: SwissBaremeConfig) -> float:
    """
    Computes the Swiss grade on a 1.0 - 6.0 scale.
    - If pass_threshold_pct == 50.0 (or scale_type == 'linear' with 50%):
        raw_grade = 1.0 + 5.0 * (points / max_points)
    - If pass_threshold_pct != 50.0 (e.g. 60% = 4.0 piecewise linear):
        below threshold: 1.0 -> 4.0 linearly from 0% to threshold%
        above threshold: 4.0 -> 6.0 linearly from threshold% to 100%
    Then rounds to the nearest step (0.1, 0.25, 0.5, or 0.01) using standard half-up rounding.
    """
    if max_points <= 0:
        return bareme.min_grade

    ratio = max(0.0, min(1.0, points / max_points))
    pct = ratio * 100.0
    thresh = bareme.pass_threshold_pct

    if abs(thresh - 50.0) < 1e-6 or bareme.scale_type == "linear" and abs(thresh - 50.0) < 1e-6:
        raw = 1.0 + 5.0 * ratio
    else:
        # Piecewise linear with pass grade 4.0 at thresh%
        if pct <= thresh:
            raw = 1.0 + 3.0 * (pct / max(1.0, thresh))
        else:
            raw = 4.0 + 2.0 * ((pct - thresh) / max(1.0, 100.0 - thresh))

    raw = max(bareme.min_grade, min(bareme.max_grade, raw))
    step = bareme.rounding_step or 0.1
    # Standard commercial half-up rounding (e.g., 4.25 with step 0.5 -> 4.5)
    steps_count = math.floor((raw / step) + 0.5 + 1e-9)
    rounded = round(steps_count * step, 2)
    return max(bareme.min_grade, min(bareme.max_grade, rounded))


def grade_student_submission(
    student_id: str,
    student_name: str,
    files: List[Tuple[str, str]],
    exam_profile: ExamProfile,
) -> StudentGradingReport:
    """
    Full pipeline to grade a student's submission files against an ExamProfile.
    """
    chunks = split_submission_into_device_chunks(files)
    devices: Dict[str, ParsedDevice] = {}

    canon_chunks = {_canonicalize_device_hostname(k, exam_profile) for k in chunks.keys()}
    for dev_hint, (src_files, raw_txt) in chunks.items():
        parsed = parse_device_text(dev_hint, raw_txt, src_files)
        hint_canon = _canonicalize_device_hostname(dev_hint, exam_profile)
        host_canon = _canonicalize_device_hostname(parsed.hostname or dev_hint, exam_profile)
        if (
            not parsed.hostname
            or parsed.hostname.lower() in ("switch", "router")
            or (hint_canon != host_canon and host_canon in canon_chunks)
        ):
            canon_name = hint_canon
        else:
            canon_name = host_canon
        parsed.hostname = canon_name
        devices[canon_name] = parsed

    discovered_subnets, global_warnings = analyze_student_subnets(devices)
    topology = build_reconstructed_topology(devices, exam_profile)
    generated_expected = generate_expected_configs_for_submission(exam_profile, devices)
    line_comparisons = build_device_line_comparisons(exam_profile, devices, generated_expected)
    matrix_grid_obj = build_student_matrix_grid(exam_profile, devices)

    evaluations: List[CriterionEvaluation] = []
    section_totals: Dict[str, Dict[str, float]] = {}

    total_awarded = 0.0
    total_max = 0.0

    if exam_profile.criteria and not (
        exam_profile.reference_configs and exam_profile.id not in ("64-21_cc1", "2026_cc1_6421_1110")
    ):
        for crit in exam_profile.criteria:
            if not crit.enabled:
                continue
            ev = evaluate_criterion(crit, devices, topology)
            evaluations.append(ev)
            total_awarded += ev.awarded_points
            total_max += ev.max_points

            if crit.section not in section_totals:
                section_totals[crit.section] = {"awarded": 0.0, "max": 0.0}
            section_totals[crit.section]["awarded"] = round(
                section_totals[crit.section]["awarded"] + ev.awarded_points, 2
            )
            section_totals[crit.section]["max"] = round(
                section_totals[crit.section]["max"] + ev.max_points, 2
            )

        total_awarded = round(total_awarded, 2)
        total_max = round(total_max, 2)
        pct = round((total_awarded / total_max * 100.0), 1) if total_max > 0 else 0.0
        swiss_grade = compute_swiss_grade(total_awarded, total_max, exam_profile.bareme)
    else:
        # Standalone Reference-Driven Mode: synchronize evaluations & Swiss grade from Matrix Grid
        evaluations, section_totals, total_awarded, total_max, pct, swiss_grade = (
            _derive_summary_from_matrix_grid(matrix_grid_obj.model_dump())
        )

    # Summarize detected room or primary block
    detected_blocks = []
    for ds in discovered_subnets:
        if ds.heg_table_id:
            detected_blocks.append(f"{ds.heg_table_id} ({ds.subnet_cidr})")
        elif ds.prefixlen <= 27 and ds.network != "172.16.0.0":
            detected_blocks.append(ds.subnet_cidr)
    detected_summary = ", ".join(detected_blocks[:4]) if detected_blocks else "Aucun sous-réseau LAN détecté"

    return StudentGradingReport(
        student_id=student_id,
        student_name=student_name,
        exam_id=exam_profile.id,
        exam_title=exam_profile.title,
        total_points=total_awarded,
        max_points=total_max,
        percentage=pct,
        swiss_grade=swiss_grade,
        passed=swiss_grade >= 4.0,
        detected_room_or_block=detected_summary,
        evaluations=evaluations,
        section_totals=section_totals,
        devices=devices,
        topology=topology,
        warnings=global_warnings,
        generated_expected_configs=generated_expected,
        device_line_comparisons=line_comparisons,
        matrix_grid=matrix_grid_obj.model_dump(),
    )


def recalculate_report_with_overrides(
    report: StudentGradingReport,
    exam_profile: ExamProfile,
    overrides: Dict[str, Dict[str, object]],
) -> StudentGradingReport:
    """
    Applies manual teacher point overrides or comments to an existing report
    and recomputes totals and Swiss Federal grade.
    """
    total_awarded = 0.0
    total_max = 0.0
    section_totals: Dict[str, Dict[str, float]] = {}

    for ev in report.evaluations:
        if ev.criterion_id in overrides:
            ov = overrides[ev.criterion_id]
            if "awarded_points" in ov and ov["awarded_points"] is not None:
                ev.awarded_points = max(0.0, min(ev.max_points, float(ov["awarded_points"])))
                ev.status = "manual_override"
            if "teacher_comment" in ov:
                ev.teacher_comment = str(ov["teacher_comment"]) if ov["teacher_comment"] else None

        total_awarded += ev.awarded_points
        total_max += ev.max_points
        if ev.section not in section_totals:
            section_totals[ev.section] = {"awarded": 0.0, "max": 0.0}
        section_totals[ev.section]["awarded"] = round(section_totals[ev.section]["awarded"] + ev.awarded_points, 2)
        section_totals[ev.section]["max"] = round(section_totals[ev.section]["max"] + ev.max_points, 2)

    report.total_points = round(total_awarded, 2)
    report.max_points = round(total_max, 2)
    report.percentage = round((total_awarded / total_max * 100.0), 1) if total_max > 0 else 0.0
    report.swiss_grade = compute_swiss_grade(report.total_points, report.max_points, exam_profile.bareme)
    report.passed = report.swiss_grade >= 4.0
    report.section_totals = section_totals
    return report


def _derive_summary_from_matrix_grid(
    matrix_grid: Dict[str, Any],
) -> Tuple[List[CriterionEvaluation], Dict[str, Dict[str, float]], float, float, float, float]:
    """Derives evaluations, section_totals, points, pct, and swiss_grade from a StudentMatrixGrid dict."""
    rtr_totals = matrix_grid.get("rtr_sheet", {}).get("totals", {})
    sw_totals = matrix_grid.get("sw_sheet", {}).get("totals", {})

    total_awarded = round(
        sum(float(v.get("obt", 0.0)) for v in rtr_totals.values())
        + sum(float(v.get("obt", 0.0)) for v in sw_totals.values()),
        2,
    )
    total_max = round(
        sum(float(v.get("max", 0.0)) for v in rtr_totals.values())
        + sum(float(v.get("max", 0.0)) for v in sw_totals.values()),
        2,
    )
    pct = round((total_awarded / total_max * 100.0), 1) if total_max > 0 else 0.0
    swiss_grade = float(matrix_grid.get("final_grade_6", 1.0))

    evaluations: List[CriterionEvaluation] = []
    section_totals: Dict[str, Dict[str, float]] = {}

    for idx, th in enumerate(matrix_grid.get("theme_breakdown", [])):
        th_title = str(th.get("title", f"Thème {idx + 1}"))
        th_awarded = float(th.get("awarded", 0.0))
        th_max = float(th.get("max", 1.25))
        th_details = str(th.get("details", ""))
        ratio = (th_awarded / th_max) if th_max > 0 else 0.0
        status = "pass" if ratio >= 0.85 else ("partial" if ratio >= 0.4 else "fail")
        evaluations.append(CriterionEvaluation(
            criterion_id=str(th.get("id", f"theme_{idx + 1}")),
            section="Pondération Thèmes",
            title=th_title,
            max_points=round(th_max, 2),
            awarded_points=round(th_awarded, 2),
            status=status,
            feedback=[th_details] if th_details else [],
            evidence_lines=[],
        ))

    for sheet_prefix, tots in (("Rtr", rtr_totals), ("sw", sw_totals)):
        for cat, val in tots.items():
            c_max = float(val.get("max", 0.0))
            c_obt = float(val.get("obt", 0.0))
            if c_max <= 0:
                continue
            sec_name = f"{sheet_prefix}: {cat}"
            section_totals[sec_name] = {"awarded": round(c_obt, 2), "max": round(c_max, 2)}

    return evaluations, section_totals, total_awarded, total_max, pct, swiss_grade


def recalculate_reports_with_ponderation(
    reports: Dict[str, StudentGradingReport],
    exam_profile: ExamProfile,
) -> Dict[str, StudentGradingReport]:
    """
    Live-recomputes matrix_grid (and grades for standalone/matrix-driven exams)
    across all cached StudentGradingReport instances matching exam_profile.id.
    """
    for rep in reports.values():
        if rep.exam_id != exam_profile.id or not rep.matrix_grid:
            continue
        updated_grid = recompute_matrix_grid_ponderation(rep.matrix_grid, exam_profile.ponderation)
        rep.matrix_grid = updated_grid
        new_grade = float(updated_grid.get("final_grade_6", rep.swiss_grade))
        rep.swiss_grade = new_grade
        rep.passed = new_grade >= 4.0
        if not exam_profile.criteria or (
            exam_profile.reference_configs and exam_profile.id not in ("64-21_cc1", "2026_cc1_6421_1110")
        ):
            evals, sec_tots, tot_aw, tot_mx, pct, _ = _derive_summary_from_matrix_grid(updated_grid)
            rep.evaluations = evals
            rep.section_totals = sec_tots
            rep.total_points = tot_aw
            rep.max_points = tot_mx
            rep.percentage = pct
    return reports


