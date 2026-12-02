import React, { useState, useEffect } from 'react';
import { ReconstructedTopology, TopologyNode, TopologyLink } from '../types';
import {
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Code2,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Copy,
  Check,
  Network,
  ShieldAlert,
} from 'lucide-react';

interface TopologyCanvasProps {
  topology: ReconstructedTopology;
  onSelectDeviceRaw?: (hostname: string) => void;
}

export const TopologyCanvas: React.FC<TopologyCanvasProps> = ({ topology, onSelectDeviceRaw }) => {
  const [nodes, setNodes] = useState<TopologyNode[]>(topology.nodes);
  const [zoom, setZoom] = useState<number>(1.0);
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<TopologyNode | null>(null);
  const [selectedLink, setSelectedLink] = useState<TopologyLink | null>(null);
  const [showTikz, setShowTikz] = useState<boolean>(false);
  const [copiedTikz, setCopiedTikz] = useState<boolean>(false);

  useEffect(() => {
    setNodes(topology.nodes);
    setSelectedNode(null);
    setSelectedLink(null);
  }, [topology]);

  const handleMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!draggingId) return;
    const svg = e.currentTarget;
    const rect = svg.getBoundingClientRect();
    const x = (e.clientX - rect.left) / zoom;
    const y = (e.clientY - rect.top) / zoom;
    setNodes((prev) =>
      prev.map((n) => (n.id === draggingId ? { ...n, x: Math.max(50, Math.min(1080, x)), y: Math.max(50, Math.min(550, y)) } : n))
    );
  };

  const handleCopyTikz = () => {
    navigator.clipboard.writeText(topology.tikz_code);
    setCopiedTikz(true);
    setTimeout(() => setCopiedTikz(false), 2000);
  };

  const getNodeCoords = (id: string) => {
    const n = nodes.find((node) => node.id.toUpperCase() === id.toUpperCase());
    return { x: n?.x ?? 400, y: n?.y ?? 250 };
  };

  const getLinkStroke = (link: TopologyLink) => {
    if (link.status === 'error') return '#C0392B';
    if (link.status === 'missing') return '#E74C3C';
    if (link.status === 'warning') return '#E67E22';
    if (link.link_type === 'wan') return '#396C85';
    return '#314B58';
  };

  const getNodeBadgeColor = (status: TopologyNode['status']) => {
    if (status === 'error' || status === 'missing') return '#C0392B';
    if (status === 'warning') return '#E67E22';
    return '#27AE60';
  };

  return (
    <div className="flex flex-col gap-4">
      {/* Top Toolbar & Legend */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white border border-slate-200 rounded-xl px-4 py-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-4 text-xs font-medium text-slate-700">
          <span className="font-semibold text-slate-900 flex items-center gap-1.5">
            <Network className="w-4 h-4 text-[#396C85]" />
            Légende Topologie HEG :
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-[#314B58] inline-block"></span> Lien Ethernet Conforme
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-0.5 bg-[#396C85] border-b border-dashed border-[#396C85] inline-block"></span> Transit / WAN (/30)
          </span>
          <span className="flex items-center gap-1.5 text-red-700">
            <span className="w-3 h-0.5 bg-[#C0392B] inline-block"></span> Erreur IP / Masque / Shutdown / MD5
          </span>
          <span className="flex items-center gap-1.5 text-red-500">
            <span className="w-3 h-0.5 border-b-2 border-dotted border-red-400 inline-block"></span> Lien ou Équipement Manquant
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.1).toFixed(1)))}
            className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700"
            title="Zoom arrière"
          >
            <ZoomOut className="w-4 h-4" />
          </button>
          <span className="text-xs font-mono text-slate-600 w-12 text-center">{Math.round(zoom * 100)}%</span>
          <button
            onClick={() => setZoom((z) => Math.min(1.5, +(z + 0.1).toFixed(1)))}
            className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700"
            title="Zoom avant"
          >
            <ZoomIn className="w-4 h-4" />
          </button>
          <button
            onClick={() => setNodes(topology.nodes)}
            className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700"
            title="Réinitialiser les positions"
          >
            <RotateCcw className="w-4 h-4" />
          </button>
          <button
            onClick={() => setShowTikz(!showTikz)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#314B58] text-white text-xs font-medium hover:bg-[#396C85] transition"
          >
            <Code2 className="w-3.5 h-3.5" />
            {showTikz ? 'Masquer Code TikZ' : 'Code LaTeX TikZ (cisco-topology.sty)'}
          </button>
        </div>
      </div>

      {/* TikZ Code Export Drawer */}
      {showTikz && (
        <div className="bg-slate-900 text-slate-100 rounded-xl p-4 border border-slate-700 shadow-inner">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-sky-300">
              Code LaTeX / TikZ compatible avec votre package officiel `cisco-topology.sty`
            </span>
            <button
              onClick={handleCopyTikz}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-white border border-slate-600"
            >
              {copiedTikz ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedTikz ? 'Copié !' : 'Copier le snippet TikZ'}
            </button>
          </div>
          <pre className="text-xs font-mono overflow-x-auto max-h-56 text-slate-200 leading-relaxed">
            {topology.tikz_code}
          </pre>
        </div>
      )}

      {/* Main Split View: SVG Canvas + Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        <div className="lg:col-span-3 bg-white border border-slate-200 rounded-xl shadow-xs overflow-auto relative">
          <svg
            width={1140 * zoom}
            height={580 * zoom}
            viewBox="0 0 1140 580"
            onMouseMove={handleMouseMove}
            onMouseUp={() => setDraggingId(null)}
            onMouseLeave={() => setDraggingId(null)}
            className="select-none bg-[radial-gradient(#e2e8f0_1px,transparent_1px)] [background-size:20px_20px]"
          >
            {/* Background Zone Bubbles */}
            <rect
              x="890"
              y="45"
              width="210"
              height="185"
              rx="14"
              fill="#E8F1F5"
              fillOpacity="0.55"
              stroke="#396C85"
              strokeDasharray="6 4"
              strokeWidth="1.5"
            />
            <text x="995" y="68" textAnchor="middle" fill="#314B58" fontSize="11" fontWeight="700">
              Réseau Cantonal (RC / A99)
            </text>

            {/* Links */}
            {topology.links.map((link) => {
              const p1 = getNodeCoords(link.source);
              const p2 = getNodeCoords(link.target);
              const midX = (p1.x + p2.x) / 2;
              const midY = (p1.y + p2.y) / 2;

              // Port badge positions (24% along the line from each endpoint)
              const srcPortX = p1.x + (p2.x - p1.x) * 0.24;
              const srcPortY = p1.y + (p2.y - p1.y) * 0.24;
              const tgtPortX = p1.x + (p2.x - p1.x) * 0.76;
              const tgtPortY = p1.y + (p2.y - p1.y) * 0.76;

              const strokeColor = getLinkStroke(link);
              const isSelected = selectedLink?.id === link.id;
              const dashArray =
                link.status === 'missing'
                  ? '4 6'
                  : link.status === 'error'
                  ? '8 5'
                  : link.link_type === 'wan'
                  ? '6 3'
                  : undefined;

              return (
                <g
                  key={link.id}
                  onClick={() => {
                    setSelectedLink(link);
                    setSelectedNode(null);
                  }}
                  className="cursor-pointer group"
                >
                  {/* Hover/click hit area */}
                  <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} stroke="transparent" strokeWidth="16" />

                  <line
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2.x}
                    y2={p2.y}
                    stroke={strokeColor}
                    strokeWidth={isSelected ? 4 : 2.5}
                    strokeDasharray={dashArray}
                  />

                  {/* Subnet Pill at Midpoint */}
                  {link.subnet && (
                    <g transform={`translate(${midX}, ${midY - 10})`}>
                      <rect
                        x="-54"
                        y="-10"
                        width="108"
                        height="19"
                        rx="4"
                        fill={link.status === 'error' ? '#FDEDEC' : '#FFFFFF'}
                        stroke={strokeColor}
                        strokeWidth="1"
                      />
                      <text
                        x="0"
                        y="3"
                        textAnchor="middle"
                        fontSize="9.5"
                        fontFamily="monospace"
                        fontWeight="700"
                        fill={link.status === 'error' ? '#C0392B' : '#314B58'}
                      >
                        {link.subnet}
                      </text>
                    </g>
                  )}

                  {/* Missing link badge */}
                  {link.status === 'missing' && (
                    <g transform={`translate(${midX}, ${midY})`}>
                      <rect x="-48" y="-10" width="96" height="20" rx="4" fill="#FDEDEC" stroke="#C0392B" />
                      <text x="0" y="4" textAnchor="middle" fontSize="9" fontWeight="700" fill="#C0392B">
                        LIEN MANQUANT
                      </text>
                    </g>
                  )}

                  {/* Source Port + IP Badge */}
                  {(link.source_port || link.source_ip) && (
                    <g transform={`translate(${srcPortX}, ${srcPortY})`}>
                      <rect
                        x="-34"
                        y="-9"
                        width="68"
                        height="18"
                        rx="3"
                        fill="#FFFFFF"
                        stroke="#396C85"
                        strokeWidth="1"
                      />
                      <text x="0" y="3" textAnchor="middle" fontSize="8.5" fontFamily="monospace" fontWeight="700" fill="#314B58">
                        {link.source_port || ''} {link.source_ip ? `.${link.source_ip.split('.').pop()}` : ''}
                      </text>
                    </g>
                  )}

                  {/* Target Port + IP Badge */}
                  {(link.target_port || link.target_ip) && (
                    <g transform={`translate(${tgtPortX}, ${tgtPortY})`}>
                      <rect
                        x="-34"
                        y="-9"
                        width="68"
                        height="18"
                        rx="3"
                        fill="#FFFFFF"
                        stroke="#396C85"
                        strokeWidth="1"
                      />
                      <text x="0" y="3" textAnchor="middle" fontSize="8.5" fontFamily="monospace" fontWeight="700" fill="#314B58">
                        {link.target_port || ''} {link.target_ip ? `.${link.target_ip.split('.').pop()}` : ''}
                      </text>
                    </g>
                  )}
                </g>
              );
            })}

            {/* Nodes (Official HEG / Cisco SVG Icons) */}
            {nodes.map((node) => {
              const nx = node.x ?? 400;
              const ny = node.y ?? 250;
              const isSelected = selectedNode?.id === node.id;
              const badgeColor = getNodeBadgeColor(node.status);
              const iconFile = `/icons/${node.device_type}.svg`;

              return (
                <g
                  key={node.id}
                  transform={`translate(${nx}, ${ny})`}
                  onMouseDown={(e) => {
                    e.stopPropagation();
                    setDraggingId(node.id);
                    setSelectedNode(node);
                    setSelectedLink(null);
                  }}
                  className="cursor-grab active:cursor-grabbing"
                  opacity={node.is_missing ? 0.55 : 1.0}
                >
                  {/* Selection / Status Halo */}
                  <circle
                    r={isSelected ? 34 : 29}
                    fill="#FFFFFF"
                    stroke={isSelected ? '#396C85' : badgeColor}
                    strokeWidth={isSelected ? 3 : 2}
                    strokeDasharray={node.is_missing ? '4 3' : undefined}
                  />

                  {/* Official HEG Cisco SVG Icon */}
                  <image href={iconFile} x="-22" y="-22" width="44" height="44" />

                  {/* Status Dot */}
                  <circle cx="21" cy="-21" r="6.5" fill={badgeColor} stroke="#FFFFFF" strokeWidth="1.5" />

                  {/* Hostname Label */}
                  <g transform="translate(0, 42)">
                    <rect
                      x="-48"
                      y="-11"
                      width="96"
                      height="20"
                      rx="4"
                      fill="#FFFFFF"
                      stroke="#CBD5E1"
                      strokeWidth="1"
                    />
                    <text x="0" y="3" textAnchor="middle" fontSize="11" fontWeight="700" fill="#314B58">
                      {node.label}
                    </text>
                  </g>

                  {/* Management IP & Protocol Sub-badges */}
                  {node.management_ip && (
                    <text
                      x="0"
                      y="62"
                      textAnchor="middle"
                      fontSize="9.5"
                      fontFamily="monospace"
                      fontWeight="600"
                      fill="#475569"
                    >
                      {node.management_ip}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </div>

        {/* Right-Hand Inspector Panel */}
        <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs flex flex-col justify-between">
          {selectedNode ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between border-b border-slate-100 pb-2.5">
                <div className="flex items-center gap-2.5">
                  <img src={`/icons/${selectedNode.device_type}.svg`} alt={selectedNode.device_type} className="w-8 h-8" />
                  <div>
                    <h4 className="font-bold text-slate-900 text-sm">{selectedNode.label}</h4>
                    <p className="text-xs text-slate-500">{selectedNode.zone || selectedNode.device_type.toUpperCase()}</p>
                  </div>
                </div>
                <span
                  className={`text-xs font-bold px-2 py-0.5 rounded-full ${
                    selectedNode.status === 'ok'
                      ? 'bg-emerald-100 text-emerald-800'
                      : selectedNode.status === 'warning'
                      ? 'bg-amber-100 text-amber-800'
                      : 'bg-red-100 text-red-800'
                  }`}
                >
                  {selectedNode.status.toUpperCase()}
                </span>
              </div>

              {selectedNode.protocols.length > 0 && (
                <div>
                  <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Protocoles Actifs</span>
                  <div className="flex flex-wrap gap-1.5 mt-1">
                    {selectedNode.protocols.map((p, i) => (
                      <span key={i} className="px-2 py-0.5 text-xs font-medium bg-sky-50 text-[#396C85] border border-sky-200 rounded">
                        {p}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {selectedNode.default_gateway && (
                <div className="text-xs bg-slate-50 p-2 rounded border border-slate-200">
                  <span className="font-semibold text-slate-600">Default Gateway : </span>
                  <span className="font-mono text-slate-900">{selectedNode.default_gateway}</span>
                </div>
              )}

              {selectedNode.issues.length > 0 && (
                <div className="bg-red-50 border border-red-200 rounded-lg p-2.5 space-y-1">
                  <div className="text-xs font-bold text-red-800 flex items-center gap-1">
                    <ShieldAlert className="w-3.5 h-3.5" /> Anomalies Détectées :
                  </div>
                  {selectedNode.issues.map((iss, idx) => (
                    <p key={idx} className="text-xs text-red-700 leading-snug">
                      • {iss}
                    </p>
                  ))}
                </div>
              )}

              <div>
                <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">
                  Interfaces Configurées ({selectedNode.interfaces_summary.length})
                </span>
                <div className="mt-1.5 space-y-1.5 max-h-60 overflow-y-auto pr-1">
                  {selectedNode.interfaces_summary.map((intf, idx) => (
                    <div
                      key={idx}
                      className={`p-2 rounded-lg border text-xs ${
                        intf.shutdown ? 'bg-red-50 border-red-200' : 'bg-slate-50 border-slate-200'
                      }`}
                    >
                      <div className="flex items-center justify-between font-mono font-bold text-slate-800">
                        <span>{intf.name}</span>
                        <span className={intf.shutdown ? 'text-red-600' : 'text-emerald-700'}>
                          {intf.shutdown ? 'SHUTDOWN' : 'UP'}
                        </span>
                      </div>
                      {intf.ip && (
                        <div className="font-mono text-slate-700 mt-0.5">
                          IP: {intf.ip}/{intf.prefixlen}
                        </div>
                      )}
                      {intf.description && <div className="text-slate-500 italic truncate">"{intf.description}"</div>}
                      <div className="flex flex-wrap gap-1 mt-1">
                        {intf.trust && (
                          <span className="px-1.5 py-0.2 bg-emerald-100 text-emerald-800 rounded text-[10px] font-semibold">
                            Snooping Trust
                          </span>
                        )}
                        {intf.rate_limit && (
                          <span className="px-1.5 py-0.2 bg-purple-100 text-purple-800 rounded text-[10px] font-semibold">
                            Rate: {intf.rate_limit} pps
                          </span>
                        )}
                        {intf.port_security && (
                          <span className="px-1.5 py-0.2 bg-amber-100 text-amber-800 rounded text-[10px] font-semibold">
                            Port-Security
                          </span>
                        )}
                        {intf.rip_md5 && (
                          <span className="px-1.5 py-0.2 bg-sky-100 text-sky-800 rounded text-[10px] font-semibold">
                            MD5: {intf.rip_md5}
                          </span>
                        )}
                        {intf.helper?.length > 0 && (
                          <span className="px-1.5 py-0.2 bg-indigo-100 text-indigo-800 rounded text-[10px] font-semibold">
                            Helper: {intf.helper[0]}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {onSelectDeviceRaw && !selectedNode.is_missing && !selectedNode.is_external && (
                <button
                  onClick={() => onSelectDeviceRaw(selectedNode.id)}
                  className="w-full py-2 px-3 rounded-lg bg-[#396C85] hover:bg-[#314B58] text-white text-xs font-semibold transition"
                >
                  Inspecter le fichier CLI complet de {selectedNode.label}
                </button>
              )}
            </div>
          ) : selectedLink ? (
            <div className="space-y-3">
              <div className="border-b border-slate-100 pb-2">
                <h4 className="font-bold text-slate-900 text-sm">
                  Liaison {selectedLink.source} ↔ {selectedLink.target}
                </h4>
                <p className="text-xs text-slate-500">
                  Découverte via : <span className="font-mono font-semibold">{selectedLink.discovery_method.toUpperCase()}</span>
                </p>
              </div>
              <div className="text-xs space-y-1.5 bg-slate-50 p-3 rounded-lg border border-slate-200">
                <div>
                  <span className="font-semibold">Extrémité A :</span> {selectedLink.source} ({selectedLink.source_port || 'N/A'}) —{' '}
                  <span className="font-mono">{selectedLink.source_ip || 'L2'}</span>
                </div>
                <div>
                  <span className="font-semibold">Extrémité B :</span> {selectedLink.target} ({selectedLink.target_port || 'N/A'}) —{' '}
                  <span className="font-mono">{selectedLink.target_ip || 'L2'}</span>
                </div>
                {selectedLink.subnet && (
                  <div>
                    <span className="font-semibold">Sous-réseau :</span>{' '}
                    <span className="font-mono font-bold text-[#396C85]">{selectedLink.subnet}</span>
                  </div>
                )}
              </div>
              {selectedLink.issues.length > 0 ? (
                <div className="bg-red-50 border border-red-200 rounded-lg p-2.5 space-y-1">
                  <div className="text-xs font-bold text-red-800">Erreurs sur cette liaison :</div>
                  {selectedLink.issues.map((iss, i) => (
                    <p key={i} className="text-xs text-red-700">
                      • {iss}
                    </p>
                  ))}
                </div>
              ) : (
                <div className="bg-emerald-50 border border-emerald-200 rounded-lg p-2.5 text-xs text-emerald-800 font-medium flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  Liaison parfaitement opérationnelle et symétrique.
                </div>
              )}
            </div>
          ) : (
            <div className="text-center py-12 px-3 text-slate-400 space-y-2">
              <Network className="w-10 h-10 mx-auto text-slate-300" />
              <p className="text-xs font-medium text-slate-600">Inspecteur Interactif</p>
              <p className="text-xs">
                Cliquez sur un routeur, un switch ou une liaison du schéma pour inspecter ses interfaces, ses adresses IP et les erreurs détectées. Vous pouvez aussi déplacer les icônes à la souris.
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Discovered Student Subnets & Dynamic HEG Offset Table */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
        <h3 className="text-sm font-bold text-slate-900 mb-1">
          Sous-Réseaux Choisis par l'Étudiant & Vérification Dynamique des Offsets HEG Genève
        </h3>
        <p className="text-xs text-slate-500 mb-3">
          Le moteur détecte automatiquement les sous-réseaux configurés par l'étudiant et calcule en temps réel les plages attendues selon la norme HEG (Routeurs N+1, Switchs N+4..N+7, Exclusions DHCP N+1..N+27).
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="bg-[#314B58] text-white">
                <th className="py-2 px-3 rounded-tl-lg">Sous-réseau</th>
                <th className="py-2 px-3">ID Salle HEG</th>
                <th className="py-2 px-3">Routeur & IP</th>
                <th className="py-2 px-3">Plage Routeurs HEG</th>
                <th className="py-2 px-3">Plage Switchs (Télécom)</th>
                <th className="py-2 px-3">Exclusions DHCP Attendues</th>
                <th className="py-2 px-3">Plage DHCP Stations</th>
                <th className="py-2 px-3 rounded-tr-lg">Diagnostic</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {topology.discovered_subnets.map((sub, i) => (
                <tr key={i} className="hover:bg-slate-50">
                  <td className="py-2 px-3 font-mono font-bold text-[#396C85]">{sub.subnet_cidr}</td>
                  <td className="py-2 px-3">
                    {sub.heg_table_id ? (
                      <span className="px-2 py-0.5 rounded bg-sky-100 text-sky-900 font-bold">
                        {sub.heg_table_id} ({sub.heg_room})
                      </span>
                    ) : (
                      <span className="text-slate-500 italic">Choix libre VLSM</span>
                    )}
                  </td>
                  <td className="py-2 px-3 font-mono">
                    {sub.router_device} ({sub.router_interface}) : <strong>{sub.router_ip}</strong>
                  </td>
                  <td className="py-2 px-3 font-mono text-slate-600">{sub.expected_router_range || '—'}</td>
                  <td className="py-2 px-3 font-mono text-slate-600">{sub.expected_switch_range || '—'}</td>
                  <td className="py-2 px-3 font-mono text-amber-800">{sub.expected_exclusion_range || '—'}</td>
                  <td className="py-2 px-3 font-mono text-emerald-800">{sub.expected_dhcp_range || '—'}</td>
                  <td className="py-2 px-3">
                    <div className="flex items-start gap-1.5">
                      {sub.status === 'ok' ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                      ) : sub.status === 'warning' ? (
                        <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />
                      ) : (
                        <XCircle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
                      )}
                      <div className="space-y-0.5">
                        {sub.notes.length > 0 ? (
                          sub.notes.map((n, idx) => <div key={idx}>{n}</div>)
                        ) : (
                          <span className="text-emerald-700 font-medium">Conforme aux normes HEG</span>
                        )}
                      </div>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

