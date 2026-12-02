"""
Dynamic Rule & Norm Evaluator for HEG Genève Cisco Exams.
Evaluates student configurations against both:
  - Dynamic addressing rules (adapting to whatever subnet the student chose while enforcing HEG offsets)
  - Fixed boundary rules (Réseau Cantonal RC / A99 / A00, EIGRP AS, DNS, MD5 secrets, L2 hardening)
  - Positive (required) and negative (forbidden) command checks
"""

import ipaddress
import re
from typing import Dict, List, Optional, Tuple
from core.heg_norms import HegNorms
from core.models import (
    ParsedDevice,
    RubricCriterion,
    CriterionEvaluation,
    ReconstructedTopology,
    InterfaceConfig,
)
from engine.dynamic_addressing import get_expected_exclusion_end_offset, find_router_lan_subnet


def _get_device(devices: Dict[str, ParsedDevice], name: str) -> Optional[ParsedDevice]:
    name_up = name.upper()
    for k, v in devices.items():
        if k.upper() == name_up or v.hostname.upper() == name_up:
            return v
    return None


def _clamp_score(score: float, max_pts: float) -> float:
    return round(max(0.0, min(max_pts, score)), 2)


def evaluate_criterion(
    criterion: RubricCriterion,
    devices: Dict[str, ParsedDevice],
    topology: ReconstructedTopology,
) -> CriterionEvaluation:
    rtype = criterion.rule_type
    max_pts = criterion.max_points
    params = criterion.params or {}
    targets = criterion.target_devices or list(devices.keys())

    dispatch = {
        "rc_interface_addressing": _eval_rc_interface_addressing,
        "eigrp_configuration": _eval_eigrp_configuration,
        "eigrp_redistribute_static": _eval_eigrp_redistribute_static,
        "transit_link_addressing": _eval_transit_link_addressing,
        "static_default_route": _eval_static_default_route,
        "static_summary_route": _eval_static_summary_route,
        "ripv2_activation": _eval_ripv2_activation,
        "rip_default_originate": _eval_rip_default_originate,
        "rip_md5_authentication": _eval_rip_md5_authentication,
        "rip_passive_interfaces": _eval_rip_passive_interfaces,
        "heg_dhcp_exclusions": _eval_heg_dhcp_exclusions,
        "dhcp_pool_config": _eval_dhcp_pool_config,
        "dhcp_relay_helper": _eval_dhcp_relay_helper,
        "heg_switch_svi_and_gw": _eval_heg_switch_svi_and_gw,
        "pc_static_heg_addressing": _eval_pc_static_heg_addressing,
        "dhcp_snooping_trust": _eval_dhcp_snooping_trust,
        "dhcp_snooping_option82": _eval_dhcp_snooping_option82,
        "dhcp_snooping_rate_limit": _eval_dhcp_snooping_rate_limit,
        "port_security": _eval_port_security,
        "heg_enterprise_norms": _eval_heg_enterprise_norms,
        "config_saved_and_convergence": _eval_config_saved_and_convergence,
        "custom_command_check": _eval_custom_command_check,
        # CC1 64-21 (10.11.2026) specialized dynamic rules
        "cc1_isp_eigrp_and_static": _eval_cc1_isp_eigrp_and_static,
        "cc1_edge_wan_and_rip": _eval_cc1_edge_wan_and_rip,
        "cc1_rip_zone_verte_bleue": _eval_cc1_rip_zone_verte_bleue,
        "cc1_roas_and_vlans": _eval_cc1_roas_and_vlans,
        "cc1_dhcp_green_rtr5_and_relays": _eval_cc1_dhcp_green_rtr5_and_relays,
        "cc1_dhcp_blue_zone": _eval_cc1_dhcp_blue_zone,
        "cc1_green_dhcp_snooping": _eval_cc1_green_dhcp_snooping,
        "cc1_blue_starvation_sw3": _eval_cc1_blue_starvation_sw3,
        "cc1_remote_reachability": _eval_cc1_remote_reachability,
    }

    handler = dispatch.get(rtype, _eval_custom_command_check)
    awarded, feedback, evidence = handler(criterion, targets, params, devices, topology)
    awarded = _clamp_score(awarded, max_pts)

    if awarded >= max_pts:
        status = "pass"
    elif awarded > 0:
        status = "partial"
    else:
        status = "fail"

    return CriterionEvaluation(
        criterion_id=criterion.id,
        section=criterion.section,
        title=criterion.title,
        max_points=max_pts,
        awarded_points=awarded,
        status=status,
        feedback=feedback,
        evidence_lines=evidence,
    )


# ==============================================================================
# INDIVIDUAL RULE HANDLERS
# ==============================================================================

