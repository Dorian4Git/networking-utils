"""
Builds the exact HEG 'Grille_CC1-Pratique' Line-by-Line Matrix (Rtr & sw sheets)
modeled directly on `260424_Grille_CC1-Pratique_Rivero.xlsx`:
  - Column B: Expected running-config line
  - Column D: Student's aligned running-config line (or extra student lines)
  - Rtr Columns: Base (Max, Obt) | Adressage (Max, Obt) | Statique/WAN (Max, Obt) | RIP (Max, Obt) | DHCP (Max, Obt)
  - sw Columns:  Base (Max, Obt) | Snooping (Max, Obt)  | Starvation (Max, Obt)   | Autres (Max, Obt)
  - Bottom Totals & 4 x 1.25 + 1.0 = 6.0 Grade Calculation
"""

import ipaddress
from typing import Dict, List, Optional, Tuple, Any
from pydantic import BaseModel, Field

from core.models import (
    ExamProfile,
    ParsedDevice,
    InterfaceConfig,
    MatrixPonderationConfig,
    ThemeComponentWeight,
    ThemeWeightRule,
)
from parsers.cisco_parser import parse_multiple_configs


class MatrixRow(BaseModel):
    row_type: str = "line"  # "device_header" | "line" | "separator"
    row_key: str = ""
    device: str = ""
    expected_cli: str = ""  # Column B
    student_cli: str = ""   # Column D
    # Category pairs: {cat_key: {"max": int/float, "obt": int/float}}
    scores: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    status: str = "neutral"  # "ok" | "partial" | "missing" | "extra" | "neutral"
    comment: str = ""


class MatrixSheet(BaseModel):
    sheet_name: str  # "Rtr" or "sw"
    categories: List[str]  # e.g. ["Base", "Adressage", "Statique", "RIP", "DHCP"] or ["Base", "Snooping", "Starvation", "Autres"]
    rows: List[MatrixRow] = Field(default_factory=list)
    totals: Dict[str, Dict[str, float]] = Field(default_factory=dict)  # {cat: {"max": X, "obt": Y, "pct": Y/X}}


class StudentMatrixGrid(BaseModel):
    rtr_sheet: MatrixSheet
    sw_sheet: MatrixSheet
    theme_breakdown: List[Dict[str, Any]] = Field(default_factory=list)
    base_point: float = 1.0
    final_grade_6: float = 1.0


def _get_dev(devices: Dict[str, ParsedDevice], name: str) -> Optional[ParsedDevice]:
    low = name.lower()
    for k, v in devices.items():
        if k.lower() == low or v.hostname.lower() == low:
            return v
    return None


def _score_cell(cat: str, max_p: float, obt_p: float) -> Tuple[Dict[str, Dict[str, float]], str]:
    d = {cat: {"max": float(max_p), "obt": float(obt_p)}}
    if max_p == 0 and obt_p == 0:
        return d, "neutral"
    if obt_p >= max_p and max_p > 0:
        return d, "ok"
    if obt_p > 0:
        return d, "partial"
    return d, "missing"


