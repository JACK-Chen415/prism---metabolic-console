import React, { useMemo, useRef, useState } from 'react';
import { gsap, useGSAP } from '../../utils/gsap';

export interface PrismQuickLogFood {
  food_name: string;
  estimated_portion: string;
  category: 'STAPLE' | 'MEAT' | 'VEG' | 'DRINK' | 'SNACK';
  nutrition: {
    calories: number;
    sodium: number;
    purine: number;
    protein?: number;
    carbs?: number;
    fat?: number;
    fiber?: number;
  };
}

export type PrismChartData = Record<string, any>;

interface PrismChartCardProps {
  chart: PrismChartData;
  onAskQuestion?: (prompt: string) => void;
  onQuickLogFood?: (food: PrismQuickLogFood) => void;
}

export function extractInlinePrismChart(content: string): {
  cleanContent: string;
  inlineChart: PrismChartData | null;
} {
  if (!content) return { cleanContent: '', inlineChart: null };
  const match = content.match(/```prism-chart\s*([\s\S]*?)```/i);
  if (!match) {
    return { cleanContent: content, inlineChart: null };
  }
  try {
    const parsed = JSON.parse(match[1].trim());
    const clean = content.replace(match[0], '').trim();
    if (parsed && typeof parsed === 'object') {
      return { cleanContent: clean, inlineChart: parsed };
    }
  } catch {
    // Ignore malformed JSON blocks from streaming partial text
  }
  return { cleanContent: content, inlineChart: null };
}

const formatNum = (val: unknown, suffix = '') => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '未知';
  const num = Number(val);
  return `${num}${suffix}`;
};

const TREND_METRICS = [
  { key: 'calories', label: '热量', unit: 'kcal', color: '#d9a441' },
  { key: 'sodium', label: '钠', unit: 'mg', color: '#11c4d4' },
  { key: 'purine', label: '嘌呤', unit: 'mg', color: '#9d4edd' },
] as const;

const RANKING_TABS = [
  { key: 'purine', label: '高嘌呤预警' },
  { key: 'sodium', label: '高钠警惕' },
  { key: 'protein', label: '高蛋白优选' },
  { key: 'fiber', label: '高膳食纤维' },
] as const;

