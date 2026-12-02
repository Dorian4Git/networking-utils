"""
FastAPI Backend for the HEG Genève Cisco Network Auto-Corrector & Topology Visualizer.
"""

import io
import os
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Any
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from core.heg_norms import HegNorms
from core.exam_store import load_all_saved_profiles, save_exam_profile, delete_saved_exam_profile
from core.models import ExamProfile, StudentGradingReport, SwissBaremeConfig, MatrixPonderationConfig
from presets.default_profiles import get_default_exam_profiles
from samples.sample_submissions import SAMPLE_SUBMISSIONS
from engine.grading import (
    grade_student_submission,
    recalculate_report_with_overrides,
    recalculate_reports_with_ponderation,
    compute_swiss_grade,
)
from engine.config_generator import generate_expected_configs_for_submission
from engine.exam_builder import build_exam_profile_from_reference, autocomplete_exam_profile
from engine.matrix_grid_builder import default_cc1_ponderation
from exporters.excel_exporter import (
    export_reports_to_excel,
    export_student_rivero_style_excel,
    export_fast_all_in_one_excel,
)
from parsers.pkt_parser import extract_configs_from_pkt_bytes

DEFAULT_REAL_SUBMISSIONS_FOLDER = (
    r"C:\Users\doria\OneDrive\Documents\JOB\HEG\Assistant\2026-2027\Automne\64-21\CC1\Rendu_CC1_64-21_20261110"
)

app = FastAPI(
    title="HEG Genève — Cisco Auto-Corrector & Topology Engine",
    version="1.0.0",
    description="Correcteur automatique de configurations Cisco IOS, reconstructeur de topologie et barème fédéral suisse.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _init_exam_profiles() -> Dict[str, ExamProfile]:
    profiles = get_default_exam_profiles()
    for pid, prof in profiles.items():
        if prof.ponderation is None and pid in ("2026_cc1_6421_1110", "64-21_cc1"):
            prof.ponderation = default_cc1_ponderation()
    saved = load_all_saved_profiles()
    profiles.update(saved)
    return profiles


# Active exam profiles (presets + disk-persisted JSON profiles) and graded reports
EXAM_PROFILES: Dict[str, ExamProfile] = _init_exam_profiles()
GRADED_REPORTS: Dict[str, StudentGradingReport] = {}


class RawGradeRequest(BaseModel):
    student_id: str = "ETU-001"
    student_name: str = "Étudiant Test"
    exam_id: str = "64-21_cc1"
    filename: str = "running-config.txt"
    raw_text: str


class OverrideRequest(BaseModel):
    exam_id: str
    overrides: Dict[str, Dict[str, Any]]


class LocalFolderGradeRequest(BaseModel):
    folder_path: str = DEFAULT_REAL_SUBMISSIONS_FOLDER
    exam_id: str = "2026_cc1_6421_1110"


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "HEG Cisco Auto-Corrector API"}


# ==============================================================================
# HEG NORMS & SUBNET CALCULATOR ENDPOINTS
# ==============================================================================

@app.get("/api/norms")
def get_all_heg_norms():
    data = HegNorms.load_data()
    return {
        "metadata": data.get("metadata", {}),
        "infrastructure_services": HegNorms.get_infrastructure_services(),
        "enterprise_norms": HegNorms.get_enterprise_norms(),
        "allocation_plan_by_mask": data.get("allocation_plan_by_mask", {}),
        "rooms": data.get("rooms", {}),
    }


@app.get("/api/norms/allocate")
def allocate_heg_subnet(cidr: str = "10.136.8.0/26"):
    try:
        return HegNorms.allocate_ips(cidr)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/norms/subnet/{subnet_id}")
def get_heg_subnet_by_id(subnet_id: str):
    res = HegNorms.get_subnet(subnet_id)
    if not res:
        raise HTTPException(status_code=404, detail=f"Sous-réseau HEG '{subnet_id}' introuvable.")
    alloc = HegNorms.allocate_ips(f"{res['network']}{res['prefix']}")
    return {"subnet": res, "allocation": alloc}