def build_student_matrix_grid(
    exam_profile: ExamProfile,
    devices: Dict[str, ParsedDevice],
) -> StudentMatrixGrid:
    """
    Constructs the exact Rtr and sw line-by-line grading matrices matching
    the teacher's Excel workflow (260424_Grille_CC1-Pratique_Rivero.xlsx).
    Uses the generic semantic reference comparator for any CC with reference_configs
    or custom exam_id, and applies MatrixPonderationConfig live.
    """
    if exam_profile.reference_configs or exam_profile.id not in ("2026_cc1_6421_1110", "64-21_cc1"):
        return _build_generic_reference_matrix_grid(exam_profile, devices)

    rtr_cats = ["Base", "Adressage", "Statique", "RIP", "DHCP"]
    sw_cats = ["Base", "Snooping", "Starvation", "Autres"]

    rtr_rows: List[MatrixRow] = []
    sw_rows: List[MatrixRow] = []

    # Collect all router LAN interfaces for dynamic gateway/subnet checks
    router_lans: List[Tuple[str, InterfaceConfig, ipaddress.IPv4Network]] = []
    for d in devices.values():
        if d.device_type == "router":
            for i in d.interfaces.values():
                if i.ip and i.network and i.prefixlen:
                    try:
                        net = ipaddress.IPv4Network(f"{i.network}/{i.prefixlen}", strict=False)
                        router_lans.append((d.hostname, i, net))
                    except Exception:
                        pass

    rtr5 = _get_dev(devices, "Rtr-5") or _get_dev(devices, "R1")
    rtr5_ips = {i.ip for i in rtr5.interfaces.values() if i.ip and not i.shutdown} if rtr5 else set()
    ref_helper_ip = next(iter(sorted(rtr5_ips)), "192.168.100.1")

    # ==========================================================================
    # BUILD ROUTER SHEET ("Rtr")
    # ==========================================================================
    router_specs = [d for d in exam_profile.expected_devices if d.device_type == "router" and not d.is_external]
    # Order routers cleanly: ISP, Edge, Rtr-3, Rtr-4, Rtr-5
    order_map = {"ISP": 1, "Edge": 2, "Rtr-1": 2, "Rtr-2": 3, "Rtr-3": 4, "Rtr-4": 5, "Rtr-5": 6}
    router_specs.sort(key=lambda x: (order_map.get(x.hostname, 99), x.hostname))

    for r_spec in router_specs:
        rname = r_spec.hostname
        dev = _get_dev(devices, rname)

        # Device Header Row
        rtr_rows.append(
            MatrixRow(
                row_type="device_header",
                device=rname,
                expected_cli=rname,
                student_cli=dev.hostname if dev else "ABSENT (Non rendu)",
                status="ok" if dev else "missing",
            )
        )

        # 1. Basic Config (service password-encryption, hostname, enable secret)
        stu_enc = "service password-encryption" if (dev and dev.service_password_encryption) else ("no service password-encryption" if dev else "")
        sc, st = _score_cell("Base", 1, 1 if (dev and dev.service_password_encryption) else 0)
        rtr_rows.append(MatrixRow(device=rname, expected_cli="service password-encryption", student_cli=stu_enc, scores=sc, status=st))

        stu_host = f"hostname {dev.hostname}" if dev else ""
        sc, st = _score_cell("Base", 0, 0)
        rtr_rows.append(MatrixRow(device=rname, expected_cli=f"hostname {rname}", student_cli=stu_host, scores=sc, status="ok" if dev else "missing"))

        stu_sec = f"enable secret 5 {dev.enable_secret}" if (dev and dev.enable_secret) else ""
        sc, st = _score_cell("Base", 1, 1 if (dev and dev.enable_secret) else 0)
        rtr_rows.append(MatrixRow(device=rname, expected_cli="enable secret 5 $1$mERr$9cTjUIEqNGurQiFU.ZeCi1", student_cli=stu_sec, scores=sc, status=st))

        rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!" if dev else ""))

        # 2. DHCP Exclusions & Pools (on Rtr-5, and on Rtr-3 if student configured local DHCP on Rtr-3)
        r3_dev = _get_dev(devices, "Rtr-3")
        blue_on_r3 = bool(r3_dev and r3_dev.dhcp_pools)
        if rname == "Rtr-5" or (rname == "Rtr-3" and blue_on_r3):
            expected_pool_count = 3 if (rname == "Rtr-5" and blue_on_r3) else (4 if rname == "Rtr-5" else 1)
            stu_excls = dev.dhcp_excluded_ranges if dev else []
            for ex_idx in range(expected_pool_count):
                stu_ex_str = ""
                if ex_idx < len(stu_excls):
                    stu_ex_str = f"ip dhcp excluded-address {stu_excls[ex_idx]['start']} {stu_excls[ex_idx]['end']}"
                elif stu_excls:
                    # Student used a covering exclusion range or fewer ranges
                    stu_ex_str = f"ip dhcp excluded-address {stu_excls[0]['start']} {stu_excls[0]['end']}"
                has_ex = ex_idx < len(stu_excls) or (len(stu_excls) >= 1 and ex_idx == 0)
                sc, st = _score_cell("DHCP", 1, 1 if has_ex else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f"ip dhcp excluded-address 192.168.{ex_idx+1}.1 192.168.{ex_idx+1}.27",
                        student_cli=stu_ex_str if ex_idx < len(stu_excls) else "",
                        scores=sc,
                        status=st,
                    )
                )

            rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!" if dev else ""))

            stu_pools = list(dev.dhcp_pools.values()) if dev else []
            for p_idx in range(expected_pool_count):
                exp_domain = "blue.cc.ch" if (rname == "Rtr-3" or (rname == "Rtr-5" and p_idx == 3)) else "green.cc.ch"
                sp = stu_pools[p_idx] if p_idx < len(stu_pools) else None

                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f"ip dhcp pool POOL-{p_idx+1}",
                        student_cli=f"ip dhcp pool {sp.name}" if sp else "",
                        status="ok" if sp else "missing",
                    )
                )
                # network
                net_ok = bool(sp and sp.network and sp.mask)
                sc, st = _score_cell("DHCP", 1, 1 if net_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" network 192.168.{p_idx+1}.0 255.255.255.0",
                        student_cli=f" network {sp.network} {sp.mask}" if net_ok else "",
                        scores=sc,
                        status=st,
                    )
                )
                # default-router
                gw_ok = bool(sp and sp.default_router)
                sc, st = _score_cell("DHCP", 1, 1 if gw_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" default-router 192.168.{p_idx+1}.1",
                        student_cli=f" default-router {sp.default_router}" if (sp and sp.default_router) else "",
                        scores=sc,
                        status=st,
                    )
                )
                # dns-server
                dns_ok = bool(sp and sp.dns_servers)
                sc, st = _score_cell("DHCP", 1, 1 if dns_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=" dns-server 188.76.65.12",
                        student_cli=f" dns-server {' '.join(sp.dns_servers)}" if dns_ok else "",
                        scores=sc,
                        status=st,
                    )
                )
                # domain-name
                dom_val = sp.domain_name if sp else None
                dom_ok = bool(dom_val and dom_val.lower() == exp_domain.lower())
                sc, st = _score_cell("DHCP", 1, 1 if dom_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" domain-name {exp_domain}",
                        student_cli=f" domain-name {dom_val}" if dom_val else "",
                        scores=sc,
                        status=st,
                    )
                )

            rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!" if dev else ""))

        # 3. Interfaces (and sub-interfaces on Rtr-4)
        my_links = [
            lk for lk in exam_profile.expected_links
            if lk.source.lower() == rname.lower() or lk.target.lower() == rname.lower()
        ]
        for lk in my_links:
            is_src = lk.source.lower() == rname.lower()
            port_short = (lk.source_port if is_src else lk.target_port) or "Fa0/0"
            peer_name = lk.target if is_src else lk.source
            peer_port = lk.target_port if is_src else lk.source_port

            # Special case: Router-on-a-Stick on Rtr-4 Fa0/1
            if rname == "Rtr-4" and port_short == "Fa0/1":
                # Check if student put VLAN 1 on physical Fa0/1 or subinterface Fa0/1.1
                fa01_phys = dev.interfaces.get("FastEthernet0/1") if dev else None
                sub_v1 = next(
                    (i for i in (dev.interfaces.values() if dev else []) if i.name.startswith("FastEthernet0/1.") and i.encapsulation_dot1q == 1),
                    None,
                )
                v1_intf = sub_v1 if (sub_v1 and sub_v1.ip) else (fa01_phys if (fa01_phys and fa01_phys.ip) else sub_v1)

                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli="interface FastEthernet0/1.1",
                        student_cli=f"interface {v1_intf.name}" if v1_intf else "",
                        status="ok" if v1_intf else "missing",
                    )
                )
                if sub_v1:
                    sc, st = _score_cell("Adressage", 1, 1)
                    rtr_rows.append(
                        MatrixRow(
                            device=rname,
                            expected_cli=" encapsulation dot1Q 1 native",
                            student_cli=f" encapsulation dot1Q {sub_v1.encapsulation_dot1q}{' native' if sub_v1.encapsulation_native else ''}",
                            scores=sc,
                            status=st,
                        )
                    )
                v1_ip_ok = bool(v1_intf and v1_intf.ip and not (fa01_phys and fa01_phys.shutdown))
                sc, st = _score_cell("Adressage", 1, 1 if v1_ip_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=" ip address 192.168.7.1 255.255.255.0",
                        student_cli=f" ip address {v1_intf.ip} {v1_intf.mask}" if (v1_intf and v1_intf.ip) else "",
                        scores=sc,
                        status=st,
                    )
                )
                v1_hlp = v1_intf.helper_addresses[0] if (v1_intf and v1_intf.helper_addresses) else ""
                v1_hlp_ok = bool(v1_hlp and (not rtr5_ips or v1_hlp in rtr5_ips))
                sc, st = _score_cell("DHCP", 1, 1 if v1_hlp_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" ip helper-address {ref_helper_ip}",
                        student_cli=f" ip helper-address {v1_hlp}" if v1_hlp else "",
                        scores=sc,
                        status=st,
                    )
                )
                rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))

                # VLAN 51 sub-interface
                sub_v51 = next(
                    (i for i in (dev.interfaces.values() if dev else []) if i.name.startswith("FastEthernet0/1.") and i.encapsulation_dot1q == 51),
                    None,
                )
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli="interface FastEthernet0/1.51",
                        student_cli=f"interface {sub_v51.name}" if sub_v51 else "",
                        status="ok" if sub_v51 else "missing",
                    )
                )
                sc, st = _score_cell("Adressage", 1, 1 if sub_v51 else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=" encapsulation dot1Q 51",
                        student_cli=f" encapsulation dot1Q {sub_v51.encapsulation_dot1q}" if sub_v51 else "",
                        scores=sc,
                        status=st,
                    )
                )
                v51_ip_ok = bool(sub_v51 and sub_v51.ip and not (fa01_phys and fa01_phys.shutdown))
                sc, st = _score_cell("Adressage", 1, 1 if v51_ip_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=" ip address 192.168.51.1 255.255.255.0",
                        student_cli=f" ip address {sub_v51.ip} {sub_v51.mask}" if (sub_v51 and sub_v51.ip) else "",
                        scores=sc,
                        status=st,
                    )
                )
                v51_hlp = sub_v51.helper_addresses[0] if (sub_v51 and sub_v51.helper_addresses) else ""
                v51_hlp_ok = bool(v51_hlp and (not rtr5_ips or v51_hlp in rtr5_ips))
                sc, st = _score_cell("DHCP", 1, 1 if v51_hlp_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" ip helper-address {ref_helper_ip}",
                        student_cli=f" ip helper-address {v51_hlp}" if v51_hlp else "",
                        scores=sc,
                        status=st,
                    )
                )
                rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))
                continue

            # Normal interface (or sub-interface on Fa0/0 / Fa0/1)
            full_port = port_short.replace("Fa", "FastEthernet").replace("Gi", "GigabitEthernet")
            m_intf = next((i for i in (dev.interfaces.values() if dev else []) if i.short_name.lower() == port_short.lower()), None)
            if (not m_intf or not m_intf.ip) and dev:
                sub_alt = [i for i in dev.interfaces.values() if i.short_name.lower().startswith(port_short.lower() + ".") and i.ip]
                if sub_alt:
                    m_intf = sub_alt[0]

            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=f"interface {full_port}",
                    student_cli=f"interface {m_intf.name}" if m_intf else "",
                    status="ok" if m_intf else "missing",
                )
            )

            # Verify IP & neighbor coherence
            ip_ok = bool(m_intf and m_intf.ip and not m_intf.shutdown)
            if ip_ok and lk.fixed_subnet == "172.16.0.0/24" and m_intf.network != "172.16.0.0":
                ip_ok = False
            elif ip_ok and peer_port:
                peer_dev = _get_dev(devices, peer_name)
                if peer_dev and peer_dev.device_type == "router":
                    p_intf = next((i for i in peer_dev.interfaces.values() if i.short_name.lower() == peer_port.lower()), None)
                    if p_intf and p_intf.ip and (m_intf.network != p_intf.network or m_intf.ip == p_intf.ip):
                        ip_ok = False

            exp_ip_line = " ip address 172.16.0.2 255.255.255.0" if lk.fixed_subnet == "172.16.0.0/24" else f" ip address <Sous-réseau_{peer_name}>"
            stu_ip_line = f" ip address {m_intf.ip} {m_intf.mask}" if (m_intf and m_intf.ip) else (" shutdown" if (m_intf and m_intf.shutdown) else "")
            sc, st = _score_cell("Adressage", 1, 1 if ip_ok else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=exp_ip_line,
                    student_cli=stu_ip_line,
                    scores=sc,
                    status=st,
                )
            )

            # Check ip helper-address on Edge Fa0/0 (or Rtr-3 Fa0/1 if relayed to Rtr-5)
            if (rname == "Edge" and port_short == "Fa0/0") or (rname == "Rtr-3" and port_short == "Fa0/1" and not blue_on_r3):
                hlp = m_intf.helper_addresses[0] if (m_intf and m_intf.helper_addresses) else ""
                hlp_ok = bool(hlp and (not rtr5_ips or hlp in rtr5_ips))
                sc, st = _score_cell("DHCP", 1, 1 if hlp_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" ip helper-address {ref_helper_ip}",
                        student_cli=f" ip helper-address {hlp}" if hlp else "",
                        scores=sc,
                        status=st,
                    )
                )

            rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))

        # 4. Routing Block (EIGRP 65200 on ISP, RIPv2 on Edge/Rtr-3/Rtr-4/Rtr-5, Static Routes)
        if rname == "ISP":
            eig = dev.routing.eigrp.get(65200) if dev else None
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli="router eigrp 65200",
                    student_cli="router eigrp 65200" if eig else "",
                    status="ok" if eig else "missing",
                )
            )
            has_pas = bool(eig and any("0/1" in p for p in eig.passive_interfaces))
            sc, st = _score_cell("Statique", 1, 1 if has_pas else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=" passive-interface FastEthernet0/1",
                    student_cli=f" passive-interface {eig.passive_interfaces[0]}" if (eig and eig.passive_interfaces) else "",
                    scores=sc,
                    status=st,
                )
            )
            def _fmt_eigrp_net(entry: Any) -> str:
                if isinstance(entry, dict):
                    net_val = (entry.get("network") or "").strip()
                    wc_val = entry.get("wildcard")
                    return f"{net_val} {wc_val}".strip() if wc_val else net_val
                return str(entry).strip()

            matched_172 = next(
                (n for n in (eig.networks if eig else []) if "172.16." in _fmt_eigrp_net(n)),
                None,
            )
            has_net = matched_172 is not None
            stu_net_str = (
                f" network {_fmt_eigrp_net(matched_172)}"
                if matched_172 is not None
                else (f" network {_fmt_eigrp_net(eig.networks[0])}" if (eig and eig.networks) else "")
            )
            sc, st = _score_cell("Statique", 1, 1 if has_net else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=" network 172.16.0.0",
                    student_cli=stu_net_str,
                    scores=sc,
                    status=st,
                )
            )
            if eig and eig.networks:
                for extra_n in eig.networks:
                    if extra_n is not matched_172:
                        rtr_rows.append(
                            MatrixRow(
                                device=rname,
                                expected_cli="",
                                student_cli=f" network {_fmt_eigrp_net(extra_n)}",
                                status="extra",
                                comment="Réseau supplémentaire dans EIGRP 65200 (seul 172.16.0.0 est nécessaire)",
                            )
                        )
            has_red = bool(eig and eig.redistribute_static and not eig.redistribute_rip)
            stu_red = " redistribute static" if (eig and eig.redistribute_static) else (" redistribute rip (ERREUR)" if (eig and eig.redistribute_rip) else "")
            sc, st = _score_cell("Statique", 2, 2 if has_red else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=" redistribute static",
                    student_cli=stu_red,
                    scores=sc,
                    status=st,
                )
            )
            has_noauto = bool(eig and eig.no_auto_summary)
            sc, st = _score_cell("Statique", 1, 1 if has_noauto else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=" no auto-summary",
                    student_cli=" no auto-summary" if has_noauto else "",
                    scores=sc,
                    status=st,
                )
            )
            rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))

            # Static summary route on ISP toward Edge
            non_def = [r for r in (dev.routing.static_routes if dev else []) if r.dest != "0.0.0.0"]
            if len(non_def) == 1:
                sc, st = _score_cell("Statique", 2, 2)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli="ip route 192.168.0.0 255.255.0.0 <IP_Edge>",
                        student_cli=non_def[0].raw,
                        scores=sc,
                        status=st,
                    )
                )
            elif len(non_def) > 1:
                # Multiple fragmented static routes: award 1/2 on first and show extras
                sc, st = _score_cell("Statique", 2, 1)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli="ip route 192.168.0.0 255.255.0.0 <IP_Edge>",
                        student_cli=non_def[0].raw,
                        scores=sc,
                        status=st,
                        comment=f"{len(non_def)} routes au lieu d'une route résumée",
                    )
                )
                for extra_r in non_def[1:]:
                    rtr_rows.append(MatrixRow(device=rname, expected_cli="", student_cli=extra_r.raw, status="extra"))
            else:
                wrong_def = [r for r in (dev.routing.static_routes if dev else []) if r.dest == "0.0.0.0"]
                sc, st = _score_cell("Statique", 2, 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli="ip route 192.168.0.0 255.255.0.0 <IP_Edge>",
                        student_cli=wrong_def[0].raw if wrong_def else "",
                        scores=sc,
                        status=st,
                    )
                )
            rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))

        if rname in ("Edge", "Rtr-3", "Rtr-4", "Rtr-5"):
            rip = dev.routing.rip if dev else None
            rip_on = bool(rip and rip.enabled)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli="router rip",
                    student_cli="router rip" if rip_on else "",
                    status="ok" if rip_on else "missing",
                )
            )
            # version 2
            v2_ok = bool(rip_on and rip.version == 2)
            sc, st = _score_cell("RIP", 1, 1 if v2_ok else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=" version 2",
                    student_cli=f" version {rip.version}" if rip_on else "",
                    scores=sc,
                    status=st,
                )
            )

            # passive-interfaces
            exp_passives = (
                ["FastEthernet0/0", "FastEthernet0/1"]
                if rname == "Edge"
                else (["FastEthernet0/1.1", "FastEthernet0/1.51"] if rname == "Rtr-4" else (["FastEthernet0/1"] if rname == "Rtr-3" else []))
            )
            stu_passives = rip.passive_interfaces if (rip_on and rip) else []
            for idx_p, exp_p in enumerate(exp_passives):
                stu_p = stu_passives[idx_p] if idx_p < len(stu_passives) else ""
                p_ok = bool(stu_p and not stu_p.lower().startswith("fastethernet1/"))
                sc, st = _score_cell("RIP", 1, 1 if p_ok else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=f" passive-interface {exp_p}",
                        student_cli=f" passive-interface {stu_p}" if stu_p else "",
                        scores=sc,
                        status=st,
                    )
                )

            # network statements (handling VLSM single classful network like Rivero.xlsx!)
            exp_net_count = 3 if rname in ("Edge", "Rtr-5") else (4 if rname == "Rtr-4" else 2)
            stu_nets = rip.networks if (rip_on and rip) else []
            for idx_n in range(exp_net_count):
                if idx_n < len(stu_nets):
                    # If this is the last student network and student used VLSM (fewer network statements covering all interfaces),
                    # award the remaining points on the last student network row just like Rivero.xlsx (O=1, P=2/3/4)!
                    if idx_n == len(stu_nets) - 1 and len(stu_nets) < exp_net_count:
                        awarded_n = exp_net_count - idx_n
                    else:
                        awarded_n = 1
                    sc, st = _score_cell("RIP", 1, awarded_n)
                    rtr_rows.append(
                        MatrixRow(
                            device=rname,
                            expected_cli=f" network 192.168.{idx_n+1}.0",
                            student_cli=f" network {stu_nets[idx_n]}",
                            scores=sc,
                            status="ok",
                        )
                    )
                else:
                    # Covered by VLSM classful network if stu_nets is non-empty, so 0 on empty row (points awarded on the VLSM row above!)
                    sc, st = _score_cell("RIP", 1, 0)
                    rtr_rows.append(
                        MatrixRow(
                            device=rname,
                            expected_cli=f" network 192.168.{idx_n+1}.0",
                            student_cli="",
                            scores=sc,
                            status="ok" if stu_nets else "missing",
                        )
                    )

            if rname == "Edge":
                def_orig = bool(rip_on and (rip.default_information_originate or rip.redistribute_static))
                stu_do_str = (
                    " default-information originate"
                    if (rip_on and rip.default_information_originate)
                    else (" redistribute static" if (rip_on and rip.redistribute_static) else "")
                )
                sc, st = _score_cell("RIP", 1, 1 if def_orig else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli=" default-information originate",
                        student_cli=stu_do_str,
                        scores=sc,
                        status=st,
                    )
                )

            no_auto = bool(rip_on and rip.no_auto_summary)
            sc, st = _score_cell("RIP", 1, 1 if no_auto else 0)
            rtr_rows.append(
                MatrixRow(
                    device=rname,
                    expected_cli=" no auto-summary",
                    student_cli=" no auto-summary" if no_auto else "",
                    scores=sc,
                    status=st,
                )
            )
            rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))

            if rname == "Edge":
                def_rts = [r for r in (dev.routing.static_routes if dev else []) if r.dest == "0.0.0.0"]
                sc, st = _score_cell("Statique", 2, 2 if def_rts else 0)
                rtr_rows.append(
                    MatrixRow(
                        device=rname,
                        expected_cli="ip route 0.0.0.0 0.0.0.0 <IP_ISP>",
                        student_cli=def_rts[0].raw if def_rts else "",
                        scores=sc,
                        status=st,
                    )
                )
                rtr_rows.append(MatrixRow(row_type="separator", device=rname, expected_cli="!", student_cli="!"))

        # 5. Console & VTY Lines (line con 0, line vty 0 4)
        con = next((v for k, v in (dev.lines.items() if dev else []) if "con" in k.lower()), None)
        rtr_rows.append(MatrixRow(device=rname, expected_cli="line con 0", student_cli="line con 0" if con else "", status="ok" if con else "missing"))
        con_pwd_ok = bool(con and (con.password or con.login == "login local"))
        sc, st = _score_cell("Base", 1, 1 if con_pwd_ok else 0)
        rtr_rows.append(
            MatrixRow(
                device=rname,
                expected_cli=" password 7 0822455D0A16",
                student_cli=f" password {'7 ' if con.encrypted else ''}{con.password}" if (con and con.password) else "",
                scores=sc,
                status=st,
            )
        )
        con_log_ok = bool(con and con.login)
        sc, st = _score_cell("Base", 1, 1 if con_log_ok else 0)
        rtr_rows.append(
            MatrixRow(
                device=rname,
                expected_cli=" login",
                student_cli=f" {con.login}" if (con and con.login) else "",
                scores=sc,
                status=st,
            )
        )

        vty = next((v for k, v in (dev.lines.items() if dev else []) if "vty" in k.lower()), None)
        rtr_rows.append(MatrixRow(device=rname, expected_cli="line vty 0 4", student_cli=f"line {vty.line_name}" if vty else "", status="ok" if vty else "missing"))
        vty_pwd_ok = bool(vty and (vty.password or vty.login == "login local"))
        sc, st = _score_cell("Base", 1, 1 if vty_pwd_ok else 0)
        rtr_rows.append(
            MatrixRow(
                device=rname,
                expected_cli=" password 7 0822455D0A16",
                student_cli=f" password {'7 ' if vty.encrypted else ''}{vty.password}" if (vty and vty.password) else "",
                scores=sc,
                status=st,
            )
        )
        sc, st = _score_cell("Base", 0, 0)
        rtr_rows.append(
            MatrixRow(
                device=rname,
                expected_cli=" login",
                student_cli=f" {vty.login}" if (vty and vty.login) else "",
                scores=sc,
                status="ok" if (vty and vty.login) else "missing",
            )
        )

    # ==========================================================================
    # BUILD SWITCH SHEET ("sw")
    # ==========================================================================
    sw_specs = [d for d in exam_profile.expected_devices if d.device_type in ("switch", "switch-l3") and not d.is_external]
    sw_order = {"Sw-1": 1, "Sw-3": 2, "Sw-41": 3, "Sw-42": 4}
    sw_specs.sort(key=lambda x: (sw_order.get(x.hostname, 99), x.hostname))

    for sw_spec in sw_specs:
        sname = sw_spec.hostname
        sw = _get_dev(devices, sname)

        sw_rows.append(
            MatrixRow(
                row_type="device_header",
                device=sname,
                expected_cli=sname,
                student_cli=sw.hostname if sw else "ABSENT (Non rendu)",
                status="ok" if sw else "missing",
            )
        )

        # 1. Basic Config
        stu_enc = "service password-encryption" if (sw and sw.service_password_encryption) else ("no service password-encryption" if sw else "")
        sc, st = _score_cell("Base", 1, 1 if (sw and sw.service_password_encryption) else 0)
        sw_rows.append(MatrixRow(device=sname, expected_cli="service password-encryption", student_cli=stu_enc, scores=sc, status=st))

        sc, st = _score_cell("Base", 0, 0)
        sw_rows.append(MatrixRow(device=sname, expected_cli=f"hostname {sname}", student_cli=f"hostname {sw.hostname}" if sw else "", scores=sc, status="ok" if sw else "missing"))

        stu_sec = f"enable secret 5 {sw.enable_secret}" if (sw and sw.enable_secret) else ""
        sc, st = _score_cell("Base", 1, 1 if (sw and sw.enable_secret) else 0)
        sw_rows.append(MatrixRow(device=sname, expected_cli="enable secret 5 $1$mERr$9cTjUIEqNGurQiFU.ZeCi1", student_cli=stu_sec, scores=sc, status=st))

        sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!" if sw else ""))

        # 2. Global DHCP Snooping (on Sw-1, Sw-41, Sw-42)
        if sname in ("Sw-1", "Sw-41", "Sw-42"):
            exp_vl = "1,51" if sname in ("Sw-41", "Sw-42") else "1"
            stu_vl = ",".join(sw.dhcp_snooping.vlans) if (sw and sw.dhcp_snooping.vlans) else ""
            vl_ok = bool(stu_vl and ("51" in stu_vl if sname in ("Sw-41", "Sw-42") else True))
            sc, st = _score_cell("Snooping", 1, 1 if vl_ok else 0)
            sw_rows.append(
                MatrixRow(
                    device=sname,
                    expected_cli=f"ip dhcp snooping vlan {exp_vl}",
                    student_cli=f"ip dhcp snooping vlan {stu_vl}" if stu_vl else "",
                    scores=sc,
                    status=st,
                )
            )
            opt_ok = bool(sw and sw.dhcp_snooping.option_82_disabled)
            sc, st = _score_cell("Snooping", 1, 1 if opt_ok else 0)
            sw_rows.append(
                MatrixRow(
                    device=sname,
                    expected_cli="no ip dhcp snooping information option",
                    student_cli="no ip dhcp snooping information option" if opt_ok else "",
                    scores=sc,
                    status=st,
                )
            )
            snoop_ok = bool(sw and sw.dhcp_snooping.enabled)
            sc, st = _score_cell("Snooping", 1, 1 if snoop_ok else 0)
            sw_rows.append(
                MatrixRow(
                    device=sname,
                    expected_cli="ip dhcp snooping",
                    student_cli="ip dhcp snooping" if snoop_ok else "",
                    scores=sc,
                    status=st,
                )
            )
            sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!" if sw else ""))

        # 3. Switch Ports (Trunks, Uplinks, Access Ports, Port-Security / Starvation)
        if sname == "Sw-1":
            fa01 = sw.interfaces.get("FastEthernet0/1") if sw else None
            trust_ok = bool(sw and any(i.dhcp_snooping_trust for i in sw.interfaces.values()))
            sw_rows.append(MatrixRow(device=sname, expected_cli="interface FastEthernet0/1", student_cli="interface FastEthernet0/1" if fa01 else "", status="ok" if fa01 else "missing"))
            sc, st = _score_cell("Snooping", 1, 1 if trust_ok else 0)
            sw_rows.append(
                MatrixRow(
                    device=sname,
                    expected_cli=" ip dhcp snooping trust",
                    student_cli=" ip dhcp snooping trust" if trust_ok else "",
                    scores=sc,
                    status=st,
                )
            )
            sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

        elif sname == "Sw-3":
            # Access ports Fa0/23 & Fa0/24 anti-starvation
            psec_list = [i for i in (sw.interfaces.values() if sw else []) if i.port_security_enabled or i.dhcp_snooping_rate_limit is not None]
            for idx_p, exp_p in enumerate(["FastEthernet0/23", "FastEthernet0/24"]):
                p_intf = (sw.interfaces.get(exp_p) if sw else None) or (psec_list[idx_p] if idx_p < len(psec_list) else None)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=f"interface {exp_p}",
                        student_cli=f"interface {p_intf.name}" if p_intf else "",
                        status="ok" if p_intf else "missing",
                    )
                )
                acc_ok = bool(p_intf and p_intf.switchport_mode == "access")
                sc, st = _score_cell("Autres", 1, 1 if acc_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport mode access",
                        student_cli=f" switchport mode {p_intf.switchport_mode}" if (p_intf and p_intf.switchport_mode) else "",
                        scores=sc,
                        status=st,
                    )
                )
                starv_ok = bool(p_intf and (p_intf.port_security_enabled or p_intf.dhcp_snooping_rate_limit is not None))
                stu_starv_cmd = ""
                if p_intf:
                    if p_intf.port_security_enabled:
                        stu_starv_cmd = " switchport port-security"
                    elif p_intf.dhcp_snooping_rate_limit is not None:
                        stu_starv_cmd = f" ip dhcp snooping limit rate {p_intf.dhcp_snooping_rate_limit}"
                sc, st = _score_cell("Starvation", 1, 1 if starv_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport port-security (ou ip dhcp snooping limit rate)",
                        student_cli=stu_starv_cmd,
                        scores=sc,
                        status=st,
                    )
                )
                sticky_ok = bool(
                    p_intf and (p_intf.port_security_mac_sticky or p_intf.port_security_violation or p_intf.dhcp_snooping_rate_limit is not None)
                )
                stu_sticky_cmd = ""
                if p_intf:
                    if p_intf.port_security_mac_sticky:
                        stu_sticky_cmd = f" switchport port-security mac-address sticky (violation {p_intf.port_security_violation or 'shutdown'})"
                    elif p_intf.port_security_violation:
                        stu_sticky_cmd = f" switchport port-security violation {p_intf.port_security_violation}"
                    elif p_intf.dhcp_snooping_rate_limit is not None:
                        stu_sticky_cmd = f" ip dhcp snooping limit rate {p_intf.dhcp_snooping_rate_limit}"
                sc, st = _score_cell("Starvation", 1, 1 if sticky_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport port-security mac-address sticky + violation restrict",
                        student_cli=stu_sticky_cmd,
                        scores=sc,
                        status=st,
                    )
                )
                sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

        elif sname in ("Sw-41", "Sw-42"):
            if sname == "Sw-42":
                fa23 = sw.interfaces.get("FastEthernet0/23") if sw else None
                acc23_ok = bool(fa23 and fa23.switchport_mode == "access")
                sw_rows.append(MatrixRow(device=sname, expected_cli="interface FastEthernet0/23", student_cli="interface FastEthernet0/23" if fa23 else "", status="ok" if fa23 else "missing"))
                sc, st = _score_cell("Autres", 1, 1 if acc23_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport mode access",
                        student_cli=" switchport mode access" if acc23_ok else "",
                        scores=sc,
                        status=st,
                    )
                )
                sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

                fa24 = sw.interfaces.get("FastEthernet0/24") if sw else None
                v51_ok = bool(fa24 and fa24.access_vlan == 51)
                acc24_ok = bool(fa24 and fa24.switchport_mode == "access")
                sw_rows.append(MatrixRow(device=sname, expected_cli="interface FastEthernet0/24", student_cli="interface FastEthernet0/24" if fa24 else "", status="ok" if fa24 else "missing"))
                sc, st = _score_cell("Autres", 1, 1 if v51_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport access vlan 51",
                        student_cli=f" switchport access vlan {fa24.access_vlan}" if (fa24 and fa24.access_vlan) else "",
                        scores=sc,
                        status=st,
                    )
                )
                sc, st = _score_cell("Autres", 1, 1 if acc24_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport mode access",
                        student_cli=" switchport mode access" if acc24_ok else "",
                        scores=sc,
                        status=st,
                    )
                )
                sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

            trunks = ["GigabitEthernet0/1", "GigabitEthernet0/2"] if sname == "Sw-41" else ["GigabitEthernet0/2"]
            for t_port in trunks:
                t_intf = sw.interfaces.get(t_port) if sw else None
                sw_rows.append(MatrixRow(device=sname, expected_cli=f"interface {t_port}", student_cli=f"interface {t_port}" if t_intf else "", status="ok" if t_intf else "missing"))
                allw_ok = bool(t_intf and (t_intf.trunk_allowed_vlans or t_intf.switchport_mode == "trunk"))
                sc, st = _score_cell("Autres", 1, 1 if allw_ok else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport trunk allowed vlan 1,51",
                        student_cli=f" switchport trunk allowed vlan {t_intf.trunk_allowed_vlans}" if (t_intf and t_intf.trunk_allowed_vlans) else (" (tous VLANs autorisés)" if allw_ok else ""),
                        scores=sc,
                        status=st,
                    )
                )
                tr_trust = bool(t_intf and t_intf.dhcp_snooping_trust)
                sc, st = _score_cell("Snooping", 1, 1 if tr_trust else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" ip dhcp snooping trust",
                        student_cli=" ip dhcp snooping trust" if tr_trust else "",
                        scores=sc,
                        status=st,
                    )
                )
                tr_mode = bool(t_intf and t_intf.switchport_mode == "trunk")
                sc, st = _score_cell("Autres", 1, 1 if tr_mode else 0)
                sw_rows.append(
                    MatrixRow(
                        device=sname,
                        expected_cli=" switchport mode trunk",
                        student_cli=" switchport mode trunk" if tr_mode else "",
                        scores=sc,
                        status=st,
                    )
                )
                sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

        # 4. SVI Vlan1 & ip default-gateway (Base: 2 pts for IP + no shutdown, 1 pt for default-gateway, just like Rivero.xlsx!)
        svis = [i for i in (sw.interfaces.values() if sw else []) if i.name.startswith("Vlan") and i.ip]
        svi = svis[0] if svis else (sw.interfaces.get("Vlan1") if sw else None)
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli="interface Vlan1",
                student_cli=f"interface {svi.name}" if svi else "",
                status="ok" if (svi and svi.ip) else "missing",
            )
        )

        matched_rtr_gw: Optional[str] = None
        if svi and svi.ip:
            try:
                svi_ip_obj = ipaddress.IPv4Address(svi.ip)
                for _, r_intf, r_net in router_lans:
                    if svi_ip_obj in r_net:
                        matched_rtr_gw = r_intf.ip
                        break
            except Exception:
                pass

        svi_ok = bool(svi and svi.ip and matched_rtr_gw and not svi.shutdown)
        sc, st = _score_cell("Base", 2, 2 if svi_ok else (1 if (svi and svi.ip and not svi.shutdown) else 0))
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli=" ip address 192.168.7.4 255.255.255.0",
                student_cli=f" ip address {svi.ip} {svi.mask}" if (svi and svi.ip) else " no ip address",
                scores=sc,
                status=st,
            )
        )
        if svi and svi.shutdown:
            sw_rows.append(MatrixRow(device=sname, expected_cli="!", student_cli=" shutdown", status="missing", comment="Interface Vlan1 éteinte (shutdown) !"))
        else:
            sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

        gw_val = sw.default_gateway if sw else None
        gw_ok = bool(gw_val and (not matched_rtr_gw or gw_val == matched_rtr_gw))
        sc, st = _score_cell("Base", 1, 1 if gw_ok else 0)
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli=f"ip default-gateway {matched_rtr_gw or '192.168.7.1'}",
                student_cli=f"ip default-gateway {gw_val}" if gw_val else "",
                scores=sc,
                status=st,
            )
        )
        sw_rows.append(MatrixRow(row_type="separator", device=sname, expected_cli="!", student_cli="!"))

        # 5. Console & VTY lines on Switch
        con = next((v for k, v in (sw.lines.items() if sw else []) if "con" in k.lower()), None)
        sw_rows.append(MatrixRow(device=sname, expected_cli="line con 0", student_cli="line con 0" if con else "", status="ok" if con else "missing"))
        con_pwd_ok = bool(con and (con.password or con.login == "login local"))
        sc, st = _score_cell("Base", 1, 1 if con_pwd_ok else 0)
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli=" password 7 0822455D0A16",
                student_cli=f" password {'7 ' if con.encrypted else ''}{con.password}" if (con and con.password) else "",
                scores=sc,
                status=st,
            )
        )
        con_log_ok = bool(con and con.login)
        sc, st = _score_cell("Base", 1, 1 if con_log_ok else 0)
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli=" login",
                student_cli=f" {con.login}" if (con and con.login) else "",
                scores=sc,
                status=st,
            )
        )

        vty = next((v for k, v in (sw.lines.items() if sw else []) if "vty" in k.lower()), None)
        sw_rows.append(MatrixRow(device=sname, expected_cli="line vty 0 4", student_cli=f"line {vty.line_name}" if vty else "", status="ok" if vty else "missing"))
        vty_pwd_ok = bool(vty and (vty.password or vty.login == "login local"))
        sc, st = _score_cell("Base", 1, 1 if vty_pwd_ok else 0)
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli=" password 7 0822455D0A16",
                student_cli=f" password {'7 ' if vty.encrypted else ''}{vty.password}" if (vty and vty.password) else "",
                scores=sc,
                status=st,
            )
        )
        sc, st = _score_cell("Base", 0, 0)
        sw_rows.append(
            MatrixRow(
                device=sname,
                expected_cli=" login",
                student_cli=f" {vty.login}" if (vty and vty.login) else "",
                scores=sc,
                status="ok" if (vty and vty.login) else "missing",
            )
        )

    # ==========================================================================
    # COMPUTE TOTALS & LIVE PONDERATION (DEFAULT 4 x 1.25 + 1.0 = 6.0)
    # ==========================================================================
    _assign_stable_row_keys("Rtr", rtr_rows)
    _assign_stable_row_keys("sw", sw_rows)

    grid = StudentMatrixGrid(
        rtr_sheet=MatrixSheet(sheet_name="Rtr", categories=rtr_cats, rows=rtr_rows, totals={}),
        sw_sheet=MatrixSheet(sheet_name="sw", categories=sw_cats, rows=sw_rows, totals={}),
        theme_breakdown=[],
        base_point=1.0,
        final_grade_6=1.0,
    )
    pond = exam_profile.ponderation or default_cc1_ponderation()
    updated_dict = recompute_matrix_grid_ponderation(grid.model_dump(), pond)
    return StudentMatrixGrid.model_validate(updated_dict)


