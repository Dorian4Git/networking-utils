import React, { useState, useEffect } from 'react';
import { ExamProfile, StudentGradingReport } from './types';
import { TopologyCanvas } from './components/TopologyCanvas';
import { RubricEditorModal } from './components/RubricEditorModal';
import { HegNormsExplorer } from './components/HegNormsExplorer';
import { CcInstanceBuilderModal } from './components/CcInstanceBuilderModal';
import { LineByLineConfigInspector } from './components/LineByLineConfigInspector';
import { ClassOverviewTab } from './components/ClassOverviewTab';
import {
  Upload,
  FileSpreadsheet,
  Sliders,
  BookOpen,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Terminal,
  Network,
  ClipboardCheck,
  Users,
  Sparkles,
  Trash2,
  FolderOpen,
  Cpu,
  Zap,
  RotateCcw,
} from 'lucide-react';

const DEFAULT_CC1_FOLDER =
  'C:\\Users\\doria\\OneDrive\\Documents\\JOB\\HEG\\Assistant\\2026-2027\\Automne\\64-21\\CC1\\Rendu_CC1_64-21_20261110';

export const App: React.FC = () => {
  const [profiles, setProfiles] = useState<ExamProfile[]>([]);
  const [selectedProfileId, setSelectedProfileId] = useState<string>('2026_cc1_6421_1110');
  const [reports, setReports] = useState<StudentGradingReport[]>([]);
  const [selectedStudentId, setSelectedStudentId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'cli' | 'rubric' | 'topology' | 'class_overview'>('cli');
  const [selectedCliDevice, setSelectedCliDevice] = useState<string | null>(null);

  // Modals
  const [showCcBuilderModal, setShowCcBuilderModal] = useState(false);
  const [showRubricModal, setShowRubricModal] = useState(false);
  const [showNormsModal, setShowNormsModal] = useState(false);
  const [showUploadModal, setShowUploadModal] = useState(false);

  // Upload & Local Folder state
  const [localFolderPath, setLocalFolderPath] = useState(DEFAULT_CC1_FOLDER);
  const [uploadStudentName, setUploadStudentName] = useState('');
  const [uploadStudentId, setUploadStudentId] = useState('');
  const [uploadBatchMode, setUploadBatchMode] = useState(false);
  const [uploadFiles, setUploadFiles] = useState<FileList | null>(null);
  const [pastedText, setPastedText] = useState('');
  const [loading, setLoading] = useState(false);

  const currentProfile = profiles.find((p) => p.id === selectedProfileId) || profiles[0];
  const currentReport = reports.find((r) => r.student_id === selectedStudentId) || reports[0] || null;

  useEffect(() => {
    fetch('/api/profiles')
      .then((r) => r.json())
      .then((data: ExamProfile[]) => {
        setProfiles(data);
      });
    // Auto-load the 12 real student submissions from yesterday's CC1 (fallback to demo if folder absent)
    loadRealFolderBatch(DEFAULT_CC1_FOLDER, '2026_cc1_6421_1110');
  }, []);

  const loadRealFolderBatch = async (folderPath: string, examId: string) => {
    setLoading(true);
    try {
      const res = await fetch('/api/grade/local-folder', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ folder_path: folderPath, exam_id: examId }),
      });
      if (res.ok) {
        const data: StudentGradingReport[] = await res.json();
        setReports(data);
        if (data.length > 0) {
          setSelectedStudentId(data[0].student_id);
        }
        return;
      }
      // Fallback to demo batch if folder not found
      await loadDemoBatch(examId);
    } catch {
      await loadDemoBatch(examId);
    } finally {
      setLoading(false);
    }
  };

  const loadDemoBatch = async (examId: string) => {
    setLoading(true);
    try {
      const res = await fetch(`/api/grade/samples-batch?exam_id=${encodeURIComponent(examId)}`, {
        method: 'POST',
      });
      const data: StudentGradingReport[] = await res.json();
      setReports(data);
      if (data.length > 0) {
        setSelectedStudentId(data[0].student_id);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleSaveProfile = async (updated: ExamProfile, isNew = false) => {
    const url = isNew ? '/api/profiles' : `/api/profiles/${encodeURIComponent(updated.id)}`;
    const method = isNew ? 'POST' : 'PUT';
    const res = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updated),
    });
    if (res.ok) {
      const saved: ExamProfile = await res.json();
      setProfiles((prev) => {
        const exists = prev.some((p) => p.id === saved.id);
        return exists ? prev.map((p) => (p.id === saved.id ? saved : p)) : [saved, ...prev];
      });
      setSelectedProfileId(saved.id);
      // Refresh graded reports for active profile
      const repRes = await fetch('/api/reports');
      const repData: StudentGradingReport[] = await repRes.json();
      setReports(repData.filter((r) => r.exam_id === saved.id));
      setShowRubricModal(false);
      setShowCcBuilderModal(false);
    }
  };

  const handleOverrideScore = async (criterionId: string, newPts?: number, comment?: string) => {
    if (!currentReport) return;
    const res = await fetch(`/api/reports/${encodeURIComponent(currentReport.student_id)}/override`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        exam_id: selectedProfileId,
        overrides: {
          [criterionId]: {
            awarded_points: newPts,
            teacher_comment: comment,
          },
        },
      }),
    });
    if (res.ok) {
      const updatedRep: StudentGradingReport = await res.json();
      setReports((prev) => prev.map((r) => (r.student_id === updatedRep.student_id ? updatedRep : r)));
    }
  };

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      if (uploadFiles && uploadFiles.length > 0) {
        const fd = new FormData();
        fd.append('exam_id', selectedProfileId);
        fd.append('student_id', uploadStudentId || `ETU-${Date.now().toString().slice(-4)}`);
        fd.append('student_name', uploadStudentName || 'Étudiant Importé');
        fd.append('batch_mode', String(uploadBatchMode));
        Array.from(uploadFiles).forEach((f) => fd.append('files', f));

        const res = await fetch('/api/grade/upload', { method: 'POST', body: fd });
        if (res.ok) {
          const newReports: StudentGradingReport[] = await res.json();
          setReports((prev) => {
            const map = new Map(prev.map((r) => [r.student_id, r]));
            newReports.forEach((nr) => map.set(nr.student_id, nr));
            return Array.from(map.values());
          });
          if (newReports.length > 0) setSelectedStudentId(newReports[0].student_id);
          setShowUploadModal(false);
          setUploadFiles(null);
        }
      } else if (pastedText.trim()) {
        const sId = uploadStudentId || `ETU-${Date.now().toString().slice(-4)}`;
        const sName = uploadStudentName || 'Étudiant Collé';
        const res = await fetch('/api/grade/text', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            student_id: sId,
            student_name: sName,
            exam_id: selectedProfileId,
            filename: 'pasted_config.txt',
            raw_text: pastedText,
          }),
        });
        if (res.ok) {
          const newRep: StudentGradingReport = await res.json();
          setReports((prev) => [...prev.filter((r) => r.student_id !== newRep.student_id), newRep]);
          setSelectedStudentId(newRep.student_id);
          setShowUploadModal(false);
          setPastedText('');
        }
      } else if (localFolderPath.trim()) {
        await loadRealFolderBatch(localFolderPath.trim(), selectedProfileId);
        setShowUploadModal(false);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleExportExcel = async () => {
    const res = await fetch('/api/export/excel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exam_id: selectedProfileId }),
    });
    if (res.ok) {
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Correction_HEG_${selectedProfileId}.xlsx`;
      a.click();
      window.URL.revokeObjectURL(url);
    }
  };

  const [exportingFast, setExportingFast] = useState(false);

  const handleFastAllExcel = async () => {
    setExportingFast(true);
    try {
      const res = await fetch('/api/export/fast-all-excel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ exam_id: selectedProfileId }),
      });
      if (res.ok) {
        const blob = await res.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `_TOUT_Correction_${selectedProfileId}.xlsx`;
        a.click();
        window.URL.revokeObjectURL(url);
      }
    } finally {
      setExportingFast(false);
    }
  };

  const handleExportZip = async () => {
    setExportingFast(true);
    try {
      const res = await fetch('/api/export/all-student-grids-zip', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ exam_id: selectedProfileId }),
      });
      if (res.ok) {
        const blob = await res.blob();
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `Correction_Grilles_${selectedProfileId}.zip`;
        a.click();
        window.URL.revokeObjectURL(url);
      }
    } finally {
      setExportingFast(false);
    }
  };

  const handlePonderationSaved = (updatedProfile: ExamProfile, updatedReports: StudentGradingReport[]) => {
    setProfiles((prev) => prev.map((p) => (p.id === updatedProfile.id ? updatedProfile : p)));
    if (updatedReports && updatedReports.length > 0) {
      const map = new Map(updatedReports.map((r) => [r.student_id, r]));
      setReports((prev) => prev.map((r) => map.get(r.student_id) || r));
    }
  };

  const handleUpdateRowMax = async (rowKey: string, newMax: number) => {
    const activeProf = profiles.find((p) => p.id === selectedProfileId);
    if (!activeProf) return;
    const basePond = activeProf.ponderation || {
      mode: 'themes_plus_base' as const,
      base_point: 1.0,
      rounding_step: 0.01,
      pass_threshold_pct: 50,
      themes: [],
      row_max_overrides: {},
    };
    const nextPond = {
      ...basePond,
      row_max_overrides: { ...(basePond.row_max_overrides || {}), [rowKey]: newMax },
    };
    const res = await fetch(`/api/profiles/${encodeURIComponent(activeProf.id)}/ponderation`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(nextPond),
    });
    if (res.ok) {
      const data = await res.json();
      handlePonderationSaved(data.profile, data.reports);
    }
  };

  const handleDeleteOrResetProfile = async (profileId: string) => {
    const isPreset = profileId === '2026_cc1_6421_1110' || profileId === '64-21_cc1';
    if (isPreset) {
      const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}/reset`, { method: 'POST' });
      if (res.ok) {
        const restored: ExamProfile = await res.json();
        setProfiles((prev) => prev.map((p) => (p.id === restored.id ? restored : p)));
      }
    } else {
      if (!window.confirm(`Supprimer l'instance CC "${profileId}" ?`)) return;
      const res = await fetch(`/api/profiles/${encodeURIComponent(profileId)}`, { method: 'DELETE' });
      if (res.ok) {
        const remaining = profiles.filter((p) => p.id !== profileId);
        setProfiles(remaining);
        if (remaining.length > 0) {
          setSelectedProfileId(remaining[0].id);
        }
      }
    }
  };

  const handleDeleteReport = async (studentId: string) => {
    await fetch(`/api/reports/${encodeURIComponent(studentId)}`, { method: 'DELETE' });
    setReports((prev) => prev.filter((r) => r.student_id !== studentId));
  };

  // Class summary stats
  const classAvgGrade =
    reports.length > 0
      ? (reports.reduce((acc, r) => acc + r.swiss_grade, 0) / reports.length).toFixed(2)
      : '—';
  const classPassCount = reports.filter((r) => r.passed).length;

  return (
    <div className="min-h-screen flex flex-col bg-slate-100 text-slate-900">
      {/* Top Header */}
      <header className="bg-[#314B58] text-white shadow-md border-b border-slate-700">
        <div className="max-w-[1600px] mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-white p-1.5 flex items-center justify-center shadow-xs">
              <img src="/icons/router.svg" alt="Cisco Router" className="w-7 h-7" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-extrabold uppercase tracking-wider px-2 py-0.5 rounded bg-[#C0392B] text-white">
                  HEG Genève
                </span>
                <h1 className="font-bold text-base md:text-lg tracking-tight">
                  Auto-Correcteur Cisco IOS, Constructeur de CC & Barème Fédéral Suisse
                </h1>
              </div>
              <p className="text-xs text-slate-300">
                Génération dynamique des <code>show running-config</code> attendus selon l'adressage de chaque étudiant
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1">
              <select
                value={selectedProfileId}
                onChange={(e) => {
                  const nextId = e.target.value;
                  setSelectedProfileId(nextId);
                  if (nextId === '2026_cc1_6421_1110') {
                    loadRealFolderBatch(localFolderPath, nextId);
                  } else if (nextId === '64-21_cc1') {
                    loadDemoBatch(nextId);
                  } else {
                    setReports((prev) => prev.filter((r) => r.exam_id === nextId));
                    setSelectedStudentId(null);
                  }
                }}
                className="rounded-lg bg-slate-800 border border-slate-600 text-white text-xs font-semibold px-3 py-2 max-w-[300px]"
              >
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
              <button
                onClick={() => handleDeleteOrResetProfile(selectedProfileId)}
                title={
                  selectedProfileId === '2026_cc1_6421_1110' || selectedProfileId === '64-21_cc1'
                    ? 'Réinitialiser ce préréglage natif'
                    : 'Supprimer ce CC personnalisé'
                }
                className="p-2 rounded-lg bg-slate-800 hover:bg-rose-700 border border-slate-600 text-slate-300 hover:text-white transition"
              >
                {selectedProfileId === '2026_cc1_6421_1110' || selectedProfileId === '64-21_cc1' ? (
                  <RotateCcw className="w-3.5 h-3.5" />
                ) : (
                  <Trash2 className="w-3.5 h-3.5" />
                )}
              </button>
            </div>

            <button
              onClick={() => setShowCcBuilderModal(true)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow-xs transition"
            >
              <Cpu className="w-3.5 h-3.5" />
              Studio / Importer CC
            </button>

            <button
              onClick={() => setShowNormsModal(true)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-600 text-xs font-semibold transition"
            >
              <BookOpen className="w-3.5 h-3.5 text-sky-300" />
              Normes HEG
            </button>

            <button
              onClick={() => setShowRubricModal(true)}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-600 text-xs font-semibold transition"
            >
              <Sliders className="w-3.5 h-3.5 text-amber-300" />
              Barème Suisse
            </button>

            <button
              onClick={() => setShowUploadModal(true)}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#396C85] hover:bg-sky-600 text-white text-xs font-bold shadow-xs transition"
            >
              <FolderOpen className="w-3.5 h-3.5" />
              Charger Dossier Rendu / Fichiers
            </button>

            <button
              onClick={handleFastAllExcel}
              disabled={exportingFast}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-slate-950 text-xs font-extrabold shadow-xs transition"
              title="Exporte en 1 clic toute la classe, les moyennes, erreurs fréquentes et grilles Rtr/sw dans un unique fichier Excel"
            >
              <Zap className="w-3.5 h-3.5" />
              {exportingFast ? 'Export...' : 'Export Rapide Tout Excel'}
            </button>

            <button
              onClick={handleExportExcel}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg bg-[#27AE60] hover:bg-emerald-600 text-white text-xs font-bold shadow-xs transition"
              title="Exporter uniquement la synthèse globale & matrices critères"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              Synthèse (.xlsx)
            </button>
          </div>
        </div>
      </header>

      {/* Main Content Layout */}
      <div className="max-w-[1600px] w-full mx-auto px-4 py-4 flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Left Sidebar: Student Roster & Class Stats */}
        <aside className="lg:col-span-3 flex flex-col gap-3">
          {/* Class Summary Card */}
          <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                <Users className="w-3.5 h-3.5 text-[#396C85]" />
                Synthèse Classe ({reports.length})
              </span>
              <button
                onClick={() => loadRealFolderBatch(localFolderPath, selectedProfileId)}
                className="text-[11px] font-semibold text-[#396C85] hover:underline flex items-center gap-1"
                title="Recharger le dossier de rendus étudiants"
              >
                <Sparkles className="w-3 h-3" /> Actualiser Rendus
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2 text-center">
              <div className="bg-slate-50 border border-slate-200 rounded-lg p-2">
                <div className="text-[11px] text-slate-500">Moyenne Suisse</div>
                <div className="text-lg font-extrabold text-[#314B58]">{classAvgGrade} / 6.0</div>
              </div>
              <div className="bg-slate-50 border border-slate-200 rounded-lg p-2">
                <div className="text-[11px] text-slate-500">Taux de Réussite</div>
                <div className="text-lg font-extrabold text-emerald-700">
                  {reports.length ? Math.round((classPassCount / reports.length) * 100) : 0}% ({classPassCount}/{reports.length})
                </div>
              </div>
            </div>
          </div>

          {/* Student List */}
          <div className="bg-white border border-slate-200 rounded-xl p-3 shadow-xs flex-1 space-y-2 max-h-[75vh] overflow-y-auto">
            <div className="text-xs font-bold text-slate-700 px-1 flex items-center justify-between">
              <span>Copies Corrigées ({reports.length})</span>
              <span className="text-[10px] font-normal text-slate-400">Cliquez pour inspecter</span>
            </div>
            {loading && <div className="text-xs text-slate-500 p-3">Analyse et correction en cours...</div>}
            {reports.map((rep) => {
              const isSelected = currentReport?.student_id === rep.student_id;
              return (
                <div
                  key={rep.student_id}
                  onClick={() => {
                    setSelectedStudentId(rep.student_id);
                    setSelectedCliDevice(null);
                  }}
                  className={`p-3 rounded-xl border transition cursor-pointer relative group ${
                    isSelected
                      ? 'bg-sky-50/90 border-[#396C85] shadow-xs'
                      : 'bg-white border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="font-bold text-xs text-slate-900">{rep.student_name}</div>
                      <div className="text-[11px] font-mono text-slate-500">{rep.student_id}</div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`px-2.5 py-1 rounded-lg text-xs font-extrabold ${
                          rep.passed
                            ? 'bg-emerald-100 text-emerald-800 border border-emerald-300'
                            : 'bg-red-100 text-red-800 border border-red-300'
                        }`}
                      >
                        {rep.swiss_grade.toFixed(1)}
                      </span>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteReport(rep.student_id);
                        }}
                        className="opacity-0 group-hover:opacity-100 p-1 text-slate-400 hover:text-red-600 transition"
                        title="Supprimer cette copie"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>
                  <div className="mt-2 flex items-center justify-between text-[11px] text-slate-600">
                    <span className="font-semibold">
                      {rep.total_points} / {rep.max_points} pts ({rep.percentage}%)
                    </span>
                    <span className="font-mono text-[10px] text-slate-500 truncate max-w-[140px]">
                      {Object.keys(rep.devices).length} éq. rendus
                    </span>
                  </div>
                  {rep.detected_room_or_block && (
                    <div className="mt-1 text-[10px] font-mono text-[#396C85] truncate">
                      Sous-réseaux : {rep.detected_room_or_block}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </aside>

        {/* Right Main Area */}
        <main className="lg:col-span-9 flex flex-col gap-4">
          {currentReport ? (
            <>
              {/* Student Summary Banner */}
              <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs flex flex-wrap items-center justify-between gap-4">
                <div>
                  <div className="flex items-center gap-2.5">
                    <h2 className="text-lg font-extrabold text-slate-900">{currentReport.student_name}</h2>
                    <span className="text-xs font-mono px-2 py-0.5 bg-slate-100 rounded text-slate-600">
                      {currentReport.student_id}
                    </span>
                    <span
                      className={`text-xs font-bold px-2.5 py-0.5 rounded-full ${
                        currentReport.passed ? 'bg-emerald-100 text-emerald-800' : 'bg-red-100 text-red-800'
                      }`}
                    >
                      {currentReport.passed ? 'RÉUSSI (≥ 4.0)' : 'INSUFFISANT (< 4.0)'}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 mt-1">
                    Équipements rendus ({Object.keys(currentReport.devices).length}) :{' '}
                    <span className="font-mono font-semibold text-slate-700">
                      {Object.keys(currentReport.devices).join(', ')}
                    </span>{' '}
                    | Sous-réseaux détectés :{' '}
                    <span className="font-mono font-semibold text-[#396C85]">
                      {currentReport.detected_room_or_block}
                    </span>
                  </p>
                </div>

                <div className="flex items-center gap-4">
                  <div className="text-right">
                    <div className="text-xs text-slate-500 font-medium">Total Points</div>
                    <div className="text-xl font-extrabold text-slate-900">
                      {currentReport.total_points}{' '}
                      <span className="text-sm font-normal text-slate-500">/ {currentReport.max_points}</span>
                    </div>
                  </div>
                  <div
                    className={`px-4 py-2 rounded-xl border-2 text-center ${
                      currentReport.passed
                        ? 'bg-emerald-50 border-emerald-400 text-emerald-900'
                        : 'bg-red-50 border-red-400 text-red-900'
                    }`}
                  >
                    <div className="text-[10px] font-bold uppercase tracking-wider">Note Fédérale Suisse</div>
                    <div className="text-2xl font-black">{currentReport.swiss_grade.toFixed(1)}</div>
                  </div>
                </div>
              </div>

              {/* Navigation Tabs */}
              <div className="flex flex-wrap items-center gap-2 border-b border-slate-200">
                <button
                  onClick={() => setActiveTab('cli')}
                  className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition ${
                    activeTab === 'cli'
                      ? 'border-[#396C85] text-[#396C85] bg-white rounded-t-lg'
                      : 'border-transparent text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <Terminal className="w-4 h-4" />
                  1. Inspection Ligne-par-Ligne ({Object.keys(currentReport.device_line_comparisons || {}).length} Équip.)
                </button>
                <button
                  onClick={() => setActiveTab('rubric')}
                  className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition ${
                    activeTab === 'rubric'
                      ? 'border-[#396C85] text-[#396C85] bg-white rounded-t-lg'
                      : 'border-transparent text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <ClipboardCheck className="w-4 h-4" />
                  2. Grille de Points & Barème ({currentReport.evaluations.length} critères)
                </button>
                <button
                  onClick={() => setActiveTab('topology')}
                  className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition ${
                    activeTab === 'topology'
                      ? 'border-[#396C85] text-[#396C85] bg-white rounded-t-lg'
                      : 'border-transparent text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <Network className="w-4 h-4" />
                  3. Topologie Reconstruite & Adressage
                </button>
                <button
                  onClick={() => setActiveTab('class_overview')}
                  className={`flex items-center gap-2 px-4 py-2.5 text-xs font-bold border-b-2 transition ${
                    activeTab === 'class_overview'
                      ? 'border-emerald-600 text-emerald-700 bg-white rounded-t-lg'
                      : 'border-transparent text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <Users className="w-4 h-4" />
                  4. Vue Globale Classe, Notes & Pondération ({reports.length})
                </button>
              </div>

              {/* TAB 1: LINE-BY-LINE CONFIG INSPECTOR */}
              {activeTab === 'cli' && (
                <LineByLineConfigInspector
                  report={currentReport}
                  selectedDevice={selectedCliDevice}
                  onSelectDevice={(hostname) => setSelectedCliDevice(hostname)}
                  onUpdateRowMax={handleUpdateRowMax}
                  onFastAllExcel={handleFastAllExcel}
                />
              )}

              {/* TAB 4: GLOBAL CLASS OVERVIEW, COPY-PASTE GRADES, PONDERATION & FAST EXCEL */}
              {activeTab === 'class_overview' && currentProfile && (
                <ClassOverviewTab
                  examProfile={currentProfile}
                  reports={reports}
                  onSelectStudent={(sid) => {
                    setSelectedStudentId(sid);
                    setActiveTab('cli');
                  }}
                  onPonderationSaved={handlePonderationSaved}
                  onFastAllExcel={handleFastAllExcel}
                  onExportZip={handleExportZip}
                  exporting={exportingFast}
                />
              )}

              {/* TAB 3: TOPOLOGY */}
              {activeTab === 'topology' && (
                <TopologyCanvas
                  topology={currentReport.topology}
                  onSelectDeviceRaw={(hostname) => {
                    setSelectedCliDevice(hostname);
                    setActiveTab('cli');
                  }}
                />
              )}

              {/* TAB 2: RUBRIC GRID */}
              {activeTab === 'rubric' && (
                <div className="bg-white border border-slate-200 rounded-xl shadow-xs overflow-hidden">
                  <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-bold text-slate-900">
                        Grille d'Évaluation Automatique & Ajustement Enseignant
                      </h3>
                      <p className="text-xs text-slate-500">
                        Vous pouvez ajuster manuellement les points d'un critère ou ajouter un commentaire : la note suisse est recalculée instantanément.
                      </p>
                    </div>
                  </div>

                  <div className="divide-y divide-slate-200">
                    {currentReport.evaluations.map((ev) => (
                      <div key={ev.criterion_id} className="p-4 hover:bg-slate-50/70 transition">
                        <div className="flex flex-wrap items-start justify-between gap-4">
                          <div className="space-y-1 flex-1">
                            <div className="flex items-center gap-2">
                              {ev.status === 'pass' ? (
                                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                              ) : ev.status === 'partial' || ev.status === 'manual_override' ? (
                                <AlertTriangle className="w-4 h-4 text-amber-500 shrink-0" />
                              ) : (
                                <XCircle className="w-4 h-4 text-red-600 shrink-0" />
                              )}
                              <span className="text-[11px] font-bold uppercase tracking-wider text-[#396C85]">
                                {ev.section}
                              </span>
                              <span className="text-sm font-bold text-slate-900">— {ev.title}</span>
                            </div>

                            {/* Diagnostic Feedback */}
                            <div className="pl-6 space-y-0.5">
                              {ev.feedback.map((f, i) => (
                                <p
                                  key={i}
                                  className={`text-xs ${
                                    ev.status === 'pass'
                                      ? 'text-emerald-800'
                                      : ev.status === 'fail'
                                      ? 'text-red-700 font-medium'
                                      : 'text-amber-800 font-medium'
                                  }`}
                                >
                                  {f}
                                </p>
                              ))}
                            </div>

                            {/* CLI Evidence */}
                            {ev.evidence_lines.length > 0 && (
                              <div className="pl-6 pt-1 flex flex-wrap gap-1.5">
                                {ev.evidence_lines.map((line, idx) => (
                                  <code
                                    key={idx}
                                    className="text-[11px] font-mono bg-slate-100 text-slate-700 px-2 py-0.5 rounded border border-slate-200"
                                  >
                                    {line}
                                  </code>
                                ))}
                              </div>
                            )}
                          </div>

                          {/* Score & Override Control */}
                          <div className="flex items-center gap-3 shrink-0">
                            <input
                              type="text"
                              placeholder="Note / commentaire enseignant..."
                              defaultValue={ev.teacher_comment || ''}
                              onBlur={(e) => handleOverrideScore(ev.criterion_id, ev.awarded_points, e.target.value)}
                              className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 w-48 bg-white"
                            />
                            <div className="flex items-center gap-1 bg-slate-100 px-2.5 py-1 rounded-lg border border-slate-200">
                              <input
                                type="number"
                                step="0.5"
                                min="0"
                                max={ev.max_points}
                                value={ev.awarded_points}
                                onChange={(e) =>
                                  handleOverrideScore(
                                    ev.criterion_id,
                                    parseFloat(e.target.value) || 0,
                                    ev.teacher_comment
                                  )
                                }
                                className="w-14 text-center font-extrabold text-sm bg-white border border-slate-300 rounded py-0.5"
                              />
                              <span className="text-xs font-bold text-slate-500">/ {ev.max_points} pts</span>
                            </div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="bg-white border border-slate-200 rounded-xl p-12 text-center text-slate-500">
              Aucune soumission chargée. Cliquez sur « Charger Dossier Rendu / Fichiers ».
            </div>
          )}
        </main>
      </div>

      {/* Upload & Local Folder Modal */}
      {showUploadModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-2xl overflow-hidden">
            <div className="bg-[#314B58] text-white px-6 py-4 flex items-center justify-between">
              <h3 className="font-bold text-base flex items-center gap-2">
                <FolderOpen className="w-4 h-4 text-sky-300" />
                Charger un Dossier de Rendus Étudiants ou Importer des Fichiers (.txt, .pkt, .zip)
              </h3>
              <button onClick={() => setShowUploadModal(false)} className="text-xs px-2 py-1 rounded hover:bg-white/10">
                ✕
              </button>
            </div>
            <form onSubmit={handleUploadSubmit} className="p-6 space-y-4 text-xs">
              {/* Option 1: Direct Local Directory Scan */}
              <div className="bg-sky-50 border border-sky-200 rounded-xl p-4 space-y-2">
                <label className="block font-bold text-[#314B58]">
                  Option 1 (Recommandé) — Scanner directement un dossier local de rendus (1 sous-dossier par étudiant) :
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={localFolderPath}
                    onChange={(e) => setLocalFolderPath(e.target.value)}
                    placeholder="C:\Users\...\Rendu_CC1_64-21_20261110"
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 font-mono bg-white"
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      await loadRealFolderBatch(localFolderPath, selectedProfileId);
                      setShowUploadModal(false);
                    }}
                    className="px-4 py-2 rounded-lg bg-[#396C85] hover:bg-[#314B58] text-white font-bold shrink-0"
                  >
                    Scanner ce Dossier
                  </button>
                </div>
                <p className="text-[11px] text-slate-600">
                  Lit automatiquement tous les fichiers <code>.txt</code> / <code>.cfg</code> ET décrypte directement les fichiers Packet Tracer <code>.pkt</code> de chaque sous-dossier étudiant (récupérant même les configs oubliées par l'étudiant !).
                </p>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Nom de l'Étudiant / Binôme</label>
                  <input
                    type="text"
                    placeholder="Ex: Sophie Meyer"
                    value={uploadStudentName}
                    onChange={(e) => setUploadStudentName(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Identifiant (Optionnel)</label>
                  <input
                    type="text"
                    placeholder="Ex: HEG-2026-014"
                    value={uploadStudentId}
                    onChange={(e) => setUploadStudentId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
              </div>

              <div className="border-2 border-dashed border-slate-300 rounded-xl p-4 bg-slate-50 text-center space-y-2">
                <input
                  type="file"
                  multiple
                  accept=".txt,.cfg,.log,.conf,.zip,.pkt,.pka"
                  onChange={(e) => setUploadFiles(e.target.files)}
                  className="block w-full text-xs text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-[#396C85] file:text-white hover:file:bg-[#314B58]"
                />
                <p className="text-[11px] text-slate-500">
                  Vous pouvez sélectionner un fichier Packet Tracer <strong>.pkt</strong>, plusieurs fichiers <code>.txt</code> d'un étudiant, ou une archive <strong>.zip</strong> contenant un sous-dossier par étudiant.
                </p>
                <label className="inline-flex items-center gap-2 text-slate-700 font-medium pt-1">
                  <input
                    type="checkbox"
                    checked={uploadBatchMode}
                    onChange={(e) => setUploadBatchMode(e.target.checked)}
                  />
                  Mode Lot : chaque fichier sélectionné correspond à un étudiant différent
                </label>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Ou coller directement les sorties CLI (`show running-config`, `show cdp neighbors`, `show ip route`, etc.) :
                </label>
                <textarea
                  rows={5}
                  placeholder="! Collez ici le contenu des show running-config..."
                  value={pastedText}
                  onChange={(e) => setPastedText(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 p-3 font-mono text-xs"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowUploadModal(false)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-slate-700 font-semibold"
                >
                  Annuler
                </button>
                <button
                  type="submit"
                  className="px-5 py-2 rounded-lg bg-[#27AE60] hover:bg-emerald-700 text-white font-bold"
                >
                  Lancer la Correction Automatique
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* CC Instance Builder & Expected Running-Config Generator Modal */}
      {showCcBuilderModal && currentProfile && (
        <CcInstanceBuilderModal
          initialProfile={currentProfile}
          onSaveProfile={handleSaveProfile}
          onClose={() => setShowCcBuilderModal(false)}
        />
      )}

      {/* Rubric & Barème Modal */}
      {showRubricModal && currentProfile && (
        <RubricEditorModal
          profile={currentProfile}
          onSave={(updated) => handleSaveProfile(updated, false)}
          onClose={() => setShowRubricModal(false)}
        />
      )}

      {/* HEG Norms Modal */}
      {showNormsModal && <HegNormsExplorer onClose={() => setShowNormsModal(false)} />}
    </div>
  );
};