# ==============================================================================
# EXAM PROFILES & RUBRIC CONFIGURATION ENDPOINTS
# ==============================================================================

@app.get("/api/profiles", response_model=List[ExamProfile])
def list_exam_profiles():
    return list(EXAM_PROFILES.values())


@app.get("/api/profiles/{profile_id}", response_model=ExamProfile)
def get_exam_profile(profile_id: str):
    if profile_id not in EXAM_PROFILES:
        raise HTTPException(status_code=404, detail=f"Profil d'examen '{profile_id}' introuvable.")
    return EXAM_PROFILES[profile_id]


@app.put("/api/profiles/{profile_id}", response_model=ExamProfile)
def update_exam_profile(profile_id: str, updated: ExamProfile):
    EXAM_PROFILES[profile_id] = updated
    save_exam_profile(updated)
    # Re-evaluate any already loaded reports for this exam so changes to points/barème/ref configs reflect immediately
    for rep_id, rep in list(GRADED_REPORTS.items()):
        if rep.exam_id == profile_id:
            files = [(f"{dev.hostname}.cfg", dev.raw_text) for dev in rep.devices.values()]
            if files:
                GRADED_REPORTS[rep_id] = grade_student_submission(
                    rep.student_id, rep.student_name, files, updated
                )
    return updated


@app.post("/api/profiles", response_model=ExamProfile)
def create_exam_profile(new_profile: ExamProfile):
    if new_profile.ponderation is None and not new_profile.reference_configs:
        new_profile.ponderation = default_cc1_ponderation()
    EXAM_PROFILES[new_profile.id] = new_profile
    save_exam_profile(new_profile)
    return new_profile


@app.delete("/api/profiles/{profile_id}")
def delete_exam_profile(profile_id: str):
    if profile_id not in EXAM_PROFILES:
        raise HTTPException(status_code=404, detail=f"Profil '{profile_id}' introuvable.")
    del EXAM_PROFILES[profile_id]
    delete_saved_exam_profile(profile_id)
    # Restore built-in default if it was a preset
    defaults = get_default_exam_profiles()
    restored = False
    if profile_id in defaults:
        prof = defaults[profile_id]
        if prof.ponderation is None and profile_id in ("2026_cc1_6421_1110", "64-21_cc1"):
            prof.ponderation = default_cc1_ponderation()
        EXAM_PROFILES[profile_id] = prof
        restored = True
    return {"status": "ok", "deleted": profile_id, "restored_preset": restored}


@app.post("/api/profiles/{profile_id}/reset", response_model=ExamProfile)
def reset_exam_profile(profile_id: str):
    delete_saved_exam_profile(profile_id)
    defaults = get_default_exam_profiles()
    if profile_id not in defaults:
        raise HTTPException(status_code=404, detail=f"Aucun préréglage natif pour '{profile_id}'.")
    prof = defaults[profile_id]
    if prof.ponderation is None and profile_id in ("2026_cc1_6421_1110", "64-21_cc1"):
        prof.ponderation = default_cc1_ponderation()
    EXAM_PROFILES[profile_id] = prof
    return prof


@app.post("/api/profiles/autocomplete", response_model=ExamProfile)
def autocomplete_studio_exam_profile(profile: ExamProfile):
    """
    Auto-completes ports, non-overlapping HEG subnets, DHCP pools/exclusions, routing,
    full editable reference_configs, and default ponderation for a Studio CC profile.
    """
    return autocomplete_exam_profile(profile)