const PrismChartCard: React.FC<PrismChartCardProps> = ({
  chart,
  onAskQuestion,
  onQuickLogFood,
}) => {
  const cardRef = useRef<HTMLDivElement>(null);
  const [trendMetric, setTrendMetric] = useState<'calories' | 'sodium' | 'purine'>('calories');
  const [activeTrendIdx, setActiveTrendIdx] = useState<number>(6);
  const [rankingTab, setRankingTab] = useState<string>(chart.default_metric || 'purine');

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        if (context.conditions?.reduceMotion || !cardRef.current) return;
        gsap.fromTo(
          cardRef.current,
          { y: 10, opacity: 0, scale: 0.985 },
          { y: 0, opacity: 1, scale: 1, duration: 0.34, ease: 'power3.out', clearProps: 'transform,opacity' }
        );
        const bars = cardRef.current.querySelectorAll('.chart-anim-bar');
        if (bars.length > 0) {
          gsap.fromTo(
            bars,
            { scaleX: 0, transformOrigin: 'left center' },
            { scaleX: 1, duration: 0.6, stagger: 0.04, ease: 'power3.out', clearProps: 'transform' }
          );
        }
        const drawLines = cardRef.current.querySelectorAll('.chart-anim-line');
        if (drawLines.length > 0) {
          gsap.fromTo(
            drawLines,
            { drawSVG: '0% 0%' },
            { drawSVG: '0% 100%', duration: 0.75, ease: 'power2.out' }
          );
        }
      });
      return () => mm.revert();
    },
    { scope: cardRef, dependencies: [chart.chart_type, trendMetric, rankingTab] }
  );

  const chartType = String(chart.chart_type || '');

  const trendSeries = useMemo(() => {
    if (chartType !== 'trend_7d') return null;
    const points: Array<Record<string, any>> = Array.isArray(chart.points) ? chart.points : [];
    const meta = TREND_METRICS.find((m) => m.key === trendMetric) || TREND_METRICS[0];
    const targetVal = Number(chart.targets?.[trendMetric] || 0);
    const values = points.map((p) => Number(p[trendMetric] || 0));
    const maxVal = Math.max(...values, targetVal * 1.15, 10);

    const w = 280;
    const h = 112;
    const padX = 14;
    const padY = 14;
    const innerW = w - padX * 2;
    const innerH = h - padY * 2;

    const coords = points.map((p, idx) => {
      const val = Number(p[trendMetric] || 0);
      const x = points.length > 1 ? padX + (idx / (points.length - 1)) * innerW : padX + innerW / 2;
      const y = padY + innerH - (val / maxVal) * innerH;
      return { x, y, val, label: p.label, date: p.date, mealCount: p.meal_count || 0 };
    });

    const linePath = coords.map((c, idx) => `${idx === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`).join(' ');
    const areaPath = coords.length
      ? `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(h - padY).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(h - padY).toFixed(1)} Z`
      : '';
    const targetY = targetVal > 0 ? padY + innerH - Math.min(targetVal / maxVal, 1) * innerH : null;

    return { meta, targetVal, coords, linePath, areaPath, targetY, w, h };
  }, [chart, chartType, trendMetric]);

  return (
    <div
      ref={cardRef}
      className="relative overflow-hidden rounded-2xl border border-primary/25 bg-[#0e1719]/95 p-4 shadow-lg"
    >
      <div className="pointer-events-none absolute -top-12 -right-10 h-28 w-28 rounded-full bg-primary/10 blur-[48px]" />

      {/* Header */}
      <div className="relative z-10 flex items-start justify-between gap-3 border-b border-white/[0.07] pb-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="material-symbols-outlined text-[16px] text-primary">monitoring</span>
            <h4 className="truncate font-serif text-sm font-bold tracking-wide text-white">
              {chart.title || '数据分析图表'}
            </h4>
          </div>
          {chart.subtitle && (
            <p className="mt-0.5 font-serif text-[11px] tracking-wide text-white/45">
              {chart.subtitle}
            </p>
          )}
        </div>
        <span className="shrink-0 rounded-full border border-primary/25 bg-primary/10 px-2 py-0.5 font-serif text-[10px] font-bold tracking-wider text-primary">
          可视化
        </span>
      </div>

      {/* 1. Today Metabolic Dashboard */}
      {chartType === 'today_metabolic' && (
        <div className="relative z-10 mt-3.5 space-y-3.5">
          <div className="space-y-2.5">
            {(chart.metrics || []).map((m: any) => {
              const barPct = Math.min(Math.max(Number(m.percent || 0), 0), 100);
              const barColor = m.exceeded ? '#fa5c38' : m.color;
              return (
                <div key={m.key} className="space-y-1">
                  <div className="flex items-center justify-between text-xs font-serif">
                    <span className="font-bold text-slate-200">{m.label}</span>
                    <span className="tabular-nums text-slate-300">
                      <strong className={m.exceeded ? 'text-[#fa5c38]' : 'text-white'}>{m.consumed}</strong>
                      <span className="text-white/40"> / {m.target} {m.unit}</span>
                      <span className="ml-1.5 text-[10px] text-white/45">({m.percent}%)</span>
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                    <div
                      className="chart-anim-bar h-full rounded-full"
                      style={{ width: `${barPct}%`, backgroundColor: barColor }}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="rounded-[12px] border border-white/[0.06] bg-white/[0.02] p-2.5">
            <div className="mb-2 flex items-center justify-between text-[11px] font-serif text-white/55">
              <span>餐次能量分布</span>
              <span>点击单餐可追问</span>
            </div>
            <div className="grid grid-cols-4 gap-1.5">
              {(chart.meal_breakdown || []).map((b: any) => (
                <button
                  key={b.meal_type}
                  type="button"
                  onClick={() =>
                    onAskQuestion?.(`分析我今天${b.label}（${b.calories} kcal，钠 ${b.sodium} mg）的营养结构是否合理`)
                  }
                  className="rounded-[10px] border border-white/[0.06] bg-background-dark/70 px-2 py-1.5 text-center transition-colors hover:border-primary/40"
                >
                  <div className="font-serif text-[10px] text-white/55">{b.label}</div>
                  <div className="mt-0.5 font-serif text-xs font-bold tabular-nums text-white">{b.calories}</div>
                  <div className="font-serif text-[9px] text-primary/75">{b.share_pct}%</div>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 2. 7-Day Trend Line Chart */}
      {chartType === 'trend_7d' && trendSeries && (
        <div className="relative z-10 mt-3 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              {TREND_METRICS.map((m) => {
                const active = trendMetric === m.key;
                return (
                  <button
                    key={m.key}
                    type="button"
                    onClick={() => setTrendMetric(m.key)}
                    className={`rounded-full border px-2.5 py-1 font-serif text-[11px] font-bold transition-colors ${
                      active
                        ? 'border-primary/45 bg-primary/15 text-primary'
                        : 'border-white/10 bg-white/[0.03] text-white/55 hover:text-white'
                    }`}
                  >
                    {m.label}
                  </button>
                );
              })}
            </div>
            <span className="font-serif text-[10px] text-white/45">
              上限 {trendSeries.targetVal} {trendSeries.meta.unit}
            </span>
          </div>

          <div className="rounded-[14px] border border-white/[0.06] bg-background-dark/65 p-2.5">
            <svg viewBox={`0 0 ${trendSeries.w} ${trendSeries.h}`} className="h-32 w-full overflow-visible">
              <defs>
                <linearGradient id={`trend-grad-${trendMetric}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={trendSeries.meta.color} stopOpacity="0.32" />
                  <stop offset="100%" stopColor={trendSeries.meta.color} stopOpacity="0.02" />
                </linearGradient>
              </defs>
              {trendSeries.targetY !== null && (
                <line
                  x1="10"
                  y1={trendSeries.targetY}
                  x2={trendSeries.w - 10}
                  y2={trendSeries.targetY}
                  stroke="rgba(255,255,255,0.2)"
                  strokeDasharray="3 3"
                  strokeWidth="1"
                />
              )}
              {trendSeries.areaPath && (
                <path d={trendSeries.areaPath} fill={`url(#trend-grad-${trendMetric})`} />
              )}
              {trendSeries.linePath && (
                <path
                  d={trendSeries.linePath}
                  fill="none"
                  stroke={trendSeries.meta.color}
                  strokeWidth="2.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="chart-anim-line"
                />
              )}
              {trendSeries.coords.map((c, idx) => {
                const isSelected = idx === activeTrendIdx;
                return (
                  <g
                    key={c.date}
                    onClick={() => setActiveTrendIdx(idx)}
                    className="cursor-pointer"
                  >
                    <circle
                      cx={c.x}
                      cy={c.y}
                      r={isSelected ? 5 : 3.2}
                      fill={isSelected ? '#ffffff' : trendSeries.meta.color}
                      stroke={trendSeries.meta.color}
                      strokeWidth="2"
                    />
                    <text
                      x={c.x}
                      y={trendSeries.h - 1}
                      textAnchor="middle"
                      fill="rgba(255,255,255,0.45)"
                      fontSize="8.5"
                    >
                      {c.label}
                    </text>
                  </g>
                );
              })}
            </svg>

            {trendSeries.coords[activeTrendIdx] && (
              <div className="mt-1 flex items-center justify-between border-t border-white/[0.06] pt-2 text-[11px] font-serif">
                <span className="text-white/60">
                  {trendSeries.coords[activeTrendIdx].date}（{trendSeries.coords[activeTrendIdx].mealCount} 笔）
                </span>
                <span className="font-bold tabular-nums text-white">
                  {trendSeries.coords[activeTrendIdx].val} {trendSeries.meta.unit}
                  {trendSeries.targetVal > 0 && trendSeries.coords[activeTrendIdx].val > trendSeries.targetVal && (
                    <span className="ml-1.5 text-[#fa5c38]">超标</span>
                  )}
                </span>
              </div>
            )}
          </div>
        </div>
      )}

      {/* 3. Macro Energy Ratio Donut & Fiber */}
      {chartType === 'macro_ratio' && (() => {
        const segments: Array<any> = chart.segments || [];
        const r = 36;
        const circumference = 2 * Math.PI * r;
        let accumulatedPct = 0;

        return (
          <div className="relative z-10 mt-3.5 space-y-3.5">
            <div className="flex items-center gap-4">
              <div className="relative h-24 w-24 shrink-0">
                <svg viewBox="0 0 100 100" className="h-full w-full -rotate-90">
                  <circle cx="50" cy="50" r={r} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="10" />
                  {segments.map((seg) => {
                    const pct = Number(seg.percent || 0);
                    const dashLen = (pct / 100) * circumference;
                    const offset = -(accumulatedPct / 100) * circumference;
                    accumulatedPct += pct;
                    if (pct <= 0) return null;
                    return (
                      <circle
                        key={seg.key}
                        cx="50"
                        cy="50"
                        r={r}
                        fill="none"
                        stroke={seg.color}
                        strokeWidth="10"
                        strokeDasharray={`${dashLen} ${circumference}`}
                        strokeDashoffset={offset}
                      />
                    );
                  })}
                </svg>
                <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
                  <span className="font-serif text-sm font-bold tabular-nums text-white">
                    {chart.total_macro_kcal || 0}
                  </span>
                  <span className="font-serif text-[9px] text-white/45">kcal</span>
                </div>
              </div>

              <div className="min-w-0 flex-1 space-y-2">
                {segments.map((seg) => (
                  <div key={seg.key} className="flex items-center justify-between gap-2 text-xs font-serif">
                    <div className="flex items-center gap-1.5 truncate">
                      <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: seg.color }} />
                      <span className="truncate text-slate-200">{seg.label}</span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5 tabular-nums">
                      <span className="font-bold text-white">{seg.percent}%</span>
                      <span className="rounded-md border border-white/10 bg-white/[0.04] px-1.5 py-0.5 text-[10px] text-white/65">
                        {seg.status}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {chart.fiber && (
              <div className="rounded-[12px] border border-white/[0.06] bg-white/[0.02] px-3 py-2">
                <div className="flex items-center justify-between text-xs font-serif">
                  <span className="text-emerald-300">膳食纤维</span>
                  <span className="tabular-nums text-white">
                    {chart.fiber.grams}g <span className="text-white/45">/ {chart.fiber.target}g ({chart.fiber.percent}%)</span>
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
                  <div
                    className="chart-anim-bar h-full rounded-full bg-emerald-400"
                    style={{ width: `${Math.min(Number(chart.fiber.percent || 0), 100)}%` }}
                  />
                </div>
              </div>
            )}
          </div>
        );
      })()}

      {/* 4. Food Comparison Radar + Bars */}
      {chartType === 'food_compare' && (() => {
        const left = chart.left || {};
        const right = chart.right || {};
        const dims: Array<any> = chart.dimensions || [];
        const cx = 80;
        const cy = 76;
        const maxR = 48;

        const polygonPoints = (field: 'left_norm' | 'right_norm') =>
          dims
            .map((d, i) => {
              const angle = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(dims.length, 1);
              const ratio = Math.max(Number(d[field] || 0), 8) / 100;
              const x = cx + Math.cos(angle) * maxR * ratio;
              const y = cy + Math.sin(angle) * maxR * ratio;
              return `${x.toFixed(1)},${y.toFixed(1)}`;
            })
            .join(' ');

        const handleLog = (foodObj: any) => {
          onQuickLogFood?.({
            food_name: foodObj.name_zh,
            estimated_portion: '100g',
            category: foodObj.meal_category || 'STAPLE',
            nutrition: {
              calories: Number(foodObj.calories || 0),
              sodium: Number(foodObj.sodium || 0),
              purine: Number(foodObj.purine || 0),
              protein: foodObj.protein ?? undefined,
              carbs: foodObj.carbs ?? undefined,
              fat: foodObj.fat ?? undefined,
              fiber: foodObj.fiber ?? undefined,
            },
          });
        };

        return (
          <div className="relative z-10 mt-3.5 space-y-3.5">
            {/* Legend + SVG Radar */}
            <div className="flex flex-col items-center gap-2 rounded-[14px] border border-white/[0.06] bg-background-dark/65 p-3">
              <div className="flex items-center gap-4 text-xs font-serif font-bold">
                <span className="flex items-center gap-1.5 text-primary">
                  <span className="h-2.5 w-2.5 rounded-full bg-primary" />
                  {left.name_zh}
                </span>
                <span className="flex items-center gap-1.5 text-ochre">
                  <span className="h-2.5 w-2.5 rounded-full bg-ochre" />
                  {right.name_zh}
                </span>
              </div>

              <svg viewBox="0 0 160 152" className="h-36 w-40">
                {[0.33, 0.66, 1].map((scale) => (
                  <polygon
                    key={scale}
                    points={dims
                      .map((_, i) => {
                        const angle = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(dims.length, 1);
                        return `${(cx + Math.cos(angle) * maxR * scale).toFixed(1)},${(cy + Math.sin(angle) * maxR * scale).toFixed(1)}`;
                      })
                      .join(' ')}
                    fill="none"
                    stroke="rgba(255,255,255,0.1)"
                    strokeWidth="0.8"
                  />
                ))}
                {dims.map((d, i) => {
                  const angle = -Math.PI / 2 + (i * 2 * Math.PI) / Math.max(dims.length, 1);
                  const lx = cx + Math.cos(angle) * (maxR + 14);
                  const ly = cy + Math.sin(angle) * (maxR + 12);
                  return (
                    <g key={d.key}>
                      <line
                        x1={cx}
                        y1={cy}
                        x2={cx + Math.cos(angle) * maxR}
                        y2={cy + Math.sin(angle) * maxR}
                        stroke="rgba(255,255,255,0.08)"
                        strokeWidth="0.8"
                      />
                      <text x={lx} y={ly} textAnchor="middle" dominantBaseline="middle" fill="rgba(255,255,255,0.65)" fontSize="8.5">
                        {d.label}
                      </text>
                    </g>
                  );
                })}
                <polygon points={polygonPoints('left_norm')} fill="rgba(17,196,212,0.22)" stroke="#11c4d4" strokeWidth="1.6" />
                <polygon points={polygonPoints('right_norm')} fill="rgba(217,164,65,0.2)" stroke="#d9a441" strokeWidth="1.6" />
              </svg>
            </div>

            {/* Side-by-side Dimension Bars */}
            <div className="space-y-2">
              {dims.map((d) => (
                <div key={d.key} className="space-y-1">
                  <div className="flex items-center justify-between text-[11px] font-serif">
                    <span className={d.winner === 'left' ? 'font-bold text-primary' : 'text-slate-300'}>
                      {formatNum(d.left_value, d.unit)}
                    </span>
                    <span className="text-white/50">{d.label}</span>
                    <span className={d.winner === 'right' ? 'font-bold text-ochre' : 'text-slate-300'}>
                      {formatNum(d.right_value, d.unit)}
                    </span>
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <div className="flex h-1.5 justify-end overflow-hidden rounded-full bg-white/[0.06]">
                      <div className="h-full rounded-full bg-primary" style={{ width: `${d.left_norm}%` }} />
                    </div>
                    <div className="flex h-1.5 justify-start overflow-hidden rounded-full bg-white/[0.06]">
                      <div className="h-full rounded-full bg-ochre" style={{ width: `${d.right_norm}%` }} />
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {onQuickLogFood && (
              <div className="grid grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => handleLog(left)}
                  className="rounded-[10px] border border-primary/30 bg-primary/10 px-2.5 py-1.5 font-serif text-[11px] font-bold text-primary transition-colors hover:bg-primary/20"
                >
                  + 记 100g {left.name_zh}
                </button>
                <button
                  type="button"
                  onClick={() => handleLog(right)}
                  className="rounded-[10px] border border-ochre/30 bg-ochre/10 px-2.5 py-1.5 font-serif text-[11px] font-bold text-ochre transition-colors hover:bg-ochre/20"
                >
                  + 记 100g {right.name_zh}
                </button>
              </div>
            )}
          </div>
        );
      })()}

      {/* 5. Risk & Benefit Food Ranking */}
      {chartType === 'risk_ranking' && (() => {
        const rankings = chart.rankings || {};
        const activeGroup = rankings[rankingTab] || rankings.purine || { items: [], unit: '', color: '#11c4d4' };
        return (
          <div className="relative z-10 mt-3 space-y-3">
            <div className="flex flex-wrap gap-1.5">
              {RANKING_TABS.map((t) => {
                const active = rankingTab === t.key;
                return (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => setRankingTab(t.key)}
                    className={`rounded-full border px-2.5 py-1 font-serif text-[11px] font-bold transition-colors ${
                      active
                        ? 'border-primary/45 bg-primary/15 text-primary'
                        : 'border-white/10 bg-white/[0.03] text-white/55 hover:text-white'
                    }`}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>

            <div className="space-y-2">
              {(activeGroup.items || []).map((item: any, idx: number) => (
                <button
                  key={item.food_code}
                  type="button"
                  onClick={() =>
                    onAskQuestion?.(`结合我的健康档案，我能吃「${item.name_zh}」吗？建议吃多少？`)
                  }
                  className="w-full rounded-[10px] border border-white/[0.05] bg-background-dark/60 px-2.5 py-2 text-left transition-colors hover:border-primary/35"
                >
                  <div className="flex items-center justify-between text-xs font-serif">
                    <span className="flex items-center gap-1.5 text-white">
                      <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-white/[0.06] text-[10px] text-white/60">
                        {idx + 1}
                      </span>
                      <span className="font-bold">{item.name_zh}</span>
                    </span>
                    <span className="font-bold tabular-nums text-slate-200">
                      {item.value} <span className="text-[10px] font-normal text-white/45">{activeGroup.unit}</span>
                    </span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-white/[0.05]">
                    <div
                      className="chart-anim-bar h-full rounded-full"
                      style={{ width: `${item.percent}%`, backgroundColor: activeGroup.color }}
                    />
                  </div>
                </button>
              ))}
            </div>
          </div>
        );
      })()}

      {/* 6. Custom Generic Bar Chart from Cloud Model */}
      {chartType === 'bar' && Array.isArray(chart.items) && (
        <div className="relative z-10 mt-3.5 space-y-2">
          {(() => {
            const maxV = Math.max(...chart.items.map((x: any) => Number(x.value || 0)), 1);
            return chart.items.map((item: any, idx: number) => {
              const pct = Math.min(Math.max((Number(item.value || 0) / maxV) * 100, 0), 100);
              return (
                <div key={`${item.label}-${idx}`} className="space-y-1">
                  <div className="flex items-center justify-between text-xs font-serif">
                    <span className="text-slate-200">{item.label}</span>
                    <span className="font-bold tabular-nums text-white">
                      {item.value} {item.unit || ''}
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                    <div
                      className="chart-anim-bar h-full rounded-full"
                      style={{ width: `${pct}%`, backgroundColor: item.color || '#11c4d4' }}
                    />
                  </div>
                </div>
              );
            });
          })()}
        </div>
      )}

      {chart.summary && (
        <p className="relative z-10 mt-3 border-t border-white/[0.07] pt-2.5 font-serif text-xs leading-relaxed text-slate-300">
          {chart.summary}
        </p>
      )}
    </div>
  );
};

export default PrismChartCard;
