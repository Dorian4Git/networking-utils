"""
Pydantic data models for parsed Cisco IOS configurations, CLI show outputs,
reconstructed topologies, exam rubrics, and Swiss Federal Barème grading results.
"""

from typing import Dict, List, Optional, Any, Literal
from pydantic import BaseModel, Field


class InterfaceConfig(BaseModel):
    name: str  # Canonical name e.g. "GigabitEthernet0/0"
    short_name: str  # Short label e.g. "Gi0/0"
    description: Optional[str] = None
    ip: Optional[str] = None
    mask: Optional[str] = None
    prefixlen: Optional[int] = None
    network: Optional[str] = None
    shutdown: bool = False  # True if 'shutdown' is active, False if 'no shutdown' or default active
    explicit_no_shutdown: bool = False
    clock_rate: Optional[int] = None
    helper_addresses: List[str] = Field(default_factory=list)
    rip_auth_mode: Optional[str] = None  # "md5" or "text"
    rip_auth_keychain: Optional[str] = None
    switchport_mode: Optional[str] = None  # "access", "trunk", "dynamic"
    access_vlan: Optional[int] = None
    trunk_native_vlan: Optional[int] = None
    trunk_allowed_vlans: Optional[str] = None
    dhcp_snooping_trust: bool = False
    dhcp_snooping_rate_limit: Optional[int] = None
    port_security_enabled: bool = False
    port_security_max: Optional[int] = None
    port_security_mac_sticky: bool = False
    port_security_violation: Optional[str] = None  # "protect", "restrict", "shutdown"
    encapsulation_dot1q: Optional[int] = None
    encapsulation_native: bool = False
    raw_lines: List[str] = Field(default_factory=list)


class DhcpPoolConfig(BaseModel):
    name: str
    network: Optional[str] = None
    mask: Optional[str] = None
    prefixlen: Optional[int] = None
    default_router: Optional[str] = None
    dns_servers: List[str] = Field(default_factory=list)
    domain_name: Optional[str] = None
    raw_lines: List[str] = Field(default_factory=list)


class KeyChainConfig(BaseModel):
    name: str
    keys: Dict[str, str] = Field(default_factory=dict)  # key_id -> key_string


class StaticRouteConfig(BaseModel):
    dest: str
    mask: str
    prefixlen: int
    next_hop: str
    ad: int = 1
    raw: str = ""


class RipConfig(BaseModel):
    enabled: bool = False
    version: Optional[int] = None
    no_auto_summary: bool = False
    auto_summary_explicit: bool = False
    networks: List[str] = Field(default_factory=list)
    passive_interfaces: List[str] = Field(default_factory=list)
    default_information_originate: bool = False
    redistribute_static: bool = False
    redistribute_eigrp: Optional[int] = None
    raw_lines: List[str] = Field(default_factory=list)


class EigrpInstanceConfig(BaseModel):
    as_number: int
    no_auto_summary: bool = False
    auto_summary_explicit: bool = False
    networks: List[Dict[str, Optional[str]]] = Field(default_factory=list)  # [{"network": ..., "wildcard": ...}]
    passive_interfaces: List[str] = Field(default_factory=list)
    redistribute_static: bool = False
    redistribute_rip: bool = False
    default_information_originate: bool = False
    raw_lines: List[str] = Field(default_factory=list)


class OspfInstanceConfig(BaseModel):
    process_id: int
    router_id: Optional[str] = None
    networks: List[Dict[str, str]] = Field(default_factory=list)  # [{"network": ..., "wildcard": ..., "area": ...}]
    passive_interfaces: List[str] = Field(default_factory=list)
    default_information_originate: bool = False
    redistribute_static: bool = False
    raw_lines: List[str] = Field(default_factory=list)


class RoutingConfig(BaseModel):
    static_routes: List[StaticRouteConfig] = Field(default_factory=list)
    rip: RipConfig = Field(default_factory=RipConfig)
    eigrp: Dict[int, EigrpInstanceConfig] = Field(default_factory=dict)
    ospf: Dict[int, OspfInstanceConfig] = Field(default_factory=dict)


class LineConfig(BaseModel):
    line_name: str  # e.g. "con 0", "aux 0", "vty 0 4"
    password: Optional[str] = None
    encrypted: bool = False
    login: Optional[str] = None  # "login" or "login local"
    transport_input: Optional[str] = None
    logging_sync: bool = False
    raw_lines: List[str] = Field(default_factory=list)


class DhcpSnoopingState(BaseModel):
    enabled: bool = False
    vlans: List[str] = Field(default_factory=list)
    option_82_disabled: bool = False  # True if 'no ip dhcp snooping information option'
    verify_mac: bool = False
    bindings: List[Dict[str, str]] = Field(default_factory=list)


