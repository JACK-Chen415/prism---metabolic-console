import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { View, AppMessage } from '../../types';
import { Flip, gsap, useGSAP } from '../../utils/gsap';

interface MessageViewProps {
  onViewChange: (view: View) => void;
  messages: AppMessage[];
  onMarkAllRead?: () => void;
}

type TabType = 'ALL' | 'WARNING' | 'ADVICE' | 'BRIEF';

const INSIGHT_CATEGORY_LABELS: Record<string, string> = {
  MISSING_MEAL: '规律进餐提醒',
  CALORIES: '热量均衡分析',
  SODIUM: '钠摄入监测',
  PURINE: '嘌呤水平监测',
  MACRO_BALANCE: '三大营养素配比',
  FIBER: '膳食纤维分析',
  CONDITION_CAUTION: '健康档案与忌口核查',
  POSITIVE_FEEDBACK: '今日饮食表现',
};

const formatAttribution = (attribution?: string): string => {
  if (!attribution) return '';
  if (!attribution.startsWith('smart-insights:')) {
    return attribution;
  }
  const parts = attribution.split('|');
  const fields: Record<string, string> = {};
  for (const part of parts) {
    const idx = part.indexOf('=');
    if (idx > 0) {
      fields[part.slice(0, idx)] = part.slice(idx + 1);
    }
  }
  const categoryLabel = fields.category ? (INSIGHT_CATEGORY_LABELS[fields.category] || '营养分析') : '营养分析';
  return fields.date ? `智能代谢评估 · ${categoryLabel} · ${fields.date}` : `智能代谢评估 · ${categoryLabel}`;
};

