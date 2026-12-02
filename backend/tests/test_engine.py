"""
Automated tests for the HEG Genève Cisco Auto-Corrector backend:
  - Interface normalization and range expansion
  - Multi-device log splitting & Cisco IOS running-config / show parsing
  - Dynamic student subnet discovery & HEG offset validation
  - Topology reconstruction & TikZ generation
  - Grading accuracy on reference, dynamic-subnet, and flawed submissions
  - Swiss Federal Barème calculation & Excel (.xlsx) export
"""

import io
import os
import sys
import openpyxl
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from main import app
from core.models import SwissBaremeConfig
from parsers.interface_utils import normalize_interface_name, expand_interface_range
from engine.grading import compute_swiss_grade, grade_student_submission
from presets.default_profiles import get_default_exam_profiles
from samples.sample_submissions import SAMPLE_SUBMISSIONS


client = TestClient(app)


def test_interface_normalization_and_range():
    assert normalize_interface_name("g0/0") == ("GigabitEthernet0/0", "Gi0/0")
    assert normalize_interface_name("Fa0/1/0") == ("FastEthernet0/1/0", "Fa0/1/0")
    assert normalize_interface_name("vlan 1") == ("Vlan1", "Vl1")

    expanded = expand_interface_range("FastEthernet0/10 - 12")
    assert len(expanded) == 3
    assert expanded[0] == ("FastEthernet0/10", "Fa0/10")
    assert expanded[2] == ("FastEthernet0/12", "Fa0/12")


def test_swiss_bareme_calculations():
    b_linear = SwissBaremeConfig(scale_type="linear", pass_threshold_pct=50.0, rounding_step=0.1)
    assert compute_swiss_grade(100, 100, b_linear) == 6.0
    assert compute_swiss_grade(0, 100, b_linear) == 1.0
    assert compute_swiss_grade(50, 100, b_linear) == 3.5

    b_half = SwissBaremeConfig(scale_type="linear", pass_threshold_pct=50.0, rounding_step=0.5)
    assert compute_swiss_grade(85, 100, b_half) == 5.5  # 1 + 4.25 = 5.25 -> 5.5

    b_thresh60 = SwissBaremeConfig(scale_type="threshold", pass_threshold_pct=60.0, rounding_step=0.1)
    assert compute_swiss_grade(60, 100, b_thresh60) == 4.0
    assert compute_swiss_grade(80, 100, b_thresh60) == 5.0


def test_grade_alice_exemplary_submission():
    profiles = get_default_exam_profiles()
    cc1 = profiles["64-21_cc1"]
    alice = SAMPLE_SUBMISSIONS["student_alice_perfect"]

    report = grade_student_submission(
        alice["student_id"], alice["student_name"], alice["files"], cc1
    )
    assert report.total_points == 100.0
    assert report.swiss_grade == 6.0
    assert report.passed is True
    assert len(report.devices) == 8  # R-EDGE, R1..R4, SW1..SW3
    assert "\\begin{tikzpicture}" in report.topology.tikz_code


def test_grade_lucas_dynamic_subnets_submission():
    """
    Verifies that when a student chooses 10.50.x.y/26 instead of 10.10.x.y/26,
    the engine dynamically validates their DHCP pools, relay helper, and HEG exclusions,
    while catching their actual errors (Option 82 missing, SW1 at .2, R3 missing passive-interface).
    """
    profiles = get_default_exam_profiles()
    cc1 = profiles["64-21_cc1"]
    lucas = SAMPLE_SUBMISSIONS["student_lucas_dynamic"]

    report = grade_student_submission(
        lucas["student_id"], lucas["student_name"], lucas["files"], cc1
    )
    eval_map = {e.criterion_id: e for e in report.evaluations}

    # Dynamic checks that MUST pass even though Lucas used 10.50.x.y and 192.168.200.0/30:
    assert eval_map["c2_transit_addr"].status == "pass"
    assert eval_map["c2_def_route"].status == "pass"
    assert eval_map["c4_dhcp_excl"].status == "pass"
    assert eval_map["c4_pool_prod"].status == "pass"
    assert eval_map["c4_dhcp_relay"].status == "pass"
    assert eval_map["c4_pool_agence"].status == "pass"

    # Specific errors caught:
    assert eval_map["c5_opt82"].status == "fail"  # Missing no ip dhcp snooping information option
    assert eval_map["c3_passive"].status == "partial"  # Missing passive-interface on R3
    assert eval_map["c4_sw_heg"].status == "partial"  # SW1 IP .2 outside N+4..N+7
    assert 85.0 <= report.total_points <= 95.0
    assert report.passed is True


