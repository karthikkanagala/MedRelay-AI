import React from "react";
import type { RiskHeatmapResponse } from "../../types";

interface RiskHeatmapTableProps {
  heatmapData: RiskHeatmapResponse;
  onSelectCell: (facilityId: string, medicineId: string) => void;
}

const SEVERITY_CELL_CLASS: Record<string, string> = {
  CRITICAL: "bg-red-600 text-white",
  HIGH: "bg-amber-400 text-slate-900",
  MEDIUM: "bg-yellow-200 text-slate-900",
  LOW: "bg-emerald-100 text-emerald-900",
};

export const RiskHeatmapTable: React.FC<RiskHeatmapTableProps> = ({ heatmapData, onSelectCell }) => (
  <div
    tabIndex={0}
    role="region"
    aria-label="15 by 30 predictive stockout risk heatmap"
    className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500"
  >
    <div className="mb-3">
      <h2 className="text-base font-bold">15 Facilities × 30 Medicines Predictive Stockout Probability (%)</h2>
      <p className="text-xs text-slate-500 dark:text-slate-400">Click or activate any cell with keyboard Enter/Space to inspect that facility-medicine forecast series.</p>
    </div>
    <table className="w-full text-[10px] border-collapse">
      <caption className="sr-only">14-day stockout probability percentage by facility and medicine</caption>
      <thead>
        <tr>
          <th scope="col" className="p-1.5 text-left sticky left-0 bg-white dark:bg-slate-900">Facility</th>
          {heatmapData.medicines.map((m) => (
            <th scope="col" key={m.medicine_id} className="p-1 font-mono" title={`${m.generic_name} ${m.strength}`}>
              {m.medicine_id}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {heatmapData.facilities.map((f) => (
          <tr key={f.facility_id}>
            <th scope="row" className="p-1.5 text-left font-mono font-bold sticky left-0 bg-white dark:bg-slate-900" title={f.name}>
              {f.facility_id}
            </th>
            {heatmapData.medicines.map((m) => {
              const cell = heatmapData.cells.find(
                (c) => c.facility_id === f.facility_id && c.medicine_id === m.medicine_id
              );
              const sev = cell?.severity || "LOW";
              const pct = Math.round((cell?.stockout_probability_14d || 0) * 100);
              const cls = SEVERITY_CELL_CLASS[sev] || SEVERITY_CELL_CLASS.LOW;
              return (
                <td key={m.medicine_id} className="p-0.5 border border-white dark:border-slate-900">
                  <button
                    type="button"
                    onClick={() => onSelectCell(f.facility_id, m.medicine_id)}
                    aria-label={`${f.facility_id} ${m.medicine_id}: ${sev}, ${pct}% 14-day stockout risk. Inspect forecast`}
                    title={`${f.facility_id} / ${m.medicine_id}: ${sev} (${pct}%)`}
                    className={`w-full py-1 px-0.5 text-center font-mono rounded-xs focus:outline-none focus:ring-2 focus:ring-offset-1 focus:ring-teal-500 ${cls}`}
                  >
                    {pct}
                  </button>
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);