# ==============================================================================
# PONDERATION ENGINE & GENERIC SEMANTIC REFERENCE MATRIX BUILDER
# ==============================================================================


def default_cc1_ponderation() -> MatrixPonderationConfig:
    """Exact Rivero 260424 CC1 ponderation: 4 themes x 1.25 + 1.0 = 6.0."""
    return MatrixPonderationConfig(
        mode="themes_plus_base",
        base_point=1.0,
        rounding_step=0.01,
        pass_threshold_pct=60.0,
        themes=[
            ThemeWeightRule(
                id="th_dhcp_sec",
                title="1. DHCP (4/6) + Snooping (1.5/6) + Starvation (0.5/6)",
                max_points=1.25,
                components=[
                    ThemeComponentWeight(sheet="Rtr", category="DHCP", weight=4.0),
                    ThemeComponentWeight(sheet="sw", category="Snooping", weight=1.5),
                    ThemeComponentWeight(sheet="sw", category="Starvation", weight=0.5),
                ],
            ),
            ThemeWeightRule(
                id="th_rip",
                title="2. Routage Dynamique RIPv2",
                max_points=1.25,
                components=[
                    ThemeComponentWeight(sheet="Rtr", category="RIP", weight=1.0),
                ],
            ),
            ThemeWeightRule(
                id="th_stat",
                title="3. Routage Statique, Résumé & WAN ISP (EIGRP 65200)",
                max_points=1.25,
                components=[
                    ThemeComponentWeight(sheet="Rtr", category="Statique", weight=1.0),
                ],
            ),
            ThemeWeightRule(
                id="th_base_addr",
                title="4. Base (2/6) + Adressage (3/6) + VLANs/Trunks (1/6)",
                max_points=1.25,
                components=[
                    ThemeComponentWeight(sheet="all", category="Base", weight=2.0),
                    ThemeComponentWeight(sheet="Rtr", category="Adressage", weight=3.0),
                    ThemeComponentWeight(sheet="sw", category="Autres", weight=1.0),
                ],
            ),
        ],
        row_max_overrides={},
    )