def test_grade_marc_flawed_submission():
    profiles = get_default_exam_profiles()
    cc1 = profiles["64-21_cc1"]
    marc = SAMPLE_SUBMISSIONS["student_marc_errors"]

    report = grade_student_submission(
        marc["student_id"], marc["student_name"], marc["files"], cc1
    )
    eval_map = {e.criterion_id: e for e in report.evaluations}
    assert eval_map["c1_redist"].status == "fail"  # Missing redistribute static
    assert report.passed is False
    # Check that SW3 is flagged as missing in topology
    missing_nodes = [n for n in report.topology.nodes if n.is_missing]
    assert any(n.id == "SW3" for n in missing_nodes)


def test_api_endpoints_and_excel_export():
    res_health = client.get("/api/health")
    assert res_health.status_code == 200

    res_batch = client.post("/api/grade/samples-batch?exam_id=64-21_cc1")
    assert res_batch.status_code == 200
    reports = res_batch.json()
    assert len(reports) == 3

    res_xlsx = client.post("/api/export/excel", json={"exam_id": "64-21_cc1"})
    assert res_xlsx.status_code == 200
    assert res_xlsx.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert len(res_xlsx.content) > 5000


def test_real_cc1_20261110_submissions():
    """
    Tests grading the 12 real student submissions from yesterday's CC1 (2026-11-10)
    and verifies expected running-config auto-generation.
    """
    from main import DEFAULT_REAL_SUBMISSIONS_FOLDER
    if not os.path.exists(DEFAULT_REAL_SUBMISSIONS_FOLDER):
        pytest.skip("Real submissions folder not mounted on this machine")

    res = client.post(
        "/api/grade/local-folder",
        json={"folder_path": DEFAULT_REAL_SUBMISSIONS_FOLDER, "exam_id": "2026_cc1_6421_1110"},
    )
    assert res.status_code == 200
    reports = res.json()
    assert len(reports) == 12

    for rep in reports:
        assert "generated_expected_configs" in rep
        assert len(rep["generated_expected_configs"]) >= 9
        assert "Rtr-5" in rep["generated_expected_configs"]
        assert "hostname Rtr-5" in rep["generated_expected_configs"]["Rtr-5"]
        assert "matrix_grid" in rep and rep["matrix_grid"] is not None
        assert len(rep["matrix_grid"]["rtr_sheet"]["rows"]) > 50
        assert len(rep["matrix_grid"]["sw_sheet"]["rows"]) > 30
        for row in rep["matrix_grid"]["rtr_sheet"]["rows"]:
            stu_cli = str(row.get("student_cli", ""))
            assert "{" not in stu_cli and "'wildcard'" not in stu_cli
            if rep["student_name"] in ("Andri", "Attia", "Ngo", "Carugati") and row.get("device") == "ISP" and "172.16.0.0" in str(row.get("expected_cli", "")):
                assert row["scores"]["Statique"]["obt"] == 1.0
        if rep["student_name"] == "Rodrigues":
            # Verify .pkt extraction recovered Sw-3 and Sw-42 so Rodrigues has all 9 devices!
            assert len(rep["devices"]) == 9
        print(
            f"{rep['student_name']:12s} | {rep['total_points']:5.1f}/{rep['max_points']:5.1f} pts | Note: {rep['swiss_grade']:.1f} | Grille: {rep['matrix_grid']['final_grade_6']:.2f}/6.0 | Devices: {len(rep['devices'])}"
        )

    # Verify individual Rivero-style Excel export
    res_grid = client.get("/api/export/student-grid/CC1-RODRIGUES?exam_id=2026_cc1_6421_1110")
    assert res_grid.status_code == 200
    assert len(res_grid.content) > 5000

    # Verify ZIP of all 12 student Rivero-style Excel grids
    res_zip = client.post("/api/export/all-student-grids-zip", json={"exam_id": "2026_cc1_6421_1110"})
    assert res_zip.status_code == 200
    assert len(res_zip.content) > 20000

    # Verify direct .pkt upload (including renamed node 'Rtr-5 DHCP' in Bislim's .pkt -> all 9 devices)
    bislim_pkt = os.path.join(DEFAULT_REAL_SUBMISSIONS_FOLDER, "Bislim", "Bislim_Saidi__CC1_64-21.pkt")
    if os.path.exists(bislim_pkt):
        with open(bislim_pkt, "rb") as f:
            res_pkt = client.post(
                "/api/grade/upload",
                data={"exam_id": "2026_cc1_6421_1110", "student_id": "PKT-BISLIM", "student_name": "Bislim PKT"},
                files={"files": ("Bislim_Saidi__CC1_64-21.pkt", f, "application/octet-stream")},
            )
        assert res_pkt.status_code == 200
        pkt_rep = res_pkt.json()[0]
        assert len(pkt_rep["devices"]) == 9


