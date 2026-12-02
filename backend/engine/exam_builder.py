"""
Standalone CC Studio & Reference Exam Builder.

Provides two core workflows:
1. build_exam_profile_from_reference: imports a reference .pkt or .txt files,
   extracts topology, devices, coordinates, protocols, reference configs, and
   initializes a ready-to-grade ExamProfile with default ponderation.
2. autocomplete_exam_profile: takes a visual studio topology (devices, links,
   studio_options) and automatically assigns clean non-overlapping HEG subnets,
   DHCP pools + HEG exclusions, routing (RIPv2 / OSPF / EIGRP / Static), L2
   security, complete editable reference_configs, and ponderation.
"""

from __future__ import annotations

import ipaddress
import re
from collections import defaultdict, deque
from typing import Any, Dict, List, Optional, Set, Tuple

from core.models import (
    ExamProfile,
    ExpectedDeviceSpec,
    ExpectedLinkSpec,
    MatrixPonderationConfig,
    ParsedDevice,
    RubricCriterion,
    SwissBaremeConfig,
    ThemeComponentWeight,
    ThemeWeightRule,
)
from engine.dynamic_addressing import get_expected_exclusion_end_offset
from parsers.cisco_parser import parse_multiple_configs
from parsers.pkt_parser import extract_full_pkt_topology


# ==============================================================================
# PONDERATION HELPERS
# ==============================================================================


def build_default_ponderation_for_features(
    has_routers: bool = True,
    has_switches: bool = True,
    has_static: bool = True,
    has_dynamic_routing: bool = True,
    has_dhcp: bool = True,
    has_snooping: bool = True,
    has_starvation: bool = True,
    has_vlans: bool = False,
) -> MatrixPonderationConfig:
    """
    Constructs a clean 6.0-point Swiss ponderation split across active exam themes:
    base_point (1.0) + sum(theme.max_points) == 6.0.
    """
    raw_themes: List[Tuple[str, str, List[ThemeComponentWeight]]] = []

    base_comps: List[ThemeComponentWeight] = []
    if has_routers and has_switches:
        base_comps.append(ThemeComponentWeight(sheet="all", category="Base", weight=1.0))
    elif has_routers:
        base_comps.append(ThemeComponentWeight(sheet="Rtr", category="Base", weight=1.0))
    elif has_switches:
        base_comps.append(ThemeComponentWeight(sheet="sw", category="Base", weight=1.0))
    if base_comps:
        raw_themes.append(("th_base", "1. Config. de base", base_comps))

    addr_comps: List[ThemeComponentWeight] = []
    if has_routers:
        addr_comps.append(ThemeComponentWeight(sheet="Rtr", category="Adressage", weight=1.0))
    if has_switches:
        addr_comps.append(ThemeComponentWeight(sheet="sw", category="Autres", weight=1.0))
    if addr_comps:
        raw_themes.append(("th_addr", "2. Adressage & Connectivité", addr_comps))

    rout_comps: List[ThemeComponentWeight] = []
    if has_static and has_routers:
        rout_comps.append(ThemeComponentWeight(sheet="Rtr", category="Statique", weight=1.0))
    if has_dynamic_routing and has_routers:
        rout_comps.append(ThemeComponentWeight(sheet="Rtr", category="Routage", weight=1.0))
    if rout_comps:
        raw_themes.append(("th_rout", "3. Routage", rout_comps))

    sec_comps: List[ThemeComponentWeight] = []
    if has_dhcp and has_routers:
        sec_comps.append(ThemeComponentWeight(sheet="Rtr", category="DHCP", weight=1.0))
    if has_snooping and has_switches:
        sec_comps.append(ThemeComponentWeight(sheet="sw", category="Snooping", weight=1.0))
    if has_starvation and has_switches:
        sec_comps.append(ThemeComponentWeight(sheet="sw", category="Starvation", weight=1.0))
    if sec_comps:
        raw_themes.append(("th_dhcp_sec", "4. DHCP & Sécurité L2", sec_comps))

    if not raw_themes:
        raw_themes.append((
            "th_global",
            "Évaluation Globale",
            [
                ThemeComponentWeight(sheet="Rtr", category="Base", weight=1.0),
                ThemeComponentWeight(sheet="Rtr", category="Adressage", weight=1.0),
                ThemeComponentWeight(sheet="sw", category="Base", weight=1.0),
            ],
        ))

    base_point = 1.0
    per_theme = round((6.0 - base_point) / len(raw_themes), 4)
    themes: List[ThemeWeightRule] = []
    running = 0.0
    for idx, (tid, title, comps) in enumerate(raw_themes):
        if idx == len(raw_themes) - 1:
            pts = round((6.0 - base_point) - running, 4)
        else:
            pts = per_theme
            running += pts
        themes.append(ThemeWeightRule(id=tid, title=title, max_points=pts, components=comps))

    return MatrixPonderationConfig(
        mode="themes_plus_base",
        base_point=base_point,
        rounding_step=0.01,
        pass_threshold_pct=50.0,
        themes=themes,
        row_max_overrides={},
    )


