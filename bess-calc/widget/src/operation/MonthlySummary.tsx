// Monthly summary: energy into the battery (from PV / from the grid) next to
// the energy it delivers, per month (bars), plus the full table (cycles, PV
// used at home, grid import/export) as the chart's table view.
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { LIGHT, type Palette } from "./colors";
import { MONTHS_DA, MONTHS_SHORT_DA, type MonthRow } from "./aggregate";

const kwh = (v: number) => `${Math.round(v).toLocaleString("da-DK")} kWh`;

interface Props {
  rows: MonthRow[];
  narrow: boolean;
  palette?: Palette;
}

export function MonthlySummary({ rows, narrow, palette = LIGHT }: Props) {
  const chartData = rows.map((r) => ({
    name: narrow ? MONTHS_SHORT_DA[r.month].slice(0, 1).toUpperCase() : MONTHS_SHORT_DA[r.month],
    full: MONTHS_DA[r.month],
    "Opladning fra sol": Math.round(r.chargePvKwh),
    "Opladning fra nettet": Math.round(r.chargeGridKwh),
    Afladning: Math.round(r.dischargeKwh),
  }));
  const hasGrid = rows.some((r) => r.chargeGridKwh >= 0.5);
  const total = rows.reduce(
    (a, r) => ({
      chargeKwh: a.chargeKwh + r.chargeKwh,
      dischargeKwh: a.dischargeKwh + r.dischargeKwh,
      cycles: a.cycles + r.cycles,
      pvSelfKwh: a.pvSelfKwh + r.pvSelfKwh,
      importKwh: a.importKwh + r.importKwh,
      exportKwh: a.exportKwh + r.exportKwh,
    }),
    { chargeKwh: 0, dischargeKwh: 0, cycles: 0, pvSelfKwh: 0, importKwh: 0, exportKwh: 0 },
  );
  return (
    <div className="bc-op-monthly">
      <div className="bc-chart">
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={chartData} margin={{ top: 8, right: 4, bottom: 0, left: 0 }} barGap={2}>
            <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={palette.grid} />
            <XAxis dataKey="name" interval={0} tick={{ fontSize: 11, fill: palette.text2 }} />
            <YAxis
              tickFormatter={(v: number) => v.toLocaleString("da-DK")}
              tick={{ fontSize: 11, fill: palette.text2 }}
              width={narrow ? 40 : 48}
              label={{
                value: "kWh",
                angle: -90,
                position: "insideLeft",
                style: { fontSize: 11, fill: palette.text2 },
              }}
            />
            {narrow ? null : (
              <Tooltip
                formatter={(value: number | string) => kwh(Number(value))}
                labelFormatter={(_, payload) => payload?.[0]?.payload?.full ?? ""}
                cursor={{ fill: "rgba(0,0,0,0.04)" }}
                itemStyle={{ color: palette.text }}
              />
            )}
            <Legend
              wrapperStyle={{ fontSize: 12 }}
              // Legend text in the text ink; the swatch carries the colour.
              formatter={(value: string) => <span style={{ color: palette.text }}>{value}</span>}
            />
            <Bar
              dataKey="Opladning fra sol"
              stackId="in"
              fill={palette.pv}
              stroke={palette.surface}
              strokeWidth={1}
              isAnimationActive={false}
              radius={hasGrid ? undefined : [3, 3, 0, 0]}
            />
            {hasGrid ? (
              <Bar
                dataKey="Opladning fra nettet"
                stackId="in"
                fill={palette.net}
                stroke={palette.surface}
                strokeWidth={1}
                isAnimationActive={false}
                radius={[3, 3, 0, 0]}
              />
            ) : null}
            <Bar
              dataKey="Afladning"
              fill={palette.battery}
              stroke={palette.surface}
              strokeWidth={1}
              isAnimationActive={false}
              radius={[3, 3, 0, 0]}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <details className="bc-details bc-op-table-details">
        <summary>Tabel pr. måned</summary>
        <div className="bc-table-wrap" tabIndex={0} role="region" aria-label="Batteriets drift pr. måned">
          <table className="bc-table bc-table--stack bc-op-table">
            <thead>
              <tr>
                <th>Måned</th>
                <th>Ind i batteriet</th>
                <th>Ud af batteriet</th>
                <th>Cyklusser</th>
                <th>Solcellestrøm brugt selv</th>
                <th>Køb fra nettet</th>
                <th>Salg til nettet</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.month}>
                  <td className="bc-cell-title">{MONTHS_DA[r.month][0].toUpperCase() + MONTHS_DA[r.month].slice(1)}</td>
                  <td data-label="Ind i batteriet">{kwh(r.chargeKwh)}</td>
                  <td data-label="Ud af batteriet">{kwh(r.dischargeKwh)}</td>
                  <td data-label="Cyklusser">{r.cycles.toLocaleString("da-DK", { maximumFractionDigits: 1 })}</td>
                  <td data-label="Solcellestrøm brugt selv">{kwh(r.pvSelfKwh)}</td>
                  <td data-label="Køb fra nettet">{kwh(r.importKwh)}</td>
                  <td data-label="Salg til nettet">{kwh(r.exportKwh)}</td>
                </tr>
              ))}
              <tr className="bc-op-total">
                <td className="bc-cell-title">Hele året</td>
                <td data-label="Ind i batteriet">{kwh(total.chargeKwh)}</td>
                <td data-label="Ud af batteriet">{kwh(total.dischargeKwh)}</td>
                <td data-label="Cyklusser">{total.cycles.toLocaleString("da-DK", { maximumFractionDigits: 0 })}</td>
                <td data-label="Solcellestrøm brugt selv">{kwh(total.pvSelfKwh)}</td>
                <td data-label="Køb fra nettet">{kwh(total.importKwh)}</td>
                <td data-label="Salg til nettet">{kwh(total.exportKwh)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
