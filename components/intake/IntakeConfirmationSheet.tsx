import React, { useRef } from 'react';
import { IntakeCandidate, IntakeDraftSession, FoodCategory } from '../../types';
import { Draggable, gsap, useGSAP } from '../../utils/gsap';

interface IntakeConfirmationSheetProps {
  session: IntakeDraftSession;
  isSubmitting: boolean;
  error?: string | null;
  reevaluatingDraftIds?: string[];
  staleEvaluationDraftIds?: string[];
  onClose: () => void;
  onChangeCandidate: (draftId: string, patch: Partial<IntakeCandidate>) => void;
  onDeleteCandidate: (draftId: string) => void;
  onAddCandidate: () => void;
  onReevaluateCandidate?: (draftId: string) => void;
  onConfirm: () => void;
}

const MEAL_OPTIONS: Array<{ value: IntakeCandidate['meal_type']; label: string }> = [
  { value: 'BREAKFAST', label: '早餐' },
  { value: 'LUNCH', label: '午餐' },
  { value: 'DINNER', label: '晚餐' },
  { value: 'SNACK', label: '加餐' },
];

const CATEGORY_OPTIONS: Array<{ value: FoodCategory; label: string }> = [
  { value: 'STAPLE', label: '主食' },
  { value: 'MEAT', label: '蛋白' },
  { value: 'VEG', label: '蔬果' },
  { value: 'DRINK', label: '饮品' },
  { value: 'SNACK', label: '零食' },
];

const UNIT_OPTIONS = ['份', '个', '碗', '杯', '根', 'g', 'ml', '包', '瓶', '听', '块'];

const levelClassMap: Record<string, string> = {
  AVOID: 'text-red-300 border-red-400/30 bg-red-500/10',
  LIMIT: 'text-amber-200 border-amber-300/30 bg-amber-500/10',
  CONDITIONAL: 'text-sky-200 border-sky-300/30 bg-sky-500/10',
  MODERATE: 'text-emerald-200 border-emerald-300/30 bg-emerald-500/10',
  RECOMMEND: 'text-emerald-200 border-emerald-300/30 bg-emerald-500/10',
  INSUFFICIENT: 'text-slate-300 border-white/10 bg-white/5',
};

const levelLabelMap: Record<string, string> = {
  AVOID: '避免',
  LIMIT: '限量',
  CONDITIONAL: '条件食用',
  MODERATE: '适量',
  RECOMMEND: '推荐',
  INSUFFICIENT: '信息不足',
};

const fieldLabelMap: Record<string, string> = {
  amount: '份量',
  normalized_amount: '份量',
  calories: '热量',
  sodium: '钠',
  purine: '嘌呤',
  protein: '蛋白质',
  carbs: '碳水',
  fat: '脂肪',
  fiber: '膳食纤维',
  sugar: '糖',
};

const originLabelMap: Record<string, string> = {
  LOCAL_RULE: '本地规则',
  LOCAL_KNOWLEDGE: '本地知识库',
  CLOUD_SUPPLEMENT: '云端补充',
  MIXED: '混合来源',
};

const sourceLabelMap: Record<IntakeCandidate['source'], string> = {
  voice: '语音',
  photo: '拍照',
  ai_quick_log: 'AI',
};

const getLevelLabel = (level?: IntakeCandidate['recommendation_level']) => {
  if (!level) return '待评估';
  return levelLabelMap[level] || '待评估';
};

const formatFieldLabel = (field: string) => fieldLabelMap[field] || field;

const summarizeFields = (fields: string[], emptyText: string) => {
  if (fields.length === 0) return emptyText;
  const visibleFields = fields.slice(0, 2).map(formatFieldLabel).join('、');
  return fields.length > 2 ? `${visibleFields}等${fields.length}项` : visibleFields;
};