def _detect_features_from_devices(devices: Dict[str, ParsedDevice]) -> Dict[str, Any]:
    routers = [d for d in devices.values() if d.device_type in ("router", "switch-l3")]
    switches = [d for d in devices.values() if d.device_type == "switch"]

    has_static = any(bool(d.routing.static_routes) for d in routers)
    has_rip = any(d.routing.rip.enabled for d in routers)
    has_ospf = any(bool(d.routing.ospf) for d in routers)
    has_eigrp = any(bool(d.routing.eigrp) for d in routers)
    has_dhcp = any(bool(d.dhcp_pools) or any(i.helper_addresses for i in d.interfaces.values()) for d in routers)
    has_snooping = any(d.dhcp_snooping.enabled or bool(d.dhcp_snooping.vlans) for d in switches)
    has_psec = any(
        any(i.port_security_enabled or i.dhcp_snooping_rate_limit is not None for i in d.interfaces.values())
        for d in switches
    )
    has_vlans = any(
        len(d.vlans) > 1
        or any(v != 1 for v in d.vlans)
        or any("." in i.name for i in d.interfaces.values())
        for d in devices.values()
    )
    has_rc = any(
        i.ip and i.ip.startswith("172.16.")
        for d in devices.values()
        for i in d.interfaces.values()
    )

    routing_protocols: List[str] = []
    if has_rip:
        routing_protocols.append("rip")
    if has_ospf:
        routing_protocols.append("ospf")
    if has_eigrp:
        routing_protocols.append("eigrp")
    if has_static:
        routing_protocols.append("static")

    first_ospf_pid = next((next(iter(d.routing.ospf.keys())) for d in routers if d.routing.ospf), 1)
    first_eigrp_as = next((next(iter(d.routing.eigrp.keys())) for d in routers if d.routing.eigrp), 100)

    inferred_pw = "cisco"
    for d in devices.values():
        for ln in d.lines.values():
            if ln.password and not ln.encrypted:
                inferred_pw = ln.password
                break

    return {
        "has_routers": len(routers) > 0,
        "has_switches": len(switches) > 0,
        "has_static": has_static,
        "has_rip": has_rip,
        "has_ospf": has_ospf,
        "has_eigrp": has_eigrp,
        "has_dynamic_routing": has_rip or has_ospf or has_eigrp,
        "has_dhcp": has_dhcp,
        "has_snooping": has_snooping,
        "has_starvation": has_psec,
        "has_vlans": has_vlans,
        "has_rc_external": has_rc,
        "routing_protocols": routing_protocols,
        "primary_routing": (
            "ospf" if has_ospf else ("eigrp" if has_eigrp else ("ripv2" if has_rip else ("static" if has_static else "none")))
        ),
        "ospf_process_id": first_ospf_pid,
        "eigrp_as": first_eigrp_as,
        "password": inferred_pw,
    }


def _build_generic_criteria_from_devices(
    expected_devices: List[ExpectedDeviceSpec],
    expected_links: List[ExpectedLinkSpec],
    parsed_devices: Dict[str, ParsedDevice],
    features: Dict[str, Any],
) -> List[RubricCriterion]:
    """Builds clean macro criteria aligned with existing rule_evaluator rule_types."""
    criteria: List[RubricCriterion] = []
    non_ext_names = [d.hostname for d in expected_devices if not d.is_external and d.device_type in ("router", "switch", "switch-l3")]
    router_names = [d.hostname for d in expected_devices if not d.is_external and d.device_type in ("router", "switch-l3")]
    switch_names = [d.hostname for d in expected_devices if not d.is_external and d.device_type == "switch"]

    if non_ext_names:
        criteria.append(RubricCriterion(
            id="basic_hardening",
            section="Configuration de base",
            title="Configuration de base & accès distant",
            description="Hostname, service password-encryption, enable secret, lignes console & VTY.",
            max_points=10.0,
            rule_type="basic_hardening",
            target_devices=non_ext_names,
            params={"require_encryption": True, "require_secret": True, "require_console_vty": True},
        ))

    if features.get("has_rc_external") and router_names:
        criteria.append(RubricCriterion(
            id="rc_addressing",
            section="Adressage",
            title="Connexion Réseau RC (172.16.0.0/24)",
            description="Respect strict du plan d'adressage 172.16.0.0/24 sur le lien externe.",
            max_points=10.0,
            rule_type="rc_subnetting",
            target_devices=router_names,
            params={"expected_subnet": "172.16.0.0/24"},
        ))

    lan_routers = []
    for d_name in router_names:
        pd = parsed_devices.get(d_name)
        if pd and any(i.ip and not i.ip.startswith("172.16.") and (i.prefixlen or 24) in (24, 25, 26, 27, 28) for i in pd.interfaces.values()):
            lan_routers.append(d_name)
    if lan_routers:
        criteria.append(RubricCriterion(
            id="lan_addressing",
            section="Adressage",
            title="Plan d'adressage LAN & Passerelles",
            description="Sous-réseaux cohérents sans chevauchement et adresses passerelles.",
            max_points=15.0,
            rule_type="dynamic_lan_subnetting",
            target_devices=lan_routers,
            params={},
        ))

    if features.get("has_rip"):
        rip_devs = [d.hostname for d in expected_devices if d.hostname in parsed_devices and parsed_devices[d.hostname].routing.rip.enabled]
        criteria.append(RubricCriterion(
            id="rip_routing",
            section="Routage",
            title="Routage dynamique RIPv2",
            description="Activation RIP version 2, no auto-summary et interfaces passives.",
            max_points=15.0,
            rule_type="ripv2_activation",
            target_devices=rip_devs or router_names,
            params={},
        ))
    elif features.get("has_static") and router_names:
        criteria.append(RubricCriterion(
            id="static_routing",
            section="Routage",
            title="Routage statique",
            description="Route par défaut et/ou routes statiques d'interconnexion.",
            max_points=15.0,
            rule_type="static_default_route",
            target_devices=router_names[:1],
            params={},
        ))

    if features.get("has_dhcp"):
        dhcp_devs = [d.hostname for d in expected_devices if d.hostname in parsed_devices and parsed_devices[d.hostname].dhcp_pools]
        if dhcp_devs:
            criteria.append(RubricCriterion(
                id="dhcp_service",
                section="Services",
                title="Service DHCP & Exclusions",
                description="Pools DHCP, passerelle, DNS et plages d'exclusion.",
                max_points=15.0,
                rule_type="dhcp_server",
                target_devices=dhcp_devs,
                params={},
            ))

    if features.get("has_snooping"):
        snoop_devs = [d.hostname for d in expected_devices if d.hostname in parsed_devices and parsed_devices[d.hostname].dhcp_snooping.enabled]
        criteria.append(RubricCriterion(
            id="dhcp_snooping",
            section="Sécurité L2",
            title="Sécurité DHCP Snooping",
            description="Protection contre les serveurs DHCP pirates (ip dhcp snooping + trust).",
            max_points=10.0,
            rule_type="dhcp_snooping",
            target_devices=snoop_devs or switch_names,
            params={},
        ))

    return criteria


