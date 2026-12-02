import React, { useState, useEffect, useRef } from 'react';
import { ExamProfile, ExpectedDeviceSpec, ExpectedLinkSpec, RubricCriterion } from '../types';
import {
  X,
  Plus,
  Trash2,
  Cpu,
  Link2,
  ShieldCheck,
  Terminal,
  Copy,
  Check,
  Save,
  FilePlus2,
  Upload,
  Sparkles,
  FileCode2,
} from 'lucide-react';

interface CcInstanceBuilderModalProps {
  initialProfile: ExamProfile;
  onSaveProfile: (profile: ExamProfile, isNew: boolean) => Promise<void>;
  onClose: () => void;
}

const RULE_TYPE_OPTIONS = [
  { value: 'cc1_isp_eigrp_and_static', label: 'ISP : Raccordement RC + EIGRP 65200 + redistribute static + Route résumée' },
  { value: 'cc1_edge_wan_and_rip', label: 'Edge : Liaison WAN Statique + Route 0.0.0.0/0 + Injection dans RIP' },
  { value: 'cc1_rip_zone_verte_bleue', label: 'RIPv2 : version 2 + no auto-summary + passive-interface (Zones RIP)' },
  { value: 'cc1_roas_and_vlans', label: 'VLANs & Router-on-a-Stick (Sous-interfaces dot1Q + Trunks Switchs)' },
  { value: 'cc1_dhcp_green_rtr5_and_relays', label: 'DHCP Centralisé (Pools + Exclusions HEG + Agents Relais ip helper-address)' },
  { value: 'cc1_dhcp_blue_zone', label: 'DHCP Hybride Filiale (Accepte Pool local OU Pool distant + Relais)' },
  { value: 'cc1_green_dhcp_snooping', label: 'Sécurité L2 Anti-Usurpation : DHCP Snooping + VLANs + no option 82 + Trust' },
  { value: 'cc1_blue_starvation_sw3', label: 'Sécurité L2 Anti-Famine : Port-Security sticky/violation ET/OU Rate-Limit' },
  { value: 'cc1_remote_reachability', label: 'Accès Distant : SVI Switchs + ip default-gateway + Lignes VTY + enable secret' },
  { value: 'rc_interface_addressing', label: 'Générique : Raccordement Interface Réseau Cantonal (172.16.0.0/24)' },
  { value: 'eigrp_configuration', label: 'Générique : EIGRP AS 65200 & no auto-summary' },
  { value: 'ripv2_activation', label: 'Générique : Activation RIPv2 & no auto-summary' },
  { value: 'rip_md5_authentication', label: 'Générique : Authentification RIPv2 MD5 (key chain)' },
  { value: 'heg_dhcp_exclusions', label: 'Générique : Exclusions DHCP selon Normes HEG (N+1..N+27 / N+77)' },
  { value: 'custom_command_check', label: 'Personnalisé : Expressions Régulières CLI (Commandes obligatoires / interdites)' },
];

