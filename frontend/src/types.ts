export interface TopologyNode {
  id: string;
  label: string;
  device_type: 'router' | 'switch' | 'switch-l3' | 'pc' | 'server' | 'cloud' | 'ap' | 'firewall' | 'client';
  zone?: string;
  is_missing: boolean;
  is_external: boolean;
  status: 'ok' | 'warning' | 'error' | 'missing';
  x?: number;
  y?: number;
  management_ip?: string;
  default_gateway?: string;
  protocols: string[];
  issues: string[];
  interfaces_summary: Array<{
    name: string;
    full_name: string;
    ip?: string;
    mask?: string;
    prefixlen?: number;
    shutdown: boolean;
    description?: string;
    trust: boolean;
    rate_limit?: number;
    port_security: boolean;
    helper: string[];
    rip_md5?: string;
  }>;
}

export interface TopologyLink {
  id: string;
  source: string;
  target: string;
  source_port?: string;
  target_port?: string;
  source_ip?: string;
  target_ip?: string;
  subnet?: string;
  link_type: 'eth' | 'serial' | 'wan' | 'missing';
  status: 'ok' | 'warning' | 'error' | 'missing';
  discovery_method: 'cdp' | 'subnet' | 'expected_only' | 'description';
  zone_label?: string;
  issues: string[];
}

export interface DiscoveredSubnet {
  zone_id: string;
  zone_name: string;
  subnet_cidr: string;
  network: string;
  prefixlen: number;
  netmask: string;
  heg_table_id?: string;
  heg_room?: string;
  router_device?: string;
  router_interface?: string;
  router_ip?: string;
  expected_router_range?: string;
  expected_switch_range?: string;
  expected_dhcp_range?: string;
  expected_exclusion_range?: string;
  status: 'ok' | 'warning' | 'error';
  notes: string[];
}

export interface ReconstructedTopology {
  nodes: TopologyNode[];
  links: TopologyLink[];
  discovered_subnets: DiscoveredSubnet[];
  tikz_code: string;
}

export interface SwissBaremeConfig {
  scale_type: 'linear' | 'threshold';
  pass_threshold_pct: number;
  rounding_step: 0.1 | 0.25 | 0.5 | 0.01;
  min_grade: number;
  max_grade: number;
}

export interface RubricCriterion {
  id: string;
  section: string;
  title: string;
  description: string;
  max_points: number;
  penalty_per_error?: number;
  rule_type: string;
  target_devices: string[];
  params: Record<string, any>;
  enabled: boolean;
}

export interface ExpectedDeviceSpec {
  hostname: string;
  device_type: 'router' | 'switch' | 'switch-l3' | 'pc' | 'server' | 'cloud' | 'ap' | 'firewall' | 'client';
  zone?: string;
  is_external?: boolean;
  x?: number;
  y?: number;
}

export interface ExpectedLinkSpec {
  source: string;
  target: string;
  source_port?: string;
  target_port?: string;
  zone_name?: string;
  link_type?: 'eth' | 'serial' | 'wan';
  expected_prefixlen?: number;
  fixed_subnet?: string;
}

export interface ThemeComponentWeight {
  sheet: 'Rtr' | 'sw' | 'all';
  category: string;
  weight: number;
}

export interface ThemeWeightRule {
  id: string;
  title: string;
  max_points: number;
  components: ThemeComponentWeight[];
}

export interface MatrixPonderationConfig {
  mode: 'themes_plus_base' | 'linear_total' | 'threshold_total';
  base_point: number;
  rounding_step: number;
  pass_threshold_pct: number;
  themes: ThemeWeightRule[];
  row_max_overrides: Record<string, number>;
}

