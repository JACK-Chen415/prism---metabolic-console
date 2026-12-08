import React, { useState } from 'react';
import { AgentPendingActionItem } from '../../types';

interface AgentActionCardProps {
  action: AgentPendingActionItem;
  onConfirm: (actionId: string) => Promise<void>;
  onReject: (actionId: string) => Promise<void>;
}

const TOOL_ICONS: Record<string, string> = {
  draft_text_intake: 'restaurant',
  propose_meal_modification: 'edit_note',
  propose_condition_update: 'medical_services',
  propose_body_target_update: 'monitor_weight',
  propose_save_memory: 'psychology',
};

const AgentActionCard: React.FC<AgentActionCardProps> = ({ action, onConfirm, onReject }) => {
  const [busy, setBusy] = useState<'confirm' | 'reject' | null>(null);
  const status = action.status || 'PENDING';
  const icon = TOOL_ICONS[action.tool_name] || 'verified_user';

  const statusBadge =
    status === 'CONFIRMED'
      ? { label: '已执行', cls: 'border-emerald-400/35 bg-emerald-500/15 text-emerald-300' }
      : status === 'REJECTED'
        ? { label: '已取消', cls: 'border-white/15 bg-white/[0.05] text-white/45' }
        : { label: '待确认', cls: 'border-ochre/40 bg-ochre/15 text-ochre' };

  const handleConfirm = async () => {
    if (busy || status !== 'PENDING') return;
    setBusy('confirm');
    try {
      await onConfirm(action.action_id);
    } finally {
      setBusy(null);
    }
  };

  const handleReject = async () => {
    if (busy || status !== 'PENDING') return;
    setBusy('reject');
    try {
      await onReject(action.action_id);
    } finally {
      setBusy(null);
    }
  };

  const resultMsg = typeof action.result?.message === 'string' ? action.result.message : null;

  return (
    <div className="rounded-[14px] border border-primary/25 bg-[#0e1e22]/95 p-3 shadow-lg">
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-primary/30 bg-primary/10 text-primary">
            <span className="material-symbols-outlined text-[16px]">{icon}</span>
          </span>
          <div className="min-w-0">
            <div className="truncate font-serif text-xs font-bold text-white">{action.title}</div>
            <div className="font-serif text-[10px] text-white/45">Human-in-the-Loop 操作确认</div>
          </div>
        </div>
        <span className={`shrink-0 rounded-full border px-2 py-0.5 font-serif text-[10px] font-bold ${statusBadge.cls}`}>
          {statusBadge.label}
        </span>
      </div>

      <p className="mt-2.5 rounded-[10px] border border-white/[0.06] bg-white/[0.03] px-2.5 py-2 font-serif text-xs leading-relaxed text-slate-200">
        {action.summary}
      </p>

      {resultMsg && (
        <div className="mt-2 font-serif text-[11px] text-emerald-300/90">
          · {resultMsg}
        </div>
      )}

      {status === 'PENDING' && (
        <div className="mt-2.5 flex items-center gap-2">
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void handleConfirm()}
            className="flex-1 rounded-[10px] bg-primary py-1.5 font-serif text-xs font-bold text-background-dark transition-colors hover:bg-primary/90 disabled:opacity-50"
          >
            {busy === 'confirm' ? '正在执行...' : '确认执行'}
          </button>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void handleReject()}
            className="rounded-[10px] border border-white/15 bg-white/[0.04] px-3.5 py-1.5 font-serif text-xs text-slate-300 transition-colors hover:bg-white/[0.08] disabled:opacity-50"
          >
            {busy === 'reject' ? '处理中...' : '取消'}
          </button>
        </div>
      )}
    </div>
  );
};

export default AgentActionCard;
