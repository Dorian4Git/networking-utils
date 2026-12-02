import React, { useEffect, useState } from 'react';
import {
  Copy,
  Check,
  Download,
  FileSpreadsheet,
  FolderOutput,
  Sliders,
  AlertTriangle,
  Users,
  TrendingUp,
  Award,
  ArrowUpDown,
  RefreshCw,
} from 'lucide-react';
import {
  ClassAnalytics,
  ExamProfile,
  MatrixPonderationConfig,
  StudentGradingReport,
} from '../types';

interface Props {
  examProfile: ExamProfile;
  reports: StudentGradingReport[];
  onSelectStudent: (studentId: string) => void;
  onPonderationSaved: (updatedProfile: ExamProfile, updatedReports: StudentGradingReport[]) => void;
  onFastAllExcel: () => Promise<void>;
  onExportZip: () => Promise<void>;
  exporting?: boolean;
}

export const ClassOverviewTab: React.FC<Props> = ({
  examProfile,
  reports,
  onSelectStudent,
  onPonderationSaved,
  onFastAllExcel,
  onExportZip,
  exporting = false,
}) => {
  const [analytics, setAnalytics] = useState<ClassAnalytics | null>(null);
  const [loading, setLoading] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<'name' | 'grade_desc' | 'grade_asc'>('name');

  // Local folder save state
  const [saveFolderPath, setSaveFolderPath] = useState<string>(
    `C:\\PROJECTS\\PRO\\HEG\\Networking\\Correction_${examProfile.id}`
  );
  const [savingFolder, setSavingFolder] = useState(false);
  const [saveResult, setSaveResult] = useState<string | null>(null);

  // Live Ponderation editor state
  const [showPondStudio, setShowPondStudio] = useState(false);
  const [pondDraft, setPondDraft] = useState<MatrixPonderationConfig | null>(
    examProfile.ponderation || null
  );
  const [applyingPond, setApplyingPond] = useState(false);

  useEffect(() => {
    setPondDraft(
      examProfile.ponderation
        ? JSON.parse(JSON.stringify(examProfile.ponderation))
        : null
    );
    setSaveFolderPath(`C:\\PROJECTS\\PRO\\HEG\\Networking\\Correction_${examProfile.id}`);
  }, [examProfile.id, examProfile.ponderation]);

  const fetchAnalytics = async () => {
    setLoading(true);
    try {
      const res = await fetch(`/api/analytics/class?exam_id=${encodeURIComponent(examProfile.id)}`);
      if (res.ok) {
        setAnalytics(await res.json());
      }
    } catch (err) {
      console.error('Failed to fetch class analytics:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchAnalytics();
  }, [examProfile.id, reports]);

  const studentsSorted = React.useMemo(() => {
    if (!analytics?.students) return [];
    const list = [...analytics.students];
    if (sortBy === 'grade_desc') {
      list.sort((a, b) => b.final_grade_6 - a.final_grade_6);
    } else if (sortBy === 'grade_asc') {
      list.sort((a, b) => a.final_grade_6 - b.final_grade_6);
    } else {
      list.sort((a, b) => a.student_name.localeCompare(b.student_name));
    }
    return list;
  }, [analytics, sortBy]);

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 2200);
    } catch {
      alert('Impossible d’accéder au presse-papier dans ce navigateur.');
    }
  };

  const handleCopyGradesOnly = () => {
    const lines = studentsSorted.map((s) => s.final_grade_6.toFixed(2));
    copyText('grades', lines.join('\n'));
  };

  const handleCopyNamesAndGrades = () => {
    const lines = studentsSorted.map((s) => `${s.student_name}\t${s.final_grade_6.toFixed(2)}`);
    copyText('names_grades', lines.join('\n'));
  };

  const handleCopyFullTsv = () => {
    const cats = analytics?.categories || [];
    const header = ['Étudiant', ...cats.map((c) => `${c} (%)`), 'Pourcentage', 'Note /6.0', 'Statut'].join('\t');
    const rows = studentsSorted.map((s) => {
      const catCols = cats.map((c) => `${s.category_scores[c]?.pct ?? 0}%`);
      return [
        s.student_name,
        ...catCols,
        `${s.percentage}%`,
        s.final_grade_6.toFixed(2),
        s.passed ? 'RÉUSSI' : 'INSUFFISANT',
      ].join('\t');
    });
    copyText('full_tsv', [header, ...rows].join('\n'));
  };

  const handleSaveToFolder = async () => {
    if (!saveFolderPath.trim()) return;
    setSavingFolder(true);
    setSaveResult(null);
    try {
      const res = await fetch('/api/export/save-to-folder', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          exam_id: examProfile.id,
          folder_path: saveFolderPath.trim(),
          include_individual: true,
          include_consolidated: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erreur écriture dossier');
      setSaveResult(`${data.count} fichiers Excel générés dans : ${data.saved_folder}`);
    } catch (e: any) {
      alert(`Erreur export dossier : ${e.message}`);
    } finally {
      setSavingFolder(false);
    }
  };

  const handleApplyPonderation = async () => {
    if (!pondDraft) return;
    setApplyingPond(true);
    try {
      const res = await fetch(`/api/profiles/${encodeURIComponent(examProfile.id)}/ponderation`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(pondDraft),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Erreur pondération');
      onPonderationSaved(data.profile, data.reports);
      await fetchAnalytics();
    } catch (e: any) {
      alert(`Erreur application pondération : ${e.message}`);
    } finally {
      setApplyingPond(false);
    }
  };

  const handleApplyEqualThemeWeights = () => {
    if (!pondDraft || !pondDraft.themes.length) return;
    const avail = Math.max(0.5, 6.0 - pondDraft.base_point);
    const each = Number((avail / pondDraft.themes.length).toFixed(3));
    setPondDraft({
      ...pondDraft,
      mode: 'themes_plus_base',
      themes: pondDraft.themes.map((t) => ({ ...t, max_points: each })),
    });
  };

  const heatCellClass = (pct: number, hasMax: boolean) => {
    if (!hasMax) return 'bg-slate-100 text-slate-400';
    if (pct >= 80) return 'bg-emerald-100 text-emerald-900 font-semibold';
    if (pct >= 50) return 'bg-amber-100 text-amber-900 font-semibold';
    return 'bg-rose-100 text-rose-900 font-semibold';
  };

  if (!analytics || analytics.count === 0) {
    return (
      <div className="bg-white rounded-xl border border-slate-200 p-10 text-center space-y-3">
        <Users className="w-10 h-10 text-slate-300 mx-auto" />
        <h3 className="text-base font-semibold text-slate-700">
          Aucun étudiant corrigé pour "{examProfile.title}"
        </h3>
        <p className="text-sm text-slate-500 max-w-lg mx-auto">
          Chargez les rendus étudiants (.pkt, .txt ou dossier de classe) depuis la barre latérale pour voir les performances globales, le tableau copier-coller des notes et l'export Excel complet.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* 1. CLASS KPI STRIP */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-sm">
          <div className="text-xs text-slate-500 flex items-center gap-1.5">
            <Users className="w-3.5 h-3.5 text-sky-600" /> Étudiants corrigés
          </div>
          <div className="text-2xl font-bold text-slate-800 mt-1">{analytics.count}</div>
          <div className="text-xs text-slate-400">Moyenne réussite : {analytics.avg_pct}%</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-sm">
          <div className="text-xs text-slate-500 flex items-center gap-1.5">
            <TrendingUp className="w-3.5 h-3.5 text-emerald-600" /> Moyenne Classe
          </div>
          <div className={`text-2xl font-bold mt-1 ${analytics.avg_grade >= 4.0 ? 'text-emerald-700' : 'text-rose-700'}`}>
            {analytics.avg_grade.toFixed(2)} <span className="text-sm font-normal text-slate-400">/ 6.0</span>
          </div>
          <div className="text-xs text-slate-400">Médiane : {analytics.median_grade.toFixed(2)}</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-sm">
          <div className="text-xs text-slate-500 flex items-center gap-1.5">
            <Award className="w-3.5 h-3.5 text-indigo-600" /> Taux de réussite
          </div>
          <div className="text-2xl font-bold text-indigo-700 mt-1">{analytics.pass_rate_pct}%</div>
          <div className="text-xs text-slate-400">{analytics.passed_count} / {analytics.count} (&gt;= 4.0)</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-sm">
          <div className="text-xs text-slate-500">Min / Max Classe</div>
          <div className="text-xl font-bold text-slate-800 mt-1">
            {analytics.min_grade.toFixed(2)} <span className="text-slate-400 font-normal">–</span> {analytics.max_grade.toFixed(2)}
          </div>
          <div className="text-xs text-slate-400">Étendue des notes /6.0</div>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 shadow-sm flex flex-col justify-between">
          <div className="text-xs text-slate-500 flex items-center justify-between">
            <span>Pondération Active</span>
            <button
              onClick={() => setShowPondStudio((v) => !v)}
              className="text-sky-600 hover:underline font-medium flex items-center gap-1"
            >
              <Sliders className="w-3 h-3" /> {showPondStudio ? 'Fermer' : 'Régler'}
            </button>
          </div>
          <div className="text-sm font-bold text-slate-800 truncate mt-1">
            {pondDraft?.mode === 'linear_total'
              ? 'Linéaire Brut'
              : pondDraft?.mode === 'threshold_total'
              ? `Seuil ${pondDraft.pass_threshold_pct}%`
              : `${pondDraft?.themes.length || 4} Thèmes + ${pondDraft?.base_point ?? 1.0}`}
          </div>
          <div className="text-xs text-slate-400">Arrondi : {pondDraft?.rounding_step ?? 0.01}</div>
        </div>
      </div>

      {/* 2. FAST EXPORT ALL TO EXCEL & QUICK COPY-PASTE GRADES */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {/* Quick Copy-Paste Box */}
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2">
              <Copy className="w-4 h-4 text-sky-600" />
              Copier-Coller Rapide des Notes ({studentsSorted.length} étudiants)
            </h3>
            <span className="text-xs text-slate-400">Prêt pour Excel / GECKO / Moodle</span>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={handleCopyGradesOnly}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-sky-600 hover:bg-sky-700 text-white rounded-lg text-xs font-medium transition-colors"
            >
              {copiedKey === 'grades' ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedKey === 'grades' ? 'Notes copiées !' : 'Copier Notes (/6.0)'}
            </button>
            <button
              onClick={handleCopyNamesAndGrades}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-800 hover:bg-slate-900 text-white rounded-lg text-xs font-medium transition-colors"
            >
              {copiedKey === 'names_grades' ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedKey === 'names_grades' ? 'Copié (2 col.) !' : 'Copier Noms + Notes'}
            </button>
            <button
              onClick={handleCopyFullTsv}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 rounded-lg text-xs font-medium transition-colors"
            >
              {copiedKey === 'full_tsv' ? <Check className="w-3.5 h-3.5" /> : <FileSpreadsheet className="w-3.5 h-3.5" />}
              {copiedKey === 'full_tsv' ? 'Tableau TSV copié !' : 'Copier Tableau Complet (TSV)'}
            </button>
          </div>
        </div>

        {/* Fast Export All Excel */}
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2">
              <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
              Export Rapide Tout vers Excel
            </h3>
            <span className="text-xs text-slate-400">Formules =AVERAGE(), =SUM(), =COUNTIF()</span>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={onFastAllExcel}
              disabled={exporting}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white rounded-lg text-xs font-semibold transition-colors"
            >
              <Download className="w-3.5 h-3.5" />
              Tout-en-1 (.xlsx)
            </button>
            <button
              onClick={onExportZip}
              disabled={exporting}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-300 rounded-lg text-xs font-medium transition-colors"
            >
              <Download className="w-3.5 h-3.5" />
              ZIP Grilles Indiv. + Synthèse
            </button>
          </div>
          <div className="flex gap-2 items-center pt-1">
            <input
              type="text"
              value={saveFolderPath}
              onChange={(e) => setSaveFolderPath(e.target.value)}
              placeholder="C:\Chemin\Dossier_Export"
              className="flex-1 text-xs border border-slate-300 rounded-lg px-2.5 py-1.5 font-mono"
            />
            <button
              onClick={handleSaveToFolder}
              disabled={savingFolder}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg text-xs font-medium whitespace-nowrap"
            >
              <FolderOutput className="w-3.5 h-3.5" />
              {savingFolder ? 'Écriture...' : 'Écrire sur Disque'}
            </button>
          </div>
          {saveResult && (
            <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded px-2.5 py-1">
              {saveResult}
            </div>
          )}
        </div>
      </div>

      {/* 3. LIVE PONDERATION STUDIO (COLLAPSIBLE) */}
      {showPondStudio && pondDraft && (
        <div className="bg-white rounded-xl border-2 border-sky-200 p-4 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
            <div>
              <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2">
                <Sliders className="w-4 h-4 text-sky-600" />
                Studio de Pondération Live — Barème / 6.0
              </h3>
              <p className="text-xs text-slate-500">
                Ajustez le poids des thèmes, les sous-coefficients, le point de base ou l'arrondi et recalculez toute la classe instantanément.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={handleApplyEqualThemeWeights}
                className="text-xs px-2.5 py-1 bg-slate-100 hover:bg-slate-200 rounded border border-slate-300 font-medium"
              >
                Poids égaux
              </button>
              <button
                onClick={handleApplyPonderation}
                disabled={applyingPond}
                className="flex items-center gap-1.5 text-xs px-3 py-1.5 bg-sky-600 hover:bg-sky-700 text-white rounded-lg font-semibold"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${applyingPond ? 'animate-spin' : ''}`} />
                {applyingPond ? 'Recalcul...' : 'Appliquer à toute la classe'}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
            <div>
              <label className="block font-semibold text-slate-600 mb-1">Mode de calcul</label>
              <select
                value={pondDraft.mode}
                onChange={(e) => setPondDraft({ ...pondDraft, mode: e.target.value as any })}
                className="w-full border border-slate-300 rounded-lg px-2.5 py-1.5"
              >
                <option value="themes_plus_base">Thèmes Pondérés + Point de base</option>
                <option value="linear_total">Linéaire Global (Obt / Max)</option>
                <option value="threshold_total">Barème Fédéral à Seuil</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">Point de base</label>
              <input
                type="number"
                step="0.25"
                min="0"
                max="3"
                value={pondDraft.base_point}
                onChange={(e) => setPondDraft({ ...pondDraft, base_point: parseFloat(e.target.value) || 0 })}
                className="w-full border border-slate-300 rounded-lg px-2.5 py-1.5"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">Arrondi note</label>
              <select
                value={pondDraft.rounding_step}
                onChange={(e) => setPondDraft({ ...pondDraft, rounding_step: parseFloat(e.target.value) })}
                className="w-full border border-slate-300 rounded-lg px-2.5 py-1.5"
              >
                <option value={0.01}>0.01 (Précis Excel)</option>
                <option value={0.1}>0.1 (Standard HEG)</option>
                <option value={0.25}>0.25</option>
                <option value={0.5}>0.5</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">Seuil 4.0 (% si mode Seuil)</label>
              <input
                type="number"
                step="5"
                min="30"
                max="80"
                value={pondDraft.pass_threshold_pct}
                onChange={(e) => setPondDraft({ ...pondDraft, pass_threshold_pct: parseFloat(e.target.value) || 50 })}
                className="w-full border border-slate-300 rounded-lg px-2.5 py-1.5"
              />
            </div>
          </div>

          {pondDraft.mode === 'themes_plus_base' && (
            <div className="space-y-2 pt-1">
              <div className="text-xs font-semibold text-slate-700 flex items-center justify-between">
                <span>Thèmes ({pondDraft.themes.length}) — Somme théorique max : {(pondDraft.base_point + pondDraft.themes.reduce((acc, t) => acc + t.max_points, 0)).toFixed(2)} / 6.00</span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                {pondDraft.themes.map((th, tIdx) => (
                  <div key={th.id} className="border border-slate-200 rounded-lg p-2.5 bg-slate-50 space-y-2">
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={th.title}
                        onChange={(e) => {
                          const next = [...pondDraft.themes];
                          next[tIdx] = { ...th, title: e.target.value };
                          setPondDraft({ ...pondDraft, themes: next });
                        }}
                        className="flex-1 text-xs font-semibold border border-slate-300 rounded px-2 py-1 bg-white"
                      />
                      <div className="flex items-center gap-1 text-xs">
                        <span className="text-slate-500">Max:</span>
                        <input
                          type="number"
                          step="0.05"
                          min="0"
                          max="5"
                          value={th.max_points}
                          onChange={(e) => {
                            const next = [...pondDraft.themes];
                            next[tIdx] = { ...th, max_points: parseFloat(e.target.value) || 0 };
                            setPondDraft({ ...pondDraft, themes: next });
                          }}
                          className="w-16 text-xs font-bold border border-slate-300 rounded px-1.5 py-1 bg-white text-center"
                        />
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {th.components.map((c, cIdx) => (
                        <div key={`${c.sheet}_${c.category}_${cIdx}`} className="flex items-center gap-1 bg-white border border-slate-200 rounded px-2 py-0.5 text-xs">
                          <span className="text-slate-600 font-medium">{c.sheet}:{c.category}</span>
                          <span className="text-slate-400">×</span>
                          <input
                            type="number"
                            step="0.5"
                            min="0"
                            value={c.weight}
                            onChange={(e) => {
                              const nextThemes = [...pondDraft.themes];
                              const nextComps = [...th.components];
                              nextComps[cIdx] = { ...c, weight: parseFloat(e.target.value) || 0 };
                              nextThemes[tIdx] = { ...th, components: nextComps };
                              setPondDraft({ ...pondDraft, themes: nextThemes });
                            }}
                            className="w-12 text-xs border border-slate-200 rounded px-1 text-center font-mono"
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 4. CLASS HEATMAP TABLE */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-slate-800">
              Vue Globale des Performances ({studentsSorted.length} étudiants)
            </h3>
            <p className="text-xs text-slate-500">
              Cliquez sur un étudiant pour inspecter sa grille ligne par ligne et sa topologie.
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <ArrowUpDown className="w-3.5 h-3.5 text-slate-400" />
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as any)}
              className="border border-slate-300 rounded-lg px-2 py-1 text-xs"
            >
              <option value="name">Tri : Alphabétique</option>
              <option value="grade_desc">Tri : Note décroissante</option>
              <option value="grade_asc">Tri : Note croissante (en difficulté d'abord)</option>
            </select>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs border-collapse">
            <thead className="bg-slate-800 text-white">
              <tr>
                <th className="text-left px-3 py-2.5 font-semibold sticky left-0 bg-slate-800 z-10">Étudiant</th>
                <th className="text-center px-2 py-2.5 font-semibold">Équip.</th>
                {analytics.categories.map((cat) => (
                  <th key={cat} className="text-center px-2 py-2.5 font-semibold whitespace-nowrap">
                    {cat}
                  </th>
                ))}
                <th className="text-center px-2.5 py-2.5 font-semibold">% Grille</th>
                <th className="text-center px-3 py-2.5 font-semibold">Note /6.0</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {studentsSorted.map((st) => (
                <tr
                  key={st.student_id}
                  onClick={() => onSelectStudent(st.student_id)}
                  className="hover:bg-sky-50 cursor-pointer transition-colors"
                >
                  <td className="px-3 py-2 font-semibold text-slate-800 sticky left-0 bg-white border-r border-slate-100">
                    <div>{st.student_name}</div>
                    {st.detected_room_or_block && (
                      <div className="text-[10px] font-normal text-slate-400 truncate max-w-[180px]">
                        {st.detected_room_or_block}
                      </div>
                    )}
                  </td>
                  <td className="px-2 py-2 text-center text-slate-600">{st.devices_count}</td>
                  {analytics.categories.map((cat) => {
                    const cs = st.category_scores[cat];
                    const hasMax = Boolean(cs && cs.max > 0);
                    return (
                      <td key={cat} className={`px-2 py-2 text-center border-x border-white ${heatCellClass(cs?.pct ?? 0, hasMax)}`}>
                        {hasMax ? `${cs.obt}/${cs.max}` : '—'}
                      </td>
                    );
                  })}
                  <td className="px-2.5 py-2 text-center font-medium text-slate-700">{st.percentage}%</td>
                  <td className="px-3 py-2 text-center">
                    <span
                      className={`inline-block px-2 py-0.5 rounded-full font-bold ${
                        st.passed
                          ? 'bg-emerald-100 text-emerald-800'
                          : 'bg-rose-100 text-rose-800'
                      }`}
                    >
                      {st.final_grade_6.toFixed(2)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* 5. TOP ERROR HOTSPOTS */}
      {analytics.top_hotspots.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-800 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-500" />
              Commandes les Plus Manquées par la Classe (Top {analytics.top_hotspots.length})
            </h3>
            {loading && <span className="text-xs text-slate-400">Actualisation...</span>}
          </div>
          <div className="divide-y divide-slate-100 max-h-80 overflow-y-auto">
            {analytics.top_hotspots.map((hs, idx) => (
              <div key={`${hs.sheet}_${hs.device}_${idx}`} className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs hover:bg-slate-50">
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">
                    {hs.sheet} · {hs.device}
                  </span>
                  <span className="px-1.5 py-0.5 rounded bg-sky-50 text-sky-700 font-medium">
                    {hs.category}
                  </span>
                  <code className="font-mono text-slate-800 truncate">{hs.expected_cli}</code>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className="text-slate-500 max-w-[260px] truncate" title={hs.failed_students.join(', ')}>
                    Manqué par : {hs.failed_students.join(', ')}
                  </span>
                  <span
                    className={`px-2 py-0.5 rounded font-bold ${
                      hs.fail_pct >= 50
                        ? 'bg-rose-100 text-rose-800'
                        : 'bg-amber-100 text-amber-800'
                    }`}
                  >
                    {hs.fail_count}/{hs.total_count} ({hs.fail_pct}%)
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