class CdpNeighbor(BaseModel):
    device_id: str
    local_interface: str
    local_short: str
    port_id: str
    remote_short: str
    capability: str = ""
    platform: str = ""
    neighbor_ip: Optional[str] = None


class IpIntBriefEntry(BaseModel):
    interface: str
    short_name: str
    ip_address: str
    status: str  # "up", "down", "administratively down"
    protocol: str  # "up", "down"


class RouteEntry(BaseModel):
    code: str  # "C", "S", "S*", "R", "R*", "D", "D EX", "O"
    network: str
    prefixlen: int
    via: Optional[str] = None
    interface: Optional[str] = None
    ad: Optional[int] = None
    metric: Optional[int] = None
    raw: str = ""


class ParsedDevice(BaseModel):
    hostname: str
    device_type: Literal["router", "switch", "switch-l3", "pc", "server", "cloud"] = "router"
    source_files: List[str] = Field(default_factory=list)
    service_password_encryption: bool = False
    no_ip_domain_lookup: bool = False
    enable_secret: Optional[str] = None
    enable_secret_encrypted: bool = False
    enable_password: Optional[str] = None
    name_servers: List[str] = Field(default_factory=list)
    ntp_servers: List[str] = Field(default_factory=list)
    default_gateway: Optional[str] = None
    dhcp_excluded_ranges: List[Dict[str, str]] = Field(default_factory=list)
    dhcp_pools: Dict[str, DhcpPoolConfig] = Field(default_factory=dict)
    key_chains: Dict[str, KeyChainConfig] = Field(default_factory=dict)
    vlans: Dict[int, str] = Field(default_factory=dict)  # vlan_id -> name
    interfaces: Dict[str, InterfaceConfig] = Field(default_factory=dict)
    routing: RoutingConfig = Field(default_factory=RoutingConfig)
    lines: Dict[str, LineConfig] = Field(default_factory=dict)
    dhcp_snooping: DhcpSnoopingState = Field(default_factory=DhcpSnoopingState)
    cdp_neighbors: List[CdpNeighbor] = Field(default_factory=list)
    ip_int_brief: List[IpIntBriefEntry] = Field(default_factory=list)
    ip_routes: List[RouteEntry] = Field(default_factory=list)
    saved_config: bool = False
    raw_text: str = ""


# ==============================================================================
# TOPOLOGY GRAPH MODELS (FOR UI & TIKZ RENDERING)
# ==============================================================================

class TopologyNode(BaseModel):
    id: str
    label: str
    device_type: Literal["router", "switch", "switch-l3", "pc", "server", "cloud", "ap", "firewall", "client"]
    zone: Optional[str] = None
    is_missing: bool = False
    is_external: bool = False  # e.g., RC (Réseau Cantonal)
    status: Literal["ok", "warning", "error", "missing"] = "ok"
    x: Optional[float] = None
    y: Optional[float] = None
    management_ip: Optional[str] = None
    default_gateway: Optional[str] = None
    protocols: List[str] = Field(default_factory=list)
    issues: List[str] = Field(default_factory=list)
    interfaces_summary: List[Dict[str, Any]] = Field(default_factory=list)


class TopologyLink(BaseModel):
    id: str
    source: str
    target: str
    source_port: Optional[str] = None
    target_port: Optional[str] = None
    source_ip: Optional[str] = None
    target_ip: Optional[str] = None
    subnet: Optional[str] = None
    link_type: Literal["eth", "serial", "wan", "missing"] = "eth"
    status: Literal["ok", "warning", "error", "missing"] = "ok"
    discovery_method: Literal["cdp", "subnet", "expected_only", "description"] = "subnet"
    zone_label: Optional[str] = None
    issues: List[str] = Field(default_factory=list)


class DiscoveredSubnet(BaseModel):
    zone_id: str
    zone_name: str
    subnet_cidr: str
    network: str
    prefixlen: int
    netmask: str
    heg_table_id: Optional[str] = None  # e.g. "A01", "A99", "A00"
    heg_room: Optional[str] = None
    router_device: Optional[str] = None
    router_interface: Optional[str] = None
    router_ip: Optional[str] = None
    expected_router_range: Optional[str] = None
    expected_switch_range: Optional[str] = None
    expected_dhcp_range: Optional[str] = None
    expected_exclusion_range: Optional[str] = None
    status: Literal["ok", "warning", "error"] = "ok"
    notes: List[str] = Field(default_factory=list)


class ReconstructedTopology(BaseModel):
    nodes: List[TopologyNode] = Field(default_factory=list)
    links: List[TopologyLink] = Field(default_factory=list)
    discovered_subnets: List[DiscoveredSubnet] = Field(default_factory=list)
    tikz_code: str = ""