def test_studio_autocomplete_semantic_grid_ponderation_and_fast_exports(tmp_path):
    """
    Tests end-to-end Standalone Studio workflow:
      1. Visual topology -> POST /api/profiles/autocomplete (OSPF + DHCP central + Snooping + RC)
      2. Disk persistence POST /api/profiles & cleanup DELETE
      3. Semantic grading with completely different student-chosen non-fixed subnets vs reference
      4. Live ponderation (row_max_overrides + linear_total + themes_plus_base)
      5. GET /api/analytics/class, POST /api/export/fast-all-excel, POST /api/export/save-to-folder
    """
    client = TestClient(app)
    exam_id = "pytest_ospf_studio_cc"

    try:
        # 1. Visual Studio Scratch Profile
        draft = {
            "id": exam_id,
            "title": "Test OSPF Studio CC",
            "module": "Module 64-21",
            "description": "Test OSPF + DHCP + Snooping",
            "rc_mode": "A99_isolated",
            "bareme": {"scale_type": "linear", "pass_threshold_pct": 50.0, "rounding_step": 0.01, "min_grade": 1.0, "max_grade": 6.0},
            "expected_devices": [
                {"hostname": "ISP", "device_type": "router", "zone": "RC", "is_external": True, "x": 500, "y": 80},
                {"hostname": "Edge", "device_type": "router", "zone": "HQ", "is_external": False, "x": 300, "y": 200},
                {"hostname": "R1", "device_type": "router", "zone": "LAN", "is_external": False, "x": 700, "y": 200},
                {"hostname": "Sw-1", "device_type": "switch", "zone": "HQ", "is_external": False, "x": 300, "y": 360},
                {"hostname": "PC1", "device_type": "pc", "zone": "HQ", "is_external": False, "x": 300, "y": 480},
            ],
            "expected_links": [
                {"source": "Edge", "target": "ISP", "link_type": "wan", "fixed_subnet": "172.16.0.0/24"},
                {"source": "Edge", "target": "R1", "link_type": "wan", "expected_prefixlen": 30},
                {"source": "Edge", "target": "Sw-1", "link_type": "eth", "expected_prefixlen": 26},
                {"source": "Sw-1", "target": "PC1", "link_type": "eth"},
            ],
            "criteria": [],
            "studio_options": {
                "routing_protocol": "ospf",
                "ospf_process_id": 1,
                "lan_prefix": 26,
                "wan_prefix": 30,
                "include_static_default": True,
                "dhcp_mode": "central",
                "dhcp_server_device": "R1",
                "has_snooping": True,
                "has_port_security": True,
                "password": "cisco",
                "enable_secret": "class",
            },
        }

        res_auto = client.post("/api/profiles/autocomplete", json=draft)
        assert res_auto.status_code == 200
        completed = res_auto.json()
        ref_cfgs = completed["reference_configs"]
        assert "Edge" in ref_cfgs and "R1" in ref_cfgs and "Sw-1" in ref_cfgs
        assert "router ospf 1" in ref_cfgs["Edge"]
        assert "ip dhcp excluded-address" in ref_cfgs["R1"]
        assert "ip dhcp snooping" in ref_cfgs["Sw-1"]
        assert completed["ponderation"] is not None

        # 2. Save profile & verify disk persistence
        res_save = client.post("/api/profiles", json=completed)
        assert res_save.status_code == 200
        persisted_path = os.path.join(
            os.path.dirname(__file__), "..", "data", "exams", f"{exam_id}.json"
        )
        assert os.path.exists(persisted_path)

        # 3. Grade Student A with COMPLETELY DIFFERENT student subnets (except fixed 172.16.0.0/24)
        stu_a_cfg = """
hostname Edge
service password-encryption
no ip domain-lookup
enable secret class
interface FastEthernet0/0
 ip address 172.16.0.55 255.255.255.0
 no shutdown
interface FastEthernet0/1
 ip address 10.77.0.1 255.255.255.252
 no shutdown
interface GigabitEthernet0/0
 ip address 10.50.10.1 255.255.255.192
 ip helper-address 10.77.0.2
 no shutdown
router ospf 1
 router-id 1.1.1.1
 passive-interface GigabitEthernet0/0
 network 10.50.10.0 0.0.0.63 area 0
 network 10.77.0.0 0.0.0.3 area 0
ip route 0.0.0.0 0.0.0.0 172.16.0.254
banner motd #Restricted#
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end
---
hostname R1
service password-encryption
no ip domain-lookup
enable secret class
ip dhcp excluded-address 10.50.10.1 10.50.10.27
ip dhcp pool LAN_HQ
 network 10.50.10.0 255.255.255.192
 default-router 10.50.10.1
 dns-server 172.16.0.254
interface FastEthernet0/0
 ip address 10.77.0.2 255.255.255.252
 no shutdown
router ospf 1
 router-id 2.2.2.2
 network 10.77.0.0 0.0.0.3 area 0
banner motd #Restricted#
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end
---
hostname ISP
service password-encryption
no ip domain-lookup
enable secret class
interface FastEthernet0/0
 ip address 172.16.0.254 255.255.255.0
 no shutdown
ip route 10.50.0.0 255.255.0.0 172.16.0.55
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end
---
hostname Sw-1
service password-encryption
no ip domain-lookup
enable secret class
ip dhcp snooping
ip dhcp snooping vlan 1
no ip dhcp snooping information option
interface FastEthernet0/1
 switchport mode access
 switchport port-security
 switchport port-security maximum 2
 ip dhcp snooping limit rate 15
interface GigabitEthernet0/1
 ip dhcp snooping trust
interface Vlan1
 ip address 10.50.10.4 255.255.255.192
 no shutdown
ip default-gateway 10.50.10.1
banner motd #Restricted#
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end
"""
        res_stu_a = client.post("/api/grade/text", json={
            "student_id": "OSPF-ALICE",
            "student_name": "Alice OSPF",
            "exam_id": exam_id,
            "filename": "alice_ospf.txt",
            "raw_text": stu_a_cfg,
        })
        assert res_stu_a.status_code == 200
        rep_a = res_stu_a.json()
        assert rep_a["matrix_grid"]["final_grade_6"] >= 5.2
        assert rep_a["swiss_grade"] == rep_a["matrix_grid"]["final_grade_6"]

        # Student B: weaker copy (wrong RC subnet & missing OSPF/Snooping)
        stu_b_cfg = """
hostname Edge
interface FastEthernet0/0
 ip address 192.168.99.5 255.255.255.0
 no shutdown
end
"""
        res_stu_b = client.post("/api/grade/text", json={
            "student_id": "OSPF-BOB",
            "student_name": "Bob Fail",
            "exam_id": exam_id,
            "filename": "bob.txt",
            "raw_text": stu_b_cfg,
        })
        assert res_stu_b.status_code == 200
        rep_b = res_stu_b.json()
        assert rep_b["matrix_grid"]["final_grade_6"] < 3.5

        # 4. Live Ponderation recalculation: row_max_overrides + linear_total
        first_row_key = next(
            r["row_key"] for r in rep_a["matrix_grid"]["rtr_sheet"]["rows"] if r["row_type"] == "line" and r["scores"]
        )
        new_pond = dict(completed["ponderation"])
        new_pond["mode"] = "linear_total"
        new_pond["rounding_step"] = 0.1
        new_pond["row_max_overrides"] = {first_row_key: 5.0}
        res_pond = client.post(f"/api/profiles/{exam_id}/ponderation", json=new_pond)
        assert res_pond.status_code == 200
        updated_reps = res_pond.json()["reports"]
        assert len(updated_reps) == 2
        upd_a = next(r for r in updated_reps if r["student_id"] == "OSPF-ALICE")
        # Check override took effect cleanly
        first_upd_row = next(r for r in upd_a["matrix_grid"]["rtr_sheet"]["rows"] if r["row_key"] == first_row_key)
        assert next(iter(first_upd_row["scores"].values()))["max"] == 5.0

        # 5. Class Analytics
        res_ana = client.get(f"/api/analytics/class?exam_id={exam_id}")
        assert res_ana.status_code == 200
        ana = res_ana.json()
        assert ana["count"] == 2
        assert ana["min_grade"] < 3.5 and ana["max_grade"] >= 5.0
        assert len(ana["top_hotspots"]) > 0

        # 6. Fast Consolidated All-in-One Excel Export
        res_fast = client.post("/api/export/fast-all-excel", json={"exam_id": exam_id})
        assert res_fast.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(res_fast.content))
        assert "Notes & Synthèse" in wb.sheetnames
        assert "Erreurs Classe" in wb.sheetnames
        assert "Alice OSPF" in wb.sheetnames
        ws_notes = wb["Notes & Synthèse"]
        formulas_text = " ".join(
            str(cell.value) for row in ws_notes.iter_rows() for cell in row if cell.value
        )
        assert "=AVERAGE(" in formulas_text
        assert "=COUNTIF(" in formulas_text

        # 7. Fast Save-to-Folder directly on disk
        out_dir = tmp_path / "excel_export"
        res_folder = client.post("/api/export/save-to-folder", json={
            "exam_id": exam_id,
            "folder_path": str(out_dir),
            "include_individual": True,
            "include_consolidated": True,
        })
        assert res_folder.status_code == 200
        assert res_folder.json()["count"] == 4  # _TOUT, _Synthese, Alice, Bob
        assert (out_dir / f"_TOUT_Correction_{exam_id}.xlsx").exists()
        assert (out_dir / f"_Synthese_Classe_{exam_id}.xlsx").exists()

        # 8. Reference .pkt import test if Attia PKT is present locally
        from main import DEFAULT_REAL_SUBMISSIONS_FOLDER
        attia_pkt = os.path.join(DEFAULT_REAL_SUBMISSIONS_FOLDER, "Attia", "attia_CC1.pkt")
        if os.path.exists(attia_pkt):
            imp_id = "pytest_imported_pkt"
            with open(attia_pkt, "rb") as pf:
                res_imp = client.post(
                    "/api/profiles/import-reference",
                    data={"exam_id": imp_id, "title": "CC1 Référence PKT"},
                    files={"files": ("attia_CC1.pkt", pf, "application/octet-stream")},
                )
            assert res_imp.status_code == 200
            imp_prof = res_imp.json()
            assert len(imp_prof["expected_devices"]) >= 9
            assert len(imp_prof["reference_configs"]) >= 8
            assert imp_prof["ponderation"] is not None
            client.delete(f"/api/profiles/{imp_id}")

    finally:
        # Clean up test profile + test reports from memory/disk
        client.delete(f"/api/profiles/{exam_id}")
        client.delete("/api/reports/OSPF-ALICE")
        client.delete("/api/reports/OSPF-BOB")





