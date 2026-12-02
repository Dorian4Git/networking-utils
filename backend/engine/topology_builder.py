"""
Reconstructs the network topology graph from student configurations, CDP tables,
and IP subnet memberships, compares it against the expected ExamProfile topology,
and generates both interactive graph data and official HEG TikZ code (cisco-topology.sty).
"""

import ipaddress
import re
from typing import Dict, List, Optional, Tuple, Set
from core.models import (
    ParsedDevice,
    ExamProfile,
    TopologyNode,
    TopologyLink,
    ReconstructedTopology,
    InterfaceConfig,
)
from engine.dynamic_addressing import analyze_student_subnets
from parsers.interface_utils import normalize_interface_name, interfaces_match


def build_reconstructed_topology(
    devices: Dict[str, ParsedDevice],
    exam_profile: Optional[ExamProfile] = None,
) -> ReconstructedTopology:
    discovered_subnets, _ = analyze_student_subnets(devices)

    nodes_map: Dict[str, TopologyNode] = {}
    links: List[TopologyLink] = []
    connected_pairs: Set[Tuple[str, str]] = set()

    # Map case-insensitive hostname -> canonical key
    dev_lookup: Dict[str, ParsedDevice] = {k.upper(): v for k, v in devices.items()}

    # 1. Initialize expected nodes from ExamProfile (if provided) so positions & missing devices are tracked
    expected_pos: Dict[str, Tuple[float, float]] = {}
    if exam_profile:
        for exp_dev in exam_profile.expected_devices:
            key_up = exp_dev.hostname.upper()
            expected_pos[key_up] = (exp_dev.x, exp_dev.y)
            if key_up not in dev_lookup and not exp_dev.is_external:
                nodes_map[key_up] = TopologyNode(
                    id=exp_dev.hostname,
                    label=exp_dev.hostname,
                    device_type=exp_dev.device_type,
                    zone=exp_dev.zone,
                    is_missing=True,
                    is_external=False,
                    status="missing",
                    x=exp_dev.x,
                    y=exp_dev.y,
                    issues=[f"Équipement {exp_dev.hostname} absent du rendu étudiant"],
                )
            elif exp_dev.is_external and key_up not in dev_lookup:
                nodes_map[key_up] = TopologyNode(
                    id=exp_dev.hostname,
                    label=exp_dev.hostname,
                    device_type=exp_dev.device_type,
                    zone=exp_dev.zone or "Réseau Cantonal (RC)",
                    is_missing=False,
                    is_external=True,
                    status="ok",
                    x=exp_dev.x,
                    y=exp_dev.y,
                    management_ip="172.16.0.1" if exam_profile.rc_mode == "A99_isolated" else "10.136.0.1",
                    protocols=["EIGRP 65200"] if exam_profile.rc_mode == "A99_isolated" else ["EIGRP 65100"],
                )

    # 2. Build nodes for all student-submitted devices
    auto_idx = 0
    for dev_key, dev in devices.items():
        key_up = dev.hostname.upper()
        x_coord, y_coord = expected_pos.get(key_up, (None, None))
        if x_coord is None:
            # Assign automatic clean layered coordinates based on device type
            if dev.device_type == "router":
                x_coord = 300.0 + (auto_idx % 4) * 220.0
                y_coord = 180.0 + (auto_idx // 4) * 160.0
            elif dev.device_type in ("switch", "switch-l3"):
                x_coord = 260.0 + (auto_idx % 4) * 220.0
                y_coord = 360.0
            else:
                x_coord = 240.0 + (auto_idx % 5) * 190.0
                y_coord = 500.0
            auto_idx += 1

        node_issues: List[str] = []
        protocols: List[str] = []
        if dev.routing.rip.enabled:
            v_str = f"v{dev.routing.rip.version}" if dev.routing.rip.version else "v1 (défaut!)"
            protocols.append(f"RIP{v_str}")
            if not dev.routing.rip.no_auto_summary:
                node_issues.append("RIP : 'no auto-summary' manquant")
        for as_num, eig in dev.routing.eigrp.items():
            protocols.append(f"EIGRP {as_num}")
            if not eig.no_auto_summary:
                node_issues.append(f"EIGRP {as_num} : 'no auto-summary' manquant")
        if dev.dhcp_pools:
            protocols.append(f"DHCP ({len(dev.dhcp_pools)})")
        if dev.dhcp_snooping.enabled:
            protocols.append("DHCP Snooping")
            if not dev.dhcp_snooping.option_82_disabled:
                node_issues.append("DHCP Snooping : 'no ip dhcp snooping information option' manquant (Piège Option 82)")

        # Management IP (check Vlan1 or any configured SVI Vlan*)
        mgmt_ip = None
        svi_intf = next(
            (i for k, i in dev.interfaces.items() if k.lower().startswith("vlan") and i.ip),
            None,
        )
        if svi_intf and svi_intf.ip:
            mgmt_ip = f"{svi_intf.ip}/{svi_intf.prefixlen or ''}"
        else:
            for intf in dev.interfaces.values():
                if intf.ip:
                    mgmt_ip = f"{intf.ip}/{intf.prefixlen or ''}"
                    break

        intfs_summary = []
        for intf in dev.interfaces.values():
            if intf.ip or intf.dhcp_snooping_trust or intf.port_security_enabled or intf.description:
                intfs_summary.append(
                    {
                        "name": intf.short_name,
                        "full_name": intf.name,
                        "ip": intf.ip,
                        "mask": intf.mask,
                        "prefixlen": intf.prefixlen,
                        "shutdown": intf.shutdown,
                        "description": intf.description,
                        "trust": intf.dhcp_snooping_trust,
                        "rate_limit": intf.dhcp_snooping_rate_limit,
                        "port_security": intf.port_security_enabled,
                        "helper": intf.helper_addresses,
                        "rip_md5": intf.rip_auth_keychain if intf.rip_auth_mode == "md5" else None,
                    }
                )
            if intf.ip and intf.shutdown:
                node_issues.append(f"Interface {intf.short_name} ({intf.ip}) est éteinte (shutdown)")

        exp_spec = next(
            (ed for ed in (exam_profile.expected_devices if exam_profile else []) if ed.hostname.upper() == key_up),
            None,
        )
        node_status = "error" if any("éteinte" in i or "Option 82" in i for i in node_issues) else ("warning" if node_issues else "ok")

        nodes_map[key_up] = TopologyNode(
            id=dev.hostname,
            label=dev.hostname,
            device_type=dev.device_type,
            zone=exp_spec.zone if exp_spec else None,
            is_missing=False,
            is_external=exp_spec.is_external if exp_spec else False,
            status=node_status,
            x=x_coord,
            y=y_coord,
            management_ip=mgmt_ip,
            default_gateway=dev.default_gateway,
            protocols=protocols,
            issues=node_issues,
            interfaces_summary=intfs_summary,
        )

    # Helper to canonicalize pair key
    def make_pair_key(a: str, b: str) -> Tuple[str, str]:
        ua, ub = a.upper(), b.upper()
        return (ua, ub) if ua < ub else (ub, ua)

    # 3. Discover links via CDP neighbors first
    for dev_key, dev in devices.items():
        for cdp in dev.cdp_neighbors:
            rem_up = cdp.device_id.upper()
            if rem_up not in nodes_map:
                # External neighbor discovered via CDP (e.g., SwitchRC or RC)
                nodes_map[rem_up] = TopologyNode(
                    id=cdp.device_id,
                    label=cdp.device_id,
                    device_type="switch" if "SW" in rem_up else "router",
                    zone="Découvert via CDP",
                    is_external=True,
                    status="ok",
                    x=780.0,
                    y=180.0,
                )
            pkey = make_pair_key(dev.hostname, cdp.device_id)
            if pkey in connected_pairs:
                continue
            connected_pairs.add(pkey)

            loc_intf = dev.interfaces.get(cdp.local_interface)
            rem_dev = dev_lookup.get(rem_up)
            rem_intf = rem_dev.interfaces.get(cdp.port_id) if rem_dev else None

            l_issues, l_status, subnet_str = _evaluate_link_health(
                dev.hostname, loc_intf, cdp.device_id, rem_intf, dev, rem_dev
            )
            links.append(
                TopologyLink(
                    id=f"link-{len(links)+1}",
                    source=nodes_map[dev.hostname.upper()].id,
                    target=nodes_map[rem_up].id,
                    source_port=cdp.local_short,
                    target_port=cdp.remote_short,
                    source_ip=loc_intf.ip if loc_intf else None,
                    target_ip=(rem_intf.ip if rem_intf else cdp.neighbor_ip),
                    subnet=subnet_str,
                    link_type="serial" if "Se" in cdp.local_short else "eth",
                    status=l_status,
                    discovery_method="cdp",
                    issues=l_issues,
                )
            )

    # 4. Discover Router <-> Router & Router <-> RC links by shared IPv4 Subnet
    router_intfs: List[Tuple[ParsedDevice, InterfaceConfig]] = []
    for dev in devices.values():
        if dev.device_type in ("router", "switch-l3"):
            for intf in dev.interfaces.values():
                if intf.ip and intf.network and intf.prefixlen and not intf.name.startswith("Loopback"):
                    router_intfs.append((dev, intf))

    for i in range(len(router_intfs)):
        dev_a, intf_a = router_intfs[i]
        net_a = ipaddress.IPv4Network(f"{intf_a.network}/{intf_a.prefixlen}", strict=False)
        for j in range(i + 1, len(router_intfs)):
            dev_b, intf_b = router_intfs[j]
            if dev_a.hostname.upper() == dev_b.hostname.upper():
                continue
            net_b = ipaddress.IPv4Network(f"{intf_b.network}/{intf_b.prefixlen}", strict=False)
            if net_a == net_b or (net_a.overlaps(net_b) and intf_a.prefixlen in (29, 30) and intf_b.prefixlen in (29, 30)):
                pkey = make_pair_key(dev_a.hostname, dev_b.hostname)
                if pkey in connected_pairs:
                    continue
                connected_pairs.add(pkey)

                l_issues, l_status, subnet_str = _evaluate_link_health(
                    dev_a.hostname, intf_a, dev_b.hostname, intf_b, dev_a, dev_b
                )
                l_type = "serial" if ("Se" in intf_a.short_name or "Se" in intf_b.short_name) else ("wan" if intf_a.prefixlen == 30 else "eth")
                links.append(
                    TopologyLink(
                        id=f"link-{len(links)+1}",
                        source=nodes_map[dev_a.hostname.upper()].id,
                        target=nodes_map[dev_b.hostname.upper()].id,
                        source_port=intf_a.short_name,
                        target_port=intf_b.short_name,
                        source_ip=intf_a.ip,
                        target_ip=intf_b.ip,
                        subnet=subnet_str,
                        link_type=l_type,
                        status=l_status,
                        discovery_method="subnet",
                        zone_label=intf_a.description or intf_b.description,
                        issues=l_issues,
                    )
                )

        # Also check if intf_a connects to external Réseau Cantonal (RC / A99 172.16.0.0/24 or A00 10.136.0.0/22)
        if intf_a.network in ("172.16.0.0", "10.136.0.0"):
            rc_key = "RC"
            if rc_key not in nodes_map:
                nodes_map[rc_key] = TopologyNode(
                    id="RC",
                    label="RC (Réseau Cantonal)",
                    device_type="cloud",
                    zone="Réseau Cantonal (A99/A00)",
                    is_external=True,
                    status="ok",
                    x=880.0,
                    y=180.0,
                    management_ip="172.16.0.1" if intf_a.network == "172.16.0.0" else "10.136.0.1",
                    protocols=["EIGRP 65200"] if intf_a.network == "172.16.0.0" else ["EIGRP 65100"],
                )
            pkey = make_pair_key(dev_a.hostname, "RC")
            if pkey not in connected_pairs:
                connected_pairs.add(pkey)
                rc_ip = "172.16.0.1" if intf_a.network == "172.16.0.0" else "10.136.0.1"
                rc_issues = []
                if intf_a.shutdown:
                    rc_issues.append(f"Interface {intf_a.short_name} vers RC est shutdown")
                if intf_a.ip == rc_ip:
                    rc_issues.append(f"Conflit d'IP avec la passerelle du Réseau Cantonal ({rc_ip}) !")
                links.append(
                    TopologyLink(
                        id=f"link-{len(links)+1}",
                        source=nodes_map[dev_a.hostname.upper()].id,
                        target=nodes_map[rc_key].id,
                        source_port=intf_a.short_name,
                        target_port="Fa0/0",
                        source_ip=intf_a.ip,
                        target_ip=rc_ip,
                        subnet=f"{intf_a.network}/{intf_a.prefixlen}",
                        link_type="eth",
                        status="error" if rc_issues else "ok",
                        discovery_method="subnet",
                        zone_label="Interconnexion RC",
                        issues=rc_issues,
                    )
                )

    # 5. Discover Switch <-> Router and Switch <-> Switch links via SVI subnet, expected links, or trunks
    for sw_dev in devices.values():
        if sw_dev.device_type != "switch":
            continue
        svi = next(
            (i for k, i in sw_dev.interfaces.items() if k.lower().startswith("vlan") and i.ip),
            sw_dev.interfaces.get("Vlan1"),
        )
        uplink_port = _find_switch_uplink_port(sw_dev)

        matched_rtr: Optional[ParsedDevice] = None
        matched_rtr_intf: Optional[InterfaceConfig] = None

        if svi and svi.ip:
            sw_ip_obj = ipaddress.IPv4Address(svi.ip)
            for rtr_dev, rtr_intf in router_intfs:
                net_obj = ipaddress.IPv4Network(f"{rtr_intf.network}/{rtr_intf.prefixlen}", strict=False)
                if sw_ip_obj in net_obj:
                    matched_rtr = rtr_dev
                    matched_rtr_intf = rtr_intf
                    break

        # Fallback: check expected_links from ExamProfile if SVI is unconfigured or through another switch (e.g. Sw-42 -> Sw-41)
        if exam_profile:
            for exp_l in exam_profile.expected_links:
                if exp_l.source.upper() == sw_dev.hostname.upper() or exp_l.target.upper() == sw_dev.hostname.upper():
                    other_name = exp_l.target if exp_l.source.upper() == sw_dev.hostname.upper() else exp_l.source
                    other_dev = dev_lookup.get(other_name.upper())
                    if other_dev and other_dev.device_type == "switch":
                        # Switch <-> Switch trunk link (e.g. Sw-41 <-> Sw-42)
                        pkey = make_pair_key(sw_dev.hostname, other_dev.hostname)
                        if pkey not in connected_pairs:
                            connected_pairs.add(pkey)
                            trunk_issues: List[str] = []
                            sw_trunks = [i for i in sw_dev.interfaces.values() if i.switchport_mode == "trunk" or i.trunk_allowed_vlans]
                            ot_trunks = [i for i in other_dev.interfaces.values() if i.switchport_mode == "trunk" or i.trunk_allowed_vlans]
                            if not sw_trunks:
                                trunk_issues.append(f"Aucun port trunk configuré sur {sw_dev.hostname}")
                            if not ot_trunks:
                                trunk_issues.append(f"Aucun port trunk configuré sur {other_dev.hostname}")
                            links.append(
                                TopologyLink(
                                    id=f"link-{len(links)+1}",
                                    source=nodes_map[sw_dev.hostname.upper()].id,
                                    target=nodes_map[other_dev.hostname.upper()].id,
                                    source_port=exp_l.source_port if exp_l.source.upper() == sw_dev.hostname.upper() else exp_l.target_port,
                                    target_port=exp_l.target_port if exp_l.source.upper() == sw_dev.hostname.upper() else exp_l.source_port,
                                    source_ip=svi.ip if svi else None,
                                    target_ip=None,
                                    subnet=exp_l.zone_name or "Trunk 802.1Q",
                                    link_type="eth",
                                    status="error" if trunk_issues else "ok",
                                    discovery_method="subnet",
                                    zone_label=exp_l.zone_name,
                                    issues=trunk_issues,
                                )
                            )
                        if matched_rtr and sw_dev.hostname.upper() == "SW-42":
                            # Sw-42 connects to Sw-41, not directly to Rtr-4
                            matched_rtr = None

        if matched_rtr and matched_rtr_intf:
            pkey = make_pair_key(sw_dev.hostname, matched_rtr.hostname)
            if pkey not in connected_pairs:
                connected_pairs.add(pkey)
                sw_issues: List[str] = []
                if sw_dev.default_gateway != matched_rtr_intf.ip:
                    sw_issues.append(
                        f"Passerelle par défaut du switch ({sw_dev.default_gateway or 'absente'}) != IP routeur ({matched_rtr_intf.ip})"
                    )
                if svi and svi.shutdown:
                    sw_issues.append(f"Interface {svi.short_name} du switch est shutdown")
                if matched_rtr_intf.shutdown:
                    sw_issues.append(f"Interface {matched_rtr_intf.short_name} sur {matched_rtr.hostname} est shutdown")

                links.append(
                    TopologyLink(
                        id=f"link-{len(links)+1}",
                        source=nodes_map[matched_rtr.hostname.upper()].id,
                        target=nodes_map[sw_dev.hostname.upper()].id,
                        source_port=matched_rtr_intf.short_name,
                        target_port=uplink_port or "Gi0/1",
                        source_ip=matched_rtr_intf.ip,
                        target_ip=svi.ip if svi else None,
                        subnet=f"{matched_rtr_intf.network}/{matched_rtr_intf.prefixlen}",
                        link_type="eth",
                        status="error" if sw_issues else "ok",
                        discovery_method="subnet",
                        zone_label=matched_rtr_intf.description,
                        issues=sw_issues,
                    )
                )

    # 6. Connect PCs to their corresponding Switch (or Router) by subnet
    for pc_dev in devices.values():
        if pc_dev.device_type != "pc":
            continue
        pc_intf = next(iter(pc_dev.interfaces.values()), None)
        if not pc_intf or not pc_intf.ip:
            continue
        pc_ip_obj = ipaddress.IPv4Address(pc_intf.ip)
        # Prefer connecting PC to a Switch in the same subnet
        target_node_id = None
        target_subnet = None
        for sw_dev in devices.values():
            if sw_dev.device_type == "switch" and "Vlan1" in sw_dev.interfaces and sw_dev.interfaces["Vlan1"].ip:
                v1 = sw_dev.interfaces["Vlan1"]
                if v1.network and v1.prefixlen:
                    net_obj = ipaddress.IPv4Network(f"{v1.network}/{v1.prefixlen}", strict=False)
                    if pc_ip_obj in net_obj:
                        target_node_id = nodes_map[sw_dev.hostname.upper()].id
                        target_subnet = f"{v1.network}/{v1.prefixlen}"
                        break
        if not target_node_id:
            for rtr_dev, rtr_intf in router_intfs:
                net_obj = ipaddress.IPv4Network(f"{rtr_intf.network}/{rtr_intf.prefixlen}", strict=False)
                if pc_ip_obj in net_obj:
                    target_node_id = nodes_map[rtr_dev.hostname.upper()].id
                    target_subnet = f"{rtr_intf.network}/{rtr_intf.prefixlen}"
                    break
        if target_node_id:
            pkey = make_pair_key(pc_dev.hostname, target_node_id)
            if pkey not in connected_pairs:
                connected_pairs.add(pkey)
                links.append(
                    TopologyLink(
                        id=f"link-{len(links)+1}",
                        source=target_node_id,
                        target=nodes_map[pc_dev.hostname.upper()].id,
                        source_port="Fa0/10",
                        target_port="Fa0",
                        source_ip=None,
                        target_ip=pc_intf.ip,
                        subnet=target_subnet,
                        link_type="eth",
                        status="ok",
                        discovery_method="subnet",
                    )
                )

    # 7. Compare against ExamProfile expected_links to surface missing links
    if exam_profile:
        for exp_link in exam_profile.expected_links:
            pkey = make_pair_key(exp_link.source, exp_link.target)
            if pkey not in connected_pairs:
                connected_pairs.add(pkey)
                src_node = nodes_map.get(exp_link.source.upper())
                tgt_node = nodes_map.get(exp_link.target.upper())
                if src_node and tgt_node:
                    links.append(
                        TopologyLink(
                            id=f"link-missing-{len(links)+1}",
                            source=src_node.id,
                            target=tgt_node.id,
                            source_port=exp_link.source_port,
                            target_port=exp_link.target_port,
                            subnet=exp_link.fixed_subnet,
                            link_type="missing",
                            status="missing",
                            discovery_method="expected_only",
                            zone_label=exp_link.zone_name,
                            issues=[
                                f"Liaison attendue entre {exp_link.source} ({exp_link.source_port or 'port'}) et {exp_link.target} ({exp_link.target_port or 'port'}) non détectée ou sous-réseaux incompatibles"
                            ],
                        )
                    )

    topo = ReconstructedTopology(
        nodes=list(nodes_map.values()),
        links=links,
        discovered_subnets=discovered_subnets,
    )
    topo.tikz_code = generate_tikz_topology(topo)
    return topo


def _find_switch_uplink_port(sw_dev: ParsedDevice) -> Optional[str]:
    for intf in sw_dev.interfaces.values():
        if intf.dhcp_snooping_trust:
            return intf.short_name
        if intf.description and ("uplink" in intf.description.lower() or "vers r" in intf.description.lower()):
            return intf.short_name
        if intf.short_name.startswith("Gi"):
            return intf.short_name
    return None


def _evaluate_link_health(
    host_a: str,
    intf_a: Optional[InterfaceConfig],
    host_b: str,
    intf_b: Optional[InterfaceConfig],
    dev_a: Optional[ParsedDevice],
    dev_b: Optional[ParsedDevice],
) -> Tuple[List[str], str, Optional[str]]:
    issues: List[str] = []
    subnet_str = None

    if intf_a and intf_a.network and intf_a.prefixlen:
        subnet_str = f"{intf_a.network}/{intf_a.prefixlen}"
    elif intf_b and intf_b.network and intf_b.prefixlen:
        subnet_str = f"{intf_b.network}/{intf_b.prefixlen}"

    if intf_a and intf_a.shutdown:
        issues.append(f"{host_a}:{intf_a.short_name} est éteint (shutdown)")
    if intf_b and intf_b.shutdown:
        issues.append(f"{host_b}:{intf_b.short_name} est éteint (shutdown)")

    if intf_a and intf_b and intf_a.ip and intf_b.ip:
        if intf_a.ip == intf_b.ip:
            issues.append(f"Conflit d'adresse IP identique ({intf_a.ip}) aux deux extrémités !")
        if intf_a.mask != intf_b.mask:
            issues.append(
                f"Masque incohérent entre {host_a}:{intf_a.short_name} ({intf_a.mask}) et {host_b}:{intf_b.short_name} ({intf_b.mask})"
            )
        if intf_a.network != intf_b.network:
            issues.append(
                f"Sous-réseaux disjoints entre {host_a}:{intf_a.short_name} ({intf_a.network}) et {host_b}:{intf_b.short_name} ({intf_b.network})"
            )

        # Check RIP MD5 authentication symmetry if configured on either end
        if intf_a.rip_auth_mode or intf_b.rip_auth_mode:
            if intf_a.rip_auth_mode != intf_b.rip_auth_mode:
                issues.append(
                    f"Mode d'authentification RIP asymétrique ({host_a}: {intf_a.rip_auth_mode or 'aucun'} vs {host_b}: {intf_b.rip_auth_mode or 'aucun'})"
                )
            elif dev_a and dev_b and intf_a.rip_auth_keychain and intf_b.rip_auth_keychain:
                kc_a = dev_a.key_chains.get(intf_a.rip_auth_keychain)
                kc_b = dev_b.key_chains.get(intf_b.rip_auth_keychain)
                if kc_a and kc_b and kc_a.keys != kc_b.keys:
                    issues.append(f"Secret MD5 key-chain différent entre {host_a} et {host_b} !")

    status = "error" if issues else "ok"
    return issues, status, subnet_str


def generate_tikz_topology(topo: ReconstructedTopology) -> str:
    r"""
    Generates a ready-to-compile LaTeX TikZ snippet using the official HEG
    cisco-topology.sty macros (\ciscoRouter, \ciscoSwitch, \ciscoEth, etc.).
    """
    lines = [
        "% === TOPOLOGIE RECONSTRUITE AUTOMATIQUEMENT (HEG cisco-topology.sty) ===",
        "\\begin{tikzpicture}[scale=1.0, transform shape]",
        "",
        "  % --- Équipements ---",
    ]

    macro_map = {
        "router": "\\ciscoRouterAbove",
        "switch": "\\ciscoSwitchBelow",
        "switch-l3": "\\ciscoSwitchLThree",
        "pc": "\\ciscoPC",
        "server": "\\ciscoServer",
        "cloud": "\\ciscoCloud",
        "firewall": "\\ciscoFirewall",
        "ap": "\\ciscoAP",
        "client": "\\ciscoClient",
    }

    for node in topo.nodes:
        safe_id = re.sub(r"[^A-Za-z0-9]", "", node.id) or "Node"
        tx = round((node.x or 300.0) / 70.0, 2)
        ty = round(-(node.y or 200.0) / 70.0, 2)
        macro = macro_map.get(node.device_type, "\\ciscoRouterAbove")
        label_tex = node.label.replace("_", "\\_")
        if node.is_missing:
            label_tex += " (MANQUANT)"
        lines.append(f"  {macro}{{{safe_id}}}{{{tx},{ty}}}{{{label_tex}}}")

    lines.append("")
    lines.append("  % --- Liaisons & Adressage ---")
    for link in topo.links:
        src_id = re.sub(r"[^A-Za-z0-9]", "", link.source)
        tgt_id = re.sub(r"[^A-Za-z0-9]", "", link.target)
        style_extra = ""
        if link.status == "error":
            style_extra = "draw=ciscored, dashed"
        elif link.status == "missing":
            style_extra = "draw=ciscored!50, dotted"
        elif link.status == "warning":
            style_extra = "draw=ciscoorange"

        macro_link = "\\ciscoSerial" if link.link_type == "serial" else "\\ciscoEth"
        opt = f"[{style_extra}]" if style_extra else ""
        src_badge = f" node[port badge, pos=0.18] {{{link.source_port or ''}}}" if link.source_port else ""
        tgt_badge = f" node[port badge, pos=0.82] {{{link.target_port or ''}}}" if link.target_port else ""
        mid_sub = f" node[ip badge, midway, above=2pt] {{{link.subnet}}}" if link.subnet else ""
        lines.append(f"  {macro_link}{opt}{{{src_id}}}{{{tgt_id}}}{src_badge}{mid_sub}{tgt_badge};")

    lines.append("\\end{tikzpicture}")
    return "\n".join(lines)
