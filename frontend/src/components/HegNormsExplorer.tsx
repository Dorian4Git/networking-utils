import React, { useState, useEffect } from 'react';
import { BookOpen, Search, Server, ShieldCheck } from 'lucide-react';

export const HegNormsExplorer: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const [normsData, setNormsData] = useState<any>(null);
  const [selectedRoom, setSelectedRoom] = useState<string>('FR31');
  const [customCidr, setCustomCidr] = useState<string>('10.136.8.0/26');
  const [allocResult, setAllocResult] = useState<any>(null);

  useEffect(() => {
    fetch('/api/norms')
      .then((r) => r.json())
      .then((d) => setNormsData(d));
    handleCalculateAlloc('10.136.8.0/26');
  }, []);

  const handleCalculateAlloc = (cidr: string) => {
    fetch(`/api/norms/allocate?cidr=${encodeURIComponent(cidr)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) setAllocResult(d);
      });
  };

  if (!normsData) return null;

  const roomInfo = normsData.rooms?.[selectedRoom];

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-6xl max-h-[90vh] flex flex-col overflow-hidden">
        <div className="bg-[#314B58] text-white px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <BookOpen className="w-5 h-5 text-sky-300" />
            <div>
              <h2 className="font-bold text-base">
                Référentiel Officiel Réseau & Normes d'Entreprise HEG Genève (Module 63-13 / 64-21)
              </h2>
              <p className="text-xs text-slate-300">
                Salles FR31, FR27, FR21, FR13, Réseau Fixe A00, Labo Isolé A99 (RC) & Calculateur d'Offsets (/22 à /30)
              </p>
            </div>
          </div>
          <button onClick={onClose} className="px-3 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-xs font-semibold">
            Fermer
          </button>
        </div>

        <div className="p-6 overflow-y-auto space-y-6">
          {/* Interactive Offset Calculator */}
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4">
            <h3 className="text-sm font-bold text-[#314B58] mb-2 flex items-center gap-2">
              <Search className="w-4 h-4 text-[#396C85]" />
              Calculateur Instantané de Répartition HEG par Masque (/22 à /30)
            </h3>
            <div className="flex items-center gap-2 mb-4">
              <input
                type="text"
                value={customCidr}
                onChange={(e) => setCustomCidr(e.target.value)}
                placeholder="Ex: 10.10.30.0/26 ou 172.16.1.0/25"
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-mono w-64"
              />
              <button
                onClick={() => handleCalculateAlloc(customCidr)}
                className="px-4 py-1.5 rounded-lg bg-[#396C85] hover:bg-[#314B58] text-white text-xs font-semibold"
              >
                Calculer les Plages HEG
              </button>
            </div>

            {allocResult && (
              <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 text-xs">
                {Object.entries(allocResult.categories || {}).map(([catKey, details]: [string, any]) => (
                  <div key={catKey} className="bg-white p-2.5 rounded-lg border border-slate-200">
                    <div className="font-bold text-slate-700 capitalize">{catKey.replace(/_/g, ' ')}</div>
                    <div className="font-mono font-bold text-[#396C85] mt-0.5">{details.range_str}</div>
                    <div className="text-[11px] text-slate-500">
                      {details.count} IP ({details.description})
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Room Selector & Subnets */}
          <div>
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                {Object.keys(normsData.rooms || {}).map((rCode) => (
                  <button
                    key={rCode}
                    onClick={() => setSelectedRoom(rCode)}
                    className={`px-3.5 py-1.5 rounded-lg text-xs font-bold transition ${
                      selectedRoom === rCode
                        ? 'bg-[#396C85] text-white shadow-xs'
                        : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                    }`}
                  >
                    Salle {rCode}
                  </button>
                ))}
              </div>
              {roomInfo && (
                <div className="text-xs text-slate-600 font-medium">
                  Routeurs autorisés sur A00 :{' '}
                  <span className="font-mono font-bold text-slate-900">
                    {roomInfo.authorized_router_ip_range_on_fixed_net}
                  </span>{' '}
                  | EIGRP Fixe : <strong>{roomInfo.eigrp_as_fixed}</strong> | EIGRP Isolé (RC) :{' '}
                  <strong>{roomInfo.eigrp_as_isolated}</strong>
                </div>
              )}
            </div>

            {roomInfo && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {Object.entries(roomInfo.tables || {}).map(([tableName, subnets]: [string, any]) => (
                  <div key={tableName} className="border border-slate-200 rounded-xl overflow-hidden">
                    <div className="bg-slate-100 px-3 py-2 font-bold text-xs text-slate-800 border-b border-slate-200">
                      Table {tableName}
                    </div>
                    <table className="w-full text-[11px] text-left">
                      <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                        <tr>
                          <th className="py-1.5 px-2.5">ID</th>
                          <th className="py-1.5 px-2.5">Réseau</th>
                          <th className="py-1.5 px-2.5">Passerelle</th>
                          <th className="py-1.5 px-2.5">Plage Stations DHCP</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 font-mono">
                        {subnets.map((s: any) => (
                          <tr
                            key={s.id}
                            onClick={() => {
                              setCustomCidr(`${s.network}${s.prefix}`);
                              handleCalculateAlloc(`${s.network}${s.prefix}`);
                            }}
                            className="hover:bg-sky-50 cursor-pointer"
                          >
                            <td className="py-1 px-2.5 font-bold text-[#396C85]">{s.id}</td>
                            <td className="py-1 px-2.5">
                              {s.network}
                              {s.prefix}
                            </td>
                            <td className="py-1 px-2.5">{s.router}</td>
                            <td className="py-1 px-2.5 text-slate-600">
                              {s.station_range ? `${s.station_range[0]} – ${s.station_range[1]}` : 'Interconnexion (/29)'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