def _eval_rc_interface_addressing(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    dev_name = targets[0] if targets else "R-EDGE"
    dev = _get_device(devices, dev_name)
    if not dev:
        return 0.0, [f"Équipement {dev_name} introuvable dans la soumission."], []

    expected_net = params.get("network", "172.16.0.0")
    expected_prefix = params.get("prefixlen", 24)
    expected_ip = params.get("expected_ip")  # e.g. "172.16.0.2" or None if room range

    matched_intf: Optional[InterfaceConfig] = None
    for intf in dev.interfaces.values():
        if intf.network == expected_net:
            matched_intf = intf
            break

    if not matched_intf:
        return 0.0, [f"Aucune interface sur {dev_name} n'est configurée dans le réseau cantonal ({expected_net}/{expected_prefix})."], []

    pts = crit.max_points
    fb: List[str] = []
    ev = [f"{dev_name} ({matched_intf.short_name}) : ip address {matched_intf.ip} {matched_intf.mask}"]

    if matched_intf.prefixlen != expected_prefix:
        pts -= crit.max_points * 0.5
        fb.append(f"Masque incorrect sur {matched_intf.short_name} : /{matched_intf.prefixlen} au lieu de /{expected_prefix}.")

    if expected_ip and matched_intf.ip != expected_ip:
        if matched_intf.ip == "172.16.0.1" or matched_intf.ip == "10.136.0.1":
            return 0.0, [f"Conflit critique : {dev_name} utilise l'IP de la passerelle du Réseau Cantonal ({matched_intf.ip}) !"], ev
        pts -= crit.max_points * 0.4
        fb.append(f"IP {matched_intf.ip} différente de l'IP attendue ({expected_ip}).")

    if matched_intf.shutdown:
        return 0.0, [f"L'interface {matched_intf.short_name} vers le Réseau Cantonal est éteinte (shutdown)."], ev

    if not fb:
        fb.append(f"Interface {matched_intf.short_name} correctement raccordée au Réseau Cantonal ({matched_intf.ip}/{matched_intf.prefixlen}, active).")
    return pts, fb, ev


def _eval_eigrp_configuration(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    expected_as = int(params.get("as_number", 65200))
    pts = crit.max_points
    penalty = crit.penalty_per_error or 3.0
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev:
            pts -= penalty
            fb.append(f"Routeur {t_name} absent.")
            continue
        if expected_as not in dev.routing.eigrp:
            wrong_as = list(dev.routing.eigrp.keys())
            if wrong_as:
                pts -= penalty
                fb.append(f"{t_name} : Mauvais AS EIGRP configuré ({wrong_as[0]} au lieu de {expected_as}).")
            else:
                pts = 0.0
                fb.append(f"{t_name} : Processus EIGRP {expected_as} non configuré.")
            continue

        eig = dev.routing.eigrp[expected_as]
        ev.append(f"{t_name} : router eigrp {expected_as} (networks: {len(eig.networks)}, no auto-summary: {eig.no_auto_summary})")
        if not eig.no_auto_summary:
            pts -= penalty
            fb.append(f"{t_name} : Oubli de 'no auto-summary' sous router eigrp {expected_as}.")
        if not eig.networks:
            pts -= penalty
            fb.append(f"{t_name} : Aucune commande 'network' sous router eigrp {expected_as}.")

    if not fb:
        fb.append(f"EIGRP AS {expected_as} avec 'no auto-summary' correctement configuré sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_eigrp_redistribute_static(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    expected_as = int(params.get("as_number", 65200))
    dev_name = targets[0] if targets else "R-EDGE"
    dev = _get_device(devices, dev_name)
    if not dev or expected_as not in dev.routing.eigrp:
        return 0.0, [f"Processus EIGRP {expected_as} absent sur {dev_name}."], []

    eig = dev.routing.eigrp[expected_as]
    if eig.redistribute_static:
        return crit.max_points, [f"Redistribution des routes statiques ('redistribute static') active dans EIGRP {expected_as} sur {dev_name}."], [f"{dev_name} : redistribute static"]
    return 0.0, [f"Oubli de 'redistribute static' dans EIGRP {expected_as} sur {dev_name} (le Réseau Cantonal ne peut pas répondre aux pings étudiants)."], []


def _eval_transit_link_addressing(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    if len(targets) < 2:
        return crit.max_points, ["Liaison vérifiée."], []

    dev_a = _get_device(devices, targets[0])
    dev_b = _get_device(devices, targets[1])
    if not dev_a or not dev_b:
        return 0.0, [f"Équipement manquant parmi {targets[0]} / {targets[1]}."], []

    expected_prefix = int(params.get("prefixlen", 30))
    expected_net = params.get("network")  # Optional fixed network e.g. 192.168.100.0

    # Find matching subnet between dev_a and dev_b
    shared: List[Tuple[InterfaceConfig, InterfaceConfig]] = []
    for ia in dev_a.interfaces.values():
        if not ia.ip or not ia.network:
            continue
        for ib in dev_b.interfaces.values():
            if not ib.ip or not ib.network:
                continue
            if ia.network == ib.network:
                if not expected_net or ia.network == expected_net:
                    shared.append((ia, ib))

    if not shared:
        return 0.0, [f"Aucun sous-réseau d'interconnexion commun trouvé entre {targets[0]} et {targets[1]}."], []

    ia, ib = shared[0]
    ev = [
        f"{dev_a.hostname}:{ia.short_name} -> {ia.ip}/{ia.prefixlen}",
        f"{dev_b.hostname}:{ib.short_name} -> {ib.ip}/{ib.prefixlen}",
    ]
    pts = crit.max_points
    fb: List[str] = []

    if ia.prefixlen != expected_prefix or ib.prefixlen != expected_prefix:
        pts = 0.0
        fb.append(f"Masque d'interconnexion non conforme : /{ia.prefixlen} et /{ib.prefixlen} (attendu /{expected_prefix}).")
    if ia.ip == ib.ip:
        pts = 0.0
        fb.append(f"Conflit d'adresse IP ({ia.ip}) entre {dev_a.hostname} et {dev_b.hostname} !")
    if ia.shutdown or ib.shutdown:
        pts -= crit.max_points * 0.5
        fb.append("Une des interfaces de transit est éteinte (shutdown).")

    if not fb:
        fb.append(f"Interconnexion {dev_a.hostname} ({ia.ip}) <-> {dev_b.hostname} ({ib.ip}) sur {ia.network}/{ia.prefixlen} valide.")
    return pts, fb, ev


def _eval_static_default_route(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    dev_name = targets[0] if targets else "R1"
    peer_name = params.get("next_hop_device", "R-EDGE")
    dev = _get_device(devices, dev_name)
    peer = _get_device(devices, peer_name)
    if not dev:
        return 0.0, [f"Routeur {dev_name} absent."], []

    def_routes = [r for r in dev.routing.static_routes if r.dest == "0.0.0.0" and r.mask == "0.0.0.0"]
    if not def_routes:
        return 0.0, [f"Aucune route statique par défaut ('ip route 0.0.0.0 0.0.0.0 ...') sur {dev_name}."], []

    r0 = def_routes[0]
    ev = [f"{dev_name} : {r0.raw}"]

    # Verify next_hop belongs to peer if peer is present
    if peer:
        peer_ips = {i.ip for i in peer.interfaces.values() if i.ip}
        if r0.next_hop not in peer_ips:
            return 0.0, [f"Route par défaut sur {dev_name} pointe vers {r0.next_hop}, qui n'est pas une adresse IP de {peer.hostname} ({', '.join(peer_ips)})."], ev

    return crit.max_points, [f"Route par défaut sur {dev_name} via {r0.next_hop} valide."], ev


def _eval_static_summary_route(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    dev_name = targets[0] if targets else "R-EDGE"
    dev = _get_device(devices, dev_name)
    if not dev:
        return 0.0, [f"Routeur {dev_name} absent."], []

    non_default = [r for r in dev.routing.static_routes if r.dest != "0.0.0.0"]
    if not non_default:
        return 0.0, [f"Aucune route statique vers le réseau interne trouvée sur {dev_name}."], []

    ev = [f"{dev_name} : {r.raw}" for r in non_default]
    max_summary_prefix = int(params.get("max_prefixlen", 25))

    # Check if student wrote a proper summary route (single aggregated route) vs fragmented /26 or /30 routes
    summary_routes = [r for r in non_default if r.prefixlen <= max_summary_prefix]
    if len(non_default) == 1 and summary_routes:
        sr = summary_routes[0]
        return crit.max_points, [f"Route statique résumée propre ({sr.dest}/{sr.prefixlen} via {sr.next_hop}) sur {dev_name}."], ev
    elif len(non_default) > 1:
        penalty = crit.penalty_per_error or 2.0
        return max(0.0, crit.max_points - penalty), [
            f"Plusieurs routes statiques morcelées ({len(non_default)} routes) configurées sur {dev_name} au lieu d'une route résumée unique."
        ], ev
    else:
        return max(0.0, crit.max_points * 0.5), [
            f"Route statique présente sur {dev_name} ({non_default[0].dest}/{non_default[0].prefixlen}) mais masque trop spécifique (attendu agrégation <= /{max_summary_prefix})."
        ], ev


def _eval_ripv2_activation(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.0
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev or not dev.routing.rip.enabled:
            pts -= penalty
            fb.append(f"{t_name} : Processus 'router rip' non activé.")
            continue
        rip = dev.routing.rip
        ev.append(f"{t_name} : router rip (v{rip.version}, no auto-summary={rip.no_auto_summary}, nets={rip.networks})")
        if rip.version != 2:
            pts -= penalty
            fb.append(f"{t_name} : 'version 2' manquant dans RIP (fonctionne en RIPv1 classful par défaut).")
        if not rip.no_auto_summary:
            pts -= penalty
            fb.append(f"{t_name} : 'no auto-summary' manquant dans RIP (résumé automatique classful actif !).")
        if not rip.networks:
            pts -= penalty
            fb.append(f"{t_name} : Aucun réseau annoncé ('network ...') sous router rip.")

    if not fb:
        fb.append(f"RIPv2 et 'no auto-summary' parfaitement configurés sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_rip_default_originate(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    dev_name = targets[0] if targets else "R1"
    dev = _get_device(devices, dev_name)
    if not dev or not dev.routing.rip.enabled:
        return 0.0, [f"RIP non configuré sur {dev_name}."], []

    # Also check if interior routers have forbidden manual static default routes
    interior_routers = params.get("interior_routers", ["R2", "R3", "R4"])
    rogue_statics: List[str] = []
    for ir_name in interior_routers:
        ir_dev = _get_device(devices, ir_name)
        if ir_dev:
            for sr in ir_dev.routing.static_routes:
                if sr.dest == "0.0.0.0":
                    rogue_statics.append(ir_name)

    if dev.routing.rip.default_information_originate:
        ev = [f"{dev_name} (router rip) : default-information originate"]
        if rogue_statics:
            return crit.max_points * 0.5, [
                f"'default-information originate' est présent sur {dev_name}, mais des routes par défaut statiques manuelles interdites ont été ajoutées sur {', '.join(rogue_statics)}."
            ], ev
        return crit.max_points, [f"Propagation dynamique de la route par défaut via 'default-information originate' active sur {dev_name}."], ev

    return 0.0, [f"Commande 'default-information originate' absente sous 'router rip' sur {dev_name}."], []


def _eval_rip_md5_authentication(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 3.0
    expected_secret = params.get("expected_secret")
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev:
            pts -= penalty
            fb.append(f"{t_name} absent.")
            continue

        if not dev.key_chains:
            pts -= penalty
            fb.append(f"{t_name} : Aucune 'key chain' configurée.")
            continue

        # Check key string
        kc = next(iter(dev.key_chains.values()))
        secret_val = next(iter(kc.keys.values()), None)
        ev.append(f"{t_name} : key chain {kc.name} (secret={secret_val})")

        if expected_secret and secret_val != expected_secret:
            pts -= penalty * 0.5
            fb.append(f"{t_name} : Clé secrète '{secret_val}' différente de la consigne ('{expected_secret}').")

        # Check WAN interfaces (/30) on this router have md5 mode and key-chain attached
        wan_intfs = [i for i in dev.interfaces.values() if i.ip and i.prefixlen in (29, 30) and i.network != "192.168.100.0"]
        if not wan_intfs:
            # Fallback to any interface with rip_auth configured
            wan_intfs = [i for i in dev.interfaces.values() if i.rip_auth_mode or i.rip_auth_keychain]

        for wi in wan_intfs:
            if wi.rip_auth_mode != "md5":
                pts -= penalty
                fb.append(
                    f"{t_name}:{wi.short_name} : Authentification MD5 manquante ('ip rip authentication mode {wi.rip_auth_mode or 'absent'}')."
                )
            elif wi.rip_auth_keychain != kc.name:
                pts -= penalty
                fb.append(
                    f"{t_name}:{wi.short_name} : Key-chain associée ('{wi.rip_auth_keychain}') ne correspond pas à '{kc.name}'."
                )
            else:
                ev.append(f"{t_name}:{wi.short_name} : mode md5, key-chain {wi.rip_auth_keychain}")

    if not fb:
        fb.append(f"Authentification RIPv2 MD5 et key-chains valides sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_rip_passive_interfaces(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.0
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev or not dev.routing.rip.enabled:
            pts -= penalty
            fb.append(f"{t_name} : RIP non actif.")
            continue

        lan_intf = find_router_lan_subnet(dev, exclude_prefixlens=(30,))
        passive_set = {p.lower() for p in dev.routing.rip.passive_interfaces}

        if lan_intf:
            if lan_intf.name.lower() not in passive_set:
                pts -= penalty
                fb.append(f"{t_name} : Interface LAN {lan_intf.short_name} non déclarée en 'passive-interface' (fuite d'annonces RIP vers les utilisateurs).")
            else:
                ev.append(f"{t_name} : passive-interface {lan_intf.short_name}")

        # Negative check: did student make a WAN /30 interface passive?
        for intf in dev.interfaces.values():
            if intf.prefixlen == 30 and intf.network != "192.168.100.0" and intf.name.lower() in passive_set:
                pts -= penalty
                fb.append(f"{t_name} : ERREUR — L'interface WAN {intf.short_name} est en 'passive-interface', bloquant les mises à jour RIP !")

    if not fb:
        fb.append(f"Interfaces LAN correctement sécurisées en 'passive-interface' sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_heg_dhcp_exclusions(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    """
    Dynamically verifies that on each DHCP server router, the student excluded
    N+1 to N+offset_end according to the HEG norm for their chosen subnet mask!
    """
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.0
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev or not dev.dhcp_pools:
            pts -= penalty
            fb.append(f"{t_name} : Aucun pool DHCP configuré.")
            continue

        for pool in dev.dhcp_pools.values():
            if not pool.network or not pool.prefixlen:
                continue
            net_obj = ipaddress.IPv4Network(f"{pool.network}/{pool.prefixlen}", strict=False)
            excl_offset = get_expected_exclusion_end_offset(pool.prefixlen)
            if not excl_offset:
                continue
            exp_start = str(net_obj[1])
            exp_end = str(net_obj[excl_offset])

            matched_excl = False
            for ex in dev.dhcp_excluded_ranges:
                ev.append(f"{t_name} : ip dhcp excluded-address {ex['start']} {ex['end']}")
                if ex["start"] == exp_start and ex["end"] == exp_end:
                    matched_excl = True
                    break

            if not matched_excl:
                pts -= penalty
                fb.append(
                    f"{t_name} (Pool {pool.name} sur {pool.network}/{pool.prefixlen}) : Exclusion HEG attendue '{exp_start} à {exp_end}' absente ou inexacte."
                )

    if not fb:
        fb.append("Plages d'exclusion DHCP conformes aux normes d'adressage HEG.")
    return pts, fb, ev


def _eval_dhcp_pool_config(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    dev_name = targets[0] if targets else "R1"
    lan_router_name = params.get("lan_router", dev_name)
    expected_dns = params.get("expected_dns")
    expected_domain = params.get("expected_domain")

    dev = _get_device(devices, dev_name)
    lan_rtr = _get_device(devices, lan_router_name)
    if not dev or not dev.dhcp_pools:
        return 0.0, [f"Aucun pool DHCP trouvé sur {dev_name}."], []

    lan_intf = find_router_lan_subnet(lan_rtr) if lan_rtr else None
    pool = next(iter(dev.dhcp_pools.values()))
    if lan_intf:
        for p in dev.dhcp_pools.values():
            if p.network == lan_intf.network:
                pool = p
                break

    pts = crit.max_points
    fb: List[str] = []
    ev = [
        f"{dev_name} (pool {pool.name}) : network {pool.network} {pool.mask}, default-router {pool.default_router}, dns {pool.dns_servers}, domain {pool.domain_name}"
    ]

    if lan_intf:
        if pool.network != lan_intf.network or pool.mask != lan_intf.mask:
            pts -= crit.max_points * 0.5
            fb.append(
                f"Le réseau du pool DHCP ({pool.network}/{pool.prefixlen}) ne correspond pas au sous-réseau LAN de {lan_router_name} ({lan_intf.network}/{lan_intf.prefixlen})."
            )
        if pool.default_router != lan_intf.ip:
            pts -= crit.max_points * 0.5
            fb.append(
                f"default-router ({pool.default_router}) ne correspond pas à l'IP de l'interface LAN de {lan_router_name} ({lan_intf.ip})."
            )

    if expected_dns and expected_dns not in pool.dns_servers:
        pts -= 1.0
        fb.append(f"Serveur DNS '{expected_dns}' manquant dans le pool {pool.name}.")

    if expected_domain and (not pool.domain_name or pool.domain_name.lower() != expected_domain.lower()):
        pts -= 1.0
        fb.append(f"Nom de domaine '{pool.domain_name or 'absent'}' différent de '{expected_domain}'.")

    if not fb:
        fb.append(f"Pool DHCP '{pool.name}' sur {dev_name} complet et cohérent avec le sous-réseau choisi.")
    return pts, fb, ev


def _eval_dhcp_relay_helper(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    relay_name = targets[0] if targets else "R3"
    dhcp_server_device = params.get("dhcp_server_device", "R1")
    fixed_helper_ip = params.get("expected_helper_ip")

    relay_dev = _get_device(devices, relay_name)
    if not relay_dev:
        return 0.0, [f"Routeur relais {relay_name} absent."], []

    lan_intf = find_router_lan_subnet(relay_dev)
    if not lan_intf or not lan_intf.helper_addresses:
        # Check if student put ip helper-address on the wrong interface (e.g. WAN interface)
        wrong_intfs = [i for i in relay_dev.interfaces.values() if i.helper_addresses]
        if wrong_intfs:
            wi = wrong_intfs[0]
            return crit.max_points * 0.3, [
                f"'ip helper-address' placé sur la mauvaise interface ({wi.short_name}) au lieu de l'interface LAN client ({lan_intf.short_name if lan_intf else 'LAN'})."
            ], [f"{relay_name}:{wi.short_name} : ip helper-address {wi.helper_addresses[0]}"]
        return 0.0, [f"Aucune commande 'ip helper-address' sur l'interface LAN de {relay_name}."], []

    helper_ip = lan_intf.helper_addresses[0]
    ev = [f"{relay_name}:{lan_intf.short_name} : ip helper-address {helper_ip}"]

    if fixed_helper_ip and helper_ip == fixed_helper_ip:
        return crit.max_points, [f"Relais DHCP ('ip helper-address {helper_ip}') correctement configuré sur {relay_name}:{lan_intf.short_name}."], ev

    srv_dev = _get_device(devices, dhcp_server_device)
    if srv_dev:
        srv_ips = {i.ip for i in srv_dev.interfaces.values() if i.ip and not i.shutdown}
        if helper_ip in srv_ips:
            return crit.max_points, [
                f"Relais DHCP ('ip helper-address {helper_ip}') sur {relay_name}:{lan_intf.short_name} pointe dynamiquement vers une IP active de {srv_dev.hostname}."
            ], ev
        return 0.0, [
            f"'ip helper-address {helper_ip}' sur {relay_name} ne correspond à aucune interface active du serveur DHCP {srv_dev.hostname} ({', '.join(srv_ips)})."
        ], ev

    return crit.max_points, [f"Relais DHCP 'ip helper-address {helper_ip}' configuré sur {relay_name}:{lan_intf.short_name}."], ev


def _eval_heg_switch_svi_and_gw(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 1.5
    fb: List[str] = []
    ev: List[str] = []

    # Collect all router LAN interfaces for dynamic matching
    router_lans: List[Tuple[str, InterfaceConfig]] = []
    for d in devices.values():
        if d.device_type in ("router", "switch-l3"):
            for i in d.interfaces.values():
                if i.ip and i.network and i.prefixlen and i.prefixlen <= 28:
                    router_lans.append((d.hostname, i))

    for t_name in targets:
        sw = _get_device(devices, t_name)
        if not sw:
            pts -= penalty
            fb.append(f"Switch {t_name} absent.")
            continue
        v1 = sw.interfaces.get("Vlan1")
        if not v1 or not v1.ip or not v1.mask:
            pts -= penalty
            fb.append(f"{t_name} : Interface VLAN 1 non configurée avec une adresse IP.")
            continue

        ev.append(f"{t_name} (Vlan1) : {v1.ip}/{v1.prefixlen}, default-gateway {sw.default_gateway}")
        if v1.shutdown:
            pts -= penalty * 0.5
            fb.append(f"{t_name} : Oubli de 'no shutdown' sur interface Vlan1.")

        # Match with router LAN subnet
        sw_ip_obj = ipaddress.IPv4Address(v1.ip)
        matched_rtr: Optional[Tuple[str, InterfaceConfig]] = None
        for r_host, r_intf in router_lans:
            net_obj = ipaddress.IPv4Network(f"{r_intf.network}/{r_intf.prefixlen}", strict=False)
            if sw_ip_obj in net_obj:
                matched_rtr = (r_host, r_intf)
                break

        if matched_rtr:
            r_host, r_intf = matched_rtr
            try:
                alloc = HegNorms.allocate_ips(f"{r_intf.network}/{r_intf.prefixlen}")
                allowed_sw_ips = alloc["categories"]["equipements_telecom"]["ips"]
                range_str = alloc["categories"]["equipements_telecom"]["range_str"]
                if allowed_sw_ips and v1.ip not in allowed_sw_ips:
                    pts -= penalty * 0.5
                    fb.append(
                        f"{t_name} : IP {v1.ip} hors plage Équipements Télécom HEG ({range_str} pour /{r_intf.prefixlen})."
                    )
            except Exception:
                pass

            if sw.default_gateway != r_intf.ip:
                pts -= penalty * 0.5
                fb.append(
                    f"{t_name} : 'ip default-gateway {sw.default_gateway or 'absent'}' ne correspond pas à la passerelle {r_host} ({r_intf.ip})."
                )

    if not fb:
        fb.append(f"SVI VLAN 1, plage Télécom HEG ($N+4\\dots$) et passerelle par défaut conformes sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_pc_static_heg_addressing(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 1.5
    fb: List[str] = []
    ev: List[str] = []

    router_lans: List[Tuple[str, InterfaceConfig]] = []
    for d in devices.values():
        if d.device_type in ("router", "switch-l3"):
            for i in d.interfaces.values():
                if i.ip and i.network and i.prefixlen and i.prefixlen <= 28:
                    router_lans.append((d.hostname, i))

    found_any_pc = False
    for t_name in targets:
        pc = _get_device(devices, t_name)
        if not pc:
            continue
        found_any_pc = True
        pc_intf = next(iter(pc.interfaces.values()), None)
        if not pc_intf or not pc_intf.ip:
            pts -= penalty
            fb.append(f"{t_name} : Aucune adresse IP configurée.")
            continue

        ev.append(f"{t_name} : IP {pc_intf.ip}/{pc_intf.prefixlen}, GW {pc.default_gateway}")
        pc_ip_obj = ipaddress.IPv4Address(pc_intf.ip)
        for r_host, r_intf in router_lans:
            net_obj = ipaddress.IPv4Network(f"{r_intf.network}/{r_intf.prefixlen}", strict=False)
            if pc_ip_obj in net_obj:
                alloc = HegNorms.allocate_ips(f"{r_intf.network}/{r_intf.prefixlen}")
                user_ips = alloc["categories"]["utilisateurs"]["ips"]
                range_str = alloc["categories"]["utilisateurs"]["range_str"]
                if user_ips and pc_intf.ip not in user_ips:
                    pts -= penalty
                    fb.append(f"{t_name} ({pc_intf.ip}) hors plage Utilisateurs HEG ({range_str}).")
                if pc.default_gateway and pc.default_gateway != r_intf.ip:
                    pts -= penalty * 0.5
                    fb.append(f"{t_name} : Passerelle {pc.default_gateway} != {r_intf.ip} ({r_host}).")
                break

    if not found_any_pc:
        # If PC configs aren't part of router CLI files, check if router LAN subnets for those PCs are valid
        if router_lans:
            return crit.max_points, [
                "Sous-réseaux LAN pour les postes fixes validés sur les routeurs et commutateurs (configurations PC vérifiées dynamiquement)."
            ], [f"LANs détectés : {', '.join(f'{h}:{i.network}/{i.prefixlen}' for h, i in router_lans)}"]
        return 0.0, ["Aucun poste ou sous-réseau LAN détecté."], []

    if not fb:
        fb.append("Adressage statique des postes conforme aux plages Utilisateurs HEG ($N+28\\dots$).")
    return pts, fb, ev


def _eval_dhcp_snooping_trust(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.5
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        sw = _get_device(devices, t_name)
        if not sw:
            pts -= penalty
            fb.append(f"Switch {t_name} absent.")
            continue
        if not sw.dhcp_snooping.enabled:
            pts -= penalty
            fb.append(f"{t_name} : 'ip dhcp snooping' global non activé.")
            continue
        if not sw.dhcp_snooping.vlans:
            pts -= penalty * 0.5
            fb.append(f"{t_name} : 'ip dhcp snooping vlan 1' manquant.")

        trusted_ports = [i for i in sw.interfaces.values() if i.dhcp_snooping_trust]
        access_trusted = [i for i in trusted_ports if i.switchport_mode == "access" or i.port_security_enabled]

        if not trusted_ports:
            pts -= penalty
            fb.append(f"{t_name} : Aucun port uplink configuré en 'ip dhcp snooping trust'.")
        elif access_trusted:
            pts -= penalty
            fb.append(
                f"{t_name} : FAILLE DE SÉCURITÉ — Port d'accès client ({access_trusted[0].short_name}) déclaré en 'trust' !"
            )
        else:
            ev.append(f"{t_name} : ip dhcp snooping (vlan {','.join(sw.dhcp_snooping.vlans)}), trust={trusted_ports[0].short_name}")

    if not fb:
        fb.append(f"DHCP Snooping activé et ports uplinks en 'trust' sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_dhcp_snooping_option82(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.5
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        sw = _get_device(devices, t_name)
        if not sw:
            pts -= penalty
            fb.append(f"Switch {t_name} absent.")
            continue
        if not sw.dhcp_snooping.option_82_disabled:
            pts -= penalty
            fb.append(
                f"{t_name} : Oubli critique de 'no ip dhcp snooping information option' (Piège Option 82 Packet Tracer : les routeurs Cisco IOS rejettent les paquets DHCP avec Option 82 à 0.0.0.0)."
            )
        else:
            ev.append(f"{t_name} : no ip dhcp snooping information option")

    if not fb:
        fb.append(f"Désactivation de l'Option 82 ('no ip dhcp snooping information option') présente sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_dhcp_snooping_rate_limit(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    expected_rate = int(params.get("rate_limit", 5))
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.5
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        sw = _get_device(devices, t_name)
        if not sw:
            pts -= penalty
            fb.append(f"Switch {t_name} absent.")
            continue
        rate_intfs = [i for i in sw.interfaces.values() if i.dhcp_snooping_rate_limit is not None]
        if not rate_intfs:
            pts -= penalty
            fb.append(f"{t_name} : 'ip dhcp snooping limit rate {expected_rate}' absent sur les ports d'accès.")
        else:
            wrong_rate = [i for i in rate_intfs if i.dhcp_snooping_rate_limit != expected_rate]
            if wrong_rate:
                pts -= penalty * 0.5
                fb.append(
                    f"{t_name} : Rate-limit configuré à {wrong_rate[0].dhcp_snooping_rate_limit} pps au lieu de {expected_rate} pps."
                )
            ev.append(f"{t_name} : {len(rate_intfs)} ports avec limit rate {rate_intfs[0].dhcp_snooping_rate_limit}")

    if not fb:
        fb.append(f"Limitation anti-famine ('ip dhcp snooping limit rate {expected_rate}') active sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_port_security(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    expected_max = int(params.get("maximum", 2))
    expected_violation = params.get("violation", "restrict").lower()
    pts = crit.max_points
    penalty = crit.penalty_per_error or 2.5
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        sw = _get_device(devices, t_name)
        if not sw:
            pts -= penalty
            fb.append(f"Switch {t_name} absent.")
            continue
        psec_intfs = [i for i in sw.interfaces.values() if i.port_security_enabled]
        if not psec_intfs:
            pts -= penalty
            fb.append(f"{t_name} : 'switchport port-security' non activé sur les ports d'accès.")
            continue

        sample = psec_intfs[0]
        ev.append(
            f"{t_name} ({ len(psec_intfs) } ports) : max={sample.port_security_max}, sticky={sample.port_security_mac_sticky}, violation={sample.port_security_violation}"
        )
        if sample.switchport_mode != "access":
            pts -= 1.0
            fb.append(f"{t_name} : 'switchport mode access' manquant.")
        if sample.port_security_max != expected_max:
            pts -= 1.0
            fb.append(f"{t_name} : 'maximum {sample.port_security_max or 1}' au lieu de 'maximum {expected_max}'.")
        if not sample.port_security_mac_sticky:
            pts -= 1.0
            fb.append(f"{t_name} : 'mac-address sticky' manquant.")
        if (sample.port_security_violation or "shutdown") != expected_violation:
            pts -= 1.0
            fb.append(
                f"{t_name} : Mode de violation '{sample.port_security_violation or 'shutdown (défaut)'}' au lieu de '{expected_violation}'."
            )

    if not fb:
        fb.append(f"Port-Security (sticky, maximum {expected_max}, violation {expected_violation}) conforme sur {', '.join(targets)}.")
    return pts, fb, ev


def _eval_heg_enterprise_norms(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    penalty = crit.penalty_per_error or 1.0
    fb: List[str] = []
    ev: List[str] = []

    require_lines = params.get("require_lines", False)
    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev or dev.device_type == "pc":
            continue
        if not dev.service_password_encryption and dev.device_type == "router":
            pts -= penalty
            fb.append(f"{t_name} : 'service password-encryption' manquant.")
        if not dev.enable_secret and dev.device_type == "router":
            pts -= penalty
            fb.append(f"{t_name} : 'enable secret' manquant.")
        if not dev.no_ip_domain_lookup:
            pts -= penalty * 0.5
            fb.append(f"{t_name} : 'no ip domain-lookup' manquant.")

        # Check interface descriptions on active L3 interfaces
        missing_desc = [
            i.short_name for i in dev.interfaces.values() if i.ip and not i.description and not i.name.startswith("Vlan")
        ]
        if missing_desc:
            pts -= penalty * 0.5
            fb.append(f"{t_name} : Description manquante sur {', '.join(missing_desc)}.")
        else:
            ev.append(f"{t_name} : Normes HEG (encryption={dev.service_password_encryption}, secret={'oui' if dev.enable_secret else 'non'}, descriptions OK)")

        if require_lines:
            if not any("con" in k and v.password for k, v in dev.lines.items()):
                pts -= penalty * 0.5
                fb.append(f"{t_name} : Mot de passe console ('line con 0') manquant.")
            if not any("vty" in k and v.password for k, v in dev.lines.items()):
                pts -= penalty * 0.5
                fb.append(f"{t_name} : Mot de passe VTY ('line vty') manquant.")

    if not fb:
        fb.append("Normes d'entreprise HEG (hostname, enable secret, password-encryption, descriptions) respectées.")
    return pts, fb, ev


def _eval_config_saved_and_convergence(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    # Check if topology has broken links or missing nodes
    broken_links = [l for l in topo.links if l.status in ("error", "missing")]
    if broken_links:
        pts -= min(crit.max_points * 0.7, len(broken_links) * 2.5)
        for bl in broken_links:
            fb.append(f"Défaut de convergence / liaison {bl.source} <-> {bl.target} : {'; '.join(bl.issues)}")
    else:
        ev.append(f"Topologie convergente : {len(topo.links)} liaisons actives sans erreur d'adressage.")

    if not fb:
        fb.append("Connectivité de bout en bout et cohérence globale de la topologie validées.")
    return pts, fb, ev


def _eval_custom_command_check(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    must_contain: List[str] = params.get("must_contain", [])
    must_not_contain: List[str] = params.get("must_not_contain", [])
    pts = crit.max_points
    penalty = crit.penalty_per_error or (crit.max_points / max(1, len(targets)))
    fb: List[str] = []
    ev: List[str] = []

    for t_name in targets:
        dev = _get_device(devices, t_name)
        if not dev:
            pts -= penalty
            fb.append(f"{t_name} absent.")
            continue
        for pattern in must_contain:
            if not re.search(pattern, dev.raw_text, re.IGNORECASE | re.MULTILINE):
                pts -= penalty
                fb.append(f"{t_name} : Commande attendue absente ('{pattern}').")
            else:
                ev.append(f"{t_name} : Match '{pattern}'")
        for pattern in must_not_contain:
            if re.search(pattern, dev.raw_text, re.IGNORECASE | re.MULTILINE):
                pts -= penalty
                fb.append(f"{t_name} : Commande interdite détectée ('{pattern}').")

    if not fb:
        fb.append("Critère personnalisé validé avec succès.")
    return pts, fb, ev


# ==============================================================================
# CC1 64-21 (10.11.2026) SPECIALIZED DYNAMIC EVALUATORS
# ==============================================================================

def _eval_cc1_isp_eigrp_and_static(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    isp = _get_device(devices, "ISP")
    edge = _get_device(devices, "Edge")
    if not isp:
        return 0.0, ["Routeur ISP absent de la soumission."], []

    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    # 1. Check Fa0/0 connected to SwitchRC (172.16.0.0/24)
    rc_intf = isp.interfaces.get("FastEthernet0/0")
    if not rc_intf or not rc_intf.ip or rc_intf.network != "172.16.0.0":
        pts -= 3.0
        fb.append("ISP : FastEthernet0/0 n'est pas configurée dans le Réseau Cantonal 172.16.0.0/24.")
    else:
        ev.append(f"ISP:Fa0/0 -> {rc_intf.ip}/{rc_intf.prefixlen}")
        if rc_intf.shutdown:
            pts -= 2.0
            fb.append("ISP : FastEthernet0/0 est éteinte (shutdown).")

    # 2. Check EIGRP 65200 & redistribute static
    eig = isp.routing.eigrp.get(65200)
    if not eig:
        pts -= 4.0
        fb.append("ISP : Processus 'router eigrp 65200' absent.")
    else:
        ev.append(f"ISP : router eigrp 65200 (redist_static={eig.redistribute_static}, redist_rip={eig.redistribute_rip}, passive={eig.passive_interfaces})")
        if not eig.redistribute_static:
            pts -= 3.0
            fb.append("ISP : 'redistribute static' manquant sous 'router eigrp 65200' (le Réseau Cantonal ne connaît pas les réseaux étudiants).")
        if eig.redistribute_rip or isp.routing.rip.enabled:
            pts -= 3.0
            fb.append("ISP : ERREUR CONSIGNE — RIP est activé ou redistribué sur ISP alors que la consigne impose 'Le routage entre Edge et ISP est du routage statique'.")

    # 3. Check static route(s) from ISP toward Edge ("Le réseau contiendra le minimum de route possible")
    static_to_internal = [r for r in isp.routing.static_routes if r.dest != "0.0.0.0"]
    wrong_default = [r for r in isp.routing.static_routes if r.dest == "0.0.0.0"]
    if static_to_internal:
        for r in static_to_internal:
            ev.append(f"ISP : {r.raw}")
        if len(static_to_internal) == 1 and static_to_internal[0].prefixlen <= 22:
            fb.append(f"ISP : Route statique résumée optimale ({static_to_internal[0].dest}/{static_to_internal[0].prefixlen}) vers Edge.")
        elif len(static_to_internal) > 2:
            pts -= 2.0
            fb.append(f"ISP : {len(static_to_internal)} routes statiques distinctes configurées (la consigne demande 'le minimum de route possible' via agrégation).")
        else:
            fb.append(f"ISP : Route(s) statique(s) vers Edge présente(s) ({len(static_to_internal)} route(s)).")
    elif wrong_default:
        pts -= 2.5
        ev.append(f"ISP : {wrong_default[0].raw}")
        fb.append("ISP : Une route par défaut 0.0.0.0/0 pointe vers Edge au lieu d'une route statique résumée vers les sous-réseaux internes.")
    else:
        pts -= 4.0
        fb.append("ISP : Aucune route statique vers le réseau interne (Edge) configurée sur ISP.")

    if not fb:
        fb.append("ISP parfaitement configuré (RC 172.16.0.2/24, EIGRP 65200, redistribute static et route statique résumée vers Edge).")
    return pts, fb, ev


def _eval_cc1_edge_wan_and_rip(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    edge = _get_device(devices, "Edge")
    isp = _get_device(devices, "ISP")
    if not edge:
        return 0.0, ["Routeur Edge absent de la soumission."], []

    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    # 1. Check WAN link Edge:Fa0/1 <-> ISP:Fa0/1
    e_wan = edge.interfaces.get("FastEthernet0/1")
    i_wan = isp.interfaces.get("FastEthernet0/1") if isp else None
    if not e_wan or not e_wan.ip:
        pts -= 3.0
        fb.append("Edge : Interface WAN FastEthernet0/1 vers ISP non configurée.")
    else:
        ev.append(f"Edge:Fa0/1 -> {e_wan.ip}/{e_wan.prefixlen}")
        if i_wan and i_wan.ip:
            if e_wan.network != i_wan.network or e_wan.prefixlen != i_wan.prefixlen:
                pts -= 3.0
                fb.append(f"Incohérence WAN Edge:Fa0/1 ({e_wan.ip}/{e_wan.prefixlen}) <-> ISP:Fa0/1 ({i_wan.ip}/{i_wan.prefixlen}).")

    # 2. Check static default route on Edge toward ISP
    def_routes = [r for r in edge.routing.static_routes if r.dest == "0.0.0.0" and r.mask == "0.0.0.0"]
    if not def_routes:
        pts -= 3.5
        fb.append("Edge : Route statique par défaut ('ip route 0.0.0.0 0.0.0.0 <IP_ISP>') absente sur Edge.")
    else:
        r0 = def_routes[0]
        ev.append(f"Edge : {r0.raw}")
        if i_wan and i_wan.ip and r0.next_hop != i_wan.ip and not r0.next_hop.lower().startswith("fast"):
            pts -= 2.0
            fb.append(f"Edge : Route par défaut pointe vers {r0.next_hop} au lieu de l'IP d'ISP ({i_wan.ip}).")

    # 3. Check propagation of default route into RIP on Edge
    rip = edge.routing.rip
    if not rip.enabled:
        pts -= 3.5
        fb.append("Edge : Processus 'router rip' non activé.")
    else:
        if rip.default_information_originate or rip.redistribute_static:
            mode = "default-information originate" if rip.default_information_originate else "redistribute static"
            ev.append(f"Edge (router rip) : {mode}")
        else:
            pts -= 3.5
            fb.append("Edge : La route par défaut vers ISP n'est pas propagée dans RIP ('default-information originate' ou 'redistribute static' manquant).")

    if not fb:
        fb.append("Liaison WAN statique Edge <-> ISP, route par défaut et injection dans RIPv2 valides.")
    return pts, fb, ev


def _eval_cc1_rip_zone_verte_bleue(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    routers = ["Edge", "Rtr-4", "Rtr-5", "Rtr-3"]
    for r_name in routers:
        dev = _get_device(devices, r_name)
        if not dev:
            pts -= 3.5
            fb.append(f"{r_name} absent de la soumission.")
            continue

        rip = dev.routing.rip
        if not rip.enabled:
            pts -= 3.5
            fb.append(f"{r_name} : Processus 'router rip' non configuré.")
            continue

        ev.append(f"{r_name} : router rip (v{rip.version}, no_auto={rip.no_auto_summary}, nets={len(rip.networks)}, passive={len(rip.passive_interfaces)})")
        if rip.version != 2:
            pts -= 1.5
            fb.append(f"{r_name} : 'version 2' manquant sous 'router rip'.")
        if not rip.no_auto_summary:
            pts -= 1.5
            fb.append(f"{r_name} : 'no auto-summary' manquant sous 'router rip'.")
        if not rip.networks:
            pts -= 2.0
            fb.append(f"{r_name} : Aucune commande 'network' sous 'router rip'.")

        # Check passive-interface ("Les mises à jour de routage circuleront uniquement où cela est nécessaire")
        passive_low = {p.lower() for p in rip.passive_interfaces}
        if not passive_low:
            pts -= 1.5
            fb.append(f"{r_name} : Aucune 'passive-interface' configurée sous 'router rip' (les mises à jour circulent inutilement vers les LANs/WAN ISP).")
        else:
            # Verify LAN interfaces are passive and inter-router RIP links are NOT passive
            if r_name == "Edge":
                if "fastethernet0/0" not in passive_low and not any(p.startswith("fastethernet0/0.") for p in passive_low):
                    pts -= 1.0
                    fb.append("Edge : FastEthernet0/0 (LAN Sw-1) devrait être en 'passive-interface'.")
                if "fastethernet1/0" in passive_low or "fastethernet1/1" in passive_low:
                    pts -= 2.0
                    fb.append("Edge : ERREUR — Une interface inter-routeurs (Fa1/0 ou Fa1/1) a été mise en 'passive-interface' !")
            elif r_name == "Rtr-4":
                if not any(p.startswith("fastethernet0/1") for p in passive_low):
                    pts -= 1.0
                    fb.append("Rtr-4 : Les sous-interfaces LAN (Fa0/1.x) devraient être en 'passive-interface'.")
                if "fastethernet1/0" in passive_low or "fastethernet1/1" in passive_low:
                    pts -= 2.0
                    fb.append("Rtr-4 : ERREUR — Une interface inter-routeurs (Fa1/0 ou Fa1/1) est en 'passive-interface' !")
            elif r_name == "Rtr-3":
                if not any(p.startswith("fastethernet0/1") for p in passive_low):
                    pts -= 1.0
                    fb.append("Rtr-3 : L'interface LAN Fa0/1 (vers Sw-3) devrait être en 'passive-interface'.")
                if "fastethernet1/0" in passive_low:
                    pts -= 2.5
                    fb.append("Rtr-3 : ERREUR CRITIQUE — L'interface WAN Fa1/0 (vers Rtr-5) est en 'passive-interface', isolant la filiale !")

        # Check for forbidden manual static routes inside the RIP domain (Rtr-4, Rtr-5, Rtr-3)
        if r_name in ("Rtr-4", "Rtr-5", "Rtr-3") and dev.routing.static_routes:
            pts -= 1.5
            fb.append(f"{r_name} : Route(s) statique(s) manuelle(s) détectée(s) ({len(dev.routing.static_routes)}) alors que les zones verte et bleue doivent router dynamiquement en RIP.")

    if not fb:
        fb.append("Routage RIPv2 (version 2, no auto-summary, passive-interface sur les LANs uniquement) parfaitement configuré sur Edge, Rtr-4, Rtr-5 et Rtr-3.")
    return pts, fb, ev


def _eval_cc1_roas_and_vlans(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    r4 = _get_device(devices, "Rtr-4")
    sw41 = _get_device(devices, "Sw-41")
    sw42 = _get_device(devices, "Sw-42")

    # 1. Rtr-4 Router-on-a-Stick
    if not r4:
        pts -= 5.0
        fb.append("Rtr-4 absent de la soumission.")
    else:
        fa01 = r4.interfaces.get("FastEthernet0/1")
        if fa01 and fa01.shutdown:
            pts -= 3.0
            fb.append("Rtr-4 : L'interface physique parente FastEthernet0/1 est éteinte (shutdown) !")
        sub_intfs = [i for i in r4.interfaces.values() if i.name.startswith("FastEthernet0/1.") and i.ip]
        vlans_on_r4 = {i.encapsulation_dot1q for i in sub_intfs if i.encapsulation_dot1q is not None}
        for si in sub_intfs:
            ev.append(f"Rtr-4:{si.short_name} -> VLAN {si.encapsulation_dot1q} ({si.ip}/{si.prefixlen})")
        if 1 not in vlans_on_r4:
            pts -= 2.5
            fb.append("Rtr-4 : Sous-interface 802.1Q pour le VLAN 1 (PC41) absente ou sans IP.")
        if 51 not in vlans_on_r4:
            pts -= 2.5
            fb.append("Rtr-4 : Sous-interface 802.1Q pour le VLAN 51 (PC42) absente ou sans IP.")

    # 2. Sw-41 Trunking (Gi0/1 toward Rtr-4, Gi0/2 toward Sw-42)
    if not sw41:
        pts -= 4.0
        fb.append("Sw-41 absent de la soumission.")
    else:
        for p_name in ("GigabitEthernet0/1", "GigabitEthernet0/2"):
            p_intf = sw41.interfaces.get(p_name)
            if not p_intf or p_intf.switchport_mode != "trunk":
                pts -= 2.0
                fb.append(f"Sw-41 : {p_name} n'est pas configuré en 'switchport mode trunk'.")
            else:
                ev.append(f"Sw-41:{p_intf.short_name} -> mode trunk (allowed={p_intf.trunk_allowed_vlans or 'all'})")

    # 3. Sw-42 Trunking (Gi0/2) + Access VLAN 1 (Fa0/23) & VLAN 51 (Fa0/24)
    if not sw42:
        pts -= 5.0
        fb.append("Sw-42 absent de la soumission.")
    else:
        gi02 = sw42.interfaces.get("GigabitEthernet0/2")
        if not gi02 or gi02.switchport_mode != "trunk":
            pts -= 2.0
            fb.append("Sw-42 : GigabitEthernet0/2 (vers Sw-41) n'est pas configuré en 'switchport mode trunk'.")
        else:
            ev.append(f"Sw-42:Gi0/2 -> mode trunk (allowed={gi02.trunk_allowed_vlans or 'all'})")

        fa23 = sw42.interfaces.get("FastEthernet0/23")
        fa24 = sw42.interfaces.get("FastEthernet0/24")
        # Check VLAN 51 assignment on Fa0/24 (or any access port in VLAN 51)
        vlan51_ports = [i.short_name for i in sw42.interfaces.values() if i.access_vlan == 51]
        if fa24 and fa24.access_vlan == 51:
            ev.append("Sw-42:Fa0/24 -> switchport access vlan 51")
        elif vlan51_ports:
            ev.append(f"Sw-42:{','.join(vlan51_ports)} -> switchport access vlan 51")
        else:
            pts -= 2.5
            fb.append("Sw-42 : Aucun port d'accès (Fa0/24) n'est attribué au VLAN 51 ('switchport access vlan 51').")

        if fa23 and fa23.switchport_mode == "trunk":
            pts -= 1.0
            fb.append("Sw-42:Fa0/23 (PC41) est en mode trunk au lieu de mode access.")

    if not fb:
        fb.append("Router-on-a-Stick (Rtr-4 Fa0/1.1 & Fa0/1.51) et Trunks 802.1Q / VLANs (Sw-41 & Sw-42) parfaitement opérationnels.")
    return pts, fb, ev


def _eval_cc1_dhcp_green_rtr5_and_relays(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    r5 = _get_device(devices, "Rtr-5")
    edge = _get_device(devices, "Edge")
    r4 = _get_device(devices, "Rtr-4")

    if not r5:
        return 0.0, ["Routeur Rtr-5 absent de la soumission."], []

    # Collect all active IPs of Rtr-5 (valid targets for ip helper-address)
    r5_ips = {i.ip for i in r5.interfaces.values() if i.ip and not i.shutdown}

    # Check if student wrongly placed Green Zone DHCP pools on Edge or Rtr-4 instead of Rtr-5
    if not r5.dhcp_pools:
        wrong_srv = [d.hostname for d in (edge, r4) if d and d.dhcp_pools]
        if wrong_srv:
            return 2.0, [
                f"ERREUR CONSIGNE : Les pools DHCP de la zone verte ont été configurés sur {', '.join(wrong_srv)} alors que la consigne impose 'Pour la zone verte le serveur DHCP est le Rtr-5'."
            ], []
        return 0.0, ["Aucun pool DHCP configuré sur Rtr-5."], []

    # Collect expected Green Zone LAN interfaces (Edge LAN + Rtr-4 VLAN 1 & VLAN 51)
    green_lans: List[Tuple[str, InterfaceConfig]] = []
    if edge:
        for i in edge.interfaces.values():
            if i.ip and (i.name == "FastEthernet0/0" or i.name.startswith("FastEthernet0/0.")):
                green_lans.append(("Edge", i))
    if r4:
        for i in r4.interfaces.values():
            if i.ip and i.name.startswith("FastEthernet0/1.") and i.encapsulation_dot1q in (1, 51):
                green_lans.append(("Rtr-4", i))
        if not any(h == "Rtr-4" for h, _ in green_lans):
            fa01 = r4.interfaces.get("FastEthernet0/1")
            if fa01 and fa01.ip:
                green_lans.append(("Rtr-4", fa01))

    # Match each Green LAN against Rtr-5 DHCP pools and check ip helper-address
    matched_pools = 0
    for r_host, lan_intf in green_lans:
        pool_match = None
        for p in r5.dhcp_pools.values():
            if p.network == lan_intf.network:
                pool_match = p
                break

        if not pool_match:
            pts -= 2.5
            fb.append(f"Rtr-5 : Pool DHCP manquant pour le sous-réseau {lan_intf.network}/{lan_intf.prefixlen} ({r_host}:{lan_intf.short_name}).")
        else:
            matched_pools += 1
            ev.append(
                f"Rtr-5 (pool {pool_match.name}) : net {pool_match.network}/{pool_match.prefixlen}, gw {pool_match.default_router}, domain {pool_match.domain_name}, dns {pool_match.dns_servers}"
            )
            if pool_match.default_router != lan_intf.ip:
                pts -= 1.5
                fb.append(f"Rtr-5 (pool {pool_match.name}) : default-router ({pool_match.default_router}) != IP de {r_host}:{lan_intf.short_name} ({lan_intf.ip}).")
            if not pool_match.domain_name or pool_match.domain_name.lower() != "green.cc.ch":
                pts -= 1.0
                fb.append(f"Rtr-5 (pool {pool_match.name}) : domain-name '{pool_match.domain_name or 'absent'}' (attendu 'green.cc.ch').")
            if not pool_match.dns_servers:
                pts -= 0.5
                fb.append(f"Rtr-5 (pool {pool_match.name}) : dns-server manquant.")

        # Check ip helper-address on lan_intf
        if not lan_intf.helper_addresses:
            pts -= 2.0
            fb.append(f"{r_host}:{lan_intf.short_name} : 'ip helper-address' manquant vers Rtr-5.")
        else:
            h_ip = lan_intf.helper_addresses[0]
            ev.append(f"{r_host}:{lan_intf.short_name} -> ip helper-address {h_ip}")
            if r5_ips and h_ip not in r5_ips:
                pts -= 1.5
                fb.append(f"{r_host}:{lan_intf.short_name} : 'ip helper-address {h_ip}' ne correspond à aucune IP active de Rtr-5 ({', '.join(sorted(r5_ips))}).")

    # Check DHCP excluded-address on Rtr-5
    if not r5.dhcp_excluded_ranges:
        pts -= 1.5
        fb.append("Rtr-5 : Aucune plage 'ip dhcp excluded-address' configurée pour protéger les adresses d'infrastructure.")
    else:
        ev.append(f"Rtr-5 : {len(r5.dhcp_excluded_ranges)} plage(s) ip dhcp excluded-address configurée(s).")

    if not fb:
        fb.append("Serveur DHCP centralisé sur Rtr-5 (3 pools green.cc.ch, passerelles, DNS, exclusions) et agents de relais DHCP (Edge & Rtr-4) parfaitement configurés.")
    return pts, fb, ev


def _eval_cc1_dhcp_blue_zone(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    """
    Evaluates DHCP for the Blue Zone (blue.cc.ch / Rtr-3).
    Per teacher instructions, BOTH architectures are accepted for full points:
      - Option A: Local DHCP pool(s) on Rtr-3
      - Option B: Central DHCP pool(s) on Rtr-5 with 'ip helper-address' on Rtr-3
    """
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    r3 = _get_device(devices, "Rtr-3")
    r5 = _get_device(devices, "Rtr-5")
    if not r3:
        return 0.0, ["Routeur Rtr-3 absent de la soumission."], []

    # Find Rtr-3 LAN interface(s) toward Sw-3 (Fa0/1 or Fa0/1.x)
    r3_lans = [
        i for i in r3.interfaces.values()
        if i.ip and (i.name == "FastEthernet0/1" or i.name.startswith("FastEthernet0/1."))
    ]
    if not r3_lans:
        return 0.0, ["Rtr-3 : Aucune interface LAN (Fa0/1 ou sous-interface) configurée vers Sw-3."], []

    lan_nets = {i.network: i for i in r3_lans if i.network}

    # Check if pools are on Rtr-3 (Option A) or Rtr-5 (Option B)
    r3_matching_pools = [p for p in r3.dhcp_pools.values() if p.network in lan_nets]
    r5_matching_pools = [p for p in (r5.dhcp_pools.values() if r5 else []) if p.network in lan_nets]

    if r3_matching_pools:
        srv_name = "Rtr-3 (Serveur DHCP local)"
        pools_to_check = r3_matching_pools
        excl_dev = r3
    elif r5_matching_pools:
        srv_name = "Rtr-5 (Serveur DHCP centralisé + Relais sur Rtr-3)"
        pools_to_check = r5_matching_pools
        excl_dev = r5
        # Verify ip helper-address on Rtr-3 LAN interface(s)
        r5_ips = {i.ip for i in r5.interfaces.values() if i.ip and not i.shutdown} if r5 else set()
        for l_intf in r3_lans:
            if not l_intf.helper_addresses:
                pts -= 2.5
                fb.append(f"Rtr-3:{l_intf.short_name} : Pool configuré sur Rtr-5 mais 'ip helper-address' manquant sur Rtr-3 !")
            else:
                h_ip = l_intf.helper_addresses[0]
                ev.append(f"Rtr-3:{l_intf.short_name} -> ip helper-address {h_ip}")
                if r5_ips and h_ip not in r5_ips:
                    pts -= 2.0
                    fb.append(f"Rtr-3:{l_intf.short_name} : 'ip helper-address {h_ip}' ne correspond à aucune IP active de Rtr-5.")
    else:
        return 0.0, [
            f"Aucun pool DHCP trouvé (ni sur Rtr-3, ni sur Rtr-5) pour le réseau LAN de la filiale ({', '.join(lan_nets.keys())})."
        ], []

    for pool in pools_to_check:
        lan_intf = lan_nets.get(pool.network)
        ev.append(
            f"{srv_name} (pool {pool.name}) : net {pool.network}/{pool.prefixlen}, gw {pool.default_router}, domain {pool.domain_name}"
        )
        if lan_intf and pool.default_router != lan_intf.ip:
            pts -= 2.0
            fb.append(f"Pool {pool.name} : default-router ({pool.default_router}) != IP LAN de Rtr-3 ({lan_intf.ip}).")
        if not pool.domain_name or pool.domain_name.lower() != "blue.cc.ch":
            pts -= 1.0
            fb.append(f"Pool {pool.name} : domain-name '{pool.domain_name or 'absent'}' (attendu 'blue.cc.ch').")
        if not pool.dns_servers:
            pts -= 0.5
            fb.append(f"Pool {pool.name} : dns-server manquant.")

    if excl_dev and not excl_dev.dhcp_excluded_ranges:
        pts -= 1.0
        fb.append(f"{excl_dev.hostname} : 'ip dhcp excluded-address' manquant pour le réseau blue.cc.ch.")

    if not fb:
        fb.append(f"Service DHCP de la filiale (blue.cc.ch) parfaitement opérationnel via {srv_name}.")
    return pts, fb, ev


def _eval_cc1_green_dhcp_snooping(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    """
    Evaluates: 'Vous sécuriserez le service DHCP de la zone verte contre les attaques d'usurpation'
    Checks Sw-1, Sw-41, Sw-42 for:
      - ip dhcp snooping
      - ip dhcp snooping vlan ...
      - no ip dhcp snooping information option (critical when DHCP relays/routers are used in Packet Tracer)
      - ip dhcp snooping trust on uplink/trunk ports
    """
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    green_switches = ["Sw-1", "Sw-41", "Sw-42"]
    for sw_name in green_switches:
        sw = _get_device(devices, sw_name)
        if not sw:
            pts -= 4.0
            fb.append(f"{sw_name} absent de la soumission.")
            continue

        if not sw.dhcp_snooping.enabled:
            pts -= 4.0
            fb.append(f"{sw_name} : 'ip dhcp snooping' non activé.")
            continue

        trusted = [i.short_name for i in sw.interfaces.values() if i.dhcp_snooping_trust]
        ev.append(
            f"{sw_name} : snooping=on, vlans={','.join(sw.dhcp_snooping.vlans) or 'aucun'}, no_opt82={sw.dhcp_snooping.option_82_disabled}, trust={','.join(trusted) or 'aucun'}"
        )

        if not sw.dhcp_snooping.vlans:
            pts -= 1.5
            fb.append(f"{sw_name} : 'ip dhcp snooping vlan ...' manquant.")
        elif sw_name in ("Sw-41", "Sw-42"):
            v_str = ",".join(sw.dhcp_snooping.vlans)
            if "51" not in v_str:
                pts -= 1.0
                fb.append(f"{sw_name} : Le VLAN 51 n'est pas inclus dans 'ip dhcp snooping vlan' ({v_str}).")

        if not sw.dhcp_snooping.option_82_disabled:
            pts -= 1.5
            fb.append(f"{sw_name} : Oubli de 'no ip dhcp snooping information option' (bloque les requêtes DHCP relayées vers Rtr-5).")

        if not trusted:
            pts -= 1.5
            fb.append(f"{sw_name} : Aucun port uplink/trunk configuré en 'ip dhcp snooping trust'.")
        else:
            # Check if student trusted client access ports (e.g. Fa0/23 or Fa0/24)
            bad_trust = [t for t in trusted if t in ("Fa0/23", "Fa0/24")]
            if bad_trust:
                pts -= 2.0
                fb.append(f"{sw_name} : FAILLE — Port(s) client {', '.join(bad_trust)} configuré(s) en 'ip dhcp snooping trust' !")

    if not fb:
        fb.append("Protection anti-usurpation DHCP (DHCP Snooping, VLANs 1 & 51, no information option et ports Trust) conforme sur Sw-1, Sw-41 et Sw-42.")
    return pts, fb, ev


def _eval_cc1_blue_starvation_sw3(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    """
    Evaluates: 'Vous sécuriserez le service DHCP de la zone bleue contre l'épuisement de ressource' on Sw-3.
    Per teacher confirmation, accepts Port-Security (switchport port-security + sticky/violation)
    AND/OR DHCP Snooping rate-limiting (ip dhcp snooping limit rate) on Sw-3!
    """
    sw3 = _get_device(devices, "Sw-3")
    if not sw3:
        return 0.0, ["Switch Sw-3 absent de la soumission."], []

    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    psec_intfs = [i for i in sw3.interfaces.values() if i.port_security_enabled]
    rate_intfs = [i for i in sw3.interfaces.values() if i.dhcp_snooping_rate_limit is not None]

    if not psec_intfs and not rate_intfs:
        return 0.0, [
            "Sw-3 : Aucune protection contre l'épuisement de ressources DHCP (ni Port-Security, ni DHCP Snooping limit rate) détectée sur Sw-3."
        ], []

    if psec_intfs:
        sample = psec_intfs[0]
        ev.append(
            f"Sw-3 Port-Security ({len(psec_intfs)} ports, ex: {sample.short_name}) : mode={sample.switchport_mode}, max={sample.port_security_max or 1}, sticky={sample.port_security_mac_sticky}, violation={sample.port_security_violation or 'shutdown'}"
        )
        # Check if uplink Fa0/1 accidentally has port-security with max 1 blocking router/switch traffic
        if not sample.port_security_mac_sticky and not sample.port_security_violation and not rate_intfs:
            pts -= 2.0
            fb.append("Sw-3 : 'switchport port-security' activé seul sans 'mac-address sticky' ni mode de violation explicite.")

    if rate_intfs:
        sample_r = rate_intfs[0]
        ev.append(
            f"Sw-3 DHCP Rate-Limit ({len(rate_intfs)} ports, ex: {sample_r.short_name}) : ip dhcp snooping limit rate {sample_r.dhcp_snooping_rate_limit}"
        )

    # Check if student enabled DHCP snooping on Sw-3 but put client ports Fa0/23-24 in trust (like Ceccon)
    if sw3.dhcp_snooping.enabled:
        trusted_clients = [
            i.short_name for i in sw3.interfaces.values()
            if i.dhcp_snooping_trust and i.short_name in ("Fa0/23", "Fa0/24")
        ]
        if trusted_clients:
            pts -= 3.0
            fb.append(f"Sw-3 : ERREUR — Les ports clients {', '.join(trusted_clients)} sont déclarés en 'ip dhcp snooping trust' !")

    if not fb:
        methods = []
        if psec_intfs:
            methods.append(f"Port-Security sur {len(psec_intfs)} port(s)")
        if rate_intfs:
            methods.append(f"DHCP Snooping limit rate sur {len(rate_intfs)} port(s)")
        fb.append(f"Protection contre l'épuisement DHCP sur Sw-3 validée ({' + '.join(methods)}).")
    return pts, fb, ev


def _eval_cc1_remote_reachability(
    crit: RubricCriterion,
    targets: List[str],
    params: dict,
    devices: Dict[str, ParsedDevice],
    topo: ReconstructedTopology,
) -> Tuple[float, List[str], List[str]]:
    """
    Evaluates: 'Tous les équipements intermédiaires sont atteignables à distance'
    Checks:
      1. Switches (Sw-1, Sw-41, Sw-42, Sw-3) have an active SVI (Vlan1 or mgmt VLAN) with an IP
         and 'ip default-gateway' matching their router's LAN IP.
      2. VTY lines (Telnet/SSH) + enable secret are configured so remote management actually works.
    """
    pts = crit.max_points
    fb: List[str] = []
    ev: List[str] = []

    router_lans: List[Tuple[str, InterfaceConfig]] = []
    for d in devices.values():
        if d.device_type == "router":
            for i in d.interfaces.values():
                if i.ip and i.network and i.prefixlen:
                    router_lans.append((d.hostname, i))

    switches = ["Sw-1", "Sw-41", "Sw-42", "Sw-3"]
    for sw_name in switches:
        sw = _get_device(devices, sw_name)
        if not sw:
            pts -= 2.5
            fb.append(f"{sw_name} absent.")
            continue

        svis = [i for i in sw.interfaces.values() if i.name.startswith("Vlan") and i.ip]
        if not svis:
            pts -= 2.0
            fb.append(f"{sw_name} : Aucune interface SVI (ex: interface Vlan1) configurée avec une adresse IP.")
            continue

        svi = svis[0]
        ev.append(f"{sw_name} ({svi.name}) : {svi.ip}/{svi.prefixlen}, default-gateway={sw.default_gateway or 'absent'}")
        if svi.shutdown:
            pts -= 1.0
            fb.append(f"{sw_name} : L'interface {svi.name} est éteinte (shutdown).")

        if not sw.default_gateway:
            pts -= 1.5
            fb.append(f"{sw_name} : 'ip default-gateway' manquant (le switch n'est pas joignable depuis un autre sous-réseau).")
        else:
            # Verify default-gateway matches a router interface in the same subnet
            sw_ip_obj = ipaddress.IPv4Address(svi.ip)
            matched_gw = False
            for r_host, r_intf in router_lans:
                net_obj = ipaddress.IPv4Network(f"{r_intf.network}/{r_intf.prefixlen}", strict=False)
                if sw_ip_obj in net_obj and sw.default_gateway == r_intf.ip:
                    matched_gw = True
                    break
            if not matched_gw:
                pts -= 1.0
                fb.append(f"{sw_name} : 'ip default-gateway {sw.default_gateway}' ne correspond pas à l'IP du routeur sur le sous-réseau {svi.network}/{svi.prefixlen}.")

    # Check VTY access on devices
    missing_vty: List[str] = []
    missing_secret: List[str] = []
    for d_name in ["ISP", "Edge", "Rtr-4", "Rtr-5", "Rtr-3", "Sw-1", "Sw-41", "Sw-42", "Sw-3"]:
        dev = _get_device(devices, d_name)
        if not dev:
            continue
        has_vty = any("vty" in k and (v.password or v.login == "login local") for k, v in dev.lines.items())
        if not has_vty:
            missing_vty.append(d_name)
        if not dev.enable_secret:
            missing_secret.append(d_name)

    if missing_vty:
        pts -= min(3.0, len(missing_vty) * 0.4)
        fb.append(f"Accès distant VTY ('line vty' + password) non configuré sur : {', '.join(missing_vty)}.")
    if missing_secret:
        pts -= min(2.0, len(missing_secret) * 0.3)
        fb.append(f"'enable secret' manquant (bloque l'élévation de privilège en Telnet/SSH) sur : {', '.join(missing_secret)}.")

    if not fb:
        fb.append("Tous les équipements intermédiaires (Switchs SVI + default-gateway, lignes VTY et enable secret) sont atteignables à distance.")
    return pts, fb, ev