const IntakeConfirmationSheet: React.FC<IntakeConfirmationSheetProps> = ({
  session,
  isSubmitting,
  error,
  reevaluatingDraftIds = [],
  staleEvaluationDraftIds = [],
  onClose,
  onChangeCandidate,
  onDeleteCandidate,
  onAddCandidate,
  onReevaluateCandidate,
  onConfirm,
}) => {
  const sourceLabel = session.source === 'voice' ? '语音候选' : session.source === 'photo' ? '拍照候选' : 'AI候选';
  const staleCandidates = session.candidates.filter((candidate) => staleEvaluationDraftIds.includes(candidate.draft_id));
  const staleCandidateNames = staleCandidates
    .map((candidate) => candidate.food_name.trim())
    .filter(Boolean);
  const staleReason = staleEvaluationDraftIds.length > 0
    ? `${staleEvaluationDraftIds.length}条候选修改后尚未重新评估${staleCandidateNames.length > 0 ? `：${staleCandidateNames.slice(0, 3).join('、')}` : ''}${staleCandidateNames.length > 3 ? '等' : ''}`
    : '';

  const backdropRef = useRef<HTMLDivElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  const dragHandleRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      let draggables: Draggable[] = [];

      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        const reduceMotion = Boolean(context.conditions?.reduceMotion);
        if (!reduceMotion) {
          const tl = gsap.timeline();
          if (backdropRef.current) {
            tl.fromTo(backdropRef.current, { opacity: 0 }, { opacity: 1, duration: 0.22, ease: 'power1.out' }, 0);
          }
          if (sheetRef.current) {
            tl.fromTo(
              sheetRef.current,
              { y: 44, scale: 0.98, opacity: 0 },
              { y: 0, scale: 1, opacity: 1, duration: 0.36, ease: 'power3.out', clearProps: 'opacity,scale' },
              0.02
            );
          }
          const cards = sheetRef.current?.querySelectorAll('.intake-candidate-card');
          if (cards && cards.length > 0) {
            tl.fromTo(
              Array.from(cards).slice(0, 8),
              { y: 12, opacity: 0 },
              { y: 0, opacity: 1, duration: 0.28, stagger: 0.04, ease: 'power2.out', clearProps: 'transform,opacity' },
              0.12
            );
          }
        }

        if (sheetRef.current && dragHandleRef.current) {
          draggables = Draggable.create(sheetRef.current, {
            type: 'y',
            trigger: dragHandleRef.current,
            bounds: { minY: 0, maxY: 280 },
            edgeResistance: 0.65,
            onDrag() {
              if (backdropRef.current) {
                const progress = Math.min(Math.max(this.y / 220, 0), 1);
                backdropRef.current.style.opacity = String(1 - progress * 0.65);
              }
            },
            onDragEnd() {
              if (this.y > 95) {
                gsap.to(sheetRef.current, {
                  y: 260,
                  opacity: 0,
                  duration: reduceMotion ? 0 : 0.22,
                  ease: 'power2.in',
                  onComplete: () => onCloseRef.current(),
                });
                if (backdropRef.current) {
                  gsap.to(backdropRef.current, { opacity: 0, duration: reduceMotion ? 0 : 0.2 });
                }
              } else {
                gsap.to(sheetRef.current, { y: 0, duration: reduceMotion ? 0 : 0.32, ease: 'back.out(1.4)' });
                if (backdropRef.current) {
                  gsap.to(backdropRef.current, { opacity: 1, duration: reduceMotion ? 0 : 0.2 });
                }
              }
            },
          });
        }
      });

      return () => {
        draggables.forEach((d) => d.kill());
        mm.revert();
      };
    },
    { scope: backdropRef, dependencies: [] }
  );

  return (
    <div ref={backdropRef} className="fixed inset-0 z-[90] bg-black/80 backdrop-blur-sm px-4 pt-[calc(16px_+_env(safe-area-inset-top))] pb-[calc(120px_+_env(safe-area-inset-bottom))] flex items-end justify-center">
      <div ref={sheetRef} className="w-full max-w-md max-h-full min-h-0 rounded-3xl border border-white/10 bg-[#101719] shadow-2xl overflow-hidden flex flex-col">
        <div ref={dragHandleRef} className="shrink-0 px-5 pt-2.5 pb-4 border-b border-white/10 bg-[#101719]/95 backdrop-blur cursor-grab active:cursor-grabbing select-none">
          <div className="mx-auto mb-2.5 h-1 w-10 rounded-full bg-white/15" aria-hidden="true" />
          <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[11px] uppercase tracking-[0.25em] text-primary/80 font-bold">{sourceLabel}</div>
            <h3 className="text-white text-lg font-serif font-bold tracking-wide mt-1">确认后写入生命日志</h3>
            <p className="text-slate-400 text-xs mt-1 font-serif tracking-wide leading-relaxed max-h-10 overflow-y-auto pr-1">
              {session.raw_input_text || session.raw_summary || '请核对候选项后再正式记账。'}
            </p>
          </div>
          <button
            onClick={onClose}
            className="w-9 h-9 rounded-full flex items-center justify-center text-slate-400 hover:text-white hover:bg-white/5 transition-colors shrink-0"
          >
            <span className="material-symbols-outlined">close</span>
          </button>
          </div>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-4 py-4 space-y-4 scroll-pb-28">
          {session.summary_warning && (
            <div className="rounded-2xl border border-amber-300/20 bg-amber-500/10 px-4 py-3 text-xs text-amber-100 leading-relaxed font-serif tracking-wide">
              {session.summary_warning}
            </div>
          )}

          {error && (
            <div className="rounded-2xl border border-red-400/20 bg-red-500/10 px-4 py-3 text-xs text-red-100 leading-relaxed font-serif tracking-wide">
              {error}
            </div>
          )}

          {session.candidates.map((candidate) => {
            const levelClass = levelClassMap[candidate.recommendation_level || 'INSUFFICIENT'] || levelClassMap.INSUFFICIENT;
            const levelLabel = getLevelLabel(candidate.recommendation_level);
            const isReevaluating = reevaluatingDraftIds.includes(candidate.draft_id);
            const isEvaluationStale = staleEvaluationDraftIds.includes(candidate.draft_id);
            const estimateSummary = summarizeFields(candidate.estimated_fields, '无估算项');
            const warningSummary = candidate.warnings.length > 0 ? `${candidate.warnings.length}条提醒` : '无风险提醒';
            const citationSummary = candidate.citations.length > 0 ? `${candidate.citations.length}个来源` : '无规则来源';
            const sourceSummary = `${sourceLabelMap[candidate.source]} · ${originLabelMap[candidate.origin] || '来源待确认'}`;
            return (
              <div key={candidate.draft_id} className="intake-candidate-card rounded-2xl border border-white/10 bg-white/[0.03] p-3.5 sm:p-4 space-y-3.5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-white text-base font-serif font-bold tracking-wide leading-snug truncate">
                      {candidate.food_name.trim() || '未命名候选'}
                    </p>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className={`inline-flex px-2 py-0.5 rounded-full border text-[10px] font-bold tracking-wide ${levelClass}`}>
                        {levelLabel}
                      </span>
                      <span className="inline-flex px-2 py-0.5 rounded-full border border-white/10 bg-white/5 text-[10px] text-slate-300 font-bold tracking-wide">
                        置信度 {Math.round((candidate.confidence || 0) * 100)}%
                      </span>
                      {candidate.local_rule_hit && (
                        <span className="inline-flex px-2 py-0.5 rounded-full border border-primary/20 bg-primary/10 text-[10px] text-primary font-bold tracking-wide">
                          命中本地规则
                        </span>
                      )}
                      {isReevaluating && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full border border-primary/20 bg-primary/10 text-[10px] text-primary font-bold tracking-wide">
                          <span className="material-symbols-outlined text-[12px] animate-spin">sync</span>
                          重新评估中
                        </span>
                      )}
                      {isEvaluationStale && !isReevaluating && (
                        <span className="inline-flex px-2 py-0.5 rounded-full border border-amber-300/30 bg-amber-500/10 text-[10px] text-amber-100 font-bold tracking-wide">
                          已修改待评估
                        </span>
                      )}
                    </div>
                    <p className="text-slate-400 text-[11px] mt-1.5 font-serif tracking-wide leading-relaxed">
                      {candidate.matched_disease_codes.length > 0 ? `命中病种：${candidate.matched_disease_codes.join('、')}` : '本地病种规则未命中'}
                    </p>
                  </div>
                  <div className="shrink-0 flex items-center gap-1">
                    {onReevaluateCandidate && (
                      <button
                        onClick={() => onReevaluateCandidate(candidate.draft_id)}
                        disabled={isSubmitting || isReevaluating || !candidate.food_name.trim()}
                        className="h-8 rounded-full border border-white/10 bg-white/5 px-2 inline-flex items-center gap-1 text-[11px] text-slate-300 hover:text-primary hover:border-primary/30 hover:bg-primary/10 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                        title="重新评估本地饮食规则"
                      >
                        <span className={`material-symbols-outlined text-[16px] ${isReevaluating ? 'animate-spin' : ''}`}>sync</span>
                        <span>{isReevaluating ? '评估中' : '重新评估'}</span>
                      </button>
                    )}
                    <button
                      onClick={() => onDeleteCandidate(candidate.draft_id)}
                      className="w-8 h-8 rounded-full flex items-center justify-center text-slate-500 hover:text-red-300 hover:bg-red-500/10 transition-colors"
                    >
                      <span className="material-symbols-outlined text-[18px]">delete</span>
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div className="rounded-xl border border-white/5 bg-black/20 px-3 py-2">
                    <p className="text-[10px] text-slate-500 font-serif font-bold tracking-wide">估算</p>
                    <p className="text-xs text-slate-200 font-serif tracking-wide mt-1 leading-snug">{estimateSummary}</p>
                  </div>
                  <div className={`rounded-xl border px-3 py-2 ${candidate.warnings.length > 0 ? 'border-red-400/20 bg-red-500/10' : 'border-white/5 bg-black/20'}`}>
                    <p className={`text-[10px] font-serif font-bold tracking-wide ${candidate.warnings.length > 0 ? 'text-red-200' : 'text-slate-500'}`}>提醒</p>
                    <p className={`text-xs font-serif tracking-wide mt-1 leading-snug ${candidate.warnings.length > 0 ? 'text-red-100' : 'text-slate-200'}`}>{warningSummary}</p>
                  </div>
                  <div className="rounded-xl border border-white/5 bg-black/20 px-3 py-2">
                    <p className="text-[10px] text-slate-500 font-serif font-bold tracking-wide">来源</p>
                    <p className="text-xs text-slate-200 font-serif tracking-wide mt-1 leading-snug">{sourceSummary}</p>
                  </div>
                  <div className="rounded-xl border border-white/5 bg-black/20 px-3 py-2">
                    <p className="text-[10px] text-slate-500 font-serif font-bold tracking-wide">依据</p>
                    <p className="text-xs text-slate-200 font-serif tracking-wide mt-1 leading-snug">{citationSummary}</p>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="col-span-2">
                    <label className="text-[11px] text-slate-500 font-serif font-bold tracking-wide block mb-1">食物名称</label>
                    <input
                      value={candidate.food_name}
                      onChange={(e) => onChangeCandidate(candidate.draft_id, { food_name: e.target.value })}
                      className="w-full bg-black/20 border border-white/10 rounded-xl px-3 py-2.5 text-white text-sm outline-none focus:border-primary/40 transition-colors font-serif tracking-wide"
                    />
                  </div>

                  <div>
                    <label className="text-[11px] text-slate-500 font-serif font-bold tracking-wide block mb-1">餐次</label>
                    <select
                      value={candidate.meal_type}
                      onChange={(e) => onChangeCandidate(candidate.draft_id, { meal_type: e.target.value as IntakeCandidate['meal_type'] })}
                      className="w-full bg-black/20 border border-white/10 rounded-xl px-3 py-2.5 text-white text-sm outline-none focus:border-primary/40 transition-colors font-serif tracking-wide"
                    >
                      {MEAL_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="text-[11px] text-slate-500 font-serif font-bold tracking-wide block mb-1">分类</label>
                    <select
                      value={candidate.category}
                      onChange={(e) => onChangeCandidate(candidate.draft_id, { category: e.target.value as FoodCategory })}
                      className="w-full bg-black/20 border border-white/10 rounded-xl px-3 py-2.5 text-white text-sm outline-none focus:border-primary/40 transition-colors font-serif tracking-wide"
                    >
                      {CATEGORY_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>{option.label}</option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="text-[11px] text-slate-500 font-serif font-bold tracking-wide block mb-1">份量</label>
                    <input
                      type="number"
                      min="0"
                      step="0.1"
                      value={candidate.normalized_amount ?? ''}
                      onChange={(e) => onChangeCandidate(candidate.draft_id, {
                        normalized_amount: e.target.value ? Number(e.target.value) : null,
                      })}
                      className="w-full bg-black/20 border border-white/10 rounded-xl px-3 py-2.5 text-white text-sm outline-none focus:border-primary/40 transition-colors font-serif tracking-wide"
                    />
                  </div>

                  <div>
                    <label className="text-[11px] text-slate-500 font-serif font-bold tracking-wide block mb-1">单位</label>
                    <select
                      value={candidate.unit || '份'}
                      onChange={(e) => onChangeCandidate(candidate.draft_id, { unit: e.target.value })}
                      className="w-full bg-black/20 border border-white/10 rounded-xl px-3 py-2.5 text-white text-sm outline-none focus:border-primary/40 transition-colors font-serif tracking-wide"
                    >
                      {UNIT_OPTIONS.map((unit) => (
                        <option key={unit} value={unit}>{unit}</option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="rounded-xl bg-black/20 border border-white/5 px-3 py-2">
                  <p className="text-[11px] text-slate-500 font-serif font-bold tracking-wide">原始份量描述</p>
                  <p className="text-sm text-slate-200 font-serif tracking-wide mt-1">{candidate.amount_text || '1份'}</p>
                </div>

                {(candidate.ingredients.length > 0 || candidate.cooking_method) && (
                  <div className="rounded-xl bg-black/20 border border-white/5 px-3 py-3 space-y-2">
                    {candidate.ingredients.length > 0 && (
                      <p className="text-xs text-slate-300 font-serif tracking-wide">主要食材：{candidate.ingredients.join('、')}</p>
                    )}
                    {candidate.cooking_method && (
                      <p className="text-xs text-slate-300 font-serif tracking-wide">烹调方式：{candidate.cooking_method}</p>
                    )}
                  </div>
                )}

                <div className="grid grid-cols-3 gap-2">
                  <div className="rounded-xl border border-white/5 bg-black/20 px-3 py-2">
                    <p className="text-[10px] text-slate-500 font-serif font-bold tracking-wide">热量</p>
                    <p className="text-sm text-white font-serif font-bold mt-1">{candidate.calories ?? '--'}</p>
                  </div>
                  <div className="rounded-xl border border-white/5 bg-black/20 px-3 py-2">
                    <p className="text-[10px] text-slate-500 font-serif font-bold tracking-wide">钠</p>
                    <p className="text-sm text-white font-serif font-bold mt-1">{candidate.sodium ?? '--'}</p>
                  </div>
                  <div className="rounded-xl border border-white/5 bg-black/20 px-3 py-2">
                    <p className="text-[10px] text-slate-500 font-serif font-bold tracking-wide">嘌呤</p>
                    <p className="text-sm text-white font-serif font-bold mt-1">{candidate.purine ?? '--'}</p>
                  </div>
                </div>

                {candidate.estimated_fields.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {candidate.estimated_fields.map((field) => (
                      <span key={field} className="inline-flex px-2 py-1 rounded-full border border-white/10 bg-white/5 text-[10px] text-slate-300 font-bold tracking-wide">
                        {formatFieldLabel(field)} 估算
                      </span>
                    ))}
                  </div>
                )}

                {candidate.warnings.length > 0 && (
                  <div className="rounded-2xl border border-red-400/20 bg-red-500/10 px-3 py-3">
                    {candidate.warnings.map((warning) => (
                      <p key={warning} className="text-xs text-red-100 leading-relaxed font-serif tracking-wide">
                        {warning}
                      </p>
                    ))}
                  </div>
                )}

                {candidate.citations.length > 0 && (
                  <div className="rounded-2xl border border-white/10 bg-black/20 px-3 py-3 space-y-1">
                    <p className="text-[11px] text-slate-500 font-serif font-bold tracking-wide">规则来源</p>
                    {candidate.citations.slice(0, 3).map((citation) => (
                      <p key={`${citation.source_code}-${citation.section_ref || 'root'}`} className="text-[11px] text-slate-300 font-serif tracking-wide leading-relaxed">
                        {citation.source_title} {citation.section_ref ? `· ${citation.section_ref}` : ''}
                      </p>
                    ))}
                  </div>
                )}

                <div>
                  <label className="text-[11px] text-slate-500 font-serif font-bold tracking-wide block mb-1">备注</label>
                  <textarea
                    rows={2}
                    value={candidate.note || ''}
                    onChange={(e) => onChangeCandidate(candidate.draft_id, { note: e.target.value })}
                    className="w-full bg-black/20 border border-white/10 rounded-xl px-3 py-2.5 text-white text-sm outline-none focus:border-primary/40 transition-colors font-serif tracking-wide resize-none"
                  />
                </div>
              </div>
            );
          })}

          {session.candidates.length === 0 && (
            <div className="rounded-2xl border border-dashed border-white/10 px-4 py-8 text-center text-slate-500 text-sm font-serif tracking-wide">
              暂无候选项，可新增一条手动确认。
            </div>
          )}
        </div>

        <div className="shrink-0 border-t border-white/10 px-4 py-4 bg-[#101719] space-y-3 shadow-[0_-12px_24px_rgba(0,0,0,0.18)]">
          {staleReason && (
            <div className="rounded-2xl border border-amber-300/25 bg-amber-500/10 px-3 py-2.5 text-xs text-amber-100 leading-relaxed font-serif tracking-wide">
              <div className="flex items-start gap-2">
                <span className="material-symbols-outlined text-[16px] mt-0.5">info</span>
                <span>暂不能确认。{staleReason}，请先点击对应候选的“重新评估”。</span>
              </div>
            </div>
          )}
          <button
            onClick={onAddCandidate}
            className="w-full h-11 rounded-2xl border border-white/10 bg-white/5 text-slate-200 text-sm font-serif font-bold tracking-wide hover:bg-white/10 transition-colors"
          >
            新增一条候选
          </button>
          <button
            onClick={onConfirm}
            disabled={isSubmitting || session.candidates.length === 0 || staleEvaluationDraftIds.length > 0}
            className="w-full h-12 rounded-2xl bg-gradient-to-r from-primary to-[#45b7aa] text-[#081012] text-sm font-serif font-bold tracking-wide disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {isSubmitting
              ? '正在写入生命日志...'
              : staleEvaluationDraftIds.length > 0
                ? '请先重新评估候选'
                : '确认并写入日志'}
          </button>
        </div>
      </div>
    </div>
  );
};

export default IntakeConfirmationSheet;
