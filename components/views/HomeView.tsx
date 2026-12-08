import React, { useEffect, useRef, useState } from 'react';
import FoodCatalog from '../catalog/FoodCatalog';
import { MealsAPI } from '../../services/api';
import { getLocalDateString } from '../../services/date';
import { View, Meal, DailyTargets, AppMessage } from '../../types';
import { gsap, useGSAP } from '../../utils/gsap';

interface HomeViewProps {
  signedIn: boolean;
  admin: boolean;
  onViewChange: (view: View) => void;
  meals: Meal[];
  dailyTargets: DailyTargets;
  latestMessage?: AppMessage;
  appMessages: AppMessage[];
}

const getRingPercent = (current: number, target: number) =>
  target > 0 ? Math.min(Math.max((current / target) * 100, 0), 100) : 0;

const formatSodiumRemaining = (val: number) => {
  const text = val > 1000 ? `${(val / 1000).toFixed(1)}g` : `${Math.round(val)}mg`;
  let sizeClass = 'text-3xl';
  if (text.length >= 6) sizeClass = 'text-lg';
  else if (text.length >= 5) sizeClass = 'text-2xl';
  return { text, sizeClass };
};

const HomeView: React.FC<HomeViewProps> = ({ signedIn, admin, onViewChange, meals, dailyTargets, latestMessage, appMessages }) => {
  const today = getLocalDateString();
  const [summary, setSummary] = useState<{ calories: number; sodium: number; purine: number }>();
  useEffect(() => {
    if (!signedIn) return;
    let active = true;
    MealsAPI.getSummary(today).then(result => {
      if (active) setSummary({
        calories: result.total_calories,
        sodium: result.total_sodium,
        purine: result.total_purine,
      });
    }).catch(() => {
      if (active) setSummary(undefined);
    });
    return () => { active = false; };
  }, [signedIn, today, meals]);

  const todayMeals = signedIn ? meals.filter(meal => meal.recordDate === today) : meals;
  const hasPending = todayMeals.some(meal => meal.pendingSync);
  const localTotals = todayMeals.reduce((acc, meal) => ({
    calories: acc.calories + meal.calories,
    sodium: acc.sodium + meal.sodium,
    purine: acc.purine + meal.purine
  }), { calories: 0, sodium: 0, purine: 0 });

  const totalConsumed = !hasPending && summary ? summary : localTotals;
  const calorieTarget = dailyTargets.recommended_calorie_target || dailyTargets.calories || 0;

  // Calculate Remaining
  const remaining = {
    calories: calorieTarget > 0 ? calorieTarget - totalConsumed.calories : 0,
    sodium: dailyTargets.sodium - totalConsumed.sodium,
    purine: dailyTargets.purine - totalConsumed.purine
  };

  const calPct = getRingPercent(totalConsumed.calories, calorieTarget);
  const sodPct = getRingPercent(totalConsumed.sodium, dailyTargets.sodium);
  const purPct = getRingPercent(totalConsumed.purine, dailyTargets.purine);

  const containerRef = useRef<HTMLDivElement>(null);
  const calArcRef = useRef<SVGCircleElement>(null);
  const sodArcRef = useRef<SVGCircleElement>(null);
  const purArcRef = useRef<SVGCircleElement>(null);
  const calRingBoxRef = useRef<HTMLDivElement>(null);
  const sodRingBoxRef = useRef<HTMLDivElement>(null);
  const purRingBoxRef = useRef<HTMLDivElement>(null);

  const calRemNumRef = useRef<HTMLParagraphElement>(null);
  const sodRemNumRef = useRef<HTMLSpanElement>(null);
  const purRemNumRef = useRef<HTMLParagraphElement>(null);
  const calConsumedRef = useRef<HTMLSpanElement>(null);
  const sodConsumedRef = useRef<HTMLSpanElement>(null);
  const purConsumedRef = useRef<HTMLSpanElement>(null);

  const prevMetricsRef = useRef({
    initialized: false,
    calPct: 0,
    sodPct: 0,
    purPct: 0,
    calRem: 0,
    sodRem: 0,
    purRem: 0,
    calConsumed: 0,
    sodConsumed: 0,
    purConsumed: 0,
  });

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        const reduceMotion = Boolean(context.conditions?.reduceMotion);
        const prev = prevMetricsRef.current;

        const animateArc = (arc: SVGCircleElement | null, fromPct: number, toPct: number, position: number, tl: gsap.core.Timeline) => {
          if (!arc) return;
          if (fromPct <= 0 && toPct <= 0) {
            gsap.set(arc, { opacity: 0, strokeDasharray: '0 9999' });
            return;
          }
          if (Math.abs(fromPct - toPct) < 0.01) {
            gsap.set(arc, { opacity: 1, drawSVG: `0% ${toPct}%` });
            return;
          }
          gsap.set(arc, { opacity: 1 });
          tl.fromTo(
            arc,
            { drawSVG: `0% ${fromPct}%` },
            {
              drawSVG: `0% ${toPct}%`,
              onComplete: () => {
                if (toPct <= 0) {
                  gsap.set(arc, { opacity: 0, strokeDasharray: '0 9999' });
                }
              },
            },
            position
          );
        };

        const applyStatic = () => {
          if (calArcRef.current) {
            if (calPct <= 0) gsap.set(calArcRef.current, { opacity: 0, strokeDasharray: '0 9999' });
            else gsap.set(calArcRef.current, { opacity: 1, drawSVG: `0% ${calPct}%` });
          }
          if (sodArcRef.current) {
            if (sodPct <= 0) gsap.set(sodArcRef.current, { opacity: 0, strokeDasharray: '0 9999' });
            else gsap.set(sodArcRef.current, { opacity: 1, drawSVG: `0% ${sodPct}%` });
          }
          if (purArcRef.current) {
            if (purPct <= 0) gsap.set(purArcRef.current, { opacity: 0, strokeDasharray: '0 9999' });
            else gsap.set(purArcRef.current, { opacity: 1, drawSVG: `0% ${purPct}%` });
          }
          if (calRemNumRef.current) calRemNumRef.current.textContent = String(Math.round(remaining.calories));
          if (sodRemNumRef.current) {
            const sodFmt = formatSodiumRemaining(remaining.sodium);
            sodRemNumRef.current.textContent = sodFmt.text;
          }
          if (purRemNumRef.current) {
            purRemNumRef.current.textContent = remaining.purine > 0 ? String(Math.round(remaining.purine)) : '超标';
          }
          if (calConsumedRef.current) calConsumedRef.current.textContent = String(Math.round(totalConsumed.calories));
          if (sodConsumedRef.current) sodConsumedRef.current.textContent = String(Math.round(totalConsumed.sodium));
          if (purConsumedRef.current) purConsumedRef.current.textContent = String(Math.round(totalConsumed.purine));
        };

        if (reduceMotion) {
          applyStatic();
        } else {
          const tl = gsap.timeline({ defaults: { duration: 0.85, ease: 'power3.out' } });

          animateArc(calArcRef.current, prev.calPct, calPct, 0, tl);
          animateArc(sodArcRef.current, prev.sodPct, sodPct, 0.08, tl);
          animateArc(purArcRef.current, prev.purPct, purPct, 0.16, tl);

          const counter = {
            calRem: prev.calRem,
            sodRem: prev.sodRem,
            purRem: prev.purRem,
            calConsumed: prev.calConsumed,
            sodConsumed: prev.sodConsumed,
            purConsumed: prev.purConsumed,
          };

          tl.to(
            counter,
            {
              calRem: remaining.calories,
              sodRem: remaining.sodium,
              purRem: remaining.purine,
              calConsumed: totalConsumed.calories,
              sodConsumed: totalConsumed.sodium,
              purConsumed: totalConsumed.purine,
              duration: 0.85,
              ease: 'power2.out',
              onUpdate: () => {
                if (calRemNumRef.current) {
                  calRemNumRef.current.textContent = String(Math.round(counter.calRem));
                }
                if (sodRemNumRef.current) {
                  sodRemNumRef.current.textContent = formatSodiumRemaining(counter.sodRem).text;
                }
                if (purRemNumRef.current) {
                  purRemNumRef.current.textContent =
                    remaining.purine > 0 ? String(Math.round(counter.purRem)) : counter.purRem > 0 ? String(Math.round(counter.purRem)) : '超标';
                }
                if (calConsumedRef.current) calConsumedRef.current.textContent = String(Math.round(counter.calConsumed));
                if (sodConsumedRef.current) sodConsumedRef.current.textContent = String(Math.round(counter.sodConsumed));
                if (purConsumedRef.current) purConsumedRef.current.textContent = String(Math.round(counter.purConsumed));
              },
              onComplete: () => {
                if (purRemNumRef.current && remaining.purine <= 0) {
                  purRemNumRef.current.textContent = '超标';
                }
              },
            },
            0
          );

          // Subtle elastic highlight if any limit is exceeded
          if (remaining.calories < 0 && calRingBoxRef.current) {
            tl.fromTo(
              calRingBoxRef.current,
              { scale: 1 },
              { scale: 1.06, duration: 0.22, yoyo: true, repeat: 1, ease: 'elastic.out(1, 0.45)', clearProps: 'transform' },
              0.55
            );
          }
          if (remaining.sodium < 0 && sodRingBoxRef.current) {
            tl.fromTo(
              sodRingBoxRef.current,
              { scale: 1 },
              { scale: 1.06, duration: 0.22, yoyo: true, repeat: 1, ease: 'elastic.out(1, 0.45)', clearProps: 'transform' },
              0.62
            );
          }
          if (remaining.purine <= 0 && purRingBoxRef.current) {
            tl.fromTo(
              purRingBoxRef.current,
              { scale: 1 },
              { scale: 1.06, duration: 0.22, yoyo: true, repeat: 1, ease: 'elastic.out(1, 0.45)', clearProps: 'transform' },
              0.69
            );
          }

          if (!prev.initialized) {
            const insightCard = containerRef.current?.querySelector('.home-insight-card');
            if (insightCard) {
              gsap.fromTo(
                insightCard,
                { y: 12, opacity: 0 },
                { y: 0, opacity: 1, duration: 0.38, delay: 0.14, ease: 'power2.out', clearProps: 'transform,opacity' }
              );
            }
          }
        }

        prevMetricsRef.current = {
          initialized: true,
          calPct,
          sodPct,
          purPct,
          calRem: remaining.calories,
          sodRem: remaining.sodium,
          purRem: remaining.purine,
          calConsumed: totalConsumed.calories,
          sodConsumed: totalConsumed.sodium,
          purConsumed: totalConsumed.purine,
        };
      });

      return () => mm.revert();
    },
    {
      scope: containerRef,
      dependencies: [
        totalConsumed.calories,
        totalConsumed.sodium,
        totalConsumed.purine,
        calorieTarget,
        dailyTargets.sodium,
        dailyTargets.purine,
      ],
    }
  );

  // Helper to determine text color based on remaining amount
  const getRemainingColor = (value: number) => {
    if (value < 0) return 'text-[#fa5c38]'; // Warning color if exceeded
    return 'text-white';
  };

  // Determine card style based on message type
  const getMessageCardStyle = (type: string) => {
    switch (type) {
      case 'WARNING':
        return {
          border: 'border-[#fa5c38]/20',
          bg: 'bg-surface-dark',
          glowColor: 'bg-[#fa5c38]/5',
          iconBg: 'bg-[#fa5c38]/10',
          iconColor: 'text-[#fa5c38]',
          icon: 'notifications_active',
          textColor: 'text-white'
        };
      case 'ADVICE':
        return {
          border: 'border-emerald-500/20',
          bg: 'bg-surface-dark',
          glowColor: 'bg-emerald-500/5',
          iconBg: 'bg-emerald-500/10',
          iconColor: 'text-emerald-500',
          icon: 'check_circle',
          textColor: 'text-white'
        };
      case 'BRIEF':
        return {
          border: 'border-mineral/20',
          bg: 'bg-surface-dark',
          glowColor: 'bg-mineral/5',
          iconBg: 'bg-mineral/10',
          iconColor: 'text-mineral',
          icon: 'article',
          textColor: 'text-white'
        };
      default:
        return {
          border: 'border-white/5',
          bg: 'bg-surface-dark',
          glowColor: 'bg-white/5',
          iconBg: 'bg-white/10',
          iconColor: 'text-white',
          icon: 'info',
          textColor: 'text-white'
        };
    }
  };

  const msgStyle = getMessageCardStyle(latestMessage?.type || 'ADVICE');
  const unreadCount = appMessages.filter(m => !m.isRead).length;
  const sodDisplay = formatSodiumRemaining(remaining.sodium);

  return (
    <div ref={containerRef} className="flex flex-col w-full h-full pb-28">
      <header className="flex items-center justify-between p-6 pb-2">
        <div className="flex items-center gap-2 text-white/80">
          <span className="material-symbols-outlined text-[28px]">landscape</span>
        </div>
        <h1 className="text-white text-xl font-serif font-bold tracking-wide flex-1 text-center">代谢分析</h1>
        <button
          onClick={() => onViewChange(View.SETTINGS)}
          className="flex items-center justify-center text-white/80 hover:text-primary transition-colors"
        >
          <span className="material-symbols-outlined">settings</span>
        </button>
      </header>

      {/* Ring Charts Section */}
      <section className="px-6 pt-8 pb-4">
        <h2 className="text-white/60 font-serif font-bold tracking-wide text-2xl mb-8 text-center">今日代谢余额</h2>
        <div className="flex justify-between items-end gap-2 px-2">

          {/* Left Ring: Calories */}
          <div className="flex flex-col items-center gap-3 flex-1">
            <div
              ref={calRingBoxRef}
              className="relative w-20 h-20 rounded-full flex items-center justify-center shadow-glow-ochre"
            >
              <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" aria-hidden="true">
                <circle cx="50" cy="50" r="44" fill="none" stroke="#1f292b" strokeWidth="8" />
                <circle
                  ref={calArcRef}
                  cx="50"
                  cy="50"
                  r="44"
                  fill="none"
                  stroke="#d9a441"
                  strokeWidth="8"
                  strokeLinecap="round"
                  strokeDasharray="0 9999"
                  opacity="0"
                  transform="rotate(-90 50 50)"
                />
              </svg>
              <div className="relative z-20 flex flex-col items-center">
                <span className="material-symbols-outlined text-ochre text-xl">local_fire_department</span>
              </div>
            </div>
            <div className="text-center">
              <p ref={calRemNumRef} className={`text-lg font-bold tracking-wide leading-tight font-serif tabular-nums ${getRemainingColor(remaining.calories)}`}>
                {Math.round(remaining.calories)}
              </p>
              <p className="text-white/50 text-xs font-bold tracking-widest font-serif">千卡</p>
            </div>
          </div>

          {/* Center Ring: Sodium (Primary) */}
          <div className="flex flex-col items-center gap-4 flex-1 -mt-4">
            <div
              ref={sodRingBoxRef}
              className="relative w-28 h-28 rounded-full flex items-center justify-center shadow-glow-cyan"
            >
              <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" aria-hidden="true">
                <circle cx="50" cy="50" r="44" fill="none" stroke="#1f292b" strokeWidth="7" />
                <circle
                  ref={sodArcRef}
                  cx="50"
                  cy="50"
                  r="44"
                  fill="none"
                  stroke="#11c4d4"
                  strokeWidth="7"
                  strokeLinecap="round"
                  strokeDasharray="0 9999"
                  opacity="0"
                  transform="rotate(-90 50 50)"
                />
              </svg>
              <div className="relative z-20 flex flex-col items-center justify-center">
                <span
                  ref={sodRemNumRef}
                  className={`${sodDisplay.sizeClass} font-bold tracking-wide font-serif tabular-nums ${getRemainingColor(remaining.sodium)}`}
                >
                  {sodDisplay.text}
                </span>
                <span className="text-white/50 text-xs font-bold tracking-widest font-serif mt-0.5">钠</span>
              </div>
            </div>
            <p className="text-[10px] text-white/30 font-serif font-bold tracking-widest">
              目标 &lt;{dailyTargets.sodium}mg
            </p>
          </div>

          {/* Right Ring: Purine */}
          <div className="flex flex-col items-center gap-3 flex-1">
            <div
              ref={purRingBoxRef}
              className="relative w-20 h-20 rounded-full flex items-center justify-center shadow-glow-purple"
            >
              <svg className="absolute inset-0 w-full h-full" viewBox="0 0 100 100" aria-hidden="true">
                <circle cx="50" cy="50" r="44" fill="none" stroke="#1f292b" strokeWidth="8" />
                <circle
                  ref={purArcRef}
                  cx="50"
                  cy="50"
                  r="44"
                  fill="none"
                  stroke="#9d4edd"
                  strokeWidth="8"
                  strokeLinecap="round"
                  strokeDasharray="0 9999"
                  opacity="0"
                  transform="rotate(-90 50 50)"
                />
              </svg>
              <div className="relative z-20 flex flex-col items-center">
                <span className="material-symbols-outlined text-purple text-xl">water_drop</span>
              </div>
            </div>
            <div className="text-center">
              <p ref={purRemNumRef} className={`text-lg font-bold tracking-wide leading-tight font-serif tabular-nums ${getRemainingColor(remaining.purine)}`}>
                {remaining.purine > 0 ? Math.round(remaining.purine) : '超标'}
              </p>
              <p className="text-white/50 text-xs font-bold tracking-widest font-serif">嘌呤(mg)</p>
            </div>
          </div>

        </div>
        <dl aria-label="当日营养摄入和建议量" className="mt-5 grid grid-cols-3 gap-2 border-t border-white/10 pt-4 text-center text-xs font-serif tracking-wide text-slate-300">
          <div><dt>能量 · 千卡</dt><dd className="font-semibold text-white font-serif tabular-nums"><span ref={calConsumedRef}>{Math.round(totalConsumed.calories)}</span> / {calorieTarget || '待计算'}</dd></div>
          <div><dt>钠 · 毫克</dt><dd className="font-semibold text-white font-serif tabular-nums"><span ref={sodConsumedRef}>{Math.round(totalConsumed.sodium)}</span> / {dailyTargets.sodium}</dd></div>
          <div><dt>嘌呤 · 毫克</dt><dd className="font-semibold text-white font-serif tabular-nums"><span ref={purConsumedRef}>{Math.round(totalConsumed.purine)}</span> / {dailyTargets.purine}</dd></div>
        </dl>
        <p className="mt-2 text-center text-xs font-serif tracking-wide text-slate-400">已摄入 / 建议量或上限{hasPending && '（含待同步记录）'}</p>
      </section>

      {signedIn ? <FoodCatalog admin={admin} /> : (
        <button
          className="mx-4 mt-2 flex items-center justify-center gap-2 rounded-2xl border border-white/10 bg-surface-dark/90 py-3.5 text-sm font-serif font-bold tracking-wide text-slate-200 hover:border-primary/40 hover:text-primary transition-all"
          onClick={() => onViewChange(View.LOGIN)}
        >
          <span className="material-symbols-outlined text-[18px] text-primary">restaurant_menu</span>
          <span>登录后查看食物目录</span>
        </button>
      )}

      <div className="relative h-px w-full my-6 bg-gradient-to-r from-transparent via-white/10 to-transparent"></div>

      {/* AI Insights Section */}
      <section className="px-4 flex flex-col gap-5">
        <div className="flex items-center justify-between px-2">
          <div className="flex items-center gap-3">
            <h3 className="text-white font-serif font-bold text-xl tracking-wide leading-none">
              AI 智能洞察
            </h3>
          </div>
          <button
            onClick={() => onViewChange(View.MESSAGES)}
            className="group flex items-center gap-1.5 text-xs text-slate-400 hover:text-white font-serif font-bold tracking-wide active:scale-95 transition-all"
            aria-label={unreadCount > 0 ? `查看洞察记录，${unreadCount} 条未读` : '查看洞察记录'}
          >
            {unreadCount > 0 && (
              <span className="min-w-5 h-5 px-1.5 rounded-full bg-primary/10 border border-primary/20 text-primary/90 flex items-center justify-center text-[10px] leading-none">
                {unreadCount}
              </span>
            )}
            <span>洞察记录</span>
            <span className="material-symbols-outlined text-[14px] text-slate-500 group-hover:text-white group-hover:translate-x-0.5 transition-transform">chevron_right</span>
          </button>
        </div>

        {/* Dynamic Insight Card based on Latest Message */}
        {latestMessage && (
          <div className={`home-insight-card group relative overflow-hidden rounded-2xl border ${msgStyle.border} p-0 shadow-lg transition-shadow duration-500 hover:shadow-2xl bg-surface-dark`}>
            {/* Background with Gradient */}
            <div className={`absolute inset-0 ${msgStyle.bg} opacity-90`}></div>
            <div className={`absolute inset-0 bg-gradient-to-br from-white/5 to-transparent opacity-50`}></div>

            {/* Glow Effect */}
            <div className={`absolute -top-10 -right-10 w-32 h-32 ${msgStyle.glowColor} rounded-full blur-[60px] opacity-60`}></div>

            <div className="relative z-10 p-5">
              {/* Header Row: Icon + Title */}
              <div className="flex items-center gap-3 mb-3">
                <div className={`w-8 h-8 rounded-lg ${msgStyle.iconBg} flex items-center justify-center ${msgStyle.iconColor} shadow-sm ring-1 ring-white/10`}>
                  <span className="material-symbols-outlined text-[20px]">{msgStyle.icon}</span>
                </div>
                <h4 className={`text-base font-bold font-serif tracking-wide ${msgStyle.textColor} flex-1 truncate`}>
                  {latestMessage.title}
                </h4>
                {/* Optional Status Indicator */}
                <div className={`w-1.5 h-1.5 rounded-full ${msgStyle.iconColor} bg-current animate-pulse opacity-80`}></div>
              </div>

              {/* Content Body */}
              <div className="pl-1">
                <p className="text-slate-300 text-sm leading-relaxed text-justify font-serif tracking-wide opacity-90">
                  {latestMessage.content}
                </p>
              </div>
            </div>
          </div>
        )}

      </section>
    </div>
  );
};

export default HomeView;