@app.post("/api/profiles/import-reference", response_model=ExamProfile)
async def import_reference_exam_profile(
    exam_id: str = Form("custom_cc_import"),
    title: str = Form("CC Importé"),
    module: str = Form("Module 64-21 — HEG Genève"),
    description: str = Form(""),
    files: List[UploadFile] = File(...),
):
    """
    Imports a teacher solution (.pkt, .zip, or .txt/.cfg files) and automatically builds
    and saves a complete standalone ExamProfile with reference_configs & ponderation.
    """
    pkt_bytes: Optional[bytes] = None
    txt_files: List[tuple] = []

    for f in files:
        content = await f.read()
        fname = f.filename or "ref.txt"
        low = fname.lower()
        if low.endswith((".pkt", ".pka")):
            pkt_bytes = content
        elif low.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        zname = info.filename
                        zlow = zname.lower()
                        raw_b = zf.read(info.filename)
                        if zlow.endswith((".pkt", ".pka")) and pkt_bytes is None:
                            pkt_bytes = raw_b
                        elif zlow.endswith((".txt", ".cfg", ".conf", ".log")):
                            txt_files.append((Path(zname).name, raw_b.decode("utf-8", errors="replace")))
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Archive ZIP invalide '{fname}': {exc}")
        else:
            txt_files.append((Path(fname).name, content.decode("utf-8", errors="replace")))

    if pkt_bytes is None and not txt_files:
        raise HTTPException(status_code=400, detail="Aucun fichier .pkt ou .txt valide détecté dans l'import.")

    try:
        profile = build_exam_profile_from_reference(
            exam_id=exam_id,
            title=title,
            module=module,
            pkt_bytes=pkt_bytes,
            txt_files=txt_files or None,
            description=description,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Impossible d'analyser la référence : {exc}")

    EXAM_PROFILES[profile.id] = profile
    save_exam_profile(profile)
    return profile


@app.post("/api/profiles/{profile_id}/ponderation")
def update_profile_ponderation(profile_id: str, ponderation: MatrixPonderationConfig):
    """
    Updates the MatrixPonderationConfig (theme weights, base point, rounding step, row_max_overrides),
    persists the profile, and recalculates all loaded reports instantaneously.
    """
    if profile_id not in EXAM_PROFILES:
        raise HTTPException(status_code=404, detail=f"Profil '{profile_id}' introuvable.")
    prof = EXAM_PROFILES[profile_id]
    prof.ponderation = ponderation
    EXAM_PROFILES[profile_id] = prof
    save_exam_profile(prof)

    recalculate_reports_with_ponderation(GRADED_REPORTS, prof)
    updated_reports = [r for r in GRADED_REPORTS.values() if r.exam_id == profile_id]
    return {"profile": prof, "reports": updated_reports}


@app.post("/api/profiles/generate-configs")
def generate_reference_configs_from_profile(profile: ExamProfile):
    """
    Generates complete expected Cisco IOS `show running-config` files for all devices
    in the given ExamProfile based on its topology, links, and rubric criteria.
    """
    return generate_expected_configs_for_submission(profile, student_devices=None)


def _resolve_pkt_expected_key(p_fname: str, p_cfg: str, expected_non_ext: set[str]) -> Optional[str]:
    """Resolves a .pkt extracted (filename, config) entry to a normalized expected hostname key."""
    import re
    dev_stem = p_fname.lower().replace("_pkt.txt", "").replace("-", "").replace("_", "").replace(" ", "")
    if dev_stem in expected_non_ext:
        return dev_stem
    m = re.search(r"^\s*hostname\s+([A-Za-z0-9_\-]+)", p_cfg, re.MULTILINE | re.IGNORECASE)
    if m:
        h_norm = m.group(1).lower().replace("-", "").replace("_", "")
        if h_norm == "tr3":
            h_norm = "rtr3"
        if h_norm in expected_non_ext:
            return h_norm
    for exp_k in sorted(expected_non_ext, key=len, reverse=True):
        if dev_stem.startswith(exp_k):
            return exp_k
    return None


@app.post("/api/grade/local-folder", response_model=List[StudentGradingReport])
def grade_local_submissions_folder(req: LocalFolderGradeRequest):
    """
    Scans a local directory containing student subfolders (e.g., Rendu_CC1_64-21_20261110),
    reads all .txt/.cfg/.log files inside each student's folder, grades each student against
    the selected ExamProfile, and generates expected running-configs adapted to each student's IPs.
    """
    profile = EXAM_PROFILES.get(req.exam_id) or next(iter(EXAM_PROFILES.values()))
    root_path = Path(req.folder_path)
    if not root_path.exists() or not root_path.is_dir():
        raise HTTPException(
            status_code=404,
            detail=f"Dossier local introuvable : {req.folder_path}",
        )

    results: List[StudentGradingReport] = []
    subfolders = sorted([p for p in root_path.iterdir() if p.is_dir()])

    # Clear previous reports for this exam when loading a full class folder
    for k in list(GRADED_REPORTS.keys()):
        if GRADED_REPORTS[k].exam_id == profile.id:
            GRADED_REPORTS.pop(k, None)

    if subfolders:
        for idx, sub in enumerate(subfolders, start=1):
            student_files: List[tuple[str, str]] = []
            pkt_files: List[Path] = []
            for fpath in sorted(sub.rglob("*")):
                if fpath.is_file():
                    ext = fpath.suffix.lower()
                    if ext in (".txt", ".cfg", ".conf", ".ios", ".log"):
                        try:
                            txt = fpath.read_text(encoding="utf-8", errors="replace")
                            student_files.append((fpath.name, txt))
                        except Exception:
                            pass
                    elif ext in (".pkt", ".pka"):
                        pkt_files.append(fpath)

            # If student is missing some expected device .txt files (e.g. Rodrigues missing Sw-3 & Sw-42)
            # or only handed in a .pkt file, automatically extract missing configs from their .pkt!
            expected_non_ext = {d.hostname.lower().replace("-", "") for d in profile.expected_devices if not d.is_external}
            txt_combined_low = "\n".join(t for _, t in student_files).lower().replace("-", "")
            missing_any_dev = any(f"hostname {h}" not in txt_combined_low for h in expected_non_ext)

            if pkt_files and (not student_files or missing_any_dev):
                # Prefer the .pkt file whose name contains the student's name (or the largest modified .pkt)
                best_pkt = sorted(
                    pkt_files,
                    key=lambda p: (sub.name.lower() in p.name.lower(), p.stat().st_size),
                    reverse=True,
                )[0]
                try:
                    pkt_extracted = extract_configs_from_pkt_bytes(best_pkt.read_bytes())
                    existing_names_norm = {
                        fn.lower().split("_")[0].split(".")[0].replace("-", "") for fn, _ in student_files
                    }
                    if "tr3" in existing_names_norm:
                        existing_names_norm.add("rtr3")
                    for p_fname, p_cfg in pkt_extracted:
                        resolved_key = _resolve_pkt_expected_key(p_fname, p_cfg, expected_non_ext)
                        if resolved_key and resolved_key not in existing_names_norm and f"hostname {resolved_key}" not in txt_combined_low:
                            student_files.append((p_fname, p_cfg))
                except Exception:
                    pass

            if not student_files:
                continue
            s_id = f"CC1-{sub.name.upper()}"
            rep = grade_student_submission(
                student_id=s_id,
                student_name=sub.name,
                files=student_files,
                exam_profile=profile,
            )
            GRADED_REPORTS[rep.student_id] = rep
            results.append(rep)
    else:
        # Single student folder containing .txt files directly
        student_files = []
        for fpath in sorted(root_path.glob("*")):
            if fpath.is_file() and fpath.suffix.lower() in (".txt", ".cfg", ".conf", ".ios", ".log"):
                txt = fpath.read_text(encoding="utf-8", errors="replace")
                student_files.append((fpath.name, txt))
        if student_files:
            s_id = f"CC1-{root_path.name.upper()}"
            rep = grade_student_submission(s_id, root_path.name, student_files, profile)
            GRADED_REPORTS[rep.student_id] = rep
            results.append(rep)

    return results


# ==============================================================================
# SAMPLES & GRADING ENDPOINTS
# ==============================================================================

@app.get("/api/samples")
def list_samples():
    return [
        {
            "key": k,
            "student_id": v["student_id"],
            "student_name": v["student_name"],
            "exam_id": v["exam_id"],
            "description": v["description"],
        }
        for k, v in SAMPLE_SUBMISSIONS.items()
    ]


@app.post("/api/grade/samples-batch", response_model=List[StudentGradingReport])
def grade_all_samples(exam_id: str = "64-21_cc1"):
    profile = EXAM_PROFILES.get(exam_id) or next(iter(EXAM_PROFILES.values()))
    results: List[StudentGradingReport] = []
    for k, sample in SAMPLE_SUBMISSIONS.items():
        report = grade_student_submission(
            student_id=sample["student_id"],
            student_name=sample["student_name"],
            files=sample["files"],
            exam_profile=profile,
        )
        GRADED_REPORTS[report.student_id] = report
        results.append(report)
    return results


@app.post("/api/grade/text", response_model=StudentGradingReport)
def grade_raw_text(req: RawGradeRequest):
    profile = EXAM_PROFILES.get(req.exam_id)
    if not profile:
        raise HTTPException(status_code=404, detail=f"Profil '{req.exam_id}' introuvable.")
    report = grade_student_submission(
        student_id=req.student_id,
        student_name=req.student_name,
        files=[(req.filename, req.raw_text)],
        exam_profile=profile,
    )
    GRADED_REPORTS[report.student_id] = report
    return report


@app.post("/api/grade/upload", response_model=List[StudentGradingReport])
async def grade_uploaded_files(
    exam_id: str = Form("64-21_cc1"),
    student_id: str = Form("ETU-UPLOAD"),
    student_name: str = Form("Étudiant Upload"),
    batch_mode: bool = Form(False),
    files: List[UploadFile] = File(...),
):
    """
    Accepts one or more .txt, .cfg, .log, or .zip files.
    - If a .zip file is uploaded with subfolders per student (e.g., Moodle export),
      automatically grades each student subfolder as a separate student!
    - Otherwise combines all uploaded files for the specified student_name.
    """
    profile = EXAM_PROFILES.get(exam_id)
    if not profile:
        raise HTTPException(status_code=404, detail=f"Profil '{exam_id}' introuvable.")

    reports_out: List[StudentGradingReport] = []
    single_student_files: List[ tuple[str, str] ] = []

    for up_file in files:
        fname = up_file.filename or "config.txt"
        raw_bytes = await up_file.read()

        if fname.lower().endswith(".zip"):
            # Inspect ZIP structure
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                student_buckets: Dict[str, List[tuple[str, str]]] = {}
                for member in zf.namelist():
                    if member.endswith("/") or "__MACOSX" in member:
                        continue
                    parts = [p for p in member.split("/") if p]
                    content_str = zf.read(member).decode("utf-8", errors="replace")
                    if len(parts) >= 2:
                        folder_student = parts[0]
                        student_buckets.setdefault(folder_student, []).append((parts[-1], content_str))
                    else:
                        student_buckets.setdefault(student_name, []).append((parts[-1], content_str))

                for idx, (s_folder, s_files) in enumerate(student_buckets.items(), start=1):
                    s_id = f"ZIP-{idx:03d}"
                    rep = grade_student_submission(s_id, s_folder, s_files, profile)
                    GRADED_REPORTS[rep.student_id] = rep
                    reports_out.append(rep)
        elif fname.lower().endswith((".pkt", ".pka")):
            try:
                pkt_extracted = extract_configs_from_pkt_bytes(raw_bytes)
                expected_non_ext = {d.hostname.lower().replace("-", "").replace("_", "") for d in profile.expected_devices if not d.is_external}
                filtered_pkt = [
                    (pf, pcfg)
                    for pf, pcfg in pkt_extracted
                    if not expected_non_ext or _resolve_pkt_expected_key(pf, pcfg, expected_non_ext) is not None
                ]
                single_student_files.extend(filtered_pkt or pkt_extracted)
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Impossible de décoder le fichier .pkt : {e}")
        else:
            text_content = raw_bytes.decode("utf-8", errors="replace")
            if batch_mode and len(files) > 1:
                # Each uploaded file is a distinct student
                stem = fname.rsplit(".", 1)[0]
                s_id = f"ETU-{stem[:12].upper()}"
                rep = grade_student_submission(s_id, stem, [(fname, text_content)], profile)
                GRADED_REPORTS[rep.student_id] = rep
                reports_out.append(rep)
            else:
                single_student_files.append((fname, text_content))

    if single_student_files:
        rep = grade_student_submission(student_id, student_name, single_student_files, profile)
        GRADED_REPORTS[rep.student_id] = rep
        reports_out.append(rep)

    return reports_out


@app.get("/api/reports", response_model=List[StudentGradingReport])
def list_graded_reports():
    return list(GRADED_REPORTS.values())


@app.delete("/api/reports/{student_id}")
def delete_graded_report(student_id: str):
    GRADED_REPORTS.pop(student_id, None)
    return {"deleted": student_id}


@app.post("/api/reports/{student_id}/override", response_model=StudentGradingReport)
def override_student_report(student_id: str, req: OverrideRequest):
    if student_id not in GRADED_REPORTS:
        raise HTTPException(status_code=404, detail=f"Rapport étudiant '{student_id}' introuvable.")
    profile = EXAM_PROFILES.get(req.exam_id) or next(iter(EXAM_PROFILES.values()))
    rep = GRADED_REPORTS[student_id]
    updated = recalculate_report_with_overrides(rep, profile, req.overrides)
    GRADED_REPORTS[student_id] = updated
    return updated


@app.post("/api/export/excel")
def export_excel_endpoint(
    exam_id: str = Body("64-21_cc1", embed=True),
    student_ids: Optional[List[str]] = Body(None, embed=True),
):
    profile = EXAM_PROFILES.get(exam_id) or next(iter(EXAM_PROFILES.values()))
    if student_ids:
        target_reports = [GRADED_REPORTS[sid] for sid in student_ids if sid in GRADED_REPORTS]
    else:
        target_reports = [r for r in GRADED_REPORTS.values() if r.exam_id == profile.id] or list(GRADED_REPORTS.values())

    if not target_reports:
        # Automatically grade samples if none loaded yet
        target_reports = grade_all_samples(profile.id)

    xlsx_bytes = export_reports_to_excel(target_reports, profile)
    filename = f"Correction_HEG_{profile.id}.xlsx"
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/export/student-grid/{student_id}")
def export_single_student_rivero_grid(student_id: str):
    """
    Downloads the exact 'Grille_CC1-Pratique_<StudentName>.xlsx' workbook (Rtr & sw sheets)
    for a single student, matching 260424_Grille_CC1-Pratique_Rivero.xlsx.
    """
    if student_id not in GRADED_REPORTS:
        raise HTTPException(status_code=404, detail=f"Étudiant '{student_id}' introuvable.")
    rep = GRADED_REPORTS[student_id]
    xlsx_bytes = export_student_rivero_style_excel(rep)
    safe_name = rep.student_name.replace(" ", "_")
    filename = f"Grille_CC1-Pratique_{safe_name}.xlsx"
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/analytics/class")
def get_class_analytics(exam_id: Optional[str] = None):
    """
    Computes global class KPIs, heatmap categories per student, theme averages,
    and the most frequently missed configuration lines across the class.
    """
    reports = list(GRADED_REPORTS.values())
    if exam_id:
        reports = [r for r in reports if r.exam_id == exam_id]

    if not reports:
        return {
            "exam_id": exam_id,
            "count": 0,
            "avg_grade": 0.0,
            "median_grade": 0.0,
            "min_grade": 0.0,
            "max_grade": 0.0,
            "passed_count": 0,
            "pass_rate_pct": 0.0,
            "avg_pct": 0.0,
            "categories": [],
            "students": [],
            "top_hotspots": [],
        }

    all_cats: List[str] = []
    seen_cats = set()
    student_rows = []
    hotspot_map: Dict[tuple, Dict[str, Any]] = {}
    grades: List[float] = []
    pcts: List[float] = []

    for rep in reports:
        mg = rep.matrix_grid or {}
        rtr_t = mg.get("rtr_sheet", {}).get("totals", {})
        sw_t = mg.get("sw_sheet", {}).get("totals", {})

        cat_scores: Dict[str, Dict[str, float]] = {}
        rtr_obt = 0.0
        rtr_max = 0.0
        sw_obt = 0.0
        sw_max = 0.0

        for sh_label, tots in (("Rtr", rtr_t), ("sw", sw_t)):
            for cat_k, val in tots.items():
                key = f"{sh_label}:{cat_k}"
                c_obt = float(val.get("obt", 0.0))
                c_max = float(val.get("max", 0.0))
                c_pct = round(float(val.get("pct", 0.0)) * 100.0, 1)
                if c_max > 0 and key not in seen_cats:
                    seen_cats.add(key)
                    all_cats.append(key)
                cat_scores[key] = {"obt": c_obt, "max": c_max, "pct": c_pct}
                if sh_label == "Rtr":
                    rtr_obt += c_obt
                    rtr_max += c_max
                else:
                    sw_obt += c_obt
                    sw_max += c_max

        tot_m = rtr_max + sw_max
        grid_pct = round((rtr_obt + sw_obt) / tot_m * 100.0, 1) if tot_m > 0 else rep.percentage
        final_6 = float(mg.get("final_grade_6", rep.swiss_grade))
        grades.append(final_6)
        pcts.append(grid_pct)

        student_rows.append({
            "student_id": rep.student_id,
            "student_name": rep.student_name,
            "final_grade_6": final_6,
            "swiss_grade": rep.swiss_grade,
            "percentage": grid_pct,
            "passed": final_6 >= 4.0,
            "rtr_obt": round(rtr_obt, 1),
            "rtr_max": round(rtr_max, 1),
            "sw_obt": round(sw_obt, 1),
            "sw_max": round(sw_max, 1),
            "devices_count": len(rep.devices),
            "detected_room_or_block": rep.detected_room_or_block or "",
            "theme_scores": mg.get("theme_breakdown", []),
            "category_scores": cat_scores,
        })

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
                    "sheet": sh_label,
                    "device": str(row.get("device", "")),
                    "category": cat,
                    "expected_cli": str(row.get("expected_cli", "")).strip(),
                    "total_count": 0,
                    "fail_count": 0,
                    "failed_students": [],
                })
                entry["total_count"] += 1
                if r_obt < r_max:
                    entry["fail_count"] += 1
                    entry["failed_students"].append(rep.student_name)

    sorted_grades = sorted(grades)
    n = len(sorted_grades)
    mid = n // 2
    median_g = sorted_grades[mid] if n % 2 == 1 else round((sorted_grades[mid - 1] + sorted_grades[mid]) / 2.0, 2)
    passed_cnt = sum(1 for g in grades if g >= 4.0)

    top_hotspots = sorted(
        hotspot_map.values(),
        key=lambda h: (h["fail_count"] / max(h["total_count"], 1), h["fail_count"]),
        reverse=True,
    )[:25]
    for h in top_hotspots:
        h["fail_pct"] = round(h["fail_count"] / max(h["total_count"], 1) * 100.0, 1)

    return {
        "exam_id": exam_id,
        "count": n,
        "avg_grade": round(sum(grades) / n, 2),
        "median_grade": round(median_g, 2),
        "min_grade": round(min(grades), 2),
        "max_grade": round(max(grades), 2),
        "passed_count": passed_cnt,
        "pass_rate_pct": round(passed_cnt / n * 100.0, 1),
        "avg_pct": round(sum(pcts) / n, 1),
        "categories": all_cats,
        "students": sorted(student_rows, key=lambda s: s["student_name"].lower()),
        "top_hotspots": [h for h in top_hotspots if h["fail_count"] > 0],
    }


