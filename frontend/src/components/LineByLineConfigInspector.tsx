import React, { useState } from 'react';
import { StudentGradingReport, DeviceLineComparison, ConfigLineCheck, MatrixSheet } from '../types';
import {
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Ban,
  Filter,
  Layers,
  FileSpreadsheet,
  Table2,
  FileCode2,
  Download,
} from 'lucide-react';

interface LineByLineConfigInspectorProps {
  report: StudentGradingReport;
  selectedDevice: string | null;
  onSelectDevice: (hostname: string | null) => void;
  onUpdateRowMax?: (rowKey: string, newMax: number) => Promise<void>;
  onFastAllExcel?: () => Promise<void>;
}

export const LineByLineConfigInspector: React.FC<LineByLineConfigInspectorProps> = ({
  report,
  selectedDevice,
  onSelectDevice,
  onUpdateRowMax,
  onFastAllExcel,
}) => {
  // Default to the exact Excel Matrix Grid ('excel_matrix') modeled on 260424_Grille_CC1-Pratique_Rivero.xlsx
  const [viewMode, setViewMode] = useState<'excel_matrix' | 'blocks' | 'raw_side_by_side'>('excel_matrix');
  const [activeSheet, setActiveSheet] = useState<'Rtr' | 'sw'>('Rtr');
  const [onlyErrors, setOnlyErrors] = useState<boolean>(false);

  const comparisons: Record<string, DeviceLineComparison> = report.device_line_comparisons || {};
  const deviceKeys = Object.keys(comparisons);
  const matrixGrid = report.matrix_grid;

  const activeDeviceKey = selectedDevice && comparisons[selectedDevice] ? selectedDevice : null;
  const devicesToRender: DeviceLineComparison[] = activeDeviceKey
    ? [comparisons[activeDeviceKey]]
    : deviceKeys.map((k) => comparisons[k]);

  const handleDownloadStudentExcel = () => {
    window.open(`/api/export/student-grid/${encodeURIComponent(report.student_id)}`, '_blank');
  };

  const handleDownloadAllZip = async () => {
    const res = await fetch('/api/export/all-student-grids-zip', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ exam_id: report.exam_id }),
    });
    if (res.ok) {
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `Grilles_CC1-Pratique_Classe_${report.exam_id}.zip`;
      a.click();
      window.URL.revokeObjectURL(url);
    }
  };

  const renderStatusBadge = (status: string) => {
    switch (status) {
      case 'ok':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-extrabold bg-emerald-100 text-emerald-800 border border-emerald-300">
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
            OK
          </span>
        );
      case 'missing':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-extrabold bg-red-100 text-red-800 border border-red-300">
            <XCircle className="w-3.5 h-3.5 text-red-600 shrink-0" />
            MANQUANT
          </span>
        );
      case 'wrong':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-extrabold bg-amber-100 text-amber-900 border border-amber-300">
            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
            INCORRECT
          </span>
        );
      case 'forbidden':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-extrabold bg-purple-100 text-purple-900 border border-purple-300">
            <Ban className="w-3.5 h-3.5 text-purple-700 shrink-0" />
            INTERDIT
          </span>
        );
      default:
        return null;
    }
  };

  const renderExcelMatrixSheet = (sheet: MatrixSheet) => {
    const cats = sheet.categories || [];
    const filteredRows = sheet.rows.filter((r) => {
      if (activeDeviceKey && r.device && r.device !== activeDeviceKey) return false;
      if (onlyErrors && r.row_type === 'line') {
        const hasScoredError = Object.values(r.scores || {}).some((s) => s.obt < s.max);
        return hasScoredError || r.status === 'missing' || r.status === 'partial';
      }
      return true;
    });

    return (
      <div className="bg-white border border-slate-300 rounded-xl shadow-xs overflow-hidden">
        {/* Excel Sheet Top Bar (Rtr / sw Tabs + Export Buttons) */}
        <div className="bg-[#217346] text-white px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="w-4 h-4 text-emerald-200" />
            <span className="font-bold text-xs tracking-wide">
              Grille_CC1-Pratique_{report.student_name}.xlsx — Vue Tableur Ligne par Ligne
            </span>
            <div className="ml-3 inline-flex rounded-lg bg-black/20 p-0.5 text-xs">
              <button
                onClick={() => {
                  setActiveSheet('Rtr');
                  onSelectDevice(null);
                }}
                className={`px-3 py-1 rounded-md font-extrabold transition ${
                  activeSheet === 'Rtr'
                    ? 'bg-white text-[#217346] shadow-xs'
                    : 'text-emerald-100 hover:bg-white/10'
                }`}
              >
                Onglet Rtr (Routeurs)
              </button>
              <button
                onClick={() => {
                  setActiveSheet('sw');
                  onSelectDevice(null);
                }}
                className={`px-3 py-1 rounded-md font-extrabold transition ${
                  activeSheet === 'sw'
                    ? 'bg-white text-[#217346] shadow-xs'
                    : 'text-emerald-100 hover:bg-white/10'
                }`}
              >
                Onglet sw (Switchs)
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handleDownloadStudentExcel}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white text-[#217346] hover:bg-emerald-50 text-xs font-extrabold shadow-xs transition"
            >
              <Download className="w-3.5 h-3.5" />
              Grille_{report.student_name}.xlsx
            </button>
            {onFastAllExcel && (
              <button
                onClick={onFastAllExcel}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-300 hover:bg-amber-200 text-slate-950 text-xs font-extrabold shadow-xs transition"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" />
                Tout-en-1 Classe (.xlsx)
              </button>
            )}
            <button
              onClick={handleDownloadAllZip}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-900/60 hover:bg-emerald-900 text-white border border-emerald-400/40 text-xs font-bold transition"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              ZIP Grilles (.zip)
            </button>
          </div>
        </div>

        {/* Excel-style Spreadsheet Table */}
        <div className="overflow-x-auto max-h-[680px]">
          <table className="w-full text-left border-collapse text-xs font-mono">
            <thead className="sticky top-0 z-10 bg-slate-800 text-white font-sans text-[11px] shadow-xs">
              <tr>
                <th className="py-2 px-2 w-10 text-center bg-slate-900 text-slate-400 border-r border-slate-700">#</th>
                <th className="py-2 px-3 w-[34%] border-r border-slate-700">
                  Col B — Attendu (Référence {sheet.sheet_name})
                </th>
                <th className="py-2 px-3 w-[34%] border-r border-slate-700">
                  Col D — Étudiant ({report.student_name})
                </th>
                {cats.map((cat) => (
                  <th
                    key={cat}
                    colSpan={2}
                    className="py-2 px-2 text-center border-r border-slate-700 bg-[#314B58]"
                  >
                    {cat}
                    <div className="grid grid-cols-2 text-[9px] text-slate-300 font-normal mt-0.5 border-t border-slate-600 pt-0.5">
                      <span>Max</span>
                      <span>Obt</span>
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {filteredRows.map((row, idx) => {
                if (row.row_type === 'device_header') {
                  return (
                    <tr key={idx} className="bg-sky-100/90 border-y-2 border-sky-300 font-sans">
                      <td className="py-2 px-2 text-center text-[10px] font-mono text-slate-500 bg-slate-100 border-r border-slate-300">
                        {idx + 1}
                      </td>
                      <td className="py-2 px-3 font-extrabold text-sm text-[#314B58] border-r border-sky-200">
                        {row.expected_cli}
                      </td>
                      <td
                        className={`py-2 px-3 font-extrabold text-sm border-r border-sky-200 ${
                          row.status === 'missing' ? 'text-red-700' : 'text-[#314B58]'
                        }`}
                      >
                        {row.student_cli}
                      </td>
                      {cats.map((cat) => (
                        <React.Fragment key={cat}>
                          <td className="py-2 px-2 text-center font-bold text-[10px] text-slate-500 bg-sky-50/60 border-r border-slate-200">
                            {cat}
                          </td>
                          <td className="py-2 px-2 text-center font-bold text-[10px] text-slate-500 bg-sky-50/60 border-r border-slate-300">
                            Pts
                          </td>
                        </React.Fragment>
                      ))}
                    </tr>
                  );
                }

                if (row.row_type === 'separator') {
                  return (
                    <tr key={idx} className="bg-slate-50/50 text-slate-400">
                      <td className="py-0.5 px-2 text-center text-[10px] bg-slate-100 border-r border-slate-200">
                        {idx + 1}
                      </td>
                      <td className="py-0.5 px-3 border-r border-slate-200">!</td>
                      <td className="py-0.5 px-3 border-r border-slate-200">{row.student_cli}</td>
                      {cats.map((cat) => (
                        <React.Fragment key={cat}>
                          <td className="py-0.5 px-1 border-r border-slate-100"></td>
                          <td className="py-0.5 px-1 border-r border-slate-200"></td>
                        </React.Fragment>
                      ))}
                    </tr>
                  );
                }

                const hasScore = Object.keys(row.scores || {}).length > 0;
                const stuCellBg = !hasScore
                  ? 'bg-white'
                  : row.status === 'ok'
                  ? 'bg-emerald-50/70 text-emerald-950 font-semibold'
                  : row.status === 'partial'
                  ? 'bg-amber-50/80 text-amber-950 font-bold'
                  : 'bg-red-50/80 text-red-900 font-bold';

                return (
                  <tr key={idx} className="hover:bg-slate-50/80 transition">
                    <td className="py-1.5 px-2 text-center text-[10px] text-slate-400 bg-slate-50 border-r border-slate-200">
                      {idx + 1}
                    </td>
                    <td className="py-1.5 px-3 whitespace-pre text-slate-800 border-r border-slate-200">
                      {row.expected_cli}
                    </td>
                    <td className={`py-1.5 px-3 whitespace-pre border-r border-slate-200 ${stuCellBg}`}>
                      {row.student_cli || (
                        <span className="text-red-400 font-sans italic text-[11px]">— Non configuré —</span>
                      )}
                      {row.comment && (
                        <div className="font-sans text-[10px] font-normal text-slate-500 mt-0.5 whitespace-normal">
                          ↳ {row.comment}
                        </div>
                      )}
                    </td>
                    {cats.map((cat) => {
                      const pair = (row.scores || {})[cat];
                      if (!pair) {
                        return (
                          <React.Fragment key={cat}>
                            <td className="py-1.5 px-2 text-center border-r border-slate-100"></td>
                            <td className="py-1.5 px-2 text-center border-r border-slate-200"></td>
                          </React.Fragment>
                        );
                      }
                      const isFull = pair.obt >= pair.max && pair.max > 0;
                      const isZero = pair.obt === 0 && pair.max > 0;
                      return (
                        <React.Fragment key={cat}>
                          <td className="py-1 px-1.5 text-center font-sans font-semibold text-slate-600 bg-slate-50 border-r border-slate-200">
                            {onUpdateRowMax && row.row_key ? (
                              <input
                                type="number"
                                step="0.5"
                                min="0"
                                defaultValue={pair.max}
                                key={`${row.row_key}_${pair.max}`}
                                title="Modifier le Max de cette ligne (pondération)"
                                onBlur={(e) => {
                                  const v = parseFloat(e.target.value);
                                  if (!isNaN(v) && v !== pair.max) {
                                    onUpdateRowMax(row.row_key!, v);
                                  }
                                }}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') {
                                    (e.target as HTMLInputElement).blur();
                                  }
                                }}
                                className="w-11 text-center font-semibold bg-white/80 hover:bg-white border border-slate-200 focus:border-sky-500 rounded px-0.5 py-0.5 text-[11px]"
                              />
                            ) : (
                              pair.max
                            )}
                          </td>
                          <td
                            className={`py-1.5 px-2 text-center font-sans font-extrabold border-r border-slate-300 ${
                              isFull
                                ? 'bg-emerald-100 text-emerald-800'
                                : isZero
                                ? 'bg-red-100 text-red-700'
                                : 'bg-amber-100 text-amber-900'
                            }`}
                          >
                            {pair.obt}
                          </td>
                        </React.Fragment>
                      );
                    })}
                  </tr>
                );
              })}

              {/* TOTAUX ROW (Just like Row 228 in Rivero.xlsx!) */}
              <tr className="bg-amber-50 border-t-2 border-slate-400 font-sans font-extrabold text-xs">
                <td className="py-2.5 px-2 bg-slate-100 border-r border-slate-300"></td>
                <td className="py-2.5 px-3 text-right text-slate-600 border-r border-slate-300">
                  Formule Excel : <code>=SUM(...)</code>
                </td>
                <td className="py-2.5 px-3 text-right text-slate-900 border-r border-slate-300">Totaux :</td>
                {cats.map((cat) => {
                  const tot = (sheet.totals || {})[cat] || { max: 0, obt: 0, pct: 0 };
                  return (
                    <React.Fragment key={cat}>
                      <td className="py-2.5 px-2 text-center bg-amber-100/70 text-slate-800 border-r border-slate-300">
                        {tot.max}
                      </td>
                      <td className="py-2.5 px-2 text-center bg-amber-200/80 text-slate-950 border-r border-slate-300">
                        {tot.obt}
                      </td>
                    </React.Fragment>
                  );
                })}
              </tr>

              {/* RATIO % ROW (Just like Row 230 in Rivero.xlsx!) */}
              <tr className="bg-slate-100 font-sans font-bold text-[11px]">
                <td className="py-2 px-2 border-r border-slate-300"></td>
                <td className="py-2 px-3 border-r border-slate-300"></td>
                <td className="py-2 px-3 text-right text-slate-700 border-r border-slate-300">Ratio (Obtenu / Max) :</td>
                {cats.map((cat) => {
                  const tot = (sheet.totals || {})[cat] || { max: 0, obt: 0, pct: 0 };
                  return (
                    <td
                      key={cat}
                      colSpan={2}
                      className="py-2 px-2 text-center text-[#314B58] border-r border-slate-300"
                    >
                      {(tot.pct * 100).toFixed(1)}% ({tot.obt}/{tot.max})
                    </td>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>

        {/* Bottom 4 x 1.25 + 1.0 = 6.0 Summary Table (Exact match to rows 245-265 of Rivero.xlsx) */}
        {matrixGrid && (
          <div className="bg-slate-50 border-t border-slate-300 p-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="text-xs font-extrabold uppercase tracking-wider text-[#314B58]">
                  Calcul Pondéré de la Note ({matrixGrid.theme_breakdown?.length || 0} Thèmes + {matrixGrid.base_point ?? 1.0} pt de base = 6.0)
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-2 pt-1">
                  {(matrixGrid.theme_breakdown || []).map((th, i) => (
                    <div key={i} className="bg-white border border-slate-200 rounded-lg p-2.5 text-xs shadow-2xs">
                      <div className="font-bold text-slate-800">{th.title}</div>
                      <div className="text-[11px] font-mono text-slate-500 mt-0.5">{th.details}</div>
                      <div className="mt-1.5 flex items-center justify-between border-t border-slate-100 pt-1">
                        <span className="text-[11px] text-slate-500">Pondération :</span>
                        <span className="font-extrabold text-[#314B58]">
                          {th.awarded.toFixed(2)} / {th.max.toFixed(2)} pt
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="bg-white border-2 border-[#314B58] rounded-xl px-5 py-3 text-center shrink-0 shadow-xs">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  Total Grille Excel (+1.0 base)
                </div>
                <div className="text-2xl font-black text-[#314B58]">
                  {matrixGrid.final_grade_6.toFixed(2)} <span className="text-sm font-normal text-slate-500">/ 6.0</span>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {/* 1. DEVICE MATRIX OVERVIEW STRIP */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-extrabold text-slate-900">
              Grille de Correction Ligne par Ligne (Format Excel `Rtr` & `sw`)
            </h3>
            <p className="text-xs text-slate-500">
              Alignement automatique <code>Attendu (Col B)</code> vs <code>Étudiant (Col D)</code> avec attribution des points par ligne (<code>Base</code>, <code>Adressage</code>, <code>Statique</code>, <code>RIP</code>, <code>DHCP</code>, <code>Snooping</code>, <code>Starvation</code>, <code>Autres</code>).
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setOnlyErrors(!onlyErrors)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold border transition ${
                onlyErrors
                  ? 'bg-red-600 text-white border-red-700 shadow-xs'
                  : 'bg-slate-100 text-slate-700 border-slate-300 hover:bg-slate-200'
              }`}
            >
              <Filter className="w-3.5 h-3.5" />
              {onlyErrors ? 'Erreurs / Oublis Uniquement' : 'Filtrer : Erreurs Uniquement'}
            </button>

            <div className="inline-flex rounded-lg border border-slate-300 bg-slate-100 p-0.5 text-xs">
              <button
                onClick={() => setViewMode('excel_matrix')}
                className={`flex items-center gap-1 px-2.5 py-1 rounded-md font-bold transition ${
                  viewMode === 'excel_matrix' ? 'bg-[#217346] text-white' : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <Table2 className="w-3.5 h-3.5" />
                Grille Excel (Rtr / sw)
              </button>
              <button
                onClick={() => setViewMode('blocks')}
                className={`flex items-center gap-1 px-2.5 py-1 rounded-md font-bold transition ${
                  viewMode === 'blocks' ? 'bg-[#314B58] text-white' : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <Layers className="w-3.5 h-3.5" />
                Diagnostic par Blocs
              </button>
              <button
                onClick={() => setViewMode('raw_side_by_side')}
                className={`flex items-center gap-1 px-2.5 py-1 rounded-md font-bold transition ${
                  viewMode === 'raw_side_by_side' ? 'bg-[#314B58] text-white' : 'text-slate-700 hover:text-slate-900'
                }`}
              >
                <FileCode2 className="w-3.5 h-3.5" />
                Fichiers Bruts
              </button>
            </div>
          </div>
        </div>

        {/* Device Filter Strip */}
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 lg:grid-cols-10 gap-2">
          <button
            onClick={() => onSelectDevice(null)}
            className={`p-2.5 rounded-xl border text-left transition flex flex-col justify-between ${
              activeDeviceKey === null
                ? 'bg-[#314B58] text-white border-[#314B58] shadow-sm'
                : 'bg-slate-50 text-slate-800 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <div className="text-xs font-extrabold">Tous ({deviceKeys.length})</div>
            <div className="text-[10px] opacity-80 mt-1">Feuille complète</div>
          </button>

          {deviceKeys.map((devKey) => {
            const comp = comparisons[devKey];
            const isSelected = activeDeviceKey === devKey;
            const errTotal = comp.missing_count + comp.wrong_count + comp.forbidden_count;

            return (
              <button
                key={devKey}
                onClick={() => {
                  onSelectDevice(devKey);
                  if (devKey.toLowerCase().startsWith('sw')) {
                    setActiveSheet('sw');
                  } else {
                    setActiveSheet('Rtr');
                  }
                }}
                className={`p-2.5 rounded-xl border text-left transition flex flex-col justify-between ${
                  isSelected
                    ? 'ring-2 ring-[#396C85] bg-sky-50 border-[#396C85]'
                    : !comp.is_present
                    ? 'bg-red-50/80 border-red-300 hover:bg-red-100/70'
                    : errTotal === 0
                    ? 'bg-emerald-50/60 border-emerald-200 hover:bg-emerald-50'
                    : 'bg-white border-slate-200 hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <div className="flex items-center gap-1.5 truncate">
                    <img src={`/icons/${comp.device_type}.svg`} alt="" className="w-4 h-4 shrink-0" />
                    <span className="font-bold text-xs text-slate-900 truncate">{comp.hostname}</span>
                  </div>
                  <span
                    className={`text-[10px] font-extrabold px-1.5 py-0.5 rounded ${
                      !comp.is_present
                        ? 'bg-red-200 text-red-900'
                        : comp.compliance_pct >= 85
                        ? 'bg-emerald-100 text-emerald-800'
                        : comp.compliance_pct >= 55
                        ? 'bg-amber-100 text-amber-900'
                        : 'bg-red-100 text-red-800'
                    }`}
                  >
                    {!comp.is_present ? 'Absent' : `${Math.round(comp.compliance_pct)}%`}
                  </span>
                </div>

                <div className="mt-2 flex items-center justify-between text-[10px]">
                  <span className="text-emerald-700 font-bold">✓ {comp.ok_count}</span>
                  {errTotal > 0 ? (
                    <span className="text-red-600 font-bold">✗ {errTotal} err.</span>
                  ) : (
                    <span className="text-emerald-600 font-semibold">Parfait</span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* VIEW MODE 1: EXCEL MATRIX (Rtr & sw sheets) */}
      {viewMode === 'excel_matrix' && matrixGrid && (
        renderExcelMatrixSheet(activeSheet === 'Rtr' ? matrixGrid.rtr_sheet : matrixGrid.sw_sheet)
      )}

      {/* VIEW MODE 2 & 3: BLOCKS OR RAW SIDE-BY-SIDE */}
      {viewMode !== 'excel_matrix' &&
        devicesToRender.map((comp) => {
          const filteredChecks = onlyErrors ? comp.lines.filter((c) => c.status !== 'ok') : comp.lines;
          const groupedBlocks: Record<string, ConfigLineCheck[]> = {};
          filteredChecks.forEach((chk) => {
            groupedBlocks[chk.block_title] = groupedBlocks[chk.block_title] || [];
            groupedBlocks[chk.block_title].push(chk);
          });

          const rawDev = report.devices[comp.hostname];
          const expectedRaw = (report.generated_expected_configs || {})[comp.hostname] || '';

          return (
            <div key={comp.hostname} className="bg-white border border-slate-200 rounded-xl shadow-xs overflow-hidden">
              <div className="bg-slate-800 text-white px-5 py-3 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <div className="w-7 h-7 rounded-lg bg-white p-1 flex items-center justify-center">
                    <img src={`/icons/${comp.device_type}.svg`} alt="" className="w-5 h-5" />
                  </div>
                  <span className="font-mono font-extrabold text-sm">{comp.hostname}</span>
                  {rawDev?.source_files && (
                    <span className="text-[11px] font-mono text-slate-400">({rawDev.source_files.join(', ')})</span>
                  )}
                </div>
                <span className="text-xs font-extrabold px-2.5 py-0.5 rounded bg-white/10">
                  {comp.ok_count} / {comp.lines.length} conformes ({comp.compliance_pct}%)
                </span>
              </div>

              {viewMode === 'blocks' && (
                <div className="divide-y divide-slate-200">
                  {Object.entries(groupedBlocks).map(([blockTitle, blockItems]) => (
                    <div key={blockTitle} className="p-4 space-y-2">
                      <div className="text-xs font-extrabold uppercase tracking-wider text-[#314B58]">{blockTitle}</div>
                      <div className="overflow-x-auto border border-slate-200 rounded-xl">
                        <table className="w-full text-left border-collapse text-xs">
                          <thead>
                            <tr className="bg-slate-50 text-slate-600 border-b border-slate-200 text-[11px]">
                              <th className="py-2 px-3 w-28">Statut</th>
                              <th className="py-2 px-3 w-1/3">Attendu</th>
                              <th className="py-2 px-3 w-1/3">Étudiant</th>
                              <th className="py-2 px-3">Diagnostic</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-200">
                            {blockItems.map((item, idx) => (
                              <tr key={idx}>
                                <td className="py-2 px-3">{renderStatusBadge(item.status)}</td>
                                <td className="py-2 px-3 font-mono text-[11px] font-bold">{item.expected_command}</td>
                                <td className="py-2 px-3 font-mono text-[11px]">{item.student_command || '— Absent —'}</td>
                                <td className="py-2 px-3 text-slate-700">{item.explanation}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {viewMode === 'raw_side_by_side' && (
                <div className="p-4 grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <div>
                    <div className="text-xs font-bold text-slate-700 uppercase mb-1.5">
                      Fichier Brut Soumis ({comp.hostname})
                    </div>
                    <pre className="bg-slate-900 text-slate-100 p-4 rounded-xl text-xs font-mono overflow-x-auto max-h-[480px] leading-relaxed">
                      {rawDev?.raw_text || '! Équipement non remis.'}
                    </pre>
                  </div>
                  <div>
                    <div className="text-xs font-bold text-emerald-800 uppercase mb-1.5">
                      Fichier Attendu Généré ({comp.hostname})
                    </div>
                    <pre className="bg-slate-950 text-emerald-300 p-4 rounded-xl text-xs font-mono overflow-x-auto max-h-[480px] leading-relaxed">
                      {expectedRaw || '! Aucune config générée.'}
                    </pre>
                  </div>
                </div>
              )}
            </div>
          );
        })}
    </div>
  );
};
