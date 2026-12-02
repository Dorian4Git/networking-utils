"""
Dynamic Cisco IOS 'show running-config' Generator.
Synthesizes expected running-configs for every device in an ExamProfile:
  - In 'Reference Mode' (no student submission), uses a clean canonical IP plan.
  - In 'Student-Adapted Mode', inspects the student's chosen subnets, masks, and VLANs
    across their devices and generates the exact expected 'show running-config' tailored
    to the student's own addressing scheme (applying HEG Genève offset rules N+1, N+4..N+7,
    exclusions N+1..N+27 or N+1..N+77, RIPv2, Static routing, RoaS VLANs, DHCP relay,
    DHCP snooping & Port-Security).
"""

import ipaddress
from typing import Dict, List, Optional, Tuple
from core.heg_norms import HegNorms
from core.models import ParsedDevice, ExamProfile, InterfaceConfig
from engine.dynamic_addressing import get_expected_exclusion_end_offset


def _get_dev(devices: Dict[str, ParsedDevice], name: str) -> Optional[ParsedDevice]:
    u = name.upper()
    for k, v in devices.items():
        if k.upper() == u or v.hostname.upper() == u:
            return v
    return None


def _get_intf_ip_mask(dev: Optional[ParsedDevice], intf_name: str, default_ip: str, default_mask: str) -> Tuple[str, str]:
    if dev:
        for k, v in dev.interfaces.items():
            if k.lower() == intf_name.lower() or v.short_name.lower() == intf_name.lower():
                if v.ip and v.mask:
                    return v.ip, v.mask
    return default_ip, default_mask


def _compute_heg_exclusion(ip_str: str, mask_str: str) -> Tuple[str, str, str]:
    """Returns (network_address, excl_start, excl_end) according to HEG offset rules."""
    try:
        net = ipaddress.IPv4Network(f"{ip_str}/{mask_str}", strict=False)
        off = get_expected_exclusion_end_offset(net.prefixlen)
        if off and off < net.num_addresses:
            return str(net.network_address), str(net[1]), str(net[off])
        return str(net.network_address), str(net[1]), str(net[min(2, net.num_addresses - 2)])
    except Exception:
        return ip_str, ip_str, ip_str


def _compute_heg_switch_ip(router_ip: str, mask_str: str, index: int = 0) -> str:
    """Returns the expected HEG telecom switch IP (e.g. N+4 or N+6) for a given router LAN."""
    try:
        net = ipaddress.IPv4Network(f"{router_ip}/{mask_str}", strict=False)
        alloc = HegNorms.allocate_ips(f"{net.network_address}/{net.prefixlen}")
        ips = alloc["categories"].get("equipements_telecom", {}).get("ips", [])
        if ips and index < len(ips):
            return ips[index]
        return str(net[min(4 + index, net.num_addresses - 2)])
    except Exception:
        return router_ip


def generate_expected_configs_for_submission(
    exam_profile: ExamProfile,
    student_devices: Optional[Dict[str, ParsedDevice]] = None,
) -> Dict[str, str]:
    """
    Generates expected Cisco IOS running-config for every device in the exam profile,
    dynamically adapted to the student's chosen subnets if student_devices is provided.
    """
    devs = student_devices or {}

    if exam_profile.reference_configs:
        return dict(exam_profile.reference_configs)

    if exam_profile.id == "2026_cc1_6421_1110" or any(
        d.hostname.upper() in ("ISP", "EDGE", "RTR-4", "RTR-5", "SW-41", "SW-42")
        for d in exam_profile.expected_devices
    ):
        return _generate_cc1_20261110_configs(devs)

    if exam_profile.studio_options and exam_profile.expected_devices:
        from engine.exam_builder import autocomplete_exam_profile
        completed = autocomplete_exam_profile(exam_profile)
        if completed.reference_configs:
            return dict(completed.reference_configs)

    # Generic fallback generator for any custom CC instance created in the Visual Builder
    return _generate_generic_profile_configs(exam_profile, devs)