# ==============================================================================
# 1. IMPORT REFERENCE EXAM (.PKT OR .TXT FILES)
# ==============================================================================


def _pick_canonical_name(raw_name: str, parsed: Optional[ParsedDevice], used_names: Set[str]) -> str:
    candidate = raw_name.strip()
    if parsed and parsed.hostname and parsed.hostname not in ("Router", "Switch", "Multilayer Switch", "Unknown"):
        candidate = parsed.hostname.strip()
    base = candidate or "Dev"
    name = base
    idx = 2
    while name in used_names:
        name = f"{base}_{idx}"
        idx += 1
    used_names.add(name)
    return name


def build_exam_profile_from_reference(
    exam_id: str,
    title: str,
    module: str = "64-21",
    pkt_bytes: Optional[bytes] = None,
    txt_files: Optional[List[Tuple[str, str]]] = None,
    description: str = "",
) -> ExamProfile:
    """
    Creates a standalone ExamProfile directly from a teacher reference .pkt or .txt files.
    """
    expected_devices: List[ExpectedDeviceSpec] = []
    expected_links: List[ExpectedLinkSpec] = []
    reference_configs: Dict[str, str] = {}
    parsed_by_name: Dict[str, ParsedDevice] = {}

    if pkt_bytes is not None:
        topo = extract_full_pkt_topology(pkt_bytes)
        raw_devices = topo.get("devices", [])
        raw_links = topo.get("links", [])

        used_names: Set[str] = set()
        pt_label_to_canon: Dict[str, str] = {}

        for d in raw_devices:
            pt_name = d["name"]
            dev_type = d["device_type"]
            if dev_type == "l3_switch":
                dev_type = "switch-l3"
            rc_text = (d.get("running_config") or "").strip()
            parsed_dev: Optional[ParsedDevice] = None
            if rc_text and dev_type in ("router", "switch", "switch-l3"):
                parsed_map = parse_multiple_configs([(f"{pt_name}.txt", rc_text)])
                if parsed_map:
                    parsed_dev = next(iter(parsed_map.values()))

            canon = _pick_canonical_name(pt_name, parsed_dev, used_names)
            pt_label_to_canon[pt_name] = canon

            is_ext = bool(d.get("is_external_hint"))
            zone = "Externe / RC" if is_ext else None
            if parsed_dev:
                parsed_by_name[canon] = parsed_dev
                reference_configs[canon] = rc_text

            expected_devices.append(ExpectedDeviceSpec(
                hostname=canon,
                device_type=dev_type,  # type: ignore[arg-type]
                zone=zone,
                is_external=is_ext,
                x=float(d.get("x", 200.0)),
                y=float(d.get("y", 200.0)),
            ))

        canon_dev_map = {ed.hostname: ed for ed in expected_devices}
        for lnk in raw_links:
            src = pt_label_to_canon.get(lnk["source"])
            dst = pt_label_to_canon.get(lnk["target"])
            if not src or not dst:
                continue
            src_dev = canon_dev_map.get(src)
            dst_dev = canon_dev_map.get(dst)
            fixed_subnet = None
            link_type = "eth"

            src_pd = parsed_by_name.get(src)
            dst_pd = parsed_by_name.get(dst)
            for pd in (src_pd, dst_pd):
                if pd:
                    for intf in pd.interfaces.values():
                        if intf.ip and intf.ip.startswith("172.16."):
                            if intf.name.lower() in (lnk.get("source_port", "").lower(), lnk.get("target_port", "").lower()):
                                fixed_subnet = f"{intf.network or '172.16.0.0'}/{intf.prefixlen or 24}"

            cable_low = (lnk.get("cable_type") or "").lower()
            if "serial" in cable_low:
                link_type = "serial"
            elif src_dev and dst_dev and src_dev.device_type in ("router", "switch-l3") and dst_dev.device_type in ("router", "switch-l3"):
                link_type = "wan"

            expected_links.append(ExpectedLinkSpec(
                source=src,
                source_port=lnk.get("source_port", "") or None,
                target=dst,
                target_port=lnk.get("target_port", "") or None,
                link_type=link_type,  # type: ignore[arg-type]
                fixed_subnet=fixed_subnet,
            ))

    elif txt_files:
        parsed_map = parse_multiple_configs(txt_files)
        routers = [d for d in parsed_map.values() if d.device_type in ("router", "switch-l3")]
        switches = [d for d in parsed_map.values() if d.device_type == "switch"]

        for idx, d in enumerate(routers):
            is_ext = "isp" in d.hostname.lower() or d.hostname.lower().endswith("rc")
            x = round(160.0 + idx * (820.0 / max(len(routers) - 1, 1)), 1) if len(routers) > 1 else 540.0
            y = 140.0 if not is_ext else 110.0
            expected_devices.append(ExpectedDeviceSpec(
                hostname=d.hostname,
                device_type=d.device_type,
                zone="Externe" if is_ext else None,
                is_external=is_ext,
                x=x,
                y=y,
            ))
            parsed_by_name[d.hostname] = d
            reference_configs[d.hostname] = d.raw_text

        for idx, d in enumerate(switches):
            x = round(180.0 + idx * (780.0 / max(len(switches) - 1, 1)), 1) if len(switches) > 1 else 540.0
            expected_devices.append(ExpectedDeviceSpec(
                hostname=d.hostname,
                device_type="switch",
                zone=None,
                is_external=False,
                x=x,
                y=360.0,
            ))
            parsed_by_name[d.hostname] = d
            reference_configs[d.hostname] = d.raw_text

        # Infer links from shared IP subnets across parsed devices
        net_endpoints: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for d in parsed_by_name.values():
            for intf in d.interfaces.values():
                if intf.network and intf.prefixlen and not intf.shutdown:
                    net_endpoints[f"{intf.network}/{intf.prefixlen}"].append((d.hostname, intf.name))

        seen_pairs = set()
        for cidr, eps in net_endpoints.items():
            if len(eps) >= 2:
                src_h, src_p = eps[0]
                for dst_h, dst_p in eps[1:]:
                    key = tuple(sorted([src_h, dst_h]))
                    if key in seen_pairs:
                        continue
                    seen_pairs.add(key)
                    fixed_subnet = cidr if cidr.startswith("172.16.") else None
                    src_type = parsed_by_name[src_h].device_type
                    dst_type = parsed_by_name[dst_h].device_type
                    link_type = "wan" if (src_type in ("router", "switch-l3") and dst_type in ("router", "switch-l3")) else "eth"
                    expected_links.append(ExpectedLinkSpec(
                        source=src_h,
                        source_port=src_p,
                        target=dst_h,
                        target_port=dst_p,
                        link_type=link_type,  # type: ignore[arg-type]
                        fixed_subnet=fixed_subnet,
                    ))

    features = _detect_features_from_devices(parsed_by_name)
    ponderation = build_default_ponderation_for_features(
        has_routers=features["has_routers"],
        has_switches=features["has_switches"],
        has_static=features["has_static"],
        has_dynamic_routing=features["has_dynamic_routing"],
        has_dhcp=features["has_dhcp"],
        has_snooping=features["has_snooping"],
        has_starvation=features["has_starvation"],
        has_vlans=features["has_vlans"],
    )
    criteria = _build_generic_criteria_from_devices(expected_devices, expected_links, parsed_by_name, features)

    studio_options = {
        "source": "imported_reference",
        "routing_protocol": features["primary_routing"],
        "routing_protocols": features["routing_protocols"],
        "ospf_process_id": features["ospf_process_id"],
        "eigrp_as": features["eigrp_as"],
        "has_dhcp": features["has_dhcp"],
        "has_snooping": features["has_snooping"],
        "has_port_security": features["has_starvation"],
        "has_vlans": features["has_vlans"],
        "has_rc_external": features["has_rc_external"],
        "password": features["password"],
    }

    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", exam_id.strip()) or "custom_cc"
    return ExamProfile(
        id=safe_id,
        title=title.strip() or f"CC Importé ({safe_id})",
        module=module.strip() or "Module 63-13 / 64-21 — HEG Genève",
        description=description.strip() or f"Profil généré automatiquement depuis la solution de référence ({len(reference_configs)} équipements).",
        rc_mode="A00_fixed" if features["has_rc_external"] else "none",
        bareme=SwissBaremeConfig(pass_threshold_pct=50.0, rounding_step=0.01),
        expected_devices=expected_devices,
        expected_links=expected_links,
        criteria=criteria,
        reference_configs=reference_configs,
        studio_options=studio_options,
        ponderation=ponderation,
    )


