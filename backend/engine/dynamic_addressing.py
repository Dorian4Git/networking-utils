"""
Dynamic Addressing & HEG Genève Subnet Resolver.
Handles both:
  1. Student-chosen subnets (VLSM / arbitrary private ranges / table IDs) by dynamically
     discovering the chosen network on each router LAN/WAN interface and computing the
     strict HEG category offsets (N+1 router, N+4..N+7 switches, N+1..N+27 DHCP exclusions, etc.)
  2. Fixed boundary networks such as Réseau Cantonal (RC / A99 / A00) and Room tables (FR31, FR27, FR21, FR13).
"""

import ipaddress
from typing import Dict, List, Optional, Tuple, Any
from core.heg_norms import HegNorms
from core.models import ParsedDevice, DiscoveredSubnet, InterfaceConfig


def lookup_heg_subnet_by_network(network_str: str, prefixlen: int) -> Optional[Dict[str, Any]]:
    """
    Checks if a given network/prefix matches any official HEG room subnet
    (A01..H18, A00, A99) in heg_network_norms.json.
    """
    data = HegNorms.load_data()
    rooms = data.get("rooms", {})
    target_cidr = f"/{prefixlen}"

    for r_code, r_info in rooms.items():
        fixed = r_info.get("fixed_network_A00", {})
        if fixed.get("network") == network_str and fixed.get("cidr") == target_cidr:
            return {"id": "A00", "room": r_code, "table": "Backbone Fixe A00", "info": fixed, "room_info": r_info}

        isolated = r_info.get("isolated_network_A99", {})
        if isolated.get("network") == network_str and isolated.get("cidr") == target_cidr:
            return {"id": "A99", "room": r_code, "table": "Réseau Isolé A99 (RC)", "info": isolated, "room_info": r_info}

        for t_name, subnets in r_info.get("tables", {}).items():
            for sub in subnets:
                if sub.get("network") == network_str and sub.get("prefix") == target_cidr:
                    return {"id": sub.get("id"), "room": r_code, "table": t_name, "info": sub, "room_info": r_info}

    return None


def get_expected_exclusion_end_offset(prefixlen: int) -> Optional[int]:
    """
    Returns the offset before 'utilisateurs' starts according to HEG norms.
    For /26: utilisateurs starts at N+28 -> exclude N+1 to N+27 (offset 27).
    For /25: utilisateurs starts at N+42 -> exclude N+1 to N+41 (offset 41).
    For /27: utilisateurs starts at N+16 -> exclude N+1 to N+15 (offset 15).
    For /24: utilisateurs starts at N+78 -> exclude N+1 to N+77 (offset 77).
    """
    try:
        alloc = HegNorms.allocate_ips(f"10.0.0.0/{prefixlen}")
        users_cat = alloc["categories"].get("utilisateurs", {})
        if users_cat.get("count", 0) > 0:
            data = HegNorms.load_data()
            start_off = data["allocation_plan_by_mask"][f"/{prefixlen}"]["categories"]["utilisateurs"]["offset_start"]
            return start_off - 1
    except Exception:
        pass
    return None