def infer_ponderation_from_sheets(
    rtr_cats: List[str],
    sw_cats: List[str],
) -> MatrixPonderationConfig:
    """Builds a fallback ponderation when none is defined on ExamProfile."""
    themes: List[ThemeWeightRule] = []
    base_comps: List[ThemeComponentWeight] = []
    if "Base" in rtr_cats and "Base" in sw_cats:
        base_comps.append(ThemeComponentWeight(sheet="all", category="Base", weight=1.0))
    elif "Base" in rtr_cats:
        base_comps.append(ThemeComponentWeight(sheet="Rtr", category="Base", weight=1.0))
    elif "Base" in sw_cats:
        base_comps.append(ThemeComponentWeight(sheet="sw", category="Base", weight=1.0))
    if base_comps:
        themes.append(ThemeWeightRule(id="th_base", title="1. Config. de base", max_points=1.25, components=base_comps))

    addr_comps: List[ThemeComponentWeight] = []
    if "Adressage" in rtr_cats:
        addr_comps.append(ThemeComponentWeight(sheet="Rtr", category="Adressage", weight=1.0))
    if "Autres" in sw_cats:
        addr_comps.append(ThemeComponentWeight(sheet="sw", category="Autres", weight=1.0))
    if addr_comps:
        themes.append(ThemeWeightRule(id="th_addr", title="2. Adressage & Connectivité", max_points=1.25, components=addr_comps))

    rout_comps: List[ThemeComponentWeight] = []
    for c in ("Statique", "Routage", "RIP"):
        if c in rtr_cats:
            rout_comps.append(ThemeComponentWeight(sheet="Rtr", category=c, weight=1.0))
    if rout_comps:
        themes.append(ThemeWeightRule(id="th_rout", title="3. Routage", max_points=1.25, components=rout_comps))

    sec_comps: List[ThemeComponentWeight] = []
    if "DHCP" in rtr_cats:
        sec_comps.append(ThemeComponentWeight(sheet="Rtr", category="DHCP", weight=1.0))
    if "Snooping" in sw_cats:
        sec_comps.append(ThemeComponentWeight(sheet="sw", category="Snooping", weight=1.0))
    if "Starvation" in sw_cats:
        sec_comps.append(ThemeComponentWeight(sheet="sw", category="Starvation", weight=1.0))
    if sec_comps:
        themes.append(ThemeWeightRule(id="th_dhcp_sec", title="4. DHCP & Sécurité L2", max_points=1.25, components=sec_comps))

    if not themes:
        return default_cc1_ponderation()

    per_t = round(5.0 / len(themes), 4)
    running = 0.0
    for idx, t in enumerate(themes):
        if idx == len(themes) - 1:
            t.max_points = round(5.0 - running, 4)
        else:
            t.max_points = per_t
            running += per_t

    return MatrixPonderationConfig(
        mode="themes_plus_base",
        base_point=1.0,
        rounding_step=0.01,
        pass_threshold_pct=60.0,
        themes=themes,
        row_max_overrides={},
    )