export const CcInstanceBuilderModal: React.FC<CcInstanceBuilderModalProps> = ({
  initialProfile,
  onSaveProfile,
  onClose,
}) => {
  const [isNewMode, setIsNewMode] = useState(false);
  const [draft, setDraft] = useState<ExamProfile>(() => JSON.parse(JSON.stringify(initialProfile)));
  const [activeStep, setActiveStep] = useState<'devices' | 'links' | 'protocols' | 'preview_configs'>('devices');
  const [generatedConfigs, setGeneratedConfigs] = useState<Record<string, string>>(
    () => ({ ...(initialProfile.reference_configs || {}) })
  );
  const [selectedPreviewDevice, setSelectedPreviewDevice] = useState<string>(
    () => Object.keys(initialProfile.reference_configs || {})[0] || ''
  );
  const [copied, setCopied] = useState(false);
  const [saving, setSaving] = useState(false);
  const [autocompleting, setAutocompleting] = useState(false);
  const [importingRef, setImportingRef] = useState(false);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const refFileInput = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (draft.reference_configs && Object.keys(draft.reference_configs).length > 0) {
      setGeneratedConfigs(draft.reference_configs);
      const keys = Object.keys(draft.reference_configs);
      if (keys.length > 0 && (!selectedPreviewDevice || !draft.reference_configs[selectedPreviewDevice])) {
        setSelectedPreviewDevice(keys[0]);
      }
    } else {
      refreshGeneratedConfigs(draft);
    }
  }, [activeStep]);

  const refreshGeneratedConfigs = async (prof: ExamProfile) => {
    try {
      const res = await fetch('/api/profiles/generate-configs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(prof),
      });
      if (res.ok) {
        const data: Record<string, string> = await res.json();
        setGeneratedConfigs(data);
        const keys = Object.keys(data);
        if (keys.length > 0 && (!selectedPreviewDevice || !data[selectedPreviewDevice])) {
          setSelectedPreviewDevice(keys[0]);
        }
      }
    } catch {
      // Ignore preview fetch errors
    }
  };

  const handleStartNewInstance = () => {
    setIsNewMode(true);
    const newId = `cc_custom_${Date.now().toString().slice(-5)}`;
    setDraft({
      ...JSON.parse(JSON.stringify(initialProfile)),
      id: newId,
      title: 'Nouvelle Instance de CC — Montage Personnalisé',
      description: 'Instance de contrôle continu configurée avec génération automatique des running-config attendus.',
    });
    setStatusBanner('Mode duplication actif : modifiez le montage ou importez une référence.');
  };

  const handleStartScratchInstance = () => {
    setIsNewMode(true);
    const newId = `cc_studio_${Date.now().toString().slice(-5)}`;
    const scratch: ExamProfile = {
      id: newId,
      title: 'Nouveau CC — Créé depuis Zéro',
      module: 'Module 64-21 — HEG Genève',
      description: 'Topologie autonome créée dans le Studio avec adressage HEG et configurations IOS auto-complétées.',
      rc_mode: 'A99_isolated',
      bareme: { scale_type: 'linear', pass_threshold_pct: 50, rounding_step: 0.01, min_grade: 1, max_grade: 6 },
      expected_devices: [
        { hostname: 'ISP', device_type: 'router', zone: 'WAN / Externe', is_external: true, x: 540, y: 80 },
        { hostname: 'Edge', device_type: 'router', zone: 'Maison mère', is_external: false, x: 360, y: 210 },
        { hostname: 'R1', device_type: 'router', zone: 'Filiale', is_external: false, x: 720, y: 210 },
        { hostname: 'Sw-1', device_type: 'switch', zone: 'Maison mère', is_external: false, x: 260, y: 390 },
        { hostname: 'Sw-2', device_type: 'switch', zone: 'Filiale', is_external: false, x: 780, y: 390 },
        { hostname: 'PC1', device_type: 'pc', zone: 'Maison mère', is_external: false, x: 200, y: 500 },
        { hostname: 'PC2', device_type: 'pc', zone: 'Filiale', is_external: false, x: 840, y: 500 },
      ],
      expected_links: [
        { source: 'Edge', target: 'ISP', link_type: 'wan', expected_prefixlen: 30 },
        { source: 'Edge', target: 'R1', link_type: 'wan', expected_prefixlen: 30 },
        { source: 'Edge', target: 'Sw-1', link_type: 'eth', expected_prefixlen: 26 },
        { source: 'R1', target: 'Sw-2', link_type: 'eth', expected_prefixlen: 26 },
        { source: 'Sw-1', target: 'PC1', link_type: 'eth' },
        { source: 'Sw-2', target: 'PC2', link_type: 'eth' },
      ],
      criteria: [],
      reference_configs: {},
      studio_options: {
        routing_protocol: 'ospf',
        ospf_process_id: 1,
        eigrp_as: 100,
        lan_prefix: 26,
        wan_prefix: 30,
        include_static_default: true,
        dhcp_mode: 'central',
        dhcp_server_device: 'R1',
        has_snooping: true,
        has_port_security: true,
        has_vlans: false,
        password: 'cisco',
        enable_secret: 'class',
      },
      ponderation: null,
    };
    setDraft(scratch);
    setGeneratedConfigs({});
    setActiveStep('devices');
    setStatusBanner('Topologie vierge initialisée ! Ajustez les équipements/liens puis cliquez sur Auto-Compléter ✨.');
  };

  const handleImportReferenceFiles = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    setImportingRef(true);
    setStatusBanner(null);
    try {
      const form = new FormData();
      const targetId = isNewMode ? draft.id : `cc_ref_${Date.now().toString().slice(-5)}`;
      const targetTitle = isNewMode ? draft.title : `CC Importé (${files[0].name.replace(/\.(pkt|zip|txt)$/i, '')})`;
      form.append('exam_id', targetId);
      form.append('title', targetTitle);
      form.append('module', draft.module || 'Module 64-21 — HEG Genève');
      form.append('description', `Importé depuis ${files[0].name}`);
      Array.from(files).forEach((f) => form.append('files', f));

      const res = await fetch('/api/profiles/import-reference', { method: 'POST', body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erreur import référence');

      setIsNewMode(true);
      setDraft(data);
      const cfgs = data.reference_configs || {};
      setGeneratedConfigs(cfgs);
      setSelectedPreviewDevice(Object.keys(cfgs)[0] || '');
      setActiveStep('preview_configs');
      setStatusBanner(
        `Corrigé de référence importé (${data.expected_devices?.length || 0} équipements, ${Object.keys(cfgs).length} configs IOS) ! Enregistrez pour activer ce CC.`
      );
    } catch (err: any) {
      alert(`Erreur import corrigé référence : ${err.message}`);
    } finally {
      setImportingRef(false);
      e.target.value = '';
    }
  };

  const handleAutocomplete = async () => {
    setAutocompleting(true);
    setStatusBanner(null);
    try {
      const res = await fetch('/api/profiles/autocomplete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(draft),
      });
      const data: ExamProfile = await res.json();
      if (!res.ok) throw new Error((data as any).detail || 'Erreur auto-complétion');
      setDraft(data);
      const cfgs = data.reference_configs || {};
      setGeneratedConfigs(cfgs);
      setSelectedPreviewDevice(Object.keys(cfgs)[0] || '');
      setActiveStep('preview_configs');
      setStatusBanner(
        `Topologie & configurations IOS générées automatiquement selon les normes HEG (${Object.keys(cfgs).length} fichiers).`
      );
    } catch (err: any) {
      alert(`Erreur Auto-Complétion : ${err.message}`);
    } finally {
      setAutocompleting(false);
    }
  };

  const setStudioOpt = (key: string, val: any) => {
    setDraft((prev) => ({
      ...prev,
      studio_options: { ...(prev.studio_options || {}), [key]: val },
    }));
  };

  const handleAddDevice = () => {
    const idx = draft.expected_devices.length + 1;
    const newDev: ExpectedDeviceSpec = {
      hostname: `Rtr-${idx}`,
      device_type: 'router',
      zone: 'Zone Principale',
      is_external: false,
      x: 200 + (idx % 4) * 180,
      y: 180 + Math.floor(idx / 4) * 160,
    };
    setDraft((prev) => ({
      ...prev,
      expected_devices: [...prev.expected_devices, newDev],
    }));
  };

  const handleUpdateDevice = (index: number, patch: Partial<ExpectedDeviceSpec>) => {
    setDraft((prev) => {
      const next = [...prev.expected_devices];
      next[index] = { ...next[index], ...patch };
      return { ...prev, expected_devices: next };
    });
  };

  const handleRemoveDevice = (index: number) => {
    setDraft((prev) => ({
      ...prev,
      expected_devices: prev.expected_devices.filter((_, i) => i !== index),
    }));
  };

  const handleAddLink = () => {
    const devs = draft.expected_devices;
    const src = devs[0]?.hostname || 'Edge';
    const dst = devs[1]?.hostname || 'ISP';
    const newLink: ExpectedLinkSpec = {
      source: src,
      target: dst,
      source_port: 'Fa0/0',
      target_port: 'Fa0/0',
      zone_name: 'Liaison Interne',
      link_type: 'eth',
      expected_prefixlen: 24,
    };
    setDraft((prev) => ({
      ...prev,
      expected_links: [...prev.expected_links, newLink],
    }));
  };

  const handleUpdateLink = (index: number, patch: Partial<ExpectedLinkSpec>) => {
    setDraft((prev) => {
      const next = [...prev.expected_links];
      next[index] = { ...next[index], ...patch };
      return { ...prev, expected_links: next };
    });
  };

  const handleRemoveLink = (index: number) => {
    setDraft((prev) => ({
      ...prev,
      expected_links: prev.expected_links.filter((_, i) => i !== index),
    }));
  };

  const handleAddCriterion = () => {
    const idx = draft.criteria.length + 1;
    const newCrit: RubricCriterion = {
      id: `crit_${Date.now().toString().slice(-4)}`,
      section: `${idx}. Nouveau Critère Protocole`,
      title: 'Vérification automatique du protocole',
      description: 'Vérifie dynamiquement la configuration attendue quel que soit le plan d’adressage choisi.',
      max_points: 10.0,
      penalty_per_error: 2.0,
      rule_type: 'cc1_rip_zone_verte_bleue',
      target_devices: draft.expected_devices.filter((d) => !d.is_external).map((d) => d.hostname),
      params: {},
      enabled: true,
    };
    setDraft((prev) => ({
      ...prev,
      criteria: [...prev.criteria, newCrit],
    }));
  };

  const handleUpdateCriterion = (index: number, patch: Partial<RubricCriterion>) => {
    setDraft((prev) => {
      const next = [...prev.criteria];
      next[index] = { ...next[index], ...patch };
      return { ...prev, criteria: next };
    });
  };

  const handleRemoveCriterion = (index: number) => {
    setDraft((prev) => ({
      ...prev,
      criteria: prev.criteria.filter((_, i) => i !== index),
    }));
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSaveProfile(draft, isNewMode);
      onClose();
    } finally {
      setSaving(false);
    }
  };

  const totalPoints = draft.criteria
    .filter((c) => c.enabled)
    .reduce((acc, c) => acc + Number(c.max_points || 0), 0);

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/70 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-6xl max-h-[92vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="bg-[#314B58] text-white px-6 py-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded bg-[#27AE60] text-white">
                Constructeur de CC & Générateur CLI
              </span>
              <h2 className="text-base font-bold">
                {isNewMode ? 'Création d’une Nouvelle Instance de CC' : `Configuration du Montage : ${draft.title}`}
              </h2>
            </div>
            <p className="text-xs text-slate-300 mt-0.5">
              Définissez les équipements, interconnexions et protocoles : le moteur génère automatiquement tous les{' '}
              <code>show running-config</code> attendus et corrige dynamiquement les sous-réseaux étudiants.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={refFileInput}
              type="file"
              multiple
              accept=".pkt,.pka,.zip,.txt,.cfg,.conf,.log"
              onChange={handleImportReferenceFiles}
              className="hidden"
            />
            <button
              onClick={() => refFileInput.current?.click()}
              disabled={importingRef}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition shadow-xs"
            >
              <Upload className="w-3.5 h-3.5" />
              {importingRef ? 'Analyse...' : 'Importer Référence (.pkt / .txt)'}
            </button>
            <button
              onClick={handleStartScratchInstance}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold transition"
            >
              <FileCode2 className="w-3.5 h-3.5" />
              Créer depuis Zéro
            </button>
            <button
              onClick={handleAutocomplete}
              disabled={autocompleting}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 text-xs font-extrabold transition shadow-xs"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {autocompleting ? 'Génération...' : 'Auto-Compléter IPs & Configs'}
            </button>
            {!isNewMode && (
              <button
                onClick={handleStartNewInstance}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold transition"
              >
                <FilePlus2 className="w-3.5 h-3.5" />
                Dupliquer
              </button>
            )}
            <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-white/10">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {statusBanner && (
          <div className="bg-emerald-50 border-b border-emerald-200 px-6 py-2 text-xs text-emerald-900 font-semibold flex items-center justify-between">
            <span>{statusBanner}</span>
            <button onClick={() => setStatusBanner(null)} className="text-emerald-700 hover:underline">
              OK
            </button>
          </div>
        )}

        {/* Metadata bar */}
        <div className="bg-slate-50 border-b border-slate-200 px-6 py-3 grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <div>
            <label className="block font-bold text-slate-600 mb-1">Identifiant Instance CC</label>
            <input
              type="text"
              value={draft.id}
              disabled={!isNewMode}
              onChange={(e) => setDraft({ ...draft, id: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono bg-white disabled:bg-slate-100"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block font-bold text-slate-600 mb-1">Titre du Contrôle Continu / TP</label>
            <input
              type="text"
              value={draft.title}
              onChange={(e) => setDraft({ ...draft, title: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 font-semibold bg-white"
            />
          </div>
          <div>
            <label className="block font-bold text-slate-600 mb-1">Mode Réseau Cantonal (RC)</label>
            <select
              value={draft.rc_mode}
              onChange={(e) => setDraft({ ...draft, rc_mode: e.target.value as any })}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white font-semibold"
            >
              <option value="A99_isolated">RC Isolé Examen (172.16.0.0/24, EIGRP 65200)</option>
              <option value="A00_fixed">RC Salle Physique HEG (10.136.0.0/16)</option>
              <option value="none">Autonome (Sans Réseau Cantonal)</option>
            </select>
          </div>
        </div>

        {/* Step Navigation */}
        <div className="flex items-center gap-2 px-6 pt-3 border-b border-slate-200 bg-white">
          <button
            onClick={() => setActiveStep('devices')}
            className={`flex items-center gap-1.5 px-4 py-2 text-xs font-bold border-b-2 transition ${
              activeStep === 'devices'
                ? 'border-[#396C85] text-[#396C85]'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Cpu className="w-4 h-4" />
            1. Équipements du Montage ({draft.expected_devices.length})
          </button>
          <button
            onClick={() => setActiveStep('links')}
            className={`flex items-center gap-1.5 px-4 py-2 text-xs font-bold border-b-2 transition ${
              activeStep === 'links'
                ? 'border-[#396C85] text-[#396C85]'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Link2 className="w-4 h-4" />
            2. Câblage & Topologie ({draft.expected_links.length} liens)
          </button>
          <button
            onClick={() => setActiveStep('protocols')}
            className={`flex items-center gap-1.5 px-4 py-2 text-xs font-bold border-b-2 transition ${
              activeStep === 'protocols'
                ? 'border-[#396C85] text-[#396C85]'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            3. Protocoles & Règles de Correction ({draft.criteria.length} règles — {totalPoints} pts)
          </button>
          <button
            onClick={() => setActiveStep('preview_configs')}
            className={`flex items-center gap-1.5 px-4 py-2 text-xs font-bold border-b-2 transition ${
              activeStep === 'preview_configs'
                ? 'border-[#27AE60] text-[#27AE60]'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Terminal className="w-4 h-4" />
            4. `show running-config` Attendus Auto-Générés
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto flex-1 space-y-4 text-xs">
          {/* STEP 1: DEVICES */}
          {activeStep === 'devices' && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-slate-600">
                  Liste des routeurs, commutateurs et nuages externes attendus dans le montage Packet Tracer / Physique :
                </p>
                <button
                  onClick={handleAddDevice}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#396C85] text-white font-bold hover:bg-[#314B58]"
                >
                  <Plus className="w-3.5 h-3.5" /> Ajouter un Équipement
                </button>
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-100 text-slate-700 border-b border-slate-200">
                      <th className="p-2.5">Hostname Attendu</th>
                      <th className="p-2.5">Type d'Équipement</th>
                      <th className="p-2.5">Zone / Domaine</th>
                      <th className="p-2.5">Externe (Non rendu)</th>
                      <th className="p-2.5">Position (X, Y)</th>
                      <th className="p-2.5 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200">
                    {draft.expected_devices.map((dev, idx) => (
                      <tr key={idx} className="hover:bg-slate-50">
                        <td className="p-2">
                          <input
                            type="text"
                            value={dev.hostname}
                            onChange={(e) => handleUpdateDevice(idx, { hostname: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono font-bold w-36"
                          />
                        </td>
                        <td className="p-2">
                          <select
                            value={dev.device_type}
                            onChange={(e) => handleUpdateDevice(idx, { device_type: e.target.value as any })}
                            className="border border-slate-300 rounded px-2 py-1 bg-white"
                          >
                            <option value="router">Routeur Cisco (2811/ISR)</option>
                            <option value="switch">Switch L2 (2960)</option>
                            <option value="switch-l3">Switch L3 (3560)</option>
                            <option value="cloud">Réseau Cantonal / Cloud</option>
                            <option value="pc">Poste PC</option>
                            <option value="server">Serveur</option>
                          </select>
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            value={dev.zone || ''}
                            onChange={(e) => handleUpdateDevice(idx, { zone: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 w-full"
                          />
                        </td>
                        <td className="p-2 text-center">
                          <input
                            type="checkbox"
                            checked={Boolean(dev.is_external)}
                            onChange={(e) => handleUpdateDevice(idx, { is_external: e.target.checked })}
                          />
                        </td>
                        <td className="p-2 flex items-center gap-1">
                          <input
                            type="number"
                            value={dev.x || 200}
                            onChange={(e) => handleUpdateDevice(idx, { x: Number(e.target.value) })}
                            className="border border-slate-300 rounded px-1.5 py-1 w-16 font-mono"
                          />
                          <input
                            type="number"
                            value={dev.y || 200}
                            onChange={(e) => handleUpdateDevice(idx, { y: Number(e.target.value) })}
                            className="border border-slate-300 rounded px-1.5 py-1 w-16 font-mono"
                          />
                        </td>
                        <td className="p-2 text-right">
                          <button
                            onClick={() => handleRemoveDevice(idx)}
                            className="p-1 text-slate-400 hover:text-red-600"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* STEP 2: LINKS */}
          {activeStep === 'links' && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-slate-600">
                  Interconnexions physiques et logiques attendues (le moteur accepte n'importe quel sous-réseau étudiant sauf si un sous-réseau fixe RC est imposé) :
                </p>
                <button
                  onClick={handleAddLink}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#396C85] text-white font-bold hover:bg-[#314B58]"
                >
                  <Plus className="w-3.5 h-3.5" /> Ajouter une Liaison
                </button>
              </div>

              <div className="border border-slate-200 rounded-xl overflow-hidden">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-100 text-slate-700 border-b border-slate-200">
                      <th className="p-2.5">Source</th>
                      <th className="p-2.5">Port Source</th>
                      <th className="p-2.5">Cible</th>
                      <th className="p-2.5">Port Cible</th>
                      <th className="p-2.5">Zone / Rôle</th>
                      <th className="p-2.5">Masque Attendu</th>
                      <th className="p-2.5">Sous-réseau Fixe (Optionnel)</th>
                      <th className="p-2.5 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200">
                    {draft.expected_links.map((lk, idx) => (
                      <tr key={idx} className="hover:bg-slate-50">
                        <td className="p-2">
                          <input
                            type="text"
                            value={lk.source}
                            onChange={(e) => handleUpdateLink(idx, { source: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono font-bold w-24"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            value={lk.source_port || ''}
                            onChange={(e) => handleUpdateLink(idx, { source_port: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono w-20"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            value={lk.target}
                            onChange={(e) => handleUpdateLink(idx, { target: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono font-bold w-24"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            value={lk.target_port || ''}
                            onChange={(e) => handleUpdateLink(idx, { target_port: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono w-20"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            value={lk.zone_name || ''}
                            onChange={(e) => handleUpdateLink(idx, { zone_name: e.target.value })}
                            className="border border-slate-300 rounded px-2 py-1 w-44"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="number"
                            value={lk.expected_prefixlen || 24}
                            onChange={(e) => handleUpdateLink(idx, { expected_prefixlen: Number(e.target.value) })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono w-16"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="text"
                            placeholder="Libre (ex: 172.16.0.0/24)"
                            value={lk.fixed_subnet || ''}
                            onChange={(e) => handleUpdateLink(idx, { fixed_subnet: e.target.value || undefined })}
                            className="border border-slate-300 rounded px-2 py-1 font-mono w-36"
                          />
                        </td>
                        <td className="p-2 text-right">
                          <button
                            onClick={() => handleRemoveLink(idx)}
                            className="p-1 text-slate-400 hover:text-red-600"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* STEP 3: PROTOCOLS & RUBRIC */}
          {activeStep === 'protocols' && (
            <div className="space-y-4">
              {/* Studio Protocol Auto-Complete Options */}
              <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="font-bold text-indigo-950 text-xs uppercase tracking-wide flex items-center gap-1.5">
                      <Sparkles className="w-4 h-4 text-indigo-600" />
                      Assistant Studio — Génération Automatique des Protocoles & Plans d'Adressage HEG
                    </h4>
                    <p className="text-[11px] text-indigo-800">
                      Sélectionnez les protocoles et options, puis cliquez sur « Auto-Compléter » pour générer tous les sous-réseaux (/26 LAN, /30 WAN), exclusions DHCP et fichiers running-config.
                    </p>
                  </div>
                  <button
                    onClick={handleAutocomplete}
                    disabled={autocompleting}
                    className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-indigo-700 hover:bg-indigo-800 text-white text-xs font-bold shadow-xs"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    {autocompleting ? 'Génération...' : 'Auto-Compléter Topologie & Configs'}
                  </button>
                </div>

                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                  <div>
                    <label className="block font-semibold text-indigo-900 mb-1">Routage Dynamique</label>
                    <select
                      value={String(draft.studio_options?.routing_protocol || 'ripv2')}
                      onChange={(e) => setStudioOpt('routing_protocol', e.target.value)}
                      className="w-full border border-indigo-200 rounded-lg px-2 py-1.5 bg-white font-semibold"
                    >
                      <option value="ripv2">RIPv2 (no auto + passive)</option>
                      <option value="ospf">OSPF (Area 0 + router-id)</option>
                      <option value="eigrp">EIGRP (no auto-summary)</option>
                      <option value="static">Statique uniquement</option>
                      <option value="none">Aucun routage</option>
                    </select>
                  </div>
                  <div>
                    <label className="block font-semibold text-indigo-900 mb-1">Service DHCP</label>
                    <select
                      value={String(draft.studio_options?.dhcp_mode || 'central')}
                      onChange={(e) => setStudioOpt('dhcp_mode', e.target.value)}
                      className="w-full border border-indigo-200 rounded-lg px-2 py-1.5 bg-white font-semibold"
                    >
                      <option value="central">Centralisé (+ ip helper-address)</option>
                      <option value="local">Local sur chaque routeur</option>
                      <option value="none">Aucun DHCP</option>
                    </select>
                  </div>
                  <div>
                    <label className="block font-semibold text-indigo-900 mb-1">Masque LAN / WAN</label>
                    <div className="flex gap-1.5">
                      <select
                        value={Number(draft.studio_options?.lan_prefix || 26)}
                        onChange={(e) => setStudioOpt('lan_prefix', Number(e.target.value))}
                        className="w-1/2 border border-indigo-200 rounded-lg px-2 py-1.5 bg-white font-mono"
                      >
                        <option value={26}>LAN /26</option>
                        <option value={24}>LAN /24</option>
                        <option value={25}>LAN /25</option>
                      </select>
                      <select
                        value={Number(draft.studio_options?.wan_prefix || 30)}
                        onChange={(e) => setStudioOpt('wan_prefix', Number(e.target.value))}
                        className="w-1/2 border border-indigo-200 rounded-lg px-2 py-1.5 bg-white font-mono"
                      >
                        <option value={30}>WAN /30</option>
                        <option value={29}>WAN /29</option>
                      </select>
                    </div>
                  </div>
                  <div>
                    <label className="block font-semibold text-indigo-900 mb-1">Mot de passe (con/vty)</label>
                    <input
                      type="text"
                      value={String(draft.studio_options?.password || 'cisco')}
                      onChange={(e) => setStudioOpt('password', e.target.value)}
                      className="w-full border border-indigo-200 rounded-lg px-2 py-1.5 bg-white font-mono"
                    />
                  </div>
                </div>

                <div className="flex flex-wrap gap-4 text-xs text-indigo-950 pt-1">
                  <label className="inline-flex items-center gap-1.5 font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(draft.studio_options?.include_static_default ?? true)}
                      onChange={(e) => setStudioOpt('include_static_default', e.target.checked)}
                    />
                    Route par défaut Statique (Edge -&gt; ISP)
                  </label>
                  <label className="inline-flex items-center gap-1.5 font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(draft.studio_options?.has_snooping ?? true)}
                      onChange={(e) => setStudioOpt('has_snooping', e.target.checked)}
                    />
                    DHCP Snooping + Trust
                  </label>
                  <label className="inline-flex items-center gap-1.5 font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(draft.studio_options?.has_port_security ?? true)}
                      onChange={(e) => setStudioOpt('has_port_security', e.target.checked)}
                    />
                    Port-Security + Limit Rate
                  </label>
                  <label className="inline-flex items-center gap-1.5 font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(draft.studio_options?.has_vlans ?? false)}
                      onChange={(e) => setStudioOpt('has_vlans', e.target.checked)}
                    />
                    VLANs 10/20 + Router-on-a-Stick
                  </label>
                </div>
              </div>

              <div className="flex items-center justify-between">
                <p className="text-slate-600">
                  Critères macro optionnels & pondération associée au CC :
                </p>
                <button
                  onClick={handleAddCriterion}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#396C85] text-white font-bold hover:bg-[#314B58]"
                >
                  <Plus className="w-3.5 h-3.5" /> Ajouter une Règle Protocole
                </button>
              </div>

              <div className="space-y-2.5">
                {draft.criteria.map((crit, idx) => (
                  <div key={crit.id} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/70 space-y-2">
                    <div className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                      <div className="md:col-span-3">
                        <label className="block text-[10px] font-bold text-slate-500 uppercase">Section</label>
                        <input
                          type="text"
                          value={crit.section}
                          onChange={(e) => handleUpdateCriterion(idx, { section: e.target.value })}
                          className="w-full border border-slate-300 rounded px-2 py-1 bg-white font-semibold"
                        />
                      </div>
                      <div className="md:col-span-5">
                        <label className="block text-[10px] font-bold text-slate-500 uppercase">Intitulé de la règle</label>
                        <input
                          type="text"
                          value={crit.title}
                          onChange={(e) => handleUpdateCriterion(idx, { title: e.target.value })}
                          className="w-full border border-slate-300 rounded px-2 py-1 bg-white font-bold"
                        />
                      </div>
                      <div className="md:col-span-2">
                        <label className="block text-[10px] font-bold text-slate-500 uppercase">Points Max</label>
                        <input
                          type="number"
                          step="0.5"
                          value={crit.max_points}
                          onChange={(e) => handleUpdateCriterion(idx, { max_points: Number(e.target.value) })}
                          className="w-full border border-slate-300 rounded px-2 py-1 bg-white font-extrabold text-center"
                        />
                      </div>
                      <div className="md:col-span-2 flex items-center justify-end gap-2 pt-3">
                        <label className="inline-flex items-center gap-1 text-slate-700 font-semibold">
                          <input
                            type="checkbox"
                            checked={crit.enabled}
                            onChange={(e) => handleUpdateCriterion(idx, { enabled: e.target.checked })}
                          />
                          Actif
                        </label>
                        <button
                          onClick={() => handleRemoveCriterion(idx)}
                          className="p-1.5 text-slate-400 hover:text-red-600"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center">
                      <div className="md:col-span-6">
                        <label className="block text-[10px] font-bold text-slate-500 uppercase">
                          Moteur d'évaluation protocole
                        </label>
                        <select
                          value={crit.rule_type}
                          onChange={(e) => handleUpdateCriterion(idx, { rule_type: e.target.value })}
                          className="w-full border border-slate-300 rounded px-2 py-1 bg-white font-medium"
                        >
                          {RULE_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="md:col-span-6">
                        <label className="block text-[10px] font-bold text-slate-500 uppercase">
                          Équipements ciblés (séparés par virgule)
                        </label>
                        <input
                          type="text"
                          value={(crit.target_devices || []).join(', ')}
                          onChange={(e) =>
                            handleUpdateCriterion(idx, {
                              target_devices: e.target.value
                                .split(',')
                                .map((s) => s.trim())
                                .filter(Boolean),
                            })
                          }
                          className="w-full border border-slate-300 rounded px-2 py-1 bg-white font-mono"
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* STEP 4: AUTO-GENERATED / EDITABLE RUNNING-CONFIGS REFERENCE */}
          {activeStep === 'preview_configs' && (
            <div className="space-y-3">
              <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-bold text-emerald-950">
                    Configurations de Référence (`show running-config`) — Éditables & Utilisées pour la Grille Ligne par Ligne
                  </div>
                  <p className="text-[11px] text-emerald-800">
                    Modifiez librement n'importe quelle commande Cisco IOS ci-dessous : le correcteur sémantique compare chaque ligne étudiante contre cette référence tout en acceptant les plans d'adressage choisis librement (hors liens fixes).
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {(!draft.reference_configs || Object.keys(draft.reference_configs).length === 0) &&
                    Object.keys(generatedConfigs).length > 0 && (
                      <button
                        onClick={() => {
                          setDraft((prev) => ({
                            ...prev,
                            reference_configs: { ...generatedConfigs },
                          }));
                          setStatusBanner('Ces running-configs sont maintenant enregistrés comme référence officielle du CC.');
                        }}
                        className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500 hover:bg-amber-600 text-slate-950 text-xs font-bold"
                      >
                        <Sparkles className="w-3.5 h-3.5" />
                        Figer comme Référence Officielle
                      </button>
                    )}
                  <button
                    onClick={() => {
                      const txt =
                        draft.reference_configs?.[selectedPreviewDevice] ??
                        generatedConfigs[selectedPreviewDevice] ??
                        '';
                      navigator.clipboard.writeText(txt);
                      setCopied(true);
                      setTimeout(() => setCopied(false), 1800);
                    }}
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-700 text-white font-bold hover:bg-emerald-800"
                  >
                    {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                    {copied ? 'Copié !' : `Copier ${selectedPreviewDevice || 'config'}`}
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {Array.from(
                  new Set([
                    ...Object.keys(draft.reference_configs || {}),
                    ...Object.keys(generatedConfigs || {}),
                  ])
                ).map((devName) => (
                  <button
                    key={devName}
                    onClick={() => setSelectedPreviewDevice(devName)}
                    className={`px-3 py-1.5 rounded-lg font-mono font-bold text-xs transition ${
                      selectedPreviewDevice === devName
                        ? 'bg-[#314B58] text-white'
                        : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                    }`}
                  >
                    {devName}
                  </button>
                ))}
              </div>

              {selectedPreviewDevice ? (
                <textarea
                  value={
                    draft.reference_configs?.[selectedPreviewDevice] ??
                    generatedConfigs[selectedPreviewDevice] ??
                    ''
                  }
                  onChange={(e) => {
                    const nextVal = e.target.value;
                    setGeneratedConfigs((prev) => ({ ...prev, [selectedPreviewDevice]: nextVal }));
                    setDraft((prev) => ({
                      ...prev,
                      reference_configs: {
                        ...(prev.reference_configs && Object.keys(prev.reference_configs).length > 0
                          ? prev.reference_configs
                          : generatedConfigs),
                        [selectedPreviewDevice]: nextVal,
                      },
                    }));
                  }}
                  spellCheck={false}
                  rows={18}
                  className="w-full bg-slate-900 text-emerald-300 p-4 rounded-xl font-mono text-xs leading-relaxed border border-slate-700 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                />
              ) : (
                <div className="bg-slate-100 text-slate-500 p-6 rounded-xl text-center text-xs">
                  Cliquez sur « Auto-Compléter IPs & Configs » ou « Importer Référence (.pkt / .txt) » pour visualiser et éditer les configurations attendues.
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="bg-slate-50 border-t border-slate-200 px-6 py-3.5 flex items-center justify-between">
          <div className="text-xs text-slate-600">
            Total Barème Actif : <strong className="text-slate-900">{totalPoints} points</strong> | Équipements :{' '}
            <strong>{draft.expected_devices.length}</strong> | Liaisons : <strong>{draft.expected_links.length}</strong>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2 rounded-lg border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-100"
            >
              Fermer
            </button>
            <button
              onClick={handleSave}
              disabled={saving}
              className="flex items-center gap-1.5 px-5 py-2 rounded-lg bg-[#27AE60] hover:bg-emerald-700 text-white text-xs font-bold shadow-xs"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? 'Enregistrement...' : 'Enregistrer & Re-corriger les Copies'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