export interface ExamProfile {
  id: string;
  title: string;
  module: string;
  description: string;
  room_constraint?: string;
  rc_mode: 'A99_isolated' | 'A00_fixed' | 'none';
  bareme: SwissBaremeConfig;
  expected_devices: ExpectedDeviceSpec[];
  expected_links: ExpectedLinkSpec[];
  criteria: RubricCriterion[];
  reference_configs?: Record<string, string>;
  studio_options?: Record<string, any>;
  ponderation?: MatrixPonderationConfig | null;
}

export interface ClassAnalyticsStudent {
  student_id: string;
  student_name: string;
  final_grade_6: number;
  swiss_grade: number;
  percentage: number;
  passed: boolean;
  rtr_obt: number;
  rtr_max: number;
  sw_obt: number;
  sw_max: number;
  devices_count: number;
  detected_room_or_block: string;
  theme_scores: Array<{ id?: string; title: string; details: string; awarded: number; max: number }>;
  category_scores: Record<string, { obt: number; max: number; pct: number }>;
}

export interface ClassErrorHotspot {
  sheet: string;
  device: string;
  category: string;
  expected_cli: string;
  total_count: number;
  fail_count: number;
  fail_pct: number;
  failed_students: string[];
}

export interface ClassAnalytics {
  exam_id: string | null;
  count: number;
  avg_grade: number;
  median_grade: number;
  min_grade: number;
  max_grade: number;
  passed_count: number;
  pass_rate_pct: number;
  avg_pct: number;
  categories: string[];
  students: ClassAnalyticsStudent[];
  top_hotspots: ClassErrorHotspot[];
}

export interface CriterionEvaluation {
  criterion_id: string;
  section: string;
  title: string;
  max_points: number;
  awarded_points: number;
  status: 'pass' | 'partial' | 'fail' | 'manual_override';
  feedback: string[];
  evidence_lines: string[];
  teacher_comment?: string;
}

export interface ConfigLineCheck {
  category: string;
  block_title: string;
  expected_command: string;
  student_command?: string | null;
  status: 'ok' | 'missing' | 'wrong' | 'forbidden' | 'info';
  explanation: string;
}

export interface AlignedCliLine {
  section_header?: string | null;
  expected_line: string;
  student_line?: string | null;
  status: 'ok' | 'missing' | 'wrong' | 'forbidden';
  note: string;
}

export interface DeviceLineComparison {
  hostname: string;
  device_type: string;
  is_present: boolean;
  ok_count: number;
  missing_count: number;
  wrong_count: number;
  forbidden_count: number;
  compliance_pct: number;
  summary_badges: Record<string, string>;
  lines: ConfigLineCheck[];
  aligned_cli: AlignedCliLine[];
}

export interface MatrixRow {
  row_type: 'device_header' | 'line' | 'separator';
  row_key?: string;
  device: string;
  expected_cli: string;
  student_cli: string;
  scores: Record<string, { max: number; obt: number }>;
  status: 'ok' | 'partial' | 'missing' | 'extra' | 'neutral';
  comment?: string;
}

export interface MatrixSheet {
  sheet_name: string;
  categories: string[];
  rows: MatrixRow[];
  totals: Record<string, { max: number; obt: number; pct: number }>;
}

export interface StudentMatrixGrid {
  rtr_sheet: MatrixSheet;
  sw_sheet: MatrixSheet;
  theme_breakdown: Array<{
    title: string;
    details: string;
    awarded: number;
    max: number;
  }>;
  base_point: number;
  final_grade_6: number;
}

export interface StudentGradingReport {
  student_id: string;
  student_name: string;
  exam_id: string;
  exam_title: string;
  total_points: number;
  max_points: number;
  percentage: number;
  swiss_grade: number;
  passed: boolean;
  detected_room_or_block?: string;
  evaluations: CriterionEvaluation[];
  section_totals: Record<string, { awarded: number; max: number }>;
  devices: Record<string, any>;
  topology: ReconstructedTopology;
  warnings: string[];
  generated_expected_configs?: Record<string, string>;
  device_line_comparisons?: Record<string, DeviceLineComparison>;
  matrix_grid?: StudentMatrixGrid;
}