# ==============================================================================
# EXAM RUBRIC & GRADING MODELS
# ==============================================================================

class SwissBaremeConfig(BaseModel):
    scale_type: Literal["linear", "threshold"] = "linear"
    pass_threshold_pct: float = 50.0  # 50% -> 4.0 for standard linear (1 + 5 * p/max), or 60% -> 4.0
    rounding_step: Literal[0.1, 0.25, 0.5, 0.01] = 0.1
    min_grade: float = 1.0
    max_grade: float = 6.0


class RubricCriterion(BaseModel):
    id: str
    section: str
    title: str
    description: str
    max_points: float
    penalty_per_error: Optional[float] = None
    rule_type: str  # Identifier for the rule evaluator
    target_devices: List[str] = Field(default_factory=list)
    params: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ExpectedLinkSpec(BaseModel):
    source: str
    target: str
    source_port: Optional[str] = None
    target_port: Optional[str] = None
    zone_name: Optional[str] = None
    link_type: Literal["eth", "serial", "wan"] = "eth"
    expected_prefixlen: Optional[int] = None
    fixed_subnet: Optional[str] = None


class ExpectedDeviceSpec(BaseModel):
    hostname: str
    device_type: Literal["router", "switch", "switch-l3", "pc", "server", "cloud"] = "router"
    zone: Optional[str] = None
    is_external: bool = False
    x: float = 0.0
    y: float = 0.0


class ThemeComponentWeight(BaseModel):
    sheet: Literal["Rtr", "sw", "all"] = "Rtr"
    category: str
    weight: float = 1.0


class ThemeWeightRule(BaseModel):
    id: str
    title: str
    max_points: float = 1.25
    components: List[ThemeComponentWeight] = Field(default_factory=list)


class MatrixPonderationConfig(BaseModel):
    mode: Literal["themes_plus_base", "linear_total", "threshold_total"] = "themes_plus_base"
    base_point: float = 1.0
    rounding_step: float = 0.01  # 0.01 = exact Excel, or 0.1, 0.25, 0.5
    pass_threshold_pct: float = 50.0
    themes: List[ThemeWeightRule] = Field(default_factory=list)
    row_max_overrides: Dict[str, float] = Field(default_factory=dict)  # row_key -> custom Max points


class ExamProfile(BaseModel):
    id: str
    title: str
    module: str = "Module 63-13 / 64-21 — HEG Genève"
    description: str = ""
    room_constraint: Optional[str] = None  # None = any, or "FR31", "FR27", "FR21", "FR13"
    rc_mode: Literal["A99_isolated", "A00_fixed", "none"] = "A99_isolated"
    bareme: SwissBaremeConfig = Field(default_factory=SwissBaremeConfig)
    expected_devices: List[ExpectedDeviceSpec] = Field(default_factory=list)
    expected_links: List[ExpectedLinkSpec] = Field(default_factory=list)
    criteria: List[RubricCriterion] = Field(default_factory=list)
    # Standalone Reference-Driven Mode: full IOS running-configs (imported from .pkt/.txt OR auto-completed in studio)
    reference_configs: Dict[str, str] = Field(default_factory=dict)
    # Studio metadata (routing protocol, DHCP server, VLANs, L2 security toggles for auto-complete)
    studio_options: Dict[str, Any] = Field(default_factory=dict)
    # Live Ponderation (editable themes + per-line Max overrides)
    ponderation: Optional[MatrixPonderationConfig] = None


class CriterionEvaluation(BaseModel):
    criterion_id: str
    section: str
    title: str
    max_points: float
    awarded_points: float
    status: Literal["pass", "partial", "fail", "manual_override"]
    feedback: List[str] = Field(default_factory=list)
    evidence_lines: List[str] = Field(default_factory=list)
    teacher_comment: Optional[str] = None


class StudentGradingReport(BaseModel):
    student_id: str
    student_name: str
    exam_id: str
    exam_title: str
    total_points: float
    max_points: float
    percentage: float
    swiss_grade: float
    passed: bool
    detected_room_or_block: Optional[str] = None
    evaluations: List[CriterionEvaluation] = Field(default_factory=list)
    section_totals: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    devices: Dict[str, ParsedDevice] = Field(default_factory=dict)
    generated_expected_configs: Dict[str, str] = Field(default_factory=dict)
    device_line_comparisons: Dict[str, Any] = Field(default_factory=dict)
    matrix_grid: Dict[str, Any] = Field(default_factory=dict)
    topology: ReconstructedTopology = Field(default_factory=ReconstructedTopology)
    warnings: List[str] = Field(default_factory=list)