def _assign_stable_row_keys(sheet_name: str, rows: List[MatrixRow]) -> None:
    seen: Dict[str, int] = {}
    for row in rows:
        if row.row_key:
            continue
        cli_sig = (row.expected_cli or row.student_cli or row.row_type).strip()[:40]
        base_sig = f"{sheet_name}:{row.device}:{cli_sig}"
        occ = seen.get(base_sig, 0) + 1
        seen[base_sig] = occ
        row.row_key = f"{base_sig}#{occ}"


def _calc_dict_totals(cats: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    res: Dict[str, Dict[str, float]] = {}
    for c in cats:
        m_sum = sum(float(r.get("scores", {}).get(c, {}).get("max", 0.0)) for r in rows)
        o_sum = sum(float(r.get("scores", {}).get(c, {}).get("obt", 0.0)) for r in rows)
        pct = (o_sum / m_sum) if m_sum > 0 else 0.0
        res[c] = {"max": round(m_sum, 2), "obt": round(o_sum, 2), "pct": round(pct, 4)}
    return res


def _round_to_step(value: float, step: float) -> float:
    if step <= 0 or step == 0.01:
        return round(value, 2)
    rounded = round(round(value / step) * step, 4)
    return round(rounded, 2)


def recompute_matrix_grid_ponderation(
    grid_dict: Dict[str, Any],
    ponderation: Optional[MatrixPonderationConfig] = None,
) -> Dict[str, Any]:
    """
    Applies row_max_overrides and MatrixPonderationConfig onto a matrix_grid dict
    in-place (returning the updated dict), recalculating totals, theme_breakdown,
    and final_grade_6 instantaneously without re-parsing student configs.
    """
    rtr_sheet = grid_dict.get("rtr_sheet", {})
    sw_sheet = grid_dict.get("sw_sheet", {})
    rtr_cats: List[str] = list(rtr_sheet.get("categories", []))
    sw_cats: List[str] = list(sw_sheet.get("categories", []))

    pond = ponderation or infer_ponderation_from_sheets(rtr_cats, sw_cats)
    overrides = pond.row_max_overrides or {}

    # 1) Assign stable row_keys if missing & apply row_max_overrides
    for sheet_name, sheet_obj in (("Rtr", rtr_sheet), ("sw", sw_sheet)):
        cats = list(sheet_obj.get("categories", []))
        rows = list(sheet_obj.get("rows", []))
        seen: Dict[str, int] = {}
        for row in rows:
            rk = row.get("row_key") or ""
            if not rk:
                cli_sig = (row.get("expected_cli") or row.get("student_cli") or row.get("row_type") or "").strip()[:40]
                base_sig = f"{sheet_name}:{row.get('device', '')}:{cli_sig}"
                occ = seen.get(base_sig, 0) + 1
                seen[base_sig] = occ
                rk = f"{base_sig}#{occ}"
                row["row_key"] = rk

            if rk in overrides and row.get("row_type", "line") == "line":
                new_max = max(0.0, float(overrides[rk]))
                scores = row.setdefault("scores", {})
                primary_cat = next(iter(scores.keys()), cats[0] if cats else "Base")
                cell = scores.get(primary_cat, {"max": 0.0, "obt": 0.0})
                old_max = float(cell.get("max", 0.0))
                old_obt = float(cell.get("obt", 0.0))
                status = row.get("status", "neutral")

                if new_max == 0.0:
                    new_obt = 0.0
                elif status == "ok" or (old_max > 0 and old_obt >= old_max):
                    new_obt = new_max
                elif old_max > 0 and old_obt > 0:
                    new_obt = round(new_max * (old_obt / old_max), 2)
                else:
                    new_obt = 0.0

                scores[primary_cat] = {"max": round(new_max, 2), "obt": round(new_obt, 2)}
                if new_max == 0.0 and new_obt == 0.0:
                    row["status"] = "neutral"
                elif new_obt >= new_max:
                    row["status"] = "ok"
                elif new_obt > 0:
                    row["status"] = "partial"
                else:
                    row["status"] = "missing"

    # 2) Recalculate totals per sheet/category
    rtr_totals = _calc_dict_totals(rtr_cats, rtr_sheet.get("rows", []))
    sw_totals = _calc_dict_totals(sw_cats, sw_sheet.get("rows", []))
    rtr_sheet["totals"] = rtr_totals
    sw_sheet["totals"] = sw_totals

    grand_max = sum(v["max"] for v in rtr_totals.values()) + sum(v["max"] for v in sw_totals.values())
    grand_obt = sum(v["obt"] for v in rtr_totals.values()) + sum(v["obt"] for v in sw_totals.values())
    grand_pct = (grand_obt / grand_max) if grand_max > 0 else 0.0

    # 3) Compute Swiss grade breakdown
    base_pt = float(pond.base_point)
    theme_breakdown: List[Dict[str, Any]] = []

    if pond.mode == "linear_total":
        earned = round(grand_pct * (6.0 - base_pt), 2)
        theme_breakdown.append({
            "id": "linear_total",
            "title": "Barème Linéaire Global (Points obtenus / Max)",
            "details": f"Total grille: {grand_obt:.1f}/{grand_max:.1f} ({grand_pct * 100:.1f}%)",
            "awarded": earned,
            "max": round(6.0 - base_pt, 2),
        })
        raw_grade = base_pt + earned
    elif pond.mode == "threshold_total":
        thr = max(0.05, min(0.95, float(pond.pass_threshold_pct) / 100.0))
        if grand_pct >= thr:
            raw_grade = 4.0 + 2.0 * (grand_pct - thr) / max(1.0 - thr, 1e-6)
        else:
            raw_grade = base_pt + (4.0 - base_pt) * (grand_pct / thr)
        theme_breakdown.append({
            "id": "threshold_total",
            "title": f"Barème Fédéral à Seuil (4.0 à {pond.pass_threshold_pct:.0f}%)",
            "details": f"Total grille: {grand_obt:.1f}/{grand_max:.1f} ({grand_pct * 100:.1f}%)",
            "awarded": round(max(0.0, raw_grade - base_pt), 2),
            "max": round(6.0 - base_pt, 2),
        })
    else:
        sum_themes = 0.0
        for theme in pond.themes:
            weighted_sum = 0.0
            weight_sum = 0.0
            detail_parts: List[str] = []

            for comp in theme.components:
                if comp.weight <= 0:
                    continue
                if comp.sheet == "all":
                    c_max = rtr_totals.get(comp.category, {}).get("max", 0.0) + sw_totals.get(comp.category, {}).get("max", 0.0)
                    c_obt = rtr_totals.get(comp.category, {}).get("obt", 0.0) + sw_totals.get(comp.category, {}).get("obt", 0.0)
                elif comp.sheet == "Rtr":
                    c_max = rtr_totals.get(comp.category, {}).get("max", 0.0)
                    c_obt = rtr_totals.get(comp.category, {}).get("obt", 0.0)
                else:
                    c_max = sw_totals.get(comp.category, {}).get("max", 0.0)
                    c_obt = sw_totals.get(comp.category, {}).get("obt", 0.0)

                if c_max > 0:
                    c_pct = c_obt / c_max
                    weighted_sum += comp.weight * c_pct
                    weight_sum += comp.weight
                    detail_parts.append(f"{comp.category}: {c_obt:.0f}/{c_max:.0f}")
                elif c_max == 0 and c_obt == 0:
                    # Keep detail visible if this category actually exists on sheet with max 0
                    if comp.category in rtr_cats or comp.category in sw_cats:
                        detail_parts.append(f"{comp.category}: 0/0")

            if weight_sum > 0:
                theme_pct = weighted_sum / weight_sum
                awarded = round(theme_pct * float(theme.max_points), 2)
                sum_themes += awarded
                theme_breakdown.append({
                    "id": theme.id,
                    "title": theme.title,
                    "details": " | ".join(detail_parts) or "Aucun point actif",
                    "awarded": awarded,
                    "max": round(float(theme.max_points), 2),
                })

        if not theme_breakdown:
            earned = round(grand_pct * (6.0 - base_pt), 2)
            raw_grade = base_pt + earned
            theme_breakdown.append({
                "id": "fallback_linear",
                "title": "Score Global",
                "details": f"Total: {grand_obt:.1f}/{grand_max:.1f}",
                "awarded": earned,
                "max": round(6.0 - base_pt, 2),
            })
        else:
            raw_grade = base_pt + sum_themes

    clamped = max(1.0, min(6.0, raw_grade))
    final_6 = _round_to_step(clamped, float(pond.rounding_step))
    final_6 = max(1.0, min(6.0, final_6))

    grid_dict["rtr_sheet"] = rtr_sheet
    grid_dict["sw_sheet"] = sw_sheet
    grid_dict["theme_breakdown"] = theme_breakdown
    grid_dict["base_point"] = round(base_pt, 2)
    grid_dict["final_grade_6"] = final_6
    return grid_dict


# ==============================================================================
# GENERIC SEMANTIC REFERENCE MATRIX BUILDER (ANY IMPORTED OR STUDIO CC)
# ==============================================================================


def _norm_intf_key(name: str) -> str:
    n = name.strip().lower()
    for prefix, short in (("fastethernet", "fa"), ("gigabitethernet", "gi"), ("serial", "se"), ("vlan", "vl"), ("loopback", "lo")):
        if n.startswith(prefix):
            return short + n[len(prefix):]
    return n


def _is_fixed_interface(dev_name: str, intf: InterfaceConfig, exam_profile: ExamProfile) -> Optional[str]:
    if intf.ip and intf.ip.startswith("172.16."):
        return "172.16.0.0/24"
    for lnk in exam_profile.expected_links:
        if lnk.fixed_subnet:
            if (lnk.source.lower() == dev_name.lower() and _norm_intf_key(lnk.source_port or "") == _norm_intf_key(intf.name)) or (
                lnk.target.lower() == dev_name.lower() and _norm_intf_key(lnk.target_port or "") == _norm_intf_key(intf.name)
            ):
                return lnk.fixed_subnet
    return None


def _build_generic_reference_matrix_grid(
    exam_profile: ExamProfile,
    devices: Dict[str, ParsedDevice],
) -> StudentMatrixGrid:
    """
    Compares student ParsedDevices against exam_profile.reference_configs line-by-line
    using semantic validation (dynamic non-fixed student subnets, HEG DHCP exclusions,
    semantic helper-address, static routes, RIP/OSPF/EIGRP, VLANs, Snooping, Port-Security).
    """
    ref_devices: Dict[str, ParsedDevice] = {}
    for name, text in exam_profile.reference_configs.items():
        if not text.strip():
            continue
        parsed_single = parse_multiple_configs([(f"{name}.txt", text)])
        if parsed_single:
            dev_obj = next(iter(parsed_single.values()))
            ref_devices[name] = dev_obj

    # Preserve order from expected_devices where available
    exp_map = {ed.hostname.lower(): ed for ed in exam_profile.expected_devices}
    ordered_names = [ed.hostname for ed in exam_profile.expected_devices if ed.hostname in ref_devices]
    for k in ref_devices:
        if k not in ordered_names:
            ordered_names.append(k)

    ref_routers = [(n, ref_devices[n]) for n in ordered_names if ref_devices[n].device_type in ("router", "switch-l3")]
    ref_switches = [
        (n, ref_devices[n])
        for n in ordered_names
        if ref_devices[n].device_type == "switch" and not (exp_map.get(n.lower()) and exp_map[n.lower()].is_external)
    ]

    # Dynamic category selection matching features in reference configs
    has_static = any(bool(r.routing.static_routes) for _, r in ref_routers)
    has_dyn = any(r.routing.rip.enabled or bool(r.routing.ospf) or bool(r.routing.eigrp) for _, r in ref_routers)
    has_dhcp = any(bool(r.dhcp_pools) or any(i.helper_addresses for i in r.interfaces.values()) for _, r in ref_routers)
    has_snoop = any(s.dhcp_snooping.enabled or bool(s.dhcp_snooping.vlans) for _, s in ref_switches)
    has_starv = any(
        any(i.port_security_enabled or i.dhcp_snooping_rate_limit is not None for i in s.interfaces.values())
        for _, s in ref_switches
    )

    rtr_cats = ["Base", "Adressage"]
    if has_static:
        rtr_cats.append("Statique")
    if has_dyn:
        rtr_cats.append("Routage")
    if has_dhcp:
        rtr_cats.append("DHCP")

    sw_cats = ["Base"]
    if has_snoop:
        sw_cats.append("Snooping")
    if has_starv:
        sw_cats.append("Starvation")
    sw_cats.append("Autres")

    # Map reference IPs -> reference device name for semantic helper-address lookup
    ref_ip_to_host: Dict[str, str] = {}
    for rk, rd in ref_devices.items():
        for intf in rd.interfaces.values():
            if intf.ip:
                ref_ip_to_host[intf.ip] = rk

    # Collect student router active networks for cross-device validation
    student_router_nets: List[Tuple[str, InterfaceConfig, ipaddress.IPv4Network]] = []
    for sd in devices.values():
        if sd.device_type in ("router", "switch-l3"):
            for intf in sd.interfaces.values():
                if intf.ip and intf.network and intf.prefixlen:
                    try:
                        student_router_nets.append((sd.hostname, intf, ipaddress.IPv4Network(f"{intf.network}/{intf.prefixlen}", strict=False)))
                    except Exception:
                        pass

    rtr_rows: List[MatrixRow] = []
    sw_rows: List[MatrixRow] = []

    def _emit_base_rows(target_rows: List[MatrixRow], ref_d: ParsedDevice, stu_d: Optional[ParsedDevice], dev_label: str) -> None:
        sc, st = _score_cell("Base", 1, 1 if (stu_d and stu_d.hostname.lower() == ref_d.hostname.lower()) else 0)
        target_rows.append(MatrixRow(
            device=dev_label,
            expected_cli=f"hostname {ref_d.hostname}",
            student_cli=f"hostname {stu_d.hostname}" if stu_d else "(absent)",
            scores=sc,
            status=st,
        ))
        if ref_d.service_password_encryption:
            sc, st = _score_cell("Base", 1, 1 if (stu_d and stu_d.service_password_encryption) else 0)
            target_rows.append(MatrixRow(
                device=dev_label,
                expected_cli="service password-encryption",
                student_cli="service password-encryption" if (stu_d and stu_d.service_password_encryption) else "",
                scores=sc,
                status=st,
            ))
        if ref_d.no_ip_domain_lookup:
            sc, st = _score_cell("Base", 1, 1 if (stu_d and stu_d.no_ip_domain_lookup) else 0)
            target_rows.append(MatrixRow(
                device=dev_label,
                expected_cli="no ip domain-lookup",
                student_cli="no ip domain-lookup" if (stu_d and stu_d.no_ip_domain_lookup) else "",
                scores=sc,
                status=st,
            ))
        if ref_d.enable_secret:
            sc, st = _score_cell("Base", 1, 1 if (stu_d and stu_d.enable_secret) else 0)
            target_rows.append(MatrixRow(
                device=dev_label,
                expected_cli="enable secret ***",
                student_cli="enable secret ***" if (stu_d and stu_d.enable_secret) else "",
                scores=sc,
                status=st,
            ))
        if "banner motd" in ref_d.raw_text.lower():
            has_banner = bool(stu_d and "banner motd" in stu_d.raw_text.lower())
            sc, st = _score_cell("Base", 1, 1 if has_banner else 0)
            target_rows.append(MatrixRow(
                device=dev_label,
                expected_cli="banner motd #...#",
                student_cli="banner motd #...#" if has_banner else "",
                scores=sc,
                status=st,
            ))
        for line_kw in ("con", "vty"):
            ref_ln = next((v for k, v in ref_d.lines.items() if line_kw in k.lower()), None)
            if not ref_ln:
                continue
            stu_ln = next((v for k, v in (stu_d.lines.items() if stu_d else []) if line_kw in k.lower()), None)
            pwd_ok = bool(stu_ln and (stu_ln.password or stu_ln.login == "login local") and stu_ln.login)
            sc, st = _score_cell("Base", 1, 1 if pwd_ok else 0)
            stu_desc = f"line {stu_ln.line_name} ({'pwd+login' if pwd_ok else 'incomplet'})" if stu_ln else ""
            target_rows.append(MatrixRow(
                device=dev_label,
                expected_cli=f"line {ref_ln.line_name} + password + login",
                student_cli=stu_desc,
                scores=sc,
                status=st,
                comment="" if pwd_ok else f"Mot de passe ou login manquant sur line {line_kw}",
            ))

    # ==========================================================================
    # EVALUATE EACH REFERENCE ROUTER
    # ==========================================================================
    for rname, ref_r in ref_routers:
        stu_r = _get_dev(devices, rname)
        rtr_rows.append(MatrixRow(
            row_type="device_header",
            device=rname,
            expected_cli=f"=== {rname} ===",
            student_cli=f"=== {stu_r.hostname if stu_r else 'ABSENT'} ===",
            status="ok" if stu_r else "missing",
        ))

        _emit_base_rows(rtr_rows, ref_r, stu_r, rname)

        stu_pool_list = list(stu_r.dhcp_pools.values()) if stu_r else []

        # DHCP Excluded & Pools
        if ref_r.dhcp_excluded_ranges:
            for idx_e, ref_ex in enumerate(ref_r.dhcp_excluded_ranges):
                ref_ex_str = f"ip dhcp excluded-address {ref_ex.get('start', '')} {ref_ex.get('end', '')}".strip()
                stu_ex = stu_r.dhcp_excluded_ranges[idx_e] if (stu_r and idx_e < len(stu_r.dhcp_excluded_ranges)) else None
                stu_ex_str = f"ip dhcp excluded-address {stu_ex.get('start', '')} {stu_ex.get('end', '')}".strip() if stu_ex else ""
                ok_ex = False
                comment = ""
                if stu_ex:
                    matched_pool = stu_pool_list[idx_e] if idx_e < len(stu_pool_list) else (stu_pool_list[0] if stu_pool_list else None)
                    if matched_pool and matched_pool.network and matched_pool.mask:
                        try:
                            p_net = ipaddress.IPv4Network(f"{matched_pool.network}/{matched_pool.mask}", strict=False)
                            exp_end = p_net.network_address + (27 if p_net.prefixlen == 26 else 77 if p_net.prefixlen == 24 else 10)
                            s_end = ipaddress.IPv4Address(stu_ex.get("end") or stu_ex.get("start"))
                            ok_ex = s_end >= exp_end
                            if not ok_ex:
                                comment = f"Fin d'exclusion trop basse ({s_end} < attendu {exp_end})"
                        except Exception:
                            ok_ex = True
                    else:
                        ok_ex = True
                sc, st = _score_cell("DHCP", 1, 1 if ok_ex else (0.5 if stu_ex else 0))
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=ref_ex_str,
                    student_cli=stu_ex_str,
                    scores=sc,
                    status=st,
                    comment=comment,
                ))

        for idx_p, ref_pool in enumerate(ref_r.dhcp_pools.values()):
            stu_pool = stu_pool_list[idx_p] if idx_p < len(stu_pool_list) else None
            sc_net, st_net = _score_cell("DHCP", 1, 1 if (stu_pool and stu_pool.network and stu_pool.mask) else 0)
            rtr_rows.append(MatrixRow(
                device=rname,
                expected_cli=f"ip dhcp pool {ref_pool.name} -> {ref_pool.network} {ref_pool.mask}",
                student_cli=f"ip dhcp pool {stu_pool.name} -> {stu_pool.network} {stu_pool.mask}" if stu_pool else "",
                scores=sc_net,
                status=st_net,
                comment="Sous-réseau choisi dynamiquement par l'étudiant" if (stu_pool and stu_pool.network) else "",
            ))
            if ref_pool.default_router:
                gw_ok = bool(
                    stu_pool and stu_pool.default_router and any(
                        intf.ip == stu_pool.default_router for _, intf, _ in student_router_nets
                    )
                )
                sc_gw, st_gw = _score_cell("DHCP", 1, 1 if gw_ok else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" default-router {ref_pool.default_router}",
                    student_cli=f" default-router {stu_pool.default_router}" if (stu_pool and stu_pool.default_router) else "",
                    scores=sc_gw,
                    status=st_gw,
                ))
            if ref_pool.dns_servers:
                dns_ok = bool(stu_pool and stu_pool.dns_servers)
                sc_dns, st_dns = _score_cell("DHCP", 1, 1 if dns_ok else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" dns-server {' '.join(ref_pool.dns_servers)}",
                    student_cli=f" dns-server {' '.join(stu_pool.dns_servers)}" if (stu_pool and stu_pool.dns_servers) else "",
                    scores=sc_dns,
                    status=st_dns,
                ))

        # Interfaces (Adressage + helper-address)
        ref_intfs = [i for i in ref_r.interfaces.values() if i.ip or i.encapsulation_dot1q]
        for ref_i in ref_intfs:
            stu_i = None
            if stu_r:
                rk_norm = _norm_intf_key(ref_i.name)
                stu_i = next((si for si in stu_r.interfaces.values() if _norm_intf_key(si.name) == rk_norm), None)
                if not stu_i and ref_i.encapsulation_dot1q:
                    stu_i = next((si for si in stu_r.interfaces.values() if si.encapsulation_dot1q == ref_i.encapsulation_dot1q), None)

            if ref_i.encapsulation_dot1q:
                vl_ok = bool(stu_i and stu_i.encapsulation_dot1q == ref_i.encapsulation_dot1q)
                sc, st = _score_cell("Adressage", 1, 1 if vl_ok else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f"interface {ref_i.name} (encap dot1Q {ref_i.encapsulation_dot1q})",
                    student_cli=f"interface {stu_i.name} (encap dot1Q {stu_i.encapsulation_dot1q})" if stu_i else "",
                    scores=sc,
                    status=st,
                ))

            if ref_i.ip:
                fixed_sub = _is_fixed_interface(rname, ref_i, exam_profile)
                ok_ip = False
                comment = ""
                if stu_i and stu_i.ip and not stu_i.shutdown:
                    if fixed_sub:
                        try:
                            ok_ip = ipaddress.IPv4Address(stu_i.ip) in ipaddress.IPv4Network(fixed_sub, strict=False)
                            if not ok_ip:
                                comment = f"IP {stu_i.ip} hors du réseau fixe imposé {fixed_sub}"
                        except Exception:
                            ok_ip = False
                    else:
                        ok_ip = True
                        if ref_i.prefixlen and stu_i.prefixlen and ref_i.prefixlen != stu_i.prefixlen:
                            comment = f"Masque /{stu_i.prefixlen} différent de /{ref_i.prefixlen}"
                elif stu_i and stu_i.ip and stu_i.shutdown:
                    comment = "Interface encore shutdown (no shutdown manquant)"

                sc, st = _score_cell("Adressage", 1, 1 if ok_ip else (0.5 if (stu_i and stu_i.ip and stu_i.shutdown) else 0))
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f"interface {ref_i.name} -> ip address {ref_i.ip} {ref_i.mask}",
                    student_cli=f"interface {stu_i.name} -> ip address {stu_i.ip} {stu_i.mask}{' (shutdown)' if stu_i.shutdown else ''}" if (stu_i and stu_i.ip) else "",
                    scores=sc,
                    status=st,
                    comment=comment,
                ))

            for helper_ip in ref_i.helper_addresses:
                target_host = ref_ip_to_host.get(helper_ip)
                stu_target = _get_dev(devices, target_host) if target_host else None
                stu_target_ips = {i.ip for i in stu_target.interfaces.values() if i.ip} if stu_target else set()
                stu_helpers = stu_i.helper_addresses if stu_i else []
                helper_ok = bool(stu_helpers and (not stu_target_ips or any(h in stu_target_ips for h in stu_helpers)))
                sc_h, st_h = _score_cell("DHCP", 1, 1 if helper_ok else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" ({ref_i.name}) ip helper-address {helper_ip}",
                    student_cli=f" ip helper-address {', '.join(stu_helpers)}" if stu_helpers else "",
                    scores=sc_h,
                    status=st_h,
                    comment="" if helper_ok else f"Doit pointer vers l'IP de {target_host or 'serveur DHCP'}",
                ))

        # Static Routes (Statique)
        for sr in ref_r.routing.static_routes:
            is_def = sr.dest == "0.0.0.0" and sr.mask == "0.0.0.0"
            stu_srs = stu_r.routing.static_routes if stu_r else []
            if is_def:
                matched_sr = next((x for x in stu_srs if x.dest == "0.0.0.0" and x.mask == "0.0.0.0"), None)
            else:
                matched_sr = next((x for x in stu_srs if x.dest != "0.0.0.0"), None)
            sc_s, st_s = _score_cell("Statique", 1, 1 if matched_sr else 0)
            rtr_rows.append(MatrixRow(
                device=rname,
                expected_cli=sr.raw or f"ip route {sr.dest} {sr.mask} {sr.next_hop}",
                student_cli=(matched_sr.raw or f"ip route {matched_sr.dest} {matched_sr.mask} {matched_sr.next_hop}") if matched_sr else "",
                scores=sc_s,
                status=st_s,
            ))

        # Dynamic Routing (Routage: RIP, OSPF, EIGRP)
        if ref_r.routing.rip.enabled:
            rip_ok = bool(stu_r and stu_r.routing.rip.enabled and stu_r.routing.rip.version == 2)
            sc, st = _score_cell("Routage", 1, 1 if rip_ok else 0)
            rtr_rows.append(MatrixRow(
                device=rname,
                expected_cli="router rip + version 2",
                student_cli=f"router rip (v{stu_r.routing.rip.version})" if (stu_r and stu_r.routing.rip.enabled) else "",
                scores=sc,
                status=st,
            ))
            if ref_r.routing.rip.no_auto_summary:
                no_auto = bool(stu_r and stu_r.routing.rip.no_auto_summary)
                sc, st = _score_cell("Routage", 1, 1 if no_auto else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=" no auto-summary",
                    student_cli=" no auto-summary" if no_auto else "",
                    scores=sc,
                    status=st,
                ))
            if ref_r.routing.rip.networks:
                stu_nets_needed = [
                    i.network for i in (stu_r.interfaces.values() if stu_r else [])
                    if i.network and not i.shutdown and not (i.ip and i.ip.startswith("172.16."))
                ]
                covered = False
                if stu_r and stu_r.routing.rip.networks:
                    if not stu_nets_needed:
                        covered = True
                    else:
                        covered = all(
                            any(sn.split(".")[:2] == rn.split(".")[:2] for rn in stu_r.routing.rip.networks)
                            for sn in stu_nets_needed
                        )
                sc, st = _score_cell("Routage", 1, 1 if covered else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" network {', '.join(ref_r.routing.rip.networks[:3])}",
                    student_cli=f" network {', '.join(stu_r.routing.rip.networks)}" if (stu_r and stu_r.routing.rip.networks) else "",
                    scores=sc,
                    status=st,
                ))
            if ref_r.routing.rip.passive_interfaces:
                has_pass = bool(stu_r and stu_r.routing.rip.passive_interfaces)
                sc, st = _score_cell("Routage", 1, 1 if has_pass else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" passive-interface {', '.join(ref_r.routing.rip.passive_interfaces)}",
                    student_cli=f" passive-interface {', '.join(stu_r.routing.rip.passive_interfaces)}" if has_pass else "",
                    scores=sc,
                    status=st,
                ))

        for ref_ospf in ref_r.routing.ospf.values():
            stu_ospf = next(iter(stu_r.routing.ospf.values()), None) if (stu_r and stu_r.routing.ospf) else None
            sc, st = _score_cell("Routage", 1, 1 if stu_ospf else 0)
            rtr_rows.append(MatrixRow(
                device=rname,
                expected_cli=f"router ospf {ref_ospf.process_id}",
                student_cli=f"router ospf {stu_ospf.process_id}" if stu_ospf else "",
                scores=sc,
                status=st,
            ))
            if ref_ospf.networks:
                ok_nets = bool(stu_ospf and len(stu_ospf.networks) >= len(ref_ospf.networks))
                sc, st = _score_cell("Routage", 1, 1 if ok_nets else (0.5 if (stu_ospf and stu_ospf.networks) else 0))
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" network {ref_ospf.networks[0].get('network')} {ref_ospf.networks[0].get('wildcard')} area {ref_ospf.networks[0].get('area')} ({len(ref_ospf.networks)}x)",
                    student_cli=", ".join(f"{n.get('network')} area {n.get('area')}" for n in stu_ospf.networks) if (stu_ospf and stu_ospf.networks) else "",
                    scores=sc,
                    status=st,
                ))
            if ref_ospf.passive_interfaces:
                has_p = bool(stu_ospf and stu_ospf.passive_interfaces)
                sc, st = _score_cell("Routage", 1, 1 if has_p else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=f" passive-interface {', '.join(ref_ospf.passive_interfaces)}",
                    student_cli=f" passive-interface {', '.join(stu_ospf.passive_interfaces)}" if has_p else "",
                    scores=sc,
                    status=st,
                ))

        for ref_eig in ref_r.routing.eigrp.values():
            stu_eig = stu_r.routing.eigrp.get(ref_eig.as_number) if stu_r else None
            if not stu_eig and stu_r and stu_r.routing.eigrp:
                stu_eig = next(iter(stu_r.routing.eigrp.values()), None)
            sc, st = _score_cell("Routage", 1, 1 if stu_eig else 0)
            rtr_rows.append(MatrixRow(
                device=rname,
                expected_cli=f"router eigrp {ref_eig.as_number}",
                student_cli=f"router eigrp {stu_eig.as_number}" if stu_eig else "",
                scores=sc,
                status=st,
            ))
            for enet in ref_eig.networks:
                ip_part = enet.get("network", "")
                wc_part = enet.get("wildcard")
                exp_str = f" network {ip_part} {wc_part}" if wc_part else f" network {ip_part}"
                stu_net_strs = [
                    f"network {sn.get('network')} {sn.get('wildcard')}" if sn.get("wildcard") else f"network {sn.get('network')}"
                    for sn in (stu_eig.networks if stu_eig else [])
                ]
                matched_net = bool(stu_eig and stu_eig.networks)
                sc_n, st_n = _score_cell("Routage", 1, 1 if matched_net else 0)
                rtr_rows.append(MatrixRow(
                    device=rname,
                    expected_cli=exp_str,
                    student_cli=", ".join(stu_net_strs) if stu_net_strs else "",
                    scores=sc_n,
                    status=st_n,
                ))

    # ==========================================================================
    # EVALUATE EACH REFERENCE SWITCH
    # ==========================================================================
    for sname, ref_sw in ref_switches:
        stu_sw = _get_dev(devices, sname)
        sw_rows.append(MatrixRow(
            row_type="device_header",
            device=sname,
            expected_cli=f"=== {sname} ===",
            student_cli=f"=== {stu_sw.hostname if stu_sw else 'ABSENT'} ===",
            status="ok" if stu_sw else "missing",
        ))

        _emit_base_rows(sw_rows, ref_sw, stu_sw, sname)

        # Snooping
        if ref_sw.dhcp_snooping.enabled:
            sc, st = _score_cell("Snooping", 1, 1 if (stu_sw and stu_sw.dhcp_snooping.enabled) else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli="ip dhcp snooping",
                student_cli="ip dhcp snooping" if (stu_sw and stu_sw.dhcp_snooping.enabled) else "",
                scores=sc,
                status=st,
            ))
        if ref_sw.dhcp_snooping.vlans:
            sc, st = _score_cell("Snooping", 1, 1 if (stu_sw and stu_sw.dhcp_snooping.vlans) else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"ip dhcp snooping vlan {','.join(str(v) for v in ref_sw.dhcp_snooping.vlans)}",
                student_cli=f"ip dhcp snooping vlan {','.join(str(v) for v in stu_sw.dhcp_snooping.vlans)}" if (stu_sw and stu_sw.dhcp_snooping.vlans) else "",
                scores=sc,
                status=st,
            ))
        if ref_sw.dhcp_snooping.option_82_disabled:
            sc, st = _score_cell("Snooping", 1, 1 if (stu_sw and stu_sw.dhcp_snooping.option_82_disabled) else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli="no ip dhcp snooping information option",
                student_cli="no ip dhcp snooping information option" if (stu_sw and stu_sw.dhcp_snooping.option_82_disabled) else "",
                scores=sc,
                status=st,
            ))
        ref_trust = [i for i in ref_sw.interfaces.values() if i.dhcp_snooping_trust]
        if ref_trust:
            stu_trust = [i for i in (stu_sw.interfaces.values() if stu_sw else []) if i.dhcp_snooping_trust]
            sc, st = _score_cell("Snooping", 1, 1 if stu_trust else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"({ref_trust[0].name}) ip dhcp snooping trust",
                student_cli=f"({', '.join(i.short_name for i in stu_trust)}) ip dhcp snooping trust" if stu_trust else "",
                scores=sc,
                status=st,
            ))

        # Starvation / Port-security
        ref_psec = [i for i in ref_sw.interfaces.values() if i.port_security_enabled]
        if ref_psec:
            stu_psec = [i for i in (stu_sw.interfaces.values() if stu_sw else []) if i.port_security_enabled]
            sc, st = _score_cell("Starvation", 1, 1 if len(stu_psec) >= len(ref_psec) else (0.5 if stu_psec else 0))
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"switchport port-security ({len(ref_psec)} ports)",
                student_cli=f"switchport port-security ({len(stu_psec)} ports)" if stu_psec else "",
                scores=sc,
                status=st,
            ))
        ref_rate = [i for i in ref_sw.interfaces.values() if i.dhcp_snooping_rate_limit is not None]
        if ref_rate:
            stu_rate = [i for i in (stu_sw.interfaces.values() if stu_sw else []) if i.dhcp_snooping_rate_limit is not None]
            sc, st = _score_cell("Starvation", 1, 1 if stu_rate else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"ip dhcp snooping limit rate {ref_rate[0].dhcp_snooping_rate_limit}",
                student_cli=f"ip dhcp snooping limit rate ({len(stu_rate)} ports)" if stu_rate else "",
                scores=sc,
                status=st,
            ))

        # SVI + default-gateway + VLANs + Trunks ("Autres")
        ref_svi = next((i for i in ref_sw.interfaces.values() if i.name.startswith("Vlan") and i.ip), None)
        if ref_svi:
            stu_svi = next((i for i in (stu_sw.interfaces.values() if stu_sw else []) if i.name.startswith("Vlan") and i.ip), None)
            svi_ok = bool(stu_svi and not stu_svi.shutdown)
            sc, st = _score_cell("Autres", 1, 1 if svi_ok else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"interface {ref_svi.name} -> ip address {ref_svi.ip} {ref_svi.mask}",
                student_cli=f"interface {stu_svi.name} -> ip address {stu_svi.ip} {stu_svi.mask}" if stu_svi else "",
                scores=sc,
                status=st,
            ))
        if ref_sw.default_gateway:
            gw_ok = bool(stu_sw and stu_sw.default_gateway)
            if stu_sw and stu_sw.default_gateway and stu_sw.interfaces:
                stu_svi = next((i for i in stu_sw.interfaces.values() if i.name.startswith("Vlan") and i.ip), None)
                if stu_svi and stu_svi.network and stu_svi.prefixlen:
                    try:
                        svi_net = ipaddress.IPv4Network(f"{stu_svi.network}/{stu_svi.prefixlen}", strict=False)
                        gw_ok = any(
                            i.ip == stu_sw.default_gateway and ipaddress.IPv4Address(i.ip) in svi_net
                            for _, i, _ in student_router_nets
                        )
                    except Exception:
                        pass
            sc, st = _score_cell("Autres", 1, 1 if gw_ok else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"ip default-gateway {ref_sw.default_gateway}",
                student_cli=f"ip default-gateway {stu_sw.default_gateway}" if (stu_sw and stu_sw.default_gateway) else "",
                scores=sc,
                status=st,
            ))

        non_def_vlans = sorted(v for v in ref_sw.vlans.keys() if v != 1)
        for vid in non_def_vlans:
            v_ok = bool(stu_sw and vid in stu_sw.vlans)
            sc, st = _score_cell("Autres", 1, 1 if v_ok else 0)
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"vlan {vid} ({ref_sw.vlans[vid]})",
                student_cli=f"vlan {vid} ({stu_sw.vlans[vid]})" if v_ok else "",
                scores=sc,
                status=st,
            ))

        ref_trunks = [i for i in ref_sw.interfaces.values() if i.switchport_mode == "trunk"]
        if ref_trunks:
            stu_trunks = [i for i in (stu_sw.interfaces.values() if stu_sw else []) if i.switchport_mode == "trunk"]
            sc, st = _score_cell("Autres", 1, 1 if len(stu_trunks) >= len(ref_trunks) else (0.5 if stu_trunks else 0))
            sw_rows.append(MatrixRow(
                device=sname,
                expected_cli=f"switchport mode trunk ({', '.join(i.short_name for i in ref_trunks)})",
                student_cli=f"switchport mode trunk ({', '.join(i.short_name for i in stu_trunks)})" if stu_trunks else "",
                scores=sc,
                status=st,
            ))

    _assign_stable_row_keys("Rtr", rtr_rows)
    _assign_stable_row_keys("sw", sw_rows)

    grid = StudentMatrixGrid(
        rtr_sheet=MatrixSheet(sheet_name="Rtr", categories=rtr_cats, rows=rtr_rows, totals={}),
        sw_sheet=MatrixSheet(sheet_name="sw", categories=sw_cats, rows=sw_rows, totals={}),
        theme_breakdown=[],
        base_point=1.0,
        final_grade_6=1.0,
    )
    pond = exam_profile.ponderation or infer_ponderation_from_sheets(rtr_cats, sw_cats)
    updated_dict = recompute_matrix_grid_ponderation(grid.model_dump(), pond)
    return StudentMatrixGrid.model_validate(updated_dict)