def analyze_student_subnets(devices: Dict[str, ParsedDevice]) -> Tuple[List[DiscoveredSubnet], List[str]]:
    """
    Discovers all subnets configured across student devices, validates overlaps,
    resolves HEG room IDs (if applicable), and computes expected HEG IP ranges
    for routers, switches, DHCP pools, and exclusions.
    """
    discovered_map: Dict[str, DiscoveredSubnet] = {}
    global_warnings: List[str] = []

    # 1. Collect all L3 interfaces from routers (and L3 switches)
    for dev_name, dev in devices.items():
        if dev.device_type not in ("router", "switch-l3"):
            continue
        for intf_name, intf in dev.interfaces.items():
            if not intf.ip or not intf.mask or not intf.network or not intf.prefixlen:
                continue
            cidr = f"{intf.network}/{intf.prefixlen}"
            heg_match = lookup_heg_subnet_by_network(intf.network, intf.prefixlen)

            # Compute dynamic HEG allocations for this student's chosen subnet
            expected_router_range = None
            expected_switch_range = None
            expected_dhcp_range = None
            expected_excl_range = None
            notes: List[str] = []
            status = "ok"

            try:
                alloc = HegNorms.allocate_ips(cidr)
                cats = alloc["categories"]
                expected_router_range = cats.get("routeurs", {}).get("range_str")
                expected_switch_range = cats.get("equipements_telecom", {}).get("range_str")
                expected_dhcp_range = cats.get("utilisateurs", {}).get("range_str")

                excl_off = get_expected_exclusion_end_offset(intf.prefixlen)
                if excl_off:
                    net_obj = ipaddress.IPv4Network(cidr, strict=False)
                    expected_excl_range = f"{net_obj[1]} - {net_obj[excl_off]}"

                # Check if router IP is inside HEG router offset range (unless RC interface where .2 is connected to RC .1)
                rtr_ips = cats.get("routeurs", {}).get("ips", [])
                if rtr_ips and intf.ip not in rtr_ips:
                    status = "warning"
                    notes.append(
                        f"IP routeur {intf.ip} sur {dev_name}:{intf.short_name} hors plage routeurs HEG ({expected_router_range})"
                    )
            except ValueError as e:
                notes.append(str(e))

            zone_label = intf.description or f"Sous-réseau {cidr}"
            if heg_match:
                notes.append(f"Sous-réseau officiel HEG détecté : {heg_match['id']} ({heg_match['table']})")

            if cidr not in discovered_map:
                discovered_map[cidr] = DiscoveredSubnet(
                    zone_id=heg_match["id"] if heg_match else f"NET-{len(discovered_map)+1}",
                    zone_name=zone_label,
                    subnet_cidr=cidr,
                    network=intf.network,
                    prefixlen=intf.prefixlen,
                    netmask=intf.mask,
                    heg_table_id=heg_match["id"] if heg_match else None,
                    heg_room=heg_match["room"] if heg_match else None,
                    router_device=dev_name,
                    router_interface=intf.short_name,
                    router_ip=intf.ip,
                    expected_router_range=expected_router_range,
                    expected_switch_range=expected_switch_range,
                    expected_dhcp_range=expected_dhcp_range,
                    expected_exclusion_range=expected_excl_range,
                    status=status,
                    notes=notes,
                )
            else:
                # Another router interface on the same subnet (e.g., WAN /30 or shared LAN)
                existing = discovered_map[cidr]
                if existing.router_ip == intf.ip and existing.router_device != dev_name:
                    existing.status = "error"
                    collision_msg = f"Conflit d'adresse IP {intf.ip} entre {existing.router_device} et {dev_name} sur {cidr} !"
                    existing.notes.append(collision_msg)
                    global_warnings.append(collision_msg)

    # 2. Check for overlapping subnets (e.g., a /25 overlapping with a /26)
    cidrs = list(discovered_map.keys())
    for i in range(len(cidrs)):
        net_i = ipaddress.IPv4Network(cidrs[i], strict=False)
        for j in range(i + 1, len(cidrs)):
            net_j = ipaddress.IPv4Network(cidrs[j], strict=False)
            if net_i.overlaps(net_j):
                msg = f"Chevauchement de sous-réseaux (VLSM invalide) entre {cidrs[i]} et {cidrs[j]} !"
                global_warnings.append(msg)
                discovered_map[cidrs[i]].status = "error"
                discovered_map[cidrs[i]].notes.append(msg)
                discovered_map[cidrs[j]].status = "error"
                discovered_map[cidrs[j]].notes.append(msg)

    # 3. Validate Switches (VLAN 1 SVI) against dynamically discovered router LAN subnets
    for dev_name, dev in devices.items():
        if dev.device_type != "switch":
            continue
        vlan1 = dev.interfaces.get("Vlan1")
        if vlan1 and vlan1.ip:
            sw_ip = ipaddress.IPv4Address(vlan1.ip)
            matched_sub: Optional[DiscoveredSubnet] = None
            for cidr, dsub in discovered_map.items():
                net_obj = ipaddress.IPv4Network(cidr, strict=False)
                if sw_ip in net_obj:
                    matched_sub = dsub
                    break

            if matched_sub:
                try:
                    alloc = HegNorms.allocate_ips(matched_sub.subnet_cidr)
                    sw_allowed = alloc["categories"].get("equipements_telecom", {}).get("ips", [])
                    if sw_allowed and vlan1.ip not in sw_allowed:
                        matched_sub.status = "warning" if matched_sub.status == "ok" else matched_sub.status
                        matched_sub.notes.append(
                            f"Switch {dev_name} (VLAN 1: {vlan1.ip}) hors plage Télécom HEG ({matched_sub.expected_switch_range})"
                        )
                    else:
                        matched_sub.notes.append(
                            f"Switch {dev_name} ({vlan1.ip}) conforme à la plage Télécom HEG ({matched_sub.expected_switch_range})"
                        )
                    if dev.default_gateway and matched_sub.router_ip and dev.default_gateway != matched_sub.router_ip:
                        matched_sub.status = "error"
                        matched_sub.notes.append(
                            f"Switch {dev_name} a ip default-gateway {dev.default_gateway} au lieu de {matched_sub.router_ip} ({matched_sub.router_device})"
                        )
                except Exception:
                    pass

    return list(discovered_map.values()), global_warnings


def find_router_lan_subnet(dev: ParsedDevice, exclude_prefixlens: Tuple[int, ...] = (30, 29)) -> Optional[InterfaceConfig]:
    """Finds the primary LAN interface on a router (typically /24, /25, /26, /27, excluding /30 WANs)."""
    for intf in dev.interfaces.values():
        if intf.ip and intf.prefixlen and intf.prefixlen not in exclude_prefixlens:
            # Skip Loopback if physical LAN exists
            if not intf.name.startswith("Loopback"):
                return intf
    return None