# ==============================================================================
# 2. VISUAL STUDIO AUTO-COMPLETE (TOPOLOGY + HEG ADDRESSING + REFERENCE CONFIGS)
# ==============================================================================


_ROUTER_PORTS = [
    "FastEthernet0/0",
    "FastEthernet0/1",
    "GigabitEthernet0/0",
    "GigabitEthernet0/1",
    "Serial0/0/0",
    "Serial0/0/1",
    "Serial0/1/0",
    "Serial0/1/1",
]
_SWITCH_ACCESS_PORTS = [f"FastEthernet0/{i}" for i in range(1, 25)]
_SWITCH_TRUNK_PORTS = ["GigabitEthernet0/1", "GigabitEthernet0/2", "FastEthernet0/24", "FastEthernet0/23"]


def _alloc_port(dev_name: str, dev_type: str, used_ports: Dict[str, Set[str]], prefer_uplink: bool = False) -> str:
    used = used_ports.setdefault(dev_name, set())
    if dev_type in ("router", "switch-l3"):
        pool = _ROUTER_PORTS
    elif dev_type == "switch":
        pool = (_SWITCH_TRUNK_PORTS + _SWITCH_ACCESS_PORTS) if prefer_uplink else (_SWITCH_ACCESS_PORTS + _SWITCH_TRUNK_PORTS)
    else:
        pool = ["FastEthernet0", "GigabitEthernet0"]
    for p in pool:
        if p not in used:
            used.add(p)
            return p
    idx = len(used) + 1
    p = f"FastEthernet{idx}/0"
    used.add(p)
    return p


def _wildcard_from_prefix(prefix: int) -> str:
    return str(ipaddress.IPv4Network(f"0.0.0.0/{prefix}").hostmask)