const MessageView: React.FC<MessageViewProps> = ({ onViewChange, messages, onMarkAllRead }) => {
  const [activeTab, setActiveTab] = useState<TabType>('ALL');
  const rootRef = useRef<HTMLDivElement>(null);
  const tabBarRef = useRef<HTMLDivElement>(null);
  const tabFlipStateRef = useRef<Flip.FlipState | null>(null);
  const reduceMotionRef = useRef(false);

  // 进入消息页时自动标记全部已读
  useEffect(() => {
    if (onMarkAllRead) {
      onMarkAllRead();
    }
  }, []);

  const filteredMessages = activeTab === 'ALL'
    ? messages
    : messages.filter(m => m.type === activeTab);

  const handleSelectTab = (tab: TabType) => {
    if (tab !== activeTab && tabBarRef.current && !reduceMotionRef.current) {
      const target = tabBarRef.current.querySelectorAll('[data-flip-id="msg-tab-indicator"]');
      if (target.length > 0) {
        tabFlipStateRef.current = Flip.getState(target);
      }
    }
    setActiveTab(tab);
  };

  useLayoutEffect(() => {
    const state = tabFlipStateRef.current;
    tabFlipStateRef.current = null;
    if (!state || !tabBarRef.current || reduceMotionRef.current) return;
    const target = tabBarRef.current.querySelectorAll('[data-flip-id="msg-tab-indicator"]');
    if (target.length === 0) return;

    const ctx = gsap.context(() => {
      Flip.from(state, {
        targets: target,
        duration: 0.34,
        ease: 'power3.out',
        simple: true,
        clearProps: 'transform',
      });
    }, tabBarRef);

    return () => ctx.revert();
  }, [activeTab]);

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        const reduceMotion = Boolean(context.conditions?.reduceMotion);
        reduceMotionRef.current = reduceMotion;
        const cards = rootRef.current?.querySelectorAll('.insight-msg-card');
        if (!cards || cards.length === 0 || reduceMotion) return;
        gsap.fromTo(
          Array.from(cards).slice(0, 12),
          { y: 10, opacity: 0 },
          {
            y: 0,
            opacity: 1,
            duration: 0.3,
            stagger: 0.035,
            ease: 'power2.out',
            clearProps: 'transform,opacity',
          }
        );
      });
      return () => mm.revert();
    },
    { scope: rootRef, dependencies: [activeTab, filteredMessages.length] }
  );

  const getTabLabel = (tab: TabType) => {
    switch (tab) {
      case 'ALL': return '全部';
      case 'WARNING': return '预警';
      case 'ADVICE': return '建议';
      case 'BRIEF': return '简报';
    }
  };

  const getTypeStyles = (type: string) => {
    switch (type) {
      case 'WARNING':
        return {
          border: 'border-[#fa5c38]',
          iconBg: 'bg-[#fa5c38]/10',
          iconColor: 'text-[#fa5c38]',
          icon: 'notifications_active'
        };
      case 'ADVICE':
        return {
          border: 'border-emerald-500',
          iconBg: 'bg-emerald-500/10',
          iconColor: 'text-emerald-500',
          icon: 'water_drop'
        };
      case 'BRIEF':
        return {
          border: 'border-mineral',
          iconBg: 'bg-mineral/10',
          iconColor: 'text-mineral',
          icon: 'article'
        };
      default:
        return {
          border: 'border-white',
          iconBg: 'bg-white/10',
          iconColor: 'text-white',
          icon: 'info'
        };
    }
  };

  return (
    <div ref={rootRef} className="flex flex-col w-full h-full pb-20">
      {/* Header Area */}
      <div className="relative sticky top-0 z-20 pt-4 bg-gradient-to-b from-[#080c0d] via-[#0d1416] to-[#0d1416]/95 backdrop-blur-sm border-b border-white/5">

        {/* Top Nav & Title */}
        <div className="px-6 pb-4 flex items-start justify-between">
          <div className="flex items-center gap-4">
            <button
              onClick={() => onViewChange(View.HOME)}
              className="w-8 h-8 flex items-center justify-center rounded-full hover:bg-white/5 transition-colors -ml-2"
            >
              <span className="material-symbols-outlined text-white/80">arrow_back</span>
            </button>
            <div className="flex flex-col">
              <h1 className="text-white text-xl font-bold font-serif tracking-widest leading-none">
                AI 洞察记录
              </h1>
              <span className="text-[11px] text-primary/50 font-serif tracking-[0.22em] mt-1">智能代谢洞察归档</span>
            </div>
          </div>
        </div>

        {/* Tabs with Mountain Silhouette Indicator */}
        <div ref={tabBarRef} className="flex items-end justify-between px-6 mt-2 relative">
          {(['ALL', 'WARNING', 'ADVICE', 'BRIEF'] as TabType[]).map((tab) => {
            const isActive = activeTab === tab;
            return (
              <button
                key={tab}
                onClick={() => handleSelectTab(tab)}
                className={`relative pb-3 px-2 flex flex-col items-center transition-colors duration-300 ${isActive ? 'text-white' : 'text-white/40 hover:text-white/60'}`}
              >
                <span className={`text-sm font-serif tracking-widest ${isActive ? 'font-bold' : 'font-medium'}`}>
                  {getTabLabel(tab)}
                </span>

                {/* Mountain Silhouette SVG for Active Tab */}
                {isActive && (
                  <div
                    data-flip-id="msg-tab-indicator"
                    className="absolute bottom-0 left-0 right-0 h-[6px] text-primary w-full flex justify-center overflow-hidden"
                  >
                    <svg viewBox="0 0 40 6" className="w-10 h-full fill-current opacity-80" preserveAspectRatio="none">
                      <path d="M0,6 L40,6 L35,2 C30,0 25,4 20,2 C15,0 10,4 5,2 L0,6 Z" />
                    </svg>
                  </div>
                )}
              </button>
            );
          })}
          {/* Bottom Line for entire tab bar */}
          <div className="absolute bottom-0 left-0 right-0 h-px bg-white/5 pointer-events-none"></div>
        </div>
      </div>

      {/* Insight Archive List - "Book Slips" */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4">
        {filteredMessages.map((msg) => {
          const styles = getTypeStyles(msg.type);
          return (
            <div
              key={msg.id}
              className="insight-msg-card group relative bg-[#162624]/90 border border-white/5 rounded-lg overflow-hidden backdrop-blur-sm shadow-lg transition-transform active:scale-[0.99]"
            >
              {/* Rice Paper Texture Overlay */}
              <div className="absolute inset-0 opacity-[0.03] pointer-events-none bg-white"></div>

              <div className="flex h-full">
                {/* Left Colored Bar */}
                <div className={`w-1.5 ${styles.border.replace('border', 'bg')} opacity-80`}></div>

                <div className="flex-1 p-5 pl-4">
                  {/* Card Header */}
                  <div className="flex justify-between items-start mb-3">
                    <div className="flex items-center gap-3">
                      <div className={`w-8 h-8 rounded-full ${styles.iconBg} flex items-center justify-center border border-white/5`}>
                        <span className={`material-symbols-outlined ${styles.iconColor} text-lg`}>{styles.icon}</span>
                      </div>
                      <h3 className="text-white text-lg font-bold font-serif tracking-wide">{msg.title}</h3>
                    </div>
                    <span className="text-white/30 text-xs font-serif tracking-wider font-light">{msg.time}</span>
                  </div>

                  {/* Content */}
                  <div className="pl-11">
                    <p className="text-slate-300 text-sm leading-relaxed font-serif text-justify">
                      {msg.content}
                    </p>

                    {/* Attribution */}
                    {msg.attribution && (
                      <p className="mt-3 text-[11px] text-slate-400 font-serif border-l-2 border-primary/30 pl-2 leading-tight">
                        {formatAttribution(msg.attribution)}
                      </p>
                    )}
                  </div>
                </div>
              </div>
            </div>
          );
        })}

        {filteredMessages.length === 0 ? (
          <div className="py-12 flex flex-col items-center justify-center text-center border border-dashed border-white/10 rounded-2xl bg-white/5">
            <span className="material-symbols-outlined text-white/20 text-4xl mb-2">history</span>
            <p className="text-sm text-slate-500 font-serif font-bold tracking-wide">暂无此类洞察</p>
            <p className="text-[11px] text-slate-600 font-serif mt-1">记录仅展示后端真实生成或同步的数据</p>
          </div>
        ) : (
          <div className="py-8 flex justify-center opacity-30">
            <span className="text-xs font-serif text-slate-500 tracking-[0.5em]">— 完 —</span>
          </div>
        )}
      </div>
    </div>
  );
};

export default MessageView;
