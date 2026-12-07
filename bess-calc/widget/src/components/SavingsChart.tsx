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
import type { StrategyEconomics } from "../types";
import { dkk, num } from "../format";
import { strategyLabel, useT, type Dict } from "../i18n";

interface Props {
  strategies: StrategyEconomics[];
}

// Validated categorical palette (dataviz reference slots 1-3); the widget
// draws its own light card surface, so light-mode values always apply.
// `label` is a key into the i18n dictionary.
const SERIES = [
  { key: "selfConsumption", label: "chartSelf", color: "#2a78d6" },
  { key: "tariff", label: "chartTariff", color: "#1baf7a" },
  { key: "arbitrage", label: "chartArbitrage", color: "#eda100" },
] as const satisfies readonly { key: string; label: keyof Dict; color: string }[];

const AXIS_TEXT = "#52514e";

// Recharts drops category ticks that don't fit on one line, which hid the
// first bar's label on phones; wrap them onto several lines instead.
function WrappedTick({ x, y, payload }: { x?: number; y?: number; payload?: { value: string } }) {
  const words = String(payload?.value ?? "").split(" ");
  const lines: string[] = [];
  for (const word of words) {
    const last = lines[lines.length - 1];
    if (last && (last + " " + word).length <= 14) lines[lines.length - 1] = `${last} ${word}`;
    else lines.push(word);
  }
  return (
    <text x={x} y={y} textAnchor="middle" fill={AXIS_TEXT} fontSize={12}>
      {lines.map((line, i) => (
        <tspan key={i} x={x} dy={i === 0 ? 12 : 14}>
          {line}
        </tspan>
      ))}
    </text>
  );
}

export function SavingsChart({ strategies }: Props) {
  const t = useT();
  const data = strategies.map((s) => ({
    name: strategyLabel(t, s),
    selfConsumption: Math.max(Math.round(s.year1.savings_self_consumption_dkk), 0),
    tariff: Math.max(Math.round(s.year1.savings_tariff_avoidance_dkk), 0),
    arbitrage: Math.max(Math.round(s.year1.savings_arbitrage_dkk), 0),
  }));

  const summary =
    `${t.chartSummaryLead} ` +
    data
      .map((d) =>
        t.chartSummaryRow(d.name, dkk(d.selfConsumption), dkk(d.tariff), dkk(d.arbitrage)),
      )
      .join(" ");

  return (
    <div className="bc-chart" role="img" aria-label={summary}>
      <ResponsiveContainer width="100%" height={280}>
        <BarChart data={data} margin={{ top: 12, right: 8, bottom: 4, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e6e5e0" />
          <XAxis dataKey="name" interval={0} height={48} tick={<WrappedTick />} />
          <YAxis
            tickFormatter={(v: number) => num(v)}
            tick={{ fontSize: 12, fill: AXIS_TEXT }}
            width={52}
          />
          <Tooltip
            formatter={(value: number | string) => dkk(Number(value))}
            // Recharts colours tooltip rows with the series colour by default;
            // the green/amber series fail WCAG contrast as text on white.
            itemStyle={{ color: AXIS_TEXT }}
            cursor={{ fill: "rgba(0,0,0,0.04)" }}
          />
          <Legend
            wrapperStyle={{ fontSize: 13 }}
            formatter={(value: string) => <span style={{ color: AXIS_TEXT }}>{value}</span>}
          />
          {SERIES.map((s, i) => (
            <Bar
              key={s.key}
              dataKey={s.key}
              name={t[s.label]}
              stackId="savings"
              isAnimationActive={false}
              fill={s.color}
              stroke="#ffffff"
              strokeWidth={2}
              radius={i === SERIES.length - 1 ? [4, 4, 0, 0] : undefined}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