def autocomplete_exam_profile(profile: ExamProfile) -> ExamProfile:
    """
    Auto-completes a CC Studio ExamProfile:
    - Assigns missing interface ports on all links
    - Assigns non-overlapping HEG-compliant subnets (/30 WAN, /26 LAN, 172.16.0.0/24 RC if applicable)
    - Computes N+1 gateways, N+4 switch SVIs, DHCP pools + N+27/N+77 exclusions + helper-addresses
    - Synthesizes full, editable Cisco IOS reference_configs for all routers & switches
    - Builds ponderation & criteria
    """
    opts = dict(profile.studio_options or {})
    routing_proto = str(opts.get("routing_protocol") or opts.get("primary_routing") or "ripv2").lower()
    include_static = bool(opts.get("include_static_default", True))
    ospf_pid = int(opts.get("ospf_process_id") or 1)
    eigrp_as = int(opts.get("eigrp_as") or 100)
    lan_prefix = int(opts.get("lan_prefix") or 26)
    wan_prefix = int(opts.get("wan_prefix") or 30)
    password = str(opts.get("password") or "cisco")
    enable_secret = str(opts.get("enable_secret") or "class")
    banner = str(opts.get("banner") or "Acces reserve aux administrateurs autorises")
    dhcp_mode = str(opts.get("dhcp_mode") or ("central" if opts.get("has_dhcp", True) else "none")).lower()
    dhcp_server_pref = str(opts.get("dhcp_server_device") or "")
    dns_server = str(opts.get("dns_server") or "172.16.0.254")
    domain_name = str(opts.get("domain_name") or "heg.ch")
    enable_snooping = bool(opts.get("has_snooping", opts.get("enable_snooping", True)))
    enable_psec = bool(opts.get("has_port_security", opts.get("enable_port_security", True)))
    enable_vlans = bool(opts.get("has_vlans", False))
    vlans_spec: List[Dict[str, Any]] = list(opts.get("vlans") or ([
        {"id": 10, "name": "USERS"},
        {"id": 20, "name": "ADMIN"},
    ] if enable_vlans else []))

    dev_map: Dict[str, ExpectedDeviceSpec] = {d.hostname: d for d in profile.expected_devices}
    used_ports: Dict[str, Set[str]] = defaultdict(set)
    for lnk in profile.expected_links:
        if lnk.source_port:
            used_ports[lnk.source].add(lnk.source_port)
        if lnk.target_port:
            used_ports[lnk.target].add(lnk.target_port)

    # Normalize & assign missing ports on links
    updated_links: List[ExpectedLinkSpec] = []
    for lnk in profile.expected_links:
        s_dev = dev_map.get(lnk.source)
        t_dev = dev_map.get(lnk.target)
        s_type = s_dev.device_type if s_dev else "router"
        t_type = t_dev.device_type if t_dev else "router"
        s_port = lnk.source_port or _alloc_port(lnk.source, s_type, used_ports, prefer_uplink=(t_type in ("router", "switch")))
        t_port = lnk.target_port or _alloc_port(lnk.target, t_type, used_ports, prefer_uplink=(s_type in ("router", "switch")))
        updated_links.append(ExpectedLinkSpec(
            source=lnk.source,
            source_port=s_port,
            target=lnk.target,
            target_port=t_port,
            zone_name=lnk.zone_name,
            link_type=lnk.link_type,
            expected_prefixlen=lnk.expected_prefixlen,
            fixed_subnet=lnk.fixed_subnet,
        ))

    non_ext_routers = [d.hostname for d in profile.expected_devices if d.device_type in ("router", "switch-l3") and not d.is_external]
    switch_names = [d.hostname for d in profile.expected_devices if d.device_type == "switch" and not d.is_external]

    intf_configs: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    static_routes: Dict[str, List[Tuple[str, str, str]]] = defaultdict(list)
    lan_segments: List[Dict[str, Any]] = []

    wan_cursor = 1
    fixed_used = False
    edge_router: Optional[str] = None
    isp_router: Optional[str] = None
    wan_peers: Dict[str, List[Tuple[str, str, str, str]]] = defaultdict(list)

    for lnk in updated_links:
        s_dev = dev_map.get(lnk.source)
        t_dev = dev_map.get(lnk.target)
        if not s_dev or not t_dev:
            continue
        both_routers = s_dev.device_type in ("router", "switch-l3") and t_dev.device_type in ("router", "switch-l3")
        has_ext = s_dev.is_external or t_dev.is_external
        s_port = lnk.source_port or "FastEthernet0/0"
        t_port = lnk.target_port or "FastEthernet0/0"

        if lnk.fixed_subnet or has_ext:
            if lnk.fixed_subnet or (not fixed_used and ("rc" in lnk.source.lower() or "rc" in lnk.target.lower() or s_dev.device_type in ("switch", "server") or t_dev.device_type in ("switch", "server"))):
                net = ipaddress.IPv4Network(lnk.fixed_subnet or "172.16.0.0/24", strict=False)
                fixed_used = True
                hosts = list(net.hosts())
                r_ip = str(hosts[min(9, len(hosts) - 1)]) if net.prefixlen <= 24 else str(hosts[0])
                ext_ip = str(hosts[-1])
                if s_dev.device_type == "router" and not s_dev.is_external:
                    intf_configs[lnk.source][s_port] = {
                        "ip": r_ip, "mask": str(net.netmask), "prefix": net.prefixlen,
                        "net": str(net.network_address), "desc": f"Lien externe -> {lnk.target}",
                        "is_lan": False, "is_external_rc": True,
                    }
                    edge_router = edge_router or lnk.source
                    static_routes[lnk.source].append(("0.0.0.0", "0.0.0.0", ext_ip))
                elif t_dev.device_type == "router" and not t_dev.is_external:
                    intf_configs[lnk.target][t_port] = {
                        "ip": r_ip, "mask": str(net.netmask), "prefix": net.prefixlen,
                        "net": str(net.network_address), "desc": f"Lien externe -> {lnk.source}",
                        "is_lan": False, "is_external_rc": True,
                    }
                    edge_router = edge_router or lnk.target
                    static_routes[lnk.target].append(("0.0.0.0", "0.0.0.0", ext_ip))
                if s_dev.is_external and s_dev.device_type == "router":
                    isp_router = lnk.source
                    intf_configs[lnk.source][s_port] = {
                        "ip": ext_ip, "mask": str(net.netmask), "prefix": net.prefixlen,
                        "net": str(net.network_address), "desc": f"Lien RC -> {lnk.target}",
                        "is_lan": False, "is_external_rc": True,
                    }
                elif t_dev.is_external and t_dev.device_type == "router":
                    isp_router = lnk.target
                    intf_configs[lnk.target][t_port] = {
                        "ip": ext_ip, "mask": str(net.netmask), "prefix": net.prefixlen,
                        "net": str(net.network_address), "desc": f"Lien RC -> {lnk.source}",
                        "is_lan": False, "is_external_rc": True,
                    }
                continue

        if both_routers or lnk.link_type in ("wan", "serial"):
            eff_wan_prefix = lnk.expected_prefixlen or wan_prefix
            base_int = int(ipaddress.IPv4Address("10.0.0.0")) + (wan_cursor - 1) * (1 << (32 - eff_wan_prefix))
            wan_cursor += 1
            net = ipaddress.IPv4Network((base_int, eff_wan_prefix))
            hosts = list(net.hosts())
            ip_a, ip_b = str(hosts[0]), str(hosts[1])
            intf_configs[lnk.source][s_port] = {
                "ip": ip_a, "mask": str(net.netmask), "prefix": net.prefixlen,
                "net": str(net.network_address), "desc": f"WAN -> {lnk.target} ({t_port})",
                "is_lan": False, "is_external_rc": has_ext,
            }
            intf_configs[lnk.target][t_port] = {
                "ip": ip_b, "mask": str(net.netmask), "prefix": net.prefixlen,
                "net": str(net.network_address), "desc": f"WAN -> {lnk.source} ({s_port})",
                "is_lan": False, "is_external_rc": has_ext,
            }
            wan_peers[lnk.source].append((s_port, ip_a, lnk.target, ip_b))
            wan_peers[lnk.target].append((t_port, ip_b, lnk.source, ip_a))
            if has_ext:
                if s_dev.is_external and not t_dev.is_external:
                    isp_router = lnk.source
                    edge_router = edge_router or lnk.target
                    if include_static:
                        static_routes[lnk.target].append(("0.0.0.0", "0.0.0.0", ip_a))
                elif t_dev.is_external and not s_dev.is_external:
                    isp_router = lnk.target
                    edge_router = edge_router or lnk.source
                    if include_static:
                        static_routes[lnk.source].append(("0.0.0.0", "0.0.0.0", ip_b))

    # L2 LAN components attached to non-external routers
    l2_adj: Dict[str, List[Tuple[str, str, str]]] = defaultdict(list)
    for lnk in updated_links:
        s_dev = dev_map.get(lnk.source)
        t_dev = dev_map.get(lnk.target)
        if not s_dev or not t_dev or s_dev.is_external or t_dev.is_external:
            continue
        if s_dev.device_type in ("router", "switch-l3") and t_dev.device_type in ("router", "switch-l3"):
            continue
        s_port = lnk.source_port or "FastEthernet0/1"
        t_port = lnk.target_port or "FastEthernet0/1"
        l2_adj[lnk.source].append((lnk.target, s_port, t_port))
        l2_adj[lnk.target].append((lnk.source, t_port, s_port))

    lan_block = 1
    visited_l2_switches: Set[str] = set()
    switch_svi: Dict[str, Tuple[str, str, str]] = {}
    switch_uplinks: Dict[str, Set[str]] = defaultdict(set)
    switch_access_ports_map: Dict[str, Set[str]] = defaultdict(set)

    for lnk in updated_links:
        s_dev = dev_map.get(lnk.source)
        t_dev = dev_map.get(lnk.target)
        if not s_dev or not t_dev or s_dev.is_external or t_dev.is_external:
            continue
        s_port = lnk.source_port or "FastEthernet0/1"
        t_port = lnk.target_port or "FastEthernet0/1"

        router_ep: Optional[Tuple[str, str]] = None
        sw_ep: Optional[Tuple[str, str]] = None
        if s_dev.device_type in ("router", "switch-l3") and t_dev.device_type != "router":
            router_ep = (lnk.source, s_port)
            sw_ep = (lnk.target, t_port)
        elif t_dev.device_type in ("router", "switch-l3") and s_dev.device_type != "router":
            router_ep = (lnk.target, t_port)
            sw_ep = (lnk.source, s_port)

        if not router_ep or not sw_ep:
            continue

        r_name, r_port = router_ep
        first_l2_name, first_l2_port = sw_ep

        comp_switches: List[str] = []
        q = deque([first_l2_name])
        seen_local = {first_l2_name}
        while q:
            cur = q.popleft()
            cd = dev_map.get(cur)
            if not cd:
                continue
            if cd.device_type == "switch" and cur not in visited_l2_switches:
                visited_l2_switches.add(cur)
                comp_switches.append(cur)
            for nb, my_p, nb_p in l2_adj.get(cur, []):
                nb_dev = dev_map.get(nb)
                if not nb_dev or nb_dev.device_type in ("router", "switch-l3"):
                    if nb == r_name:
                        switch_uplinks[cur].add(my_p)
                    continue
                if nb_dev.device_type in ("pc", "server"):
                    switch_access_ports_map[cur].add(my_p)
                elif nb_dev.device_type == "switch":
                    switch_uplinks[cur].add(my_p)
                if nb not in seen_local:
                    seen_local.add(nb)
                    q.append(nb)

        if first_l2_name in dev_map and dev_map[first_l2_name].device_type == "switch":
            switch_uplinks[first_l2_name].add(first_l2_port)

        if enable_vlans and vlans_spec and comp_switches:
            intf_configs[r_name][r_port] = {
                "ip": None, "mask": None, "prefix": None, "net": None,
                "desc": f"Trunk RoaS -> {first_l2_name}", "is_lan": False, "is_parent_roas": True,
            }
            for v_idx, v in enumerate(vlans_spec):
                vid = int(v["id"])
                net = ipaddress.IPv4Network(f"192.168.{lan_block}.0/{lan_prefix}", strict=False)
                lan_block += 1
                gw_ip = str(net.network_address + 1)
                sub_name = f"{r_port}.{vid}"
                intf_configs[r_name][sub_name] = {
                    "ip": gw_ip, "mask": str(net.netmask), "prefix": net.prefixlen,
                    "net": str(net.network_address), "desc": f"VLAN {vid} ({v['name']})",
                    "is_lan": True, "vlan_id": vid,
                }
                lan_segments.append({
                    "router": r_name, "interface": sub_name, "net": str(net.network_address),
                    "mask": str(net.netmask), "prefix": net.prefixlen, "gw": gw_ip, "vlan_id": vid,
                    "switches": comp_switches if v_idx == 0 else [],
                })
                if v_idx == 0:
                    for s_i, sw_n in enumerate(comp_switches):
                        sw_ip = str(net.network_address + 4 + s_i)
                        switch_svi[sw_n] = (sw_ip, str(net.netmask), gw_ip)
        else:
            net = ipaddress.IPv4Network(f"192.168.{lan_block}.0/{lan_prefix}", strict=False)
            lan_block += 1
            gw_ip = str(net.network_address + 1)
            intf_configs[r_name][r_port] = {
                "ip": gw_ip, "mask": str(net.netmask), "prefix": net.prefixlen,
                "net": str(net.network_address), "desc": f"LAN -> {first_l2_name}",
                "is_lan": True, "vlan_id": 1,
            }
            for s_i, sw_n in enumerate(comp_switches):
                sw_ip = str(net.network_address + 4 + s_i)
                switch_svi[sw_n] = (sw_ip, str(net.netmask), gw_ip)
            lan_segments.append({
                "router": r_name, "interface": r_port, "net": str(net.network_address),
                "mask": str(net.netmask), "prefix": net.prefixlen, "gw": gw_ip, "vlan_id": 1,
                "switches": comp_switches,
            })

    for sw_n in switch_names:
        if sw_n not in switch_svi:
            net = ipaddress.IPv4Network(f"192.168.{lan_block}.0/{lan_prefix}", strict=False)
            lan_block += 1
            switch_svi[sw_n] = (str(net.network_address + 4), str(net.netmask), str(net.network_address + 1))

    dhcp_server_name = dhcp_server_pref if dhcp_server_pref in non_ext_routers else ""
    dhcp_server_ip = ""
    if dhcp_mode == "central" and non_ext_routers:
        if not dhcp_server_name:
            candidates = [r for r in non_ext_routers if r != edge_router] or non_ext_routers
            dhcp_server_name = candidates[-1]
        for p_info in intf_configs.get(dhcp_server_name, {}).values():
            if p_info.get("ip") and not p_info.get("is_external_rc"):
                dhcp_server_ip = p_info["ip"]
                if not p_info.get("is_lan"):
                    break

    if isp_router and edge_router and include_static and wan_peers.get(isp_router):
        for _, _, peer_name, peer_ip in wan_peers[isp_router]:
            if peer_name == edge_router and lan_segments:
                static_routes[isp_router].append(("192.168.0.0", "255.255.0.0", peer_ip))

    if include_static and not edge_router and isp_router and wan_peers.get(isp_router):
        _, isp_ip, peer_name, _ = wan_peers[isp_router][0]
        static_routes[peer_name].append(("0.0.0.0", "0.0.0.0", isp_ip))

    reference_configs: Dict[str, str] = {}

    for dev in profile.expected_devices:
        if dev.device_type not in ("router", "switch", "switch-l3"):
            continue
        name = dev.hostname
        lines: List[str] = [
            "version 15.1",
            "no service timestamps log datetime msec",
            "no service timestamps debug datetime msec",
            "service password-encryption",
            "!",
            f"hostname {name}",
            "!",
            f"enable secret {enable_secret}",
            "!",
            "no ip domain-lookup",
        ]
        if domain_name:
            lines.append(f"ip domain-name {domain_name}")
        lines.append("!")

        if dev.device_type in ("router", "switch-l3") and not dev.is_external and dhcp_mode != "none" and lan_segments:
            served_segs = (
                lan_segments
                if (dhcp_mode == "central" and name == dhcp_server_name)
                else ([seg for seg in lan_segments if seg["router"] == name] if dhcp_mode == "local" else [])
            )
            if served_segs:
                for seg in served_segs:
                    net_obj = ipaddress.IPv4Network(f"{seg['net']}/{seg['prefix']}", strict=False)
                    off = get_expected_exclusion_end_offset(seg["prefix"]) or 10
                    excl_end = str(net_obj.network_address + min(off, net_obj.num_addresses - 2))
                    lines.append(f"ip dhcp excluded-address {seg['gw']} {excl_end}")
                lines.append("!")
                for seg in served_segs:
                    pool_name = f"POOL_{seg['router']}_V{seg['vlan_id']}" if len(served_segs) > 1 else f"POOL_{name}"
                    lines.extend([
                        f"ip dhcp pool {pool_name}",
                        f" network {seg['net']} {seg['mask']}",
                        f" default-router {seg['gw']}",
                        f" dns-server {dns_server}",
                        f" domain-name {domain_name}",
                        "!",
                    ])

        if dev.device_type == "switch" and not dev.is_external:
            if enable_vlans and vlans_spec:
                for v in vlans_spec:
                    lines.extend([f"vlan {v['id']}", f" name {v['name']}"])
                lines.append("!")
            if enable_snooping:
                vlan_list = ",".join(str(v["id"]) for v in vlans_spec) if (enable_vlans and vlans_spec) else "1"
                lines.extend([
                    "ip dhcp snooping",
                    f"ip dhcp snooping vlan {vlan_list}",
                    "no ip dhcp snooping information option",
                    "!",
                ])

        if dev.device_type in ("router", "switch-l3"):
            dev_intfs = intf_configs.get(name, {})
            for intf_name in sorted(dev_intfs.keys()):
                info = dev_intfs[intf_name]
                lines.append(f"interface {intf_name}")
                if info.get("desc"):
                    lines.append(f" description {info['desc']}")
                if info.get("vlan_id") and "." in intf_name:
                    lines.append(f" encapsulation dot1Q {info['vlan_id']}")
                if info.get("ip"):
                    lines.append(f" ip address {info['ip']} {info['mask']}")
                    if info.get("is_lan") and dhcp_mode == "central" and dhcp_server_ip and name != dhcp_server_name:
                        lines.append(f" ip helper-address {dhcp_server_ip}")
                else:
                    lines.append(" no ip address")
                if not info.get("is_parent_roas") or "." not in intf_name:
                    lines.append(" no shutdown")
                lines.append("!")
        elif dev.device_type == "switch" and not dev.is_external:
            uplinks = sorted(switch_uplinks.get(name, set()))
            access_ports = sorted(switch_access_ports_map.get(name, set()))
            for up in uplinks:
                lines.append(f"interface {up}")
                lines.append(" description Uplink")
                if enable_vlans:
                    lines.append(" switchport mode trunk")
                if enable_snooping:
                    lines.append(" ip dhcp snooping trust")
                lines.append("!")
            default_access_vlan = int(vlans_spec[0]["id"]) if (enable_vlans and vlans_spec) else 1
            if not access_ports:
                access_ports = ["FastEthernet0/1", "FastEthernet0/2"]
            for ap in access_ports:
                lines.extend([
                    f"interface {ap}",
                    " switchport mode access",
                ])
                if default_access_vlan != 1:
                    lines.append(f" switchport access vlan {default_access_vlan}")
                lines.append(" spanning-tree portfast")
                if enable_psec:
                    lines.extend([
                        " switchport port-security",
                        " switchport port-security maximum 2",
                        " switchport port-security violation shutdown",
                    ])
                if enable_snooping and enable_psec:
                    lines.append(" ip dhcp snooping limit rate 15")
                lines.append("!")
            sw_ip, sw_mask, sw_gw = switch_svi[name]
            mgmt_vlan = int(vlans_spec[0]["id"]) if (enable_vlans and vlans_spec) else 1
            lines.extend([
                f"interface Vlan{mgmt_vlan}",
                f" ip address {sw_ip} {sw_mask}",
                " no shutdown",
                "!",
                f"ip default-gateway {sw_gw}",
                "!",
            ])

        if dev.device_type in ("router", "switch-l3") and not dev.is_external:
            dev_intfs = intf_configs.get(name, {})
            internal_nets = [
                (iname, info) for iname, info in dev_intfs.items()
                if info.get("net") and not info.get("is_external_rc")
            ]
            lan_ifaces = [iname for iname, info in internal_nets if info.get("is_lan")]

            if routing_proto in ("rip", "ripv2") and internal_nets:
                lines.extend(["router rip", " version 2", " no auto-summary"])
                for iname in lan_ifaces:
                    lines.append(f" passive-interface {iname}")
                seen_majors: Set[str] = set()
                for _, info in internal_nets:
                    net_str = info["net"]
                    first_oct = int(net_str.split(".")[0])
                    if first_oct < 128:
                        maj = f"{net_str.split('.')[0]}.0.0.0"
                    elif first_oct < 192:
                        parts = net_str.split(".")
                        maj = f"{parts[0]}.{parts[1]}.0.0"
                    else:
                        parts = net_str.split(".")
                        maj = f"{parts[0]}.{parts[1]}.{parts[2]}.0"
                    if maj not in seen_majors:
                        seen_majors.add(maj)
                        lines.append(f" network {maj}")
                if name == edge_router and any(d == "0.0.0.0" for d, _, _ in static_routes.get(name, [])):
                    lines.append(" default-information originate")
                lines.append("!")
            elif routing_proto == "ospf" and internal_nets:
                r_idx = non_ext_routers.index(name) + 1 if name in non_ext_routers else 1
                lines.extend([f"router ospf {ospf_pid}", f" router-id {r_idx}.{r_idx}.{r_idx}.{r_idx}"])
                for iname in lan_ifaces:
                    lines.append(f" passive-interface {iname}")
                for _, info in internal_nets:
                    wc = _wildcard_from_prefix(int(info["prefix"]))
                    lines.append(f" network {info['net']} {wc} area 0")
                if name == edge_router and any(d == "0.0.0.0" for d, _, _ in static_routes.get(name, [])):
                    lines.append(" default-information originate")
                lines.append("!")
            elif routing_proto == "eigrp" and internal_nets:
                lines.extend([f"router eigrp {eigrp_as}", " no auto-summary"])
                for iname in lan_ifaces:
                    lines.append(f" passive-interface {iname}")
                for _, info in internal_nets:
                    wc = _wildcard_from_prefix(int(info["prefix"]))
                    lines.append(f" network {info['net']} {wc}")
                lines.append("!")

        for dest, mask, nh in static_routes.get(name, []):
            lines.append(f"ip route {dest} {mask} {nh}")
        if static_routes.get(name):
            lines.append("!")

        lines.extend([
            f"banner motd #{banner}#",
            "!",
            "line con 0",
            f" password {password}",
            " logging synchronous",
            " login",
            "line vty 0 4",
            f" password {password}",
            " login",
            " transport input all",
            "!",
            "end",
        ])

        reference_configs[name] = "\n".join(lines)

    parsed_map = parse_multiple_configs([(f"{k}.txt", v) for k, v in reference_configs.items()])
    features = _detect_features_from_devices(parsed_map)
    ponderation = profile.ponderation or build_default_ponderation_for_features(
        has_routers=features["has_routers"],
        has_switches=features["has_switches"],
        has_static=features["has_static"],
        has_dynamic_routing=features["has_dynamic_routing"],
        has_dhcp=features["has_dhcp"],
        has_snooping=features["has_snooping"],
        has_starvation=features["has_starvation"],
        has_vlans=features["has_vlans"],
    )
    criteria = _build_generic_criteria_from_devices(profile.expected_devices, updated_links, parsed_map, features)

    opts.update({
        "routing_protocol": routing_proto,
        "ospf_process_id": ospf_pid,
        "eigrp_as": eigrp_as,
        "lan_prefix": lan_prefix,
        "wan_prefix": wan_prefix,
        "dhcp_mode": dhcp_mode,
        "dhcp_server_device": dhcp_server_name,
        "has_dhcp": dhcp_mode != "none",
        "has_snooping": enable_snooping,
        "has_port_security": enable_psec,
        "has_vlans": enable_vlans,
        "has_rc_external": fixed_used,
        "password": password,
    })

    return profile.model_copy(update={
        "expected_links": updated_links,
        "reference_configs": reference_configs,
        "ponderation": ponderation,
        "criteria": criteria or profile.criteria,
        "studio_options": opts,
    })
