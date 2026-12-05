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

interface Props {
  strategies: StrategyEconomics[];
}

// Validated categorical palette (dataviz reference slots 1-3); the widget
// draws its own light card surface, so light-mode values always apply.
const SERIES = [
  { key: "Egetforbrug", color: "#2a78d6" },
  { key: "Tarifbesparelse", color: "#1baf7a" },
  { key: "Arbitrage", color: "#eda100" },
] as const;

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
  const data = strategies.map((s) => ({
    name: s.label_da,
    Egetforbrug: Math.max(Math.round(s.year1.savings_self_consumption_dkk), 0),
    Tarifbesparelse: Math.max(Math.round(s.year1.savings_tariff_avoidance_dkk), 0),
    Arbitrage: Math.max(Math.round(s.year1.savings_arbitrage_dkk), 0),
  }));

  const summary =
    "Søjlediagram over besparelsen i år 1. " +
    data
      .map(
        (d) =>
          `${d.name}: egetforbrug ${dkk(d.Egetforbrug)}, tarifbesparelse ${dkk(
            d.Tarifbesparelse,
          )}, arbitrage ${dkk(d.Arbitrage)}.`,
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
