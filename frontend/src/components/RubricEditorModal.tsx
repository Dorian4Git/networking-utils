import React, { useState } from 'react';
import { ExamProfile, RubricCriterion } from '../types';
import { X, Plus, Save, Sliders, Calculator } from 'lucide-react';

interface RubricEditorModalProps {
  profile: ExamProfile;
  onSave: (updated: ExamProfile) => void;
  onClose: () => void;
}

export const RubricEditorModal: React.FC<RubricEditorModalProps> = ({ profile, onSave, onClose }) => {
  const [draft, setDraft] = useState<ExamProfile>(JSON.parse(JSON.stringify(profile)));
  const [newTitle, setNewTitle] = useState('');
  const [newSection, setNewSection] = useState('7. Règles Personnalisées');
  const [newPoints, setNewPoints] = useState(5);
  const [newTargets, setNewTargets] = useState('R1, R2');
  const [mustContain, setMustContain] = useState('');
  const [mustNotContain, setMustNotContain] = useState('');

  const totalEnabledPoints = draft.criteria
    .filter((c) => c.enabled)
    .reduce((acc, c) => acc + Number(c.max_points || 0), 0);

  const handleCriterionChange = (idx: number, field: keyof RubricCriterion, value: any) => {
    const updatedCriteria = [...draft.criteria];
    updatedCriteria[idx] = { ...updatedCriteria[idx], [field]: value };
    setDraft({ ...draft, criteria: updatedCriteria });
  };

  const handleAddCustomCriterion = () => {
    if (!newTitle.trim()) return;
    const customCrit: RubricCriterion = {
      id: `custom_${Date.now()}`,
      section: newSection,
      title: newTitle.trim(),
      description: `Vérification CLI personnalisée (Obligatoire: ${mustContain || 'aucun'} | Interdit: ${mustNotContain || 'aucun'})`,
      max_points: Number(newPoints) || 5,
      penalty_per_error: Number(newPoints) || 5,
      rule_type: 'custom_command_check',
      target_devices: newTargets
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
      params: {
        must_contain: mustContain
          .split('\n')
          .map((s) => s.trim())
          .filter(Boolean),
        must_not_contain: mustNotContain
          .split('\n')
          .map((s) => s.trim())
          .filter(Boolean),
      },
      enabled: true,
    };
    setDraft({ ...draft, criteria: [...draft.criteria, customCrit] });
    setNewTitle('');
    setMustContain('');
    setMustNotContain('');
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="bg-[#314B58] text-white px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Sliders className="w-5 h-5 text-sky-300" />
            <div>
              <h2 className="font-bold text-base">Configuration Globale du Barème Suisse & Grille d'Évaluation</h2>
              <p className="text-xs text-slate-300">{draft.title}</p>
            </div>
          </div>
          <button onClick={onClose} className="p-1 rounded-lg hover:bg-white/10">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1">
          {/* Swiss Federal Barème Settings */}
          <div className="bg-sky-50/70 border border-sky-200 rounded-xl p-4">
            <h3 className="text-sm font-bold text-[#314B58] flex items-center gap-2 mb-3">
              <Calculator className="w-4 h-4 text-[#396C85]" />
              Paramètres du Barème Fédéral Suisse (HES-SO / HEG Genève)
            </h3>
            <div className="grid grid-cols-1 md:grid-cols-4 gap-4 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Formule de Calcul</label>
                <select
                  value={draft.bareme.scale_type}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      bareme: { ...draft.bareme, scale_type: e.target.value as 'linear' | 'threshold' },
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-medium"
                >
                  <option value="linear">Linéaire Standard : 1 + 5 × (Pts / Max)</option>
                  <option value="threshold">Seuil Personnalisé (Note 4.0 au seuil %)</option>
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Seuil de Réussite (Note 4.0)</label>
                <select
                  value={draft.bareme.pass_threshold_pct}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      bareme: { ...draft.bareme, pass_threshold_pct: Number(e.target.value) },
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-medium"
                >
                  <option value={50}>50% (Linéaire pur : 60% = 4.0, 50% = 3.5)</option>
                  <option value={55}>55% = Note 4.0</option>
                  <option value={60}>60% = Note 4.0</option>
                  <option value={65}>65% = Note 4.0</option>
                </select>
              </div>

              <div>
                <label className="block font-semibold text-slate-700 mb-1">Arrondi de la Note</label>
                <select
                  value={draft.bareme.rounding_step}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      bareme: { ...draft.bareme, rounding_step: Number(e.target.value) as any },
                    })
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-medium"
                >
                  <option value={0.1}>Au dixième (0.1 — Standard HEG)</option>
                  <option value={0.25}>Au quart de point (0.25)</option>
                  <option value={0.5}>Au demi-point (0.5)</option>
                  <option value={0.01}>Au centième (0.01)</option>
                </select>
              </div>

              <div className="bg-white rounded-lg p-3 border border-sky-200 flex flex-col justify-center">
                <span className="text-slate-500 font-medium">Total Points Actifs :</span>
                <span className="text-xl font-extrabold text-[#396C85]">{totalEnabledPoints} pts</span>
              </div>
            </div>
          </div>

          {/* Rubric Criteria Table */}
          <div>
            <h3 className="text-sm font-bold text-slate-900 mb-2">
              Critères de Correction & Pondération ({draft.criteria.length} règles)
            </h3>
            <div className="border border-slate-200 rounded-xl overflow-hidden">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-100 text-slate-700 font-bold border-b border-slate-200">
                  <tr>
                    <th className="py-2.5 px-3 w-12 text-center">Actif</th>
                    <th className="py-2.5 px-3">Section</th>
                    <th className="py-2.5 px-3">Critère & Règle</th>
                    <th className="py-2.5 px-3">Équipements Cibles</th>
                    <th className="py-2.5 px-3 w-24 text-center">Points Max</th>
                    <th className="py-2.5 px-3 w-24 text-center">Pénalité / Err</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {draft.criteria.map((c, idx) => (
                    <tr key={c.id} className={c.enabled ? 'bg-white' : 'bg-slate-50 opacity-50'}>
                      <td className="py-2 px-3 text-center">
                        <input
                          type="checkbox"
                          checked={c.enabled}
                          onChange={(e) => handleCriterionChange(idx, 'enabled', e.target.checked)}
                          className="rounded border-slate-300"
                        />
                      </td>
                      <td className="py-2 px-3 font-semibold text-slate-700">{c.section}</td>
                      <td className="py-2 px-3">
                        <div className="font-bold text-slate-900">{c.title}</div>
                        <div className="text-slate-500 text-[11px]">{c.description}</div>
                      </td>
                      <td className="py-2 px-3 font-mono text-slate-600">{c.target_devices.join(', ')}</td>
                      <td className="py-2 px-3 text-center">
                        <input
                          type="number"
                          step="0.5"
                          min="0"
                          value={c.max_points}
                          onChange={(e) => handleCriterionChange(idx, 'max_points', parseFloat(e.target.value) || 0)}
                          className="w-16 text-center font-bold border border-slate-300 rounded px-1.5 py-1"
                        />
                      </td>
                      <td className="py-2 px-3 text-center">
                        <input
                          type="number"
                          step="0.5"
                          min="0"
                          value={c.penalty_per_error ?? c.max_points}
                          onChange={(e) =>
                            handleCriterionChange(idx, 'penalty_per_error', parseFloat(e.target.value) || 0)
                          }
                          className="w-16 text-center text-red-700 border border-slate-300 rounded px-1.5 py-1"
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Add Custom Positive / Negative CLI Check */}
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-3">
            <h4 className="text-xs font-bold text-slate-800 uppercase tracking-wider flex items-center gap-1.5">
              <Plus className="w-4 h-4 text-[#396C85]" />
              Ajouter une Règle CLI Personnalisée (Présence Obligatoire ou Commande Interdite)
            </h4>
            <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
              <input
                type="text"
                placeholder="Section (ex: 7. Bonus / Sécurité)"
                value={newSection}
                onChange={(e) => setNewSection(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2"
              />
              <input
                type="text"
                placeholder="Titre du critère (ex: Bannière MOTD)"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 md:col-span-2"
              />
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  placeholder="Cibles (R1, R2)"
                  value={newTargets}
                  onChange={(e) => setNewTargets(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-3 py-2 w-full font-mono"
                />
                <input
                  type="number"
                  placeholder="Pts"
                  value={newPoints}
                  onChange={(e) => setNewPoints(Number(e.target.value))}
                  className="rounded-lg border border-slate-300 bg-white px-2 py-2 w-20 text-center font-bold"
                />
              </div>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block font-semibold text-emerald-800 mb-1">
                  Commandes obligatoires (1 regex ou commande par ligne) :
                </label>
                <textarea
                  rows={2}
                  placeholder="banner motd&#10;service password-encryption"
                  value={mustContain}
                  onChange={(e) => setMustContain(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white p-2 font-mono"
                />
              </div>
              <div>
                <label className="block font-semibold text-red-800 mb-1">
                  Commandes interdites (pénalisées si présentes) :
                </label>
                <textarea
                  rows={2}
                  placeholder="telnet&#10;no service password-encryption"
                  value={mustNotContain}
                  onChange={(e) => setMustNotContain(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white p-2 font-mono"
                />
              </div>
            </div>
            <button
              onClick={handleAddCustomCriterion}
              className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold flex items-center gap-1.5"
            >
              <Plus className="w-3.5 h-3.5" /> Ajouter ce critère au barème
            </button>
          </div>
        </div>

        {/* Footer */}
        <div className="bg-slate-100 border-t border-slate-200 px-6 py-3.5 flex items-center justify-end gap-3">
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-slate-300 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50"
          >
            Annuler
          </button>
          <button
            onClick={() => onSave(draft)}
            className="px-5 py-2 rounded-lg bg-[#27AE60] hover:bg-emerald-700 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm"
          >
            <Save className="w-4 h-4" /> Enregistrer & Recalculer toutes les Notes
          </button>
        </div>
      </div>
    </div>
  );
};