@app.post("/api/export/fast-all-excel")
def export_fast_all_in_one_endpoint(
    exam_id: str = Body("2026_cc1_6421_1110", embed=True),
    student_ids: Optional[List[str]] = Body(None, embed=True),
):
    """
    Fast 1-click export of ALL students into a single consolidated Excel workbook
    (_TOUT_Correction_<id>.xlsx) with 'Notes & Synthèse' (=AVERAGE/=MEDIAN/=COUNTIF),
    'Erreurs Classe', and one combined Rtr+sw correction tab per student.
    """
    profile = EXAM_PROFILES.get(exam_id) or next(iter(EXAM_PROFILES.values()))
    if student_ids:
        target_reports = [GRADED_REPORTS[sid] for sid in student_ids if sid in GRADED_REPORTS]
    else:
        target_reports = [r for r in GRADED_REPORTS.values() if r.exam_id == profile.id] or list(GRADED_REPORTS.values())

    if not target_reports:
        target_reports = grade_all_samples(profile.id)

    xlsx_bytes = export_fast_all_in_one_excel(target_reports, profile)
    filename = f"_TOUT_Correction_{profile.id}.xlsx"
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class SaveToFolderRequest(BaseModel):
    exam_id: str = "2026_cc1_6421_1110"
    folder_path: str
    student_ids: Optional[List[str]] = None
    include_individual: bool = True
    include_consolidated: bool = True