def _generate_cc1_20261110_configs(devs: Dict[str, ParsedDevice]) -> Dict[str, str]:
    """
    Synthesizes the expected running-configs for the 9 devices of CC1 64-21 (2026-11-10):
      ISP, Edge, Rtr-3, Rtr-4, Rtr-5, Sw-1, Sw-3, Sw-41, Sw-42
    using the student's own chosen subnets (or canonical reference subnets if absent).
    """
    isp = _get_dev(devs, "ISP")
    edge = _get_dev(devs, "Edge")
    rtr3 = _get_dev(devs, "Rtr-3") or _get_dev(devs, "tr-3")
    rtr4 = _get_dev(devs, "Rtr-4")
    rtr5 = _get_dev(devs, "Rtr-5")
    sw1 = _get_dev(devs, "Sw-1")
    sw3 = _get_dev(devs, "Sw-3")
    sw41 = _get_dev(devs, "Sw-41")
    sw42 = _get_dev(devs, "Sw-42")

    # 1. Resolve student's chosen IPs/masks (with fallback to reference montage)
    isp_rc_ip, isp_rc_mask = _get_intf_ip_mask(isp, "FastEthernet0/0", "172.16.0.2", "255.255.255.0")
    isp_wan_ip, isp_wan_mask = _get_intf_ip_mask(isp, "FastEthernet0/1", "192.168.1.253", "255.255.255.252")
    edge_wan_ip, edge_wan_mask = _get_intf_ip_mask(edge, "FastEthernet0/1", "192.168.1.254", isp_wan_mask)

    edge_lan_ip, edge_lan_mask = _get_intf_ip_mask(edge, "FastEthernet0/0", "192.168.0.1", "255.255.255.192")
    edge_r5_ip, edge_r5_mask = _get_intf_ip_mask(edge, "FastEthernet1/0", "192.168.1.65", "255.255.255.192")
    edge_r4_ip, edge_r4_mask = _get_intf_ip_mask(edge, "FastEthernet1/1", "192.168.1.1", "255.255.255.192")

    r4_edge_ip, r4_edge_mask = _get_intf_ip_mask(rtr4, "FastEthernet1/1", "192.168.1.2", edge_r4_mask)
    r4_r5_ip, r4_r5_mask = _get_intf_ip_mask(rtr4, "FastEthernet1/0", "192.168.1.129", "255.255.255.192")
    r4_v1_ip, r4_v1_mask = _get_intf_ip_mask(rtr4, "FastEthernet0/1.1", "192.168.10.1", "255.255.255.0")
    r4_v51_ip, r4_v51_mask = _get_intf_ip_mask(rtr4, "FastEthernet0/1.51", "192.168.51.1", "255.255.255.0")

    r5_r3_ip, r5_r3_mask = _get_intf_ip_mask(rtr5, "FastEthernet0/0", "192.168.1.193", "255.255.255.192")
    r5_r4_ip, r5_r4_mask = _get_intf_ip_mask(rtr5, "FastEthernet1/0", "192.168.1.130", r4_r5_mask)
    r5_edge_ip, r5_edge_mask = _get_intf_ip_mask(rtr5, "FastEthernet1/1", "192.168.1.66", edge_r5_mask)
    r5_lo_ip, r5_lo_mask = _get_intf_ip_mask(rtr5, "Loopback0", "", "")

    # Helper target IP on Rtr-5 (Loopback0 if configured by student, else Rtr-5's closest physical interface)
    dhcp_srv_ip_for_edge = r5_lo_ip or r5_edge_ip
    dhcp_srv_ip_for_r4 = r5_lo_ip or r5_r4_ip

    r3_r5_ip, r3_r5_mask = _get_intf_ip_mask(rtr3, "FastEthernet1/0", "192.168.1.194", r5_r3_mask)
    r3_lan_ip, r3_lan_mask = _get_intf_ip_mask(rtr3, "FastEthernet0/1", "192.168.30.1", "255.255.255.192")

    # Compute expected networks & HEG exclusions for the 3 Green LANs + 1 Blue LAN
    net_sw1, excl_sw1_s, excl_sw1_e = _compute_heg_exclusion(edge_lan_ip, edge_lan_mask)
    net_v1, excl_v1_s, excl_v1_e = _compute_heg_exclusion(r4_v1_ip, r4_v1_mask)
    net_v51, excl_v51_s, excl_v51_e = _compute_heg_exclusion(r4_v51_ip, r4_v51_mask)
    net_blue, excl_blue_s, excl_blue_e = _compute_heg_exclusion(r3_lan_ip, r3_lan_mask)

    sw1_exp_ip = _compute_heg_switch_ip(edge_lan_ip, edge_lan_mask, 0)
    sw41_exp_ip = _compute_heg_switch_ip(r4_v1_ip, r4_v1_mask, 0)
    sw42_exp_ip = _compute_heg_switch_ip(r4_v1_ip, r4_v1_mask, 1)
    sw3_exp_ip = _compute_heg_switch_ip(r3_lan_ip, r3_lan_mask, 0)

    # Collect classful / major RIP networks for each router
    def rip_net_lines(ips: List[str]) -> str:
        seen = []
        for ip in ips:
            if not ip:
                continue
            parts = ip.split(".")
            if parts[0] == "10":
                n = "10.0.0.0"
            elif parts[0] == "172" and 16 <= int(parts[1]) <= 31:
                n = f"172.{parts[1]}.0.0"
            else:
                n = f"{parts[0]}.{parts[1]}.{parts[2]}.0"
            if n not in seen:
                seen.append(n)
        return "\n".join(f" network {n}" for n in seen)

    configs: Dict[str, str] = {}

    # --- ISP ---
    configs["ISP"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : ISP ===
hostname ISP
enable secret class
service password-encryption
no ip domain-lookup
!
interface FastEthernet0/0
 description Connexion vers SwitchRC (Reseau Cantonal 172.16.0.0/24)
 ip address {isp_rc_ip} {isp_rc_mask}
 no shutdown
!
interface FastEthernet0/1
 description Liaison WAN Statique vers Edge
 ip address {isp_wan_ip} {isp_wan_mask}
 no shutdown
!
router eigrp 65200
 network 172.16.0.0
 redistribute static
 no auto-summary
!
! Route statique resumee vers les reseaux internes (Maison mere + Filiale) via Edge
ip route 192.168.0.0 255.255.192.0 {edge_wan_ip}
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end"""

    # --- Edge ---
    configs["Edge"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Edge ===
hostname Edge
enable secret class
service password-encryption
no ip domain-lookup
!
interface FastEthernet0/0
 description LAN Sw-1 (PC1 - Zone Verte)
 ip address {edge_lan_ip} {edge_lan_mask}
 ip helper-address {dhcp_srv_ip_for_edge}
 no shutdown
!
interface FastEthernet0/1
 description Liaison WAN Statique vers ISP
 ip address {edge_wan_ip} {edge_wan_mask}
 no shutdown
!
interface FastEthernet1/0
 description Liaison RIP vers Rtr-5
 ip address {edge_r5_ip} {edge_r5_mask}
 no shutdown
!
interface FastEthernet1/1
 description Liaison RIP vers Rtr-4
 ip address {edge_r4_ip} {edge_r4_mask}
 no shutdown
!
router rip
 version 2
 passive-interface FastEthernet0/0
 passive-interface FastEthernet0/1
{rip_net_lines([edge_lan_ip, edge_r5_ip, edge_r4_ip])}
 default-information originate
 no auto-summary
!
ip route 0.0.0.0 0.0.0.0 {isp_wan_ip}
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end"""

    # --- Rtr-4 ---
    configs["Rtr-4"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Rtr-4 ===
hostname Rtr-4
enable secret class
service password-encryption
no ip domain-lookup
!
interface FastEthernet0/1
 description Trunk Router-on-a-Stick vers Sw-41
 no ip address
 no shutdown
!
interface FastEthernet0/1.1
 encapsulation dot1Q 1 native
 ip address {r4_v1_ip} {r4_v1_mask}
 ip helper-address {dhcp_srv_ip_for_r4}
!
interface FastEthernet0/1.51
 encapsulation dot1Q 51
 ip address {r4_v51_ip} {r4_v51_mask}
 ip helper-address {dhcp_srv_ip_for_r4}
!
interface FastEthernet1/0
 description Liaison RIP vers Rtr-5
 ip address {r4_r5_ip} {r4_r5_mask}
 no shutdown
!
interface FastEthernet1/1
 description Liaison RIP vers Edge
 ip address {r4_edge_ip} {r4_edge_mask}
 no shutdown
!
router rip
 version 2
 passive-interface FastEthernet0/1
 passive-interface FastEthernet0/1.1
 passive-interface FastEthernet0/1.51
{rip_net_lines([r4_v1_ip, r4_v51_ip, r4_r5_ip, r4_edge_ip])}
 no auto-summary
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end"""

    # --- Rtr-5 ---
    lo_block = ""
    if r5_lo_ip:
        lo_block = f"""interface Loopback0
 ip address {r5_lo_ip} {r5_lo_mask}
!
"""
    configs["Rtr-5"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Rtr-5 ===
hostname Rtr-5
enable secret class
service password-encryption
no ip domain-lookup
!
! Exclusions HEG obligatoires pour chaque sous-reseau DHCP de la zone verte
ip dhcp excluded-address {excl_sw1_s} {excl_sw1_e}
ip dhcp excluded-address {excl_v1_s} {excl_v1_e}
ip dhcp excluded-address {excl_v51_s} {excl_v51_e}
!
ip dhcp pool POOL-GREEN-SW1
 network {net_sw1} {edge_lan_mask}
 default-router {edge_lan_ip}
 dns-server 188.76.65.12
 domain-name green.cc.ch
!
ip dhcp pool POOL-GREEN-VLAN1
 network {net_v1} {r4_v1_mask}
 default-router {r4_v1_ip}
 dns-server 188.76.65.12
 domain-name green.cc.ch
!
ip dhcp pool POOL-GREEN-VLAN51
 network {net_v51} {r4_v51_mask}
 default-router {r4_v51_ip}
 dns-server 188.76.65.12
 domain-name green.cc.ch
!
{lo_block}interface FastEthernet0/0
 description Liaison RIP vers Rtr-3 (Filiale)
 ip address {r5_r3_ip} {r5_r3_mask}
 no shutdown
!
interface FastEthernet1/0
 description Liaison RIP vers Rtr-4
 ip address {r5_r4_ip} {r5_r4_mask}
 no shutdown
!
interface FastEthernet1/1
 description Liaison RIP vers Edge
 ip address {r5_edge_ip} {r5_edge_mask}
 no shutdown
!
router rip
 version 2
{rip_net_lines([r5_lo_ip, r5_r3_ip, r5_r4_ip, r5_edge_ip])}
 no auto-summary
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end"""

    # --- Rtr-3 ---
    configs["Rtr-3"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Rtr-3 ===
hostname Rtr-3
enable secret class
service password-encryption
no ip domain-lookup
!
! Option A: Serveur DHCP local sur Rtr-3 (ou Option B: ip helper-address vers Rtr-5)
ip dhcp excluded-address {excl_blue_s} {excl_blue_e}
ip dhcp pool POOL-BLUE-FILIALE
 network {net_blue} {r3_lan_mask}
 default-router {r3_lan_ip}
 dns-server 188.76.65.12
 domain-name blue.cc.ch
!
interface FastEthernet0/1
 description LAN Filiale (Sw-3 - blue.cc.ch)
 ip address {r3_lan_ip} {r3_lan_mask}
 no shutdown
!
interface FastEthernet1/0
 description Liaison RIP vers Rtr-5
 ip address {r3_r5_ip} {r3_r5_mask}
 no shutdown
!
router rip
 version 2
 passive-interface FastEthernet0/1
{rip_net_lines([r3_lan_ip, r3_r5_ip])}
 no auto-summary
!
line con 0
 password cisco
 login
line vty 0 4
 password cisco
 login
end"""

    # --- Sw-1 ---
    configs["Sw-1"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Sw-1 ===
hostname Sw-1
enable secret class
service password-encryption
no ip domain-lookup
!
ip dhcp snooping
ip dhcp snooping vlan 1
no ip dhcp snooping information option
!
interface FastEthernet0/1
 description Uplink vers Edge (Trusted)
 ip dhcp snooping trust
!
interface Vlan1
 ip address {sw1_exp_ip} {edge_lan_mask}
 no shutdown
!
ip default-gateway {edge_lan_ip}
!
line con 0
 password cisco
 login
line vty 0 15
 password cisco
 login
end"""

    # --- Sw-41 ---
    configs["Sw-41"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Sw-41 ===
hostname Sw-41
enable secret class
service password-encryption
no ip domain-lookup
!
ip dhcp snooping
ip dhcp snooping vlan 1,51
no ip dhcp snooping information option
!
interface GigabitEthernet0/1
 description Trunk Uplink vers Rtr-4 (Trusted)
 switchport mode trunk
 switchport trunk allowed vlan 1,51
 ip dhcp snooping trust
!
interface GigabitEthernet0/2
 description Trunk vers Sw-42
 switchport mode trunk
 switchport trunk allowed vlan 1,51
!
interface Vlan1
 ip address {sw41_exp_ip} {r4_v1_mask}
 no shutdown
!
ip default-gateway {r4_v1_ip}
!
line con 0
 password cisco
 login
line vty 0 15
 password cisco
 login
end"""

    # --- Sw-42 ---
    configs["Sw-42"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Sw-42 ===
hostname Sw-42
enable secret class
service password-encryption
no ip domain-lookup
!
ip dhcp snooping
ip dhcp snooping vlan 1,51
no ip dhcp snooping information option
!
interface FastEthernet0/23
 description Poste PC41 (VLAN 1)
 switchport mode access
 switchport access vlan 1
 switchport nonegotiate
!
interface FastEthernet0/24
 description Poste PC42 (VLAN 51)
 switchport mode access
 switchport access vlan 51
 switchport nonegotiate
!
interface GigabitEthernet0/2
 description Trunk Uplink vers Sw-41 (Trusted)
 switchport mode trunk
 switchport trunk allowed vlan 1,51
 ip dhcp snooping trust
!
interface Vlan1
 ip address {sw42_exp_ip} {r4_v1_mask}
 no shutdown
!
ip default-gateway {r4_v1_ip}
!
line con 0
 password cisco
 login
line vty 0 15
 password cisco
 login
end"""

    # --- Sw-3 ---
    configs["Sw-3"] = f"""! === CONFIGURATION ATTENDUE (ADAPTÉE À L'ADRESSAGE ÉTUDIANT) : Sw-3 ===
hostname Sw-3
enable secret class
service password-encryption
no ip domain-lookup
!
ip dhcp snooping
ip dhcp snooping vlan 1
no ip dhcp snooping information option
!
interface FastEthernet0/1
 description Uplink vers Rtr-3 (Trusted)
 ip dhcp snooping trust
!
interface range FastEthernet0/23 - 24
 description Postes PC31 & PC32 (Anti-Epuisement DHCP / Starvation)
 switchport mode access
 ip dhcp snooping limit rate 5
 switchport port-security
 switchport port-security maximum 2
 switchport port-security mac-address sticky
 switchport port-security violation restrict
!
interface Vlan1
 ip address {sw3_exp_ip} {r3_lan_mask}
 no shutdown
!
ip default-gateway {r3_lan_ip}
!
line con 0
 password cisco
 login
line vty 0 15
 password cisco
 login
end"""

    return configs


def _generate_generic_profile_configs(
    exam_profile: ExamProfile,
    devs: Dict[str, ParsedDevice],
) -> Dict[str, str]:
    configs: Dict[str, str] = {}
    for exp_dev in exam_profile.expected_devices:
        if exp_dev.is_external:
            continue
        st_dev = _get_dev(devs, exp_dev.hostname)
        if exp_dev.device_type == "router":
            intfs = []
            if st_dev:
                for i in st_dev.interfaces.values():
                    if i.ip and i.mask:
                        intfs.append({"name": i.name, "ip": i.ip, "mask": i.mask, "description": i.description or f"Lien {i.short_name}"})
            if not intfs:
                intfs = [{"name": "GigabitEthernet0/0", "ip": "10.10.10.1", "mask": "255.255.255.192", "description": "LAN"}]
            configs[exp_dev.hostname] = HegNorms.generate_cisco_router_config(
                hostname=exp_dev.hostname,
                interfaces=intfs,
            )
        elif exp_dev.device_type in ("switch", "switch-l3"):
            v1_ip = "10.10.10.4"
            v1_mask = "255.255.255.192"
            gw = "10.10.10.1"
            if st_dev:
                v1 = st_dev.interfaces.get("Vlan1")
                if v1 and v1.ip and v1.mask:
                    v1_ip, v1_mask = v1.ip, v1.mask
                if st_dev.default_gateway:
                    gw = st_dev.default_gateway
            configs[exp_dev.hostname] = HegNorms.generate_cisco_switch_config(
                hostname=exp_dev.hostname,
                vlan1_ip=v1_ip,
                vlan1_mask=v1_mask,
                default_gateway=gw,
            )
    return configs