@app.post("/api/export/save-to-folder")
def save_all_excel_to_folder(req: SaveToFolderRequest):
    """
    Writes the consolidated _TOUT_Correction workbook, _Synthese_Classe, and individual
    Grille_<StudentName>.xlsx files directly into a target local folder on disk.
    """
    profile = EXAM_PROFILES.get(req.exam_id) or next(iter(EXAM_PROFILES.values()))
    if req.student_ids:
        target_reports = [GRADED_REPORTS[sid] for sid in req.student_ids if sid in GRADED_REPORTS]
    else:
        target_reports = [r for r in GRADED_REPORTS.values() if r.exam_id == profile.id] or list(GRADED_REPORTS.values())

    if not target_reports:
        raise HTTPException(status_code=400, detail="Aucun étudiant corrigé à exporter.")

    dest = Path(req.folder_path.strip())
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Impossible de créer/accéder au dossier '{req.folder_path}': {exc}")

    written: List[str] = []
    if req.include_consolidated:
        all_name = f"_TOUT_Correction_{profile.id}.xlsx"
        (dest / all_name).write_bytes(export_fast_all_in_one_excel(target_reports, profile))
        written.append(all_name)

        syn_name = f"_Synthese_Classe_{profile.id}.xlsx"
        (dest / syn_name).write_bytes(export_reports_to_excel(target_reports, profile))
        written.append(syn_name)

    if req.include_individual:
        for rep in target_reports:
            safe_name = rep.student_name.replace(" ", "_").replace("/", "_")
            fname = f"Grille_{profile.id}_{safe_name}.xlsx"
            (dest / fname).write_bytes(export_student_rivero_style_excel(rep))
            written.append(fname)

    return {
        "status": "ok",
        "saved_folder": str(dest),
        "count": len(written),
        "files_written": written,
    }


@app.post("/api/export/all-student-grids-zip")
def export_all_student_rivero_grids_zip(
    exam_id: str = Body("2026_cc1_6421_1110", embed=True),
    student_ids: Optional[List[str]] = Body(None, embed=True),
):
    """
    Exports a ZIP archive containing one 'Grille_<Nom>.xlsx' (Rtr & sw sheets)
    for every graded student in the class, plus _TOUT_Correction and global summary!
    """
    profile = EXAM_PROFILES.get(exam_id) or next(iter(EXAM_PROFILES.values()))
    if student_ids:
        target_reports = [GRADED_REPORTS[sid] for sid in student_ids if sid in GRADED_REPORTS]
    else:
        target_reports = [r for r in GRADED_REPORTS.values() if r.exam_id == profile.id] or list(GRADED_REPORTS.values())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rep in target_reports:
            safe_name = rep.student_name.replace(" ", "_").replace("/", "_")
            xlsx_b = export_student_rivero_style_excel(rep)
            zf.writestr(f"Grille_{profile.id}_{safe_name}.xlsx", xlsx_b)
        if target_reports:
            all_b = export_fast_all_in_one_excel(target_reports, profile)
            zf.writestr(f"_TOUT_Correction_{profile.id}.xlsx", all_b)
            summary_b = export_reports_to_excel(target_reports, profile)
            zf.writestr(f"_Synthese_Classe_{profile.id}.xlsx", summary_b)

    return StreamingResponse(
        io.BytesIO(buf.getvalue()),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="Correction_Grilles_{profile.id}.zip"'},
    )


