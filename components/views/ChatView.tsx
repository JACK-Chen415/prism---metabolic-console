import React, { useState, useRef, useEffect } from 'react';
import {
  AgentPendingActionItem,
  AgentStepItem,
  AgentUsageStats,
  AppMessage,
  ConditionData,
  ChatStreamEvent,
  DailyTargets,
  IntakeCandidate,
  IntakeDraftSession,
  KnowledgeFallbackStatus,
  KnowledgeOrigin,
  Meal,
  UserMemoryItem,
  View,
} from '../../types';
import { AgentAPI, ChatAPI, IntakeAPI, TokenManager } from '../../services/api';
import { CatalogAPI, CatalogFood } from '../../services/catalog';
import { getLocalDateString } from '../../services/date';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import { clearChatSessionId, getChatSessionId, setChatSessionId } from '../../services/sessionState';
import IntakeConfirmationSheet from '../intake/IntakeConfirmationSheet';
import PrismChartCard, { extractInlinePrismChart, PrismChartData, PrismQuickLogFood } from '../chat/PrismChartCard';
import AgentActionCard from '../chat/AgentActionCard';
import { gsap, useGSAP } from '../../utils/gsap';

marked.setOptions({
  breaks: true,
  gfm: true,
});

const renderMarkdown = (content: string): string => {
  try {
    const raw = marked.parse(content) as string;
    return DOMPurify.sanitize(raw);
  } catch {
    return DOMPurify.sanitize(content);
  }
};

interface ChatViewProps {
  onViewChange: (view: View) => void;
  onMealLogged?: (recordDate?: string) => void | Promise<void>;
  pendingIntakeSession: IntakeDraftSession | null;
  onPendingIntakeSessionChange: (session: IntakeDraftSession | null) => void;
  meals?: Meal[];
  dailyTargets?: DailyTargets;
  medicalConditions?: ConditionData[];
  appMessages?: AppMessage[];
  onAgentMutated?: () => void;
}

type MessageRole = 'USER' | 'AI' | 'SYSTEM';

interface Message {
  id: string;
  serverId?: number;
  role: MessageRole;
  content: string;
  image?: string;
  aiName?: string;
  recognizedFoods?: RecognizedFood[];
  attachments?: Record<string, unknown>;
  origin?: KnowledgeOrigin;
  fallbackStatus?: KnowledgeFallbackStatus;
  statusText?: string;
  isStreaming?: boolean;
  timestamp: number;
}

interface RecognizedFood {
  food_name: string;
  estimated_portion: string;
  category: string;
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

interface RecognitionResponse {
  foods?: RecognizedFood[];
  ai_response?: string;
}

interface PendingImage {
  file: File;
  url: string;
}

interface PendingTextClarification {
  contextText: string;
  latestFollowUpPrompt: string;
}

interface ChatSessionItem {
  id: number;
  title: string;
  updated_at: string;
  message_count: number;
}

const ORIGIN_BADGE_MAP: Record<string, { label: string; badgeClass: string }> = {
  LOCAL_RULE: {
    label: '本地权威规则',
    badgeClass: 'border-primary/35 bg-primary/10 text-primary',
  },
  LOCAL_KNOWLEDGE: {
    label: '本地权威数据',
    badgeClass: 'border-emerald-400/35 bg-emerald-500/10 text-emerald-300',
  },
  MIXED: {
    label: '规则护栏 + AI',
    badgeClass: 'border-ochre/35 bg-ochre/10 text-ochre',
  },
  CLOUD_SUPPLEMENT: {
    label: 'AI 综合分析',
    badgeClass: 'border-white/15 bg-white/[0.05] text-slate-300',
  },
};

const ChatView: React.FC<ChatViewProps> = ({
  onViewChange,
  onMealLogged,
  pendingIntakeSession,
  onPendingIntakeSessionChange,
  meals = [],
  dailyTargets,
  medicalConditions = [],
  appMessages = [],
  onAgentMutated,
}) => {
  const [messages, setMessages] = useState<Message[]>([]);
  const [inputValue, setInputValue] = useState('');
  const [pendingImage, setPendingImage] = useState<PendingImage | null>(null);
  const [isListening, setIsListening] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [isParsingIntake, setIsParsingIntake] = useState(false);
  const [pendingTextClarification, setPendingTextClarification] = useState<PendingTextClarification | null>(null);
  const [isSubmittingIntake, setIsSubmittingIntake] = useState(false);
  const [intakeError, setIntakeError] = useState<string | null>(null);
  const [reevaluatingDraftIds, setReevaluatingDraftIds] = useState<string[]>([]);
  const [staleEvaluationDraftIds, setStaleEvaluationDraftIds] = useState<string[]>([]);
  const [sessionId, setSessionId] = useState<number | null>(() => getChatSessionId());
  const [isLoadingHistory, setIsLoadingHistory] = useState(false);

  // Popover menus, text-log toggle, citations, traces, usage, memories & session drawer state
  const [showPlusMenu, setShowPlusMenu] = useState(false);
  const [showContextPopover, setShowContextPopover] = useState(false);
  const [showComparePicker, setShowComparePicker] = useState(false);
  const [explicitTextLogMode, setExplicitTextLogMode] = useState(false);
  const [catalogFoods, setCatalogFoods] = useState<CatalogFood[]>([]);
  const [compareLeftCode, setCompareLeftCode] = useState('chicken_egg');
  const [compareRightCode, setCompareRightCode] = useState('salted_duck_egg');
  const [expandedCitations, setExpandedCitations] = useState<Record<string, boolean>>({});
  const [expandedTraceMsgIds, setExpandedTraceMsgIds] = useState<Record<string, boolean>>({});
  const [liveUsage, setLiveUsage] = useState<AgentUsageStats | null>(null);
  const [userMemories, setUserMemories] = useState<UserMemoryItem[]>([]);
  const [isLoadingMemories, setIsLoadingMemories] = useState(false);
  const [showSessionDrawer, setShowSessionDrawer] = useState(false);
  const [sessions, setSessions] = useState<ChatSessionItem[]>([]);
  const [isLoadingSessions, setIsLoadingSessions] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const plusMenuRef = useRef<HTMLDivElement>(null);
  const sessionDrawerRef = useRef<HTMLDivElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const pendingIntakeSessionRef = useRef<IntakeDraftSession | null>(pendingIntakeSession);

  // Real-time today metabolic budget summary & real token context usage
  const today = getLocalDateString();
  const todayMeals = meals.filter((m) => !m.recordDate || m.recordDate === today);
  const consumedCal = Math.round(todayMeals.reduce((sum, m) => sum + (m.calories || 0), 0));
  const consumedSod = Math.round(todayMeals.reduce((sum, m) => sum + (m.sodium || 0), 0));
  const consumedPur = Math.round(todayMeals.reduce((sum, m) => sum + (m.purine || 0), 0));
  const calTarget = dailyTargets?.recommended_calorie_target || dailyTargets?.calories || 0;
  const sodTarget = dailyTargets?.sodium || 2300;
  const purTarget = dailyTargets?.purine || 600;
  const remCal = calTarget > 0 ? calTarget - consumedCal : null;
  const remSod = sodTarget - consumedSod;
  const remPur = purTarget - consumedPur;
  const activeConditions = medicalConditions.filter((c) => c.type === 'CHRONIC' || c.type === 'ALLERGY');
  const unreadWarningInsight = appMessages.find((m) => !m.isRead && m.type === 'WARNING') || null;
  const sessionChars = messages.reduce((sum, m) => sum + (m.content?.length || 0), 0);
  const fallbackContextPct = Math.min(
    99,
    Math.max(messages.length > 0 ? 4 : 0, Math.round((sessionChars / 6000) * 100))
  );
  const contextUsagePct = liveUsage?.context_usage_pct ?? fallbackContextPct;

  useEffect(() => {
    pendingIntakeSessionRef.current = pendingIntakeSession;
    if (pendingIntakeSession) setPendingTextClarification(null);
    if (!pendingIntakeSession) {
      setReevaluatingDraftIds([]);
      setStaleEvaluationDraftIds([]);
      return;
    }
    const activeDraftIds = new Set(pendingIntakeSession.candidates.map((c) => c.draft_id));
    const keepActiveIds = (ids: string[]) => {
      const nextIds = ids.filter((id) => activeDraftIds.has(id));
      return nextIds.length === ids.length ? ids : nextIds;
    };
    setReevaluatingDraftIds(keepActiveIds);
    setStaleEvaluationDraftIds(keepActiveIds);
  }, [pendingIntakeSession]);

  const mapServerMessages = (rawMessages: any[]): Message[] =>
    (rawMessages || []).map((m: any) => {
      const role = (m.role || '').toUpperCase();
      const isUser = role === 'USER';
      return {
        id: m.id.toString(),
        serverId: m.id,
        role: isUser ? ('USER' as MessageRole) : ('AI' as MessageRole),
        content: m.content,
        aiName: !isUser ? '食鉴AI' : undefined,
        attachments: m.attachments,
        origin: m.attachments?.knowledge?.origin,
        fallbackStatus: m.attachments?.knowledge?.fallback_status,
        timestamp: new Date(m.created_at).getTime(),
      };
    });

  useEffect(() => {
    const initSession = async () => {
      if (!TokenManager.isAuthenticated()) return;
      const savedId = getChatSessionId();
      if (savedId) {
        try {
          setIsLoadingHistory(true);
          const session = (await ChatAPI.getSession(savedId)) as any;
          setSessionId(session.id);
          setMessages(mapServerMessages(session.messages || []));
          setIsLoadingHistory(false);
          return;
        } catch {
          clearChatSessionId();
          setIsLoadingHistory(false);
        }
      }
      try {
        const res = (await ChatAPI.createSession('食鉴AI对话')) as any;
        if (res?.id) {
          setSessionId(res.id);
          setChatSessionId(res.id);
        }
      } catch (err) {
        console.error('创建会话失败:', err);
      }
    };
    void initSession();
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isSending]);

  useEffect(() => {
    if (!showComparePicker || catalogFoods.length > 0 || !TokenManager.isAuthenticated()) return;
    CatalogAPI.foods('', '')
      .then((list) => {
        setCatalogFoods(list);
        if (list.length >= 2) {
          if (!list.some((f) => f.food_code === compareLeftCode)) setCompareLeftCode(list[0].food_code);
          if (!list.some((f) => f.food_code === compareRightCode)) setCompareRightCode(list[1].food_code);
        }
      })
      .catch(() => {});
  }, [showComparePicker, catalogFoods.length]);

  useGSAP(
    () => {
      if (!showPlusMenu || !plusMenuRef.current) return;
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (ctx) => {
        if (ctx.conditions?.reduceMotion || !plusMenuRef.current) return;
        gsap.fromTo(
          plusMenuRef.current,
          { y: 8, opacity: 0 },
          { y: 0, opacity: 1, duration: 0.22, ease: 'power2.out', clearProps: 'transform,opacity' }
        );
      });
      return () => mm.revert();
    },
    { scope: plusMenuRef, dependencies: [showPlusMenu] }
  );

  useGSAP(
    () => {
      if (!showSessionDrawer || !sessionDrawerRef.current) return;
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (ctx) => {
        if (ctx.conditions?.reduceMotion || !sessionDrawerRef.current) return;
        gsap.fromTo(
          sessionDrawerRef.current,
          { x: 24, opacity: 0 },
          { x: 0, opacity: 1, duration: 0.26, ease: 'power3.out', clearProps: 'transform,opacity' }
        );
      });
      return () => mm.revert();
    },
    { scope: sessionDrawerRef, dependencies: [showSessionDrawer] }
  );

  const loadSessionsList = async () => {
    if (!TokenManager.isAuthenticated()) return;
    setIsLoadingSessions(true);
    try {
      const res = (await ChatAPI.listSessions(1, 30)) as any;
      setSessions(res?.items || []);
    } catch (err) {
      console.error('加载历史会话失败:', err);
    } finally {
      setIsLoadingSessions(false);
    }
  };

  const handleOpenSessionDrawer = () => {
    setShowSessionDrawer(true);
    void loadSessionsList();
  };

  const handleSwitchSession = async (targetId: number) => {
    setIsLoadingHistory(true);
    setShowSessionDrawer(false);
    try {
      const session = (await ChatAPI.getSession(targetId)) as any;
      setExplicitTextLogMode(false);
      setPendingTextClarification(null);
      setSessionId(session.id);
      setChatSessionId(session.id);
      setMessages(mapServerMessages(session.messages || []));
    } catch (err) {
      console.error('切换会话失败:', err);
    } finally {
      setIsLoadingHistory(false);
    }
  };

  const handleCreateNewSession = async () => {
    setShowPlusMenu(false);
    setShowComparePicker(false);
    setShowContextPopover(false);
    setExplicitTextLogMode(false);
    setPendingTextClarification(null);
    if (!TokenManager.isAuthenticated()) {
      setMessages([]);
      setShowSessionDrawer(false);
      return;
    }
    try {
      const res = (await ChatAPI.createSession('新健康对话')) as any;
      if (res?.id) {
        setSessionId(res.id);
        setChatSessionId(res.id);
        setMessages([]);
        setShowSessionDrawer(false);
      }
    } catch (err) {
      console.error('新建对话失败:', err);
    }
  };

  const handleDeleteSession = async (targetId: number, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await ChatAPI.deleteSession(targetId);
      setSessions((prev) => prev.filter((s) => s.id !== targetId));
      if (targetId === sessionId) {
        await handleCreateNewSession();
      }
    } catch (err) {
      console.error('删除会话失败:', err);
    }
  };

  const formatTime = (timestamp: number) => {
    const date = new Date(timestamp);
    const now = new Date();
    const isToday = date.toDateString() === now.toDateString();
    const timeStr = date.toLocaleTimeString('zh-CN', {
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
    });
    return isToday ? `今天 ${timeStr}` : `${date.getMonth() + 1}月${date.getDate()}日 ${timeStr}`;
  };

  const getSystemNoticePresentation = (content: string) => {
    if (content.includes('失败')) {
      return {
        icon: 'error',
        label: '系统提醒',
        shellClass: 'border-red-400/15 bg-red-500/5 text-red-100',
        iconClass: 'text-red-300',
        labelClass: 'text-red-300/75',
      };
    }
    if (content.includes('已记入') || content.includes('已生成')) {
      return {
        icon: 'task_alt',
        label: '流程更新',
        shellClass: 'border-emerald-400/15 bg-emerald-500/5 text-emerald-100',
        iconClass: 'text-emerald-300',
        labelClass: 'text-emerald-300/75',
      };
    }
    return {
      icon: 'info',
      label: '系统提示',
      shellClass: 'border-white/10 bg-white/[0.03] text-slate-300',
      iconClass: 'text-slate-400',
      labelClass: 'text-slate-500',
    };
  };

  const formatRecognizedFoodMeta = (food: RecognizedFood) => {
    const nutrition = food.nutrition;
    const details = [
      food.estimated_portion,
      nutrition?.calories ? `${Math.round(nutrition.calories)} kcal` : '',
      nutrition?.sodium ? `钠 ${Math.round(nutrition.sodium)}mg` : '',
      nutrition?.purine ? `嘌呤 ${Math.round(nutrition.purine)}mg` : '',
    ].filter(Boolean);
    return details.join(' · ');
  };

  const handleGalleryClick = () => {
    fileInputRef.current?.click();
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const imageUrl = URL.createObjectURL(file);
    setPendingImage((prev) => {
      if (prev) URL.revokeObjectURL(prev.url);
      return { file, url: imageUrl };
    });
    e.target.value = '';
  };

  const clearPendingImage = () => {
    setPendingImage((prev) => {
      if (prev) URL.revokeObjectURL(prev.url);
      return null;
    });
  };

  const autoLogVoiceTranscript = async (transcript: string) => {
    const cleanTranscript = transcript.trim();
    if (!cleanTranscript) return;

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now().toString(),
        role: 'USER',
        content: `语音录入：${cleanTranscript}`,
        timestamp: Date.now(),
      },
    ]);

    if (!TokenManager.isAuthenticated()) {
      setInputValue((prev) => (prev ? `${prev} ${cleanTranscript}` : cleanTranscript));
      setMessages((prev) => [
        ...prev,
        {
          id: (Date.now() + 1).toString(),
          role: 'AI',
          aiName: '食鉴AI',
          content: '已完成语音转文字。请登录后使用自动饮食记录功能。',
          timestamp: Date.now(),
        },
      ]);
      return;
    }

    setIsParsingIntake(true);
    setIntakeError(null);

    try {
      const session = await IntakeAPI.parseVoice(cleanTranscript);
      if (!session.candidates?.length) {
        setInputValue(cleanTranscript);
        setMessages((prev) => [
          ...prev,
          {
            id: (Date.now() + 1).toString(),
            role: 'AI',
            aiName: '食鉴AI',
            content: '我听到了你的语音，但没有识别出可记录的饮食内容。你可以补充“吃了什么、分量、口味、时间”等信息后再试一次。',
            timestamp: Date.now(),
          },
        ]);
        return;
      }

      const result = await IntakeAPI.confirm({
        source: session.source,
        raw_input_text: session.raw_input_text || cleanTranscript,
        raw_summary: session.raw_summary || null,
        record_date: session.record_date,
        candidates: session.candidates,
      });

      if (result.failed_items?.length) {
        const failedDraftIds = new Set(result.failed_items.map((item) => item.draft_id));
        const remainingCandidates = session.candidates.filter((c) => failedDraftIds.has(c.draft_id));
        onPendingIntakeSessionChange({ ...session, candidates: remainingCandidates });
        setIntakeError(result.failed_items.map((item) => `${item.food_name}: ${item.reason}`).join('；'));
        setMessages((prev) => [
          ...prev,
          {
            id: (Date.now() + 1).toString(),
            role: 'AI',
            aiName: '食鉴AI',
            content: `语音已解析，但有 ${result.failed_items.length} 项没有自动写入。请在下方候选卡片里检查后手动确认。`,
            timestamp: Date.now(),
          },
        ]);
      }

      if (result.meal_ids?.length) {
        await onMealLogged?.(session.record_date);
        const loggedNames = session.candidates
          .filter((c) => !result.failed_items?.some((item) => item.draft_id === c.draft_id))
          .map((c) => `${c.food_name}${c.amount_text ? `（${c.amount_text}）` : ''}`)
          .join('、');
        setMessages((prev) => [
          ...prev,
          {
            id: (Date.now() + 2).toString(),
            role: 'AI',
            aiName: '食鉴AI',
            content: `已根据语音自动记录到今天的饮食日志：${loggedNames || `${result.meal_ids.length} 项饮食`}。`,
            timestamp: Date.now(),
          },
        ]);
      }
    } catch (error) {
      console.error('语音自动记录失败', error);
      setInputValue(cleanTranscript);
      setIntakeError(error instanceof Error ? error.message : '语音自动记录失败，请稍后重试。');
      setMessages((prev) => [
        ...prev,
        {
          id: (Date.now() + 1).toString(),
          role: 'AI',
          aiName: '食鉴AI',
          content: '语音转文字已完成，但自动记录失败。我已把识别到的文字放回输入框，你可以修改后重新发送或稍后再试。',
          timestamp: Date.now(),
        },
      ]);
    } finally {
      setIsParsingIntake(false);
    }
  };

  const startListening = () => {
    if (isListening || isParsingIntake || isSubmittingIntake) return;
    if ('webkitSpeechRecognition' in window || 'SpeechRecognition' in window) {
      // @ts-ignore
      const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      const recognition = new SpeechRecognition();
      recognition.lang = 'zh-CN';
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;
      recognition.onstart = () => setIsListening(true);
      recognition.onresult = (event: any) => {
        const transcript = event.results?.[0]?.[0]?.transcript || '';
        setIsListening(false);
        void autoLogVoiceTranscript(transcript);
      };
      recognition.onerror = (event: any) => {
        console.error('Speech recognition error', event.error);
        setIsListening(false);
        setIntakeError(
          event?.error === 'not-allowed' ? '浏览器没有麦克风权限，请允许麦克风后重试。' : '语音识别失败，请稍后重试。'
        );
      };
      recognition.onend = () => setIsListening(false);
      recognition.start();
    } else {
      alert('您的浏览器暂不支持语音识别功能。建议使用最新版 Chrome 或 Edge。');
    }
  };

  const updateMessage = (messageId: string, patch: Partial<Message> | ((message: Message) => Partial<Message>)) => {
    setMessages((prev) =>
      prev.map((message) => {
        if (message.id !== messageId) return message;
        const nextPatch = typeof patch === 'function' ? patch(message) : patch;
        return { ...message, ...nextPatch };
      })
    );
  };

  const shouldFallbackToJson = (error: unknown): boolean => {
    const message = error instanceof Error ? error.message : String(error);
    return (
      message.includes('404') ||
      message.includes('405') ||
      message.includes('不支持流式响应') ||
      message.includes('Failed to fetch')
    );
  };

  const showAgentIntakeDraft = (attachments?: Record<string, unknown>) => {
    const draft = attachments?.intake_draft as IntakeDraftSession | undefined;
    if (draft?.status === 'ready' && draft.candidates?.length) {
      setIntakeError(null);
      onPendingIntakeSessionChange(draft);
    }
  };

  const sendJsonFallback = async (assistantMessageId: string, sessionIdValue: number, content: string) => {
    updateMessage(assistantMessageId, {
      statusText: '正在使用普通模式生成回复...',
      isStreaming: true,
    });
    const response = (await ChatAPI.sendMessage(sessionIdValue, content)) as any;
    const knowledge = response?.attachments?.knowledge;
    const aiContent = response?.ai_message?.content || response?.content || `已收到您的消息："${content}"。`;
    updateMessage(assistantMessageId, {
      serverId: response?.id,
      content: aiContent,
      attachments: response?.attachments,
      origin: knowledge?.origin,
      fallbackStatus: knowledge?.fallback_status,
      statusText: '回复完成',
      isStreaming: false,
      timestamp: Date.now(),
    });
    showAgentIntakeDraft(response?.attachments);
  };

  const appendStreamDelta = (assistantMessageId: string, chunk: string) => {
    updateMessage(assistantMessageId, (message) => ({
      content: `${message.content}${chunk}`,
      statusText: '正在生成回复...',
      isStreaming: true,
      timestamp: Date.now(),
    }));
  };

  const pushAiMessage = (content: string) => {
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now().toString(),
        role: 'AI',
        aiName: '食鉴AI',
        content,
        timestamp: Date.now(),
      },
    ]);
  };

  const pushSystemMessage = (content: string) => {
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now().toString(),
        role: 'SYSTEM',
        content,
        timestamp: Date.now(),
      },
    ]);
  };

  const appendClarificationContext = (contextText: string, answerText: string) =>
    [contextText.trim(), answerText.trim()].filter(Boolean).join('\n');

  const sendTextPrompt = async (promptText: string, isExplicitTextLogSend = false) => {
    const cleanPrompt = promptText.trim();
    if (!cleanPrompt || isSending || isParsingIntake) return;

    const isAuthenticated = TokenManager.isAuthenticated();

    const newUserMsg: Message = {
      id: Date.now().toString(),
      role: 'USER',
      content: cleanPrompt,
      timestamp: Date.now(),
    };
    setMessages((prev) => [...prev, newUserMsg]);
    setInputValue('');
    setShowPlusMenu(false);
    setShowComparePicker(false);
    setShowContextPopover(false);

    if (!isAuthenticated && isExplicitTextLogSend) {
      setExplicitTextLogMode(false);
      pushAiMessage('请登录后使用文本记餐。我不会把这条内容当作普通聊天处理。');
      return;
    }

    if (isExplicitTextLogSend) {
      setIsParsingIntake(true);
      setIntakeError(null);
      const activeClarification = pendingTextClarification;
      try {
        const intakeSession = await IntakeAPI.parseText(cleanPrompt, activeClarification?.contextText);
        if (intakeSession.status === 'ready' && intakeSession.candidates?.length) {
          setExplicitTextLogMode(false);
          setPendingTextClarification(null);
          onPendingIntakeSessionChange(intakeSession);
          pushSystemMessage(
            activeClarification
              ? '已根据你补充的信息生成待确认的饮食草稿，请检查后确认写入日志。'
              : '已生成待确认的饮食草稿，请检查后确认写入日志。'
          );
          return;
        }

        if (intakeSession.status === 'needs_clarification') {
          const followUpPrompt = intakeSession.follow_up_prompt || '请再补充一些饮食细节，我再帮你整理成待确认记录。';
          const nextContextText = activeClarification
            ? appendClarificationContext(activeClarification.contextText, cleanPrompt)
            : intakeSession.raw_input_text?.trim() || cleanPrompt;
          setPendingTextClarification({ contextText: nextContextText, latestFollowUpPrompt: followUpPrompt });
          pushAiMessage(followUpPrompt);
          return;
        }

        setPendingTextClarification(null);
        setExplicitTextLogMode(false);
        pushAiMessage(intakeSession.refusal_reason || '请补充吃了什么、什么时候吃的，以及大致分量后再试一次。');
      } catch (error) {
        console.error('文本饮食解析失败:', error);
        setIntakeError(error instanceof Error ? error.message : '文本记餐解析失败，请稍后重试。');
        setInputValue(cleanPrompt);
      } finally {
        setIsParsingIntake(false);
      }
      return;
    }

    setIsSending(true);
    let activeSessionId = sessionId;
    if (isAuthenticated && !activeSessionId) {
      try {
        const created = (await ChatAPI.createSession('食鉴AI对话')) as any;
        if (created?.id) {
          activeSessionId = created.id;
          setSessionId(created.id);
          setChatSessionId(created.id);
        }
      } catch (err) {
        console.error('创建会话失败:', err);
      }
    }

    if (isAuthenticated && activeSessionId) {
      const assistantMessageId = (Date.now() + 1).toString();
      let streamStarted = false;
      let serverStreamError: string | null = null;
      const streamingMessage: Message = {
        id: assistantMessageId,
        role: 'AI',
        aiName: '食鉴AI',
        content: '',
        statusText: 'Agent 正在识别意图并检查安全规则...',
        isStreaming: true,
        timestamp: Date.now(),
      };
      setMessages((prev) => [...prev, streamingMessage]);

      const controller = new AbortController();
      abortControllerRef.current = controller;
      try {
        await ChatAPI.sendMessageStream(
          activeSessionId,
          cleanPrompt,
          undefined,
          (event: ChatStreamEvent) => {
            streamStarted = true;
            if (event.event === 'meta') return;
            if (event.event === 'status') {
              updateMessage(assistantMessageId, {
                statusText: event.data.message || '正在生成回复...',
                isStreaming: true,
              });
              return;
            }
            if (event.event === 'tool_start') {
              updateMessage(assistantMessageId, (msg) => {
                const prevSteps = Array.isArray(msg.attachments?.agent_steps)
                  ? (msg.attachments!.agent_steps as AgentStepItem[])
                  : [];
                return {
                  statusText: `Agent 正在调用：${event.data.label || event.data.tool}...`,
                  attachments: {
                    ...(msg.attachments || {}),
                    agent_steps: [
                      ...prevSteps,
                      {
                        step_index: event.data.step_index,
                        tool: event.data.tool || 'tool',
                        label: event.data.label || event.data.tool || '工具调用',
                        access_level: event.data.access_level,
                        arguments: event.data.arguments,
                        status: 'running',
                      },
                    ],
                  },
                };
              });
              return;
            }
            if (event.event === 'tool_result') {
              updateMessage(assistantMessageId, (msg) => {
                const prevSteps = Array.isArray(msg.attachments?.agent_steps)
                  ? (msg.attachments!.agent_steps as AgentStepItem[])
                  : [];
                const updated = prevSteps.map((s) =>
                  s.step_index === event.data.step_index || (s.tool === event.data.tool && s.status === 'running')
                    ? {
                        ...s,
                        status: event.data.status || 'done',
                        latency_ms: event.data.latency_ms,
                        summary: event.data.summary,
                      }
                    : s
                );
                return {
                  attachments: {
                    ...(msg.attachments || {}),
                    agent_steps: updated,
                  },
                };
              });
              return;
            }
            if (event.event === 'artifact_chart' && event.data.chart) {
              updateMessage(assistantMessageId, (msg) => ({
                attachments: {
                  ...(msg.attachments || {}),
                  chart: event.data.chart,
                },
              }));
              return;
            }
            if (event.event === 'action_request' && event.data.pending_action) {
              updateMessage(assistantMessageId, (msg) => ({
                attachments: {
                  ...(msg.attachments || {}),
                  pending_action: event.data.pending_action,
                },
              }));
              return;
            }
            if (event.event === 'usage') {
              setLiveUsage({
                prompt_tokens: Number(event.data.prompt_tokens || 0),
                completion_tokens: Number(event.data.completion_tokens || 0),
                total_tokens: Number(event.data.total_tokens || 0),
                context_budget_tokens: Number(event.data.context_budget_tokens || 8000),
                context_usage_pct: Number(event.data.context_usage_pct || 0),
                tokens_per_sec: event.data.tokens_per_sec ?? null,
                has_rolling_summary: Boolean(event.data.has_rolling_summary),
              });
              return;
            }
            if (event.event === 'delta' && event.data.content) {
              appendStreamDelta(assistantMessageId, event.data.content);
              return;
            }
            if (event.event === 'done') {
              const doneUsage = (event.data.attachments as any)?.usage as AgentUsageStats | undefined;
              if (doneUsage) setLiveUsage(doneUsage);
              updateMessage(assistantMessageId, {
                serverId: event.data.message_id,
                attachments: event.data.attachments,
                origin: event.data.origin,
                fallbackStatus: event.data.fallback_status,
                statusText: '回复完成',
                isStreaming: false,
                timestamp: Date.now(),
              });
              showAgentIntakeDraft(event.data.attachments);
              return;
            }
            if (event.event === 'error') {
              serverStreamError = event.data.message || '生成失败，请重试。';
              updateMessage(assistantMessageId, {
                content: serverStreamError,
                statusText: '生成失败，请重试',
                isStreaming: false,
                timestamp: Date.now(),
              });
            }
          },
          controller.signal
        );
        if (serverStreamError) console.warn('流式消息返回错误:', serverStreamError);
      } catch (error: any) {
        if (error?.name === 'AbortError' || controller.signal.aborted) {
          updateMessage(assistantMessageId, (msg) => ({
            content: msg.content ? `${msg.content}\n\n*(已由用户停止生成)*` : '已停止本次生成。',
            statusText: '已停止',
            isStreaming: false,
            timestamp: Date.now(),
          }));
        } else {
          console.error('流式发送失败:', error);
          if (!streamStarted && shouldFallbackToJson(error)) {
            try {
              await sendJsonFallback(assistantMessageId, activeSessionId, cleanPrompt);
            } catch {
              updateMessage(assistantMessageId, {
                content: '抱歉，AI服务暂时不可用，请稍后重试。',
                statusText: '生成失败，请重试',
                isStreaming: false,
                timestamp: Date.now(),
              });
            }
          } else {
            updateMessage(assistantMessageId, {
              content: '抱歉，AI服务暂时不可用，请稍后重试。',
              statusText: '生成失败，请重试',
              isStreaming: false,
              timestamp: Date.now(),
            });
          }
        }
      } finally {
        abortControllerRef.current = null;
        setIsSending(false);
      }
    } else {
      setTimeout(() => {
        setMessages((prev) => [
          ...prev,
          {
            id: (Date.now() + 1).toString(),
            role: 'AI',
            aiName: '食鉴AI',
            content: `收到，已识别您的输入："${cleanPrompt}"。请登录后体验完整AI分析功能。`,
            timestamp: Date.now(),
          },
        ]);
        setIsSending(false);
      }, 600);
    }
  };

  const handleStopStreaming = () => {
    abortControllerRef.current?.abort();
  };

  const loadUserMemories = async () => {
    if (!TokenManager.isAuthenticated()) return;
    setIsLoadingMemories(true);
    try {
      const list = await AgentAPI.listMemories();
      setUserMemories(Array.isArray(list) ? list : []);
    } catch {
      // Ignore quietly
    } finally {
      setIsLoadingMemories(false);
    }
  };

  const handleConfirmPendingAction = async (msgId: string, actionId: string) => {
    const res = await AgentAPI.confirmAction(actionId);
    updateMessage(msgId, (msg) => {
      const prevAction = msg.attachments?.pending_action as AgentPendingActionItem | undefined;
      return {
        attachments: {
          ...(msg.attachments || {}),
          pending_action: prevAction
            ? { ...prevAction, status: res.status, result: res.result }
            : undefined,
        },
      };
    });
    if (res.tool_name === 'draft_text_intake') {
      onPendingIntakeSessionChange(null);
    }
    await onMealLogged?.();
    onAgentMutated?.();
    await loadUserMemories();
  };

  const handleRejectPendingAction = async (msgId: string, actionId: string) => {
    const res = await AgentAPI.rejectAction(actionId);
    updateMessage(msgId, (msg) => {
      const prevAction = msg.attachments?.pending_action as AgentPendingActionItem | undefined;
      return {
        attachments: {
          ...(msg.attachments || {}),
          pending_action: prevAction
            ? { ...prevAction, status: res.status, result: res.result }
            : undefined,
        },
      };
    });
  };

  const handleSendMessage = async () => {
    if ((!inputValue.trim() && !pendingImage) || isSending || isParsingIntake) return;
    const currentInput = inputValue.trim();

    if (pendingImage) {
      const imageToSend = pendingImage;
      const messageContent = currentInput || '请识别这张食物图片';
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now().toString(),
          role: 'USER',
          content: messageContent,
          image: imageToSend.url,
          timestamp: Date.now(),
        },
      ]);
      setInputValue('');
      setPendingImage(null);

      if (!TokenManager.isAuthenticated()) {
        pushAiMessage('已收到图片和提示词。请登录后体验完整图片识别与营养分析功能。');
        return;
      }

      setIsParsingIntake(true);
      setIntakeError(null);
      try {
        const result = (await ChatAPI.recognizeFoodUpload(imageToSend.file, currentInput)) as RecognitionResponse;
        setMessages((prev) => [
          ...prev,
          {
            id: (Date.now() + 1).toString(),
            role: 'AI',
            aiName: '食鉴AI',
            content: result?.ai_response || '已完成图片识别。',
            recognizedFoods: result?.foods || [],
            timestamp: Date.now(),
          },
        ]);
        const session = await IntakeAPI.parsePhotoResult({
          recognized_foods: result?.foods || [],
          ai_response: result?.ai_response || '已完成图片识别。',
        });
        onPendingIntakeSessionChange(session);
        pushSystemMessage('已生成拍照候选，请确认后再写入生命日志。');
      } catch (error) {
        console.error('食物识别失败:', error);
        setIntakeError(error instanceof Error ? error.message : '抱歉，食物识别服务暂时不可用。');
      } finally {
        setIsParsingIntake(false);
      }
      return;
    }

    await sendTextPrompt(currentInput, explicitTextLogMode);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void handleSendMessage();
    }
  };

  const handleTextareaInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInputValue(e.target.value);
    const el = e.target;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 120) + 'px';
  };

  const handleQuickLog = async (food: RecognizedFood | PrismQuickLogFood) => {
    if (!TokenManager.isAuthenticated()) return;
    try {
      const hour = new Date().getHours();
      const mealType = hour < 10 ? 'BREAKFAST' : hour < 14 ? 'LUNCH' : hour < 21 ? 'DINNER' : 'SNACK';
      await ChatAPI.quickLog(food, mealType, sessionId || undefined);
      await onMealLogged?.();
      pushSystemMessage(
        `已记入${mealType === 'BREAKFAST' ? '早餐' : mealType === 'LUNCH' ? '午餐' : mealType === 'DINNER' ? '晚餐' : '加餐'}：${food.food_name}`
      );
    } catch (error) {
      pushSystemMessage(`记日志失败：${error instanceof Error ? error.message : '未知错误'}`);
    }
  };

  const handlePendingCandidateChange = (draftId: string, patch: Partial<IntakeCandidate>) => {
    if (!pendingIntakeSession) return;
    if (
      Object.prototype.hasOwnProperty.call(patch, 'food_name') ||
      Object.prototype.hasOwnProperty.call(patch, 'food_code') ||
      Object.prototype.hasOwnProperty.call(patch, 'category') ||
      Object.prototype.hasOwnProperty.call(patch, 'normalized_amount') ||
      Object.prototype.hasOwnProperty.call(patch, 'unit')
    ) {
      setStaleEvaluationDraftIds((prev) => (prev.includes(draftId) ? prev : [...prev, draftId]));
    }
    onPendingIntakeSessionChange({
      ...pendingIntakeSession,
      candidates: pendingIntakeSession.candidates.map((candidate) => {
        if (candidate.draft_id !== draftId) return candidate;
        const nextCandidate = { ...candidate, ...patch };
        if (patch.normalized_amount !== undefined || patch.unit !== undefined) {
          const amount = nextCandidate.normalized_amount;
          const unit = nextCandidate.unit || '份';
          nextCandidate.amount_text = amount ? `${amount}${unit}` : candidate.amount_text;
        }
        return nextCandidate;
      }),
    });
  };

  const handleDeletePendingCandidate = (draftId: string) => {
    if (!pendingIntakeSession) return;
    setReevaluatingDraftIds((prev) => prev.filter((id) => id !== draftId));
    setStaleEvaluationDraftIds((prev) => prev.filter((id) => id !== draftId));
    onPendingIntakeSessionChange({
      ...pendingIntakeSession,
      candidates: pendingIntakeSession.candidates.filter((c) => c.draft_id !== draftId),
    });
  };

  const handleReevaluatePendingCandidate = async (draftId: string) => {
    const session = pendingIntakeSessionRef.current;
    if (!session || reevaluatingDraftIds.includes(draftId)) return;
    const candidate = session.candidates.find((item) => item.draft_id === draftId);
    const foodName = candidate?.food_name.trim();
    if (!candidate || !foodName) return;

    setReevaluatingDraftIds((prev) => (prev.includes(draftId) ? prev : [...prev, draftId]));
    setIntakeError(null);
    try {
      const reevaluatedCandidate = await IntakeAPI.reevaluateCandidate(candidate);
      const latestSession = pendingIntakeSessionRef.current;
      if (!latestSession) return;
      onPendingIntakeSessionChange({
        ...latestSession,
        candidates: latestSession.candidates.map((item) =>
          item.draft_id === draftId ? { ...item, ...reevaluatedCandidate, draft_id: item.draft_id } : item
        ),
      });
      setStaleEvaluationDraftIds((prev) => prev.filter((id) => id !== draftId));
    } catch (error) {
      setIntakeError(`${candidate.food_name}: ${error instanceof Error ? error.message : '重新评估失败，请稍后重试。'}`);
    } finally {
      setReevaluatingDraftIds((prev) => prev.filter((id) => id !== draftId));
    }
  };

  const handleAddPendingCandidate = () => {
    const fallbackMealType = pendingIntakeSession?.candidates[0]?.meal_type || 'DINNER';
    const source = pendingIntakeSession?.source || 'voice';
    const nextCandidate: IntakeCandidate = {
      draft_id: crypto.randomUUID(),
      source,
      meal_type: fallbackMealType,
      category: 'STAPLE',
      food_name: '',
      food_code: null,
      amount_text: '1份',
      normalized_amount: 1,
      unit: '份',
      time_hint: pendingIntakeSession?.meal_time_hint || null,
      note: '',
      confidence: 0.2,
      ingredients: [],
      cooking_method: null,
      calories: null,
      protein: null,
      carbs: null,
      fat: null,
      fiber: null,
      sodium: null,
      sugar: null,
      purine: null,
      allergen_tags: [],
      risk_tags: [],
      estimated_fields: [],
      estimated_notes: [],
      local_rule_hit: false,
      matched_disease_codes: [],
      recommendation_level: null,
      warnings: [],
      citations: [],
      origin: 'LOCAL_KNOWLEDGE',
      fallback_status: 'NO_LOCAL_MATCH_ALLOW_CLOUD',
      conflict_note: null,
      caution_note: null,
    };
    onPendingIntakeSessionChange({
      source,
      raw_input_text: pendingIntakeSession?.raw_input_text || null,
      raw_summary: pendingIntakeSession?.raw_summary || null,
      record_date: pendingIntakeSession?.record_date || new Date().toISOString().slice(0, 10),
      meal_time_hint: pendingIntakeSession?.meal_time_hint || null,
      summary_warning: pendingIntakeSession?.summary_warning || null,
      candidates: [...(pendingIntakeSession?.candidates || []), nextCandidate],
    });
  };

  const handleConfirmIntake = async () => {
    if (!pendingIntakeSession || isSubmittingIntake) return;
    if (staleEvaluationDraftIds.length > 0) {
      setIntakeError('候选项已修改，请先点击“重新评估”，再确认写入日志。');
      return;
    }
    setIsSubmittingIntake(true);
    setIntakeError(null);
    try {
      const result = await IntakeAPI.confirm({
        source: pendingIntakeSession.source,
        raw_input_text: pendingIntakeSession.raw_input_text || null,
        raw_summary: pendingIntakeSession.raw_summary || null,
        record_date: pendingIntakeSession.record_date,
        candidates: pendingIntakeSession.candidates,
      });
      if (result.failed_items?.length) {
        setIntakeError(result.failed_items.map((item) => `${item.food_name}: ${item.reason}`).join('；'));
        const failedDraftIds = new Set(result.failed_items.map((item) => item.draft_id));
        onPendingIntakeSessionChange({
          ...pendingIntakeSession,
          candidates: pendingIntakeSession.candidates.filter((c) => failedDraftIds.has(c.draft_id)),
        });
      }
      if (result.meal_ids?.length && !result.failed_items?.length) {
        onPendingIntakeSessionChange(null);
        await onMealLogged?.(pendingIntakeSession.record_date);
        onViewChange(View.LOG);
      } else if (result.meal_ids?.length) {
        await onMealLogged?.(pendingIntakeSession.record_date);
      }
    } catch (error) {
      setIntakeError(error instanceof Error ? error.message : '确认写入失败，请稍后重试。');
    } finally {
      setIsSubmittingIntake(false);
    }
  };

  const canSendComposer = Boolean(inputValue.trim() || pendingImage);
  const sendButtonLabel = pendingImage ? (inputValue.trim() ? '发送图片' : '直接发送') : explicitTextLogMode ? '记餐' : '发送';
  const composerBusyMessage = isSubmittingIntake
    ? '正在写入饮食日志，请稍候。'
    : isParsingIntake
      ? pendingImage
        ? '正在识别图片并整理饮食候选。'
        : '正在整理待确认的饮食草稿。'
      : isSending
        ? '食鉴 Agent 正在调度工具并分析...'
        : isListening
          ? '正在听你说，结束后会自动整理。'
          : null;
  const composerPlaceholder = isListening
    ? '正在聆听，请说出你吃了什么、分量和口味...'
    : isParsingIntake
      ? '正在解析饮食内容...'
      : isSubmittingIntake
        ? '正在写入饮食日志...'
        : pendingImage
          ? '可补充：半份、少油、重点看嘌呤...'
          : pendingTextClarification
            ? '请补充上面的记餐问题...'
            : explicitTextLogMode
              ? '文本记餐：写下食物、时间和大致分量...'
              : '问忌口、比食材、看趋势，或直接说刚吃了什么...';
  const ringCircumference = 37.7;
  const ringOffset = ringCircumference * (1 - contextUsagePct / 100);
  const contextRingColor = contextUsagePct >= 80 ? '#fa5c38' : contextUsagePct >= 50 ? '#d9a441' : '#11c4d4';

  return (
    <div className="flex flex-col w-full h-[100dvh] overflow-hidden">
      <input type="file" accept="image/*" className="hidden" ref={fileInputRef} onChange={handleFileChange} />

      {/* Pinned Top Header & Real-time Metabolic Context Strip */}
      <div className="shrink-0 z-20 bg-background-dark/95 backdrop-blur-xl border-b border-white/[0.06]">
        {/* Top Navigation */}
        <div className="flex items-center justify-between px-4 py-3 border-b border-white/[0.05]">
        <button
          type="button"
          onClick={() => onViewChange(View.HOME)}
          aria-label="返回首页"
          className="w-8 h-8 flex items-center justify-center rounded-full hover:bg-white/5 transition-colors"
        >
          <span className="material-symbols-outlined text-white">arrow_back</span>
        </button>

        <h2 className="text-lg font-bold text-white font-serif tracking-wide">食鉴AI</h2>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={handleOpenSessionDrawer}
            aria-label="历史会话"
            title="历史会话"
            className="w-8 h-8 flex items-center justify-center rounded-full text-white/75 hover:bg-white/5 hover:text-primary transition-colors"
          >
            <span className="material-symbols-outlined text-[20px]">history</span>
          </button>
          <button
            type="button"
            onClick={handleCreateNewSession}
            aria-label="新建对话"
            title="新建对话"
            className="w-8 h-8 flex items-center justify-center rounded-full text-white/75 hover:bg-white/5 hover:text-primary transition-colors"
          >
            <span className="material-symbols-outlined text-[20px]">add_comment</span>
          </button>
        </div>
        </div>

        {/* Real-time Metabolic Context Strip (pinned at top) */}
        <div className="px-4 py-2.5">
        <div className="rounded-2xl border border-white/[0.08] bg-surface-dark/90 px-3.5 py-2.5 flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0 flex-wrap">
              <span className="inline-flex items-center gap-1 text-[11px] font-serif font-bold text-primary">
                <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                实时档案
              </span>
              {activeConditions.length > 0 ? (
                activeConditions.slice(0, 3).map((cond) => (
                  <span
                    key={cond.id}
                    className={`rounded-full border px-2 py-0.5 font-serif text-[10px] font-bold ${
                      cond.type === 'ALLERGY'
                        ? 'border-red-400/30 bg-red-500/10 text-red-200'
                        : 'border-ochre/30 bg-ochre/10 text-ochre'
                    }`}
                  >
                    {cond.title}
                  </span>
                ))
              ) : (
                <button
                  type="button"
                  onClick={() => onViewChange(View.MEDICAL_ARCHIVES)}
                  className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 font-serif text-[10px] text-slate-300 hover:border-primary/40 hover:text-primary transition-colors"
                >
                  未设健康档案 · 去完善
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => onViewChange(View.MEDICAL_ARCHIVES)}
              className="shrink-0 font-serif text-[10px] text-white/45 hover:text-primary transition-colors"
            >
              管理
            </button>
          </div>

          <div className="flex items-center justify-between border-t border-white/[0.05] pt-1.5 text-[11px] font-serif tabular-nums text-slate-300">
            <span className="text-white/45">今日剩余</span>
            <div className="flex items-center gap-2.5">
              <span>
                能量 <strong className={remCal !== null && remCal < 0 ? 'text-[#fa5c38]' : 'text-ochre'}>{remCal === null ? '待算' : `${remCal}kcal`}</strong>
              </span>
              <span className="text-white/20">·</span>
              <span>
                钠 <strong className={remSod < 0 ? 'text-[#fa5c38]' : 'text-primary'}>{remSod}mg</strong>
              </span>
              <span className="text-white/20">·</span>
              <span>
                嘌呤 <strong className={remPur < 0 ? 'text-[#fa5c38]' : 'text-purple'}>{remPur}mg</strong>
              </span>
            </div>
          </div>
        </div>
        </div>
      </div>

      {/* Message List & Empty State */}
      <div className="flex-1 min-h-0 overflow-y-auto no-scrollbar px-4 py-4 flex flex-col gap-5">
        {unreadWarningInsight && (
          <button
            type="button"
            onClick={() =>
              void sendTextPrompt(
                `系统检测到今日预警「${unreadWarningInsight.title}」（${unreadWarningInsight.content}），请帮我复盘原因并给出下一餐补救配餐克数建议。`
              )
            }
            className="flex items-center justify-between gap-2 rounded-[14px] border border-[#fa5c38]/35 bg-[#fa5c38]/10 px-3 py-2 text-left transition-colors hover:bg-[#fa5c38]/15"
          >
            <div className="flex items-center gap-2 min-w-0">
              <span className="material-symbols-outlined shrink-0 text-[16px] text-[#fa5c38]">warning</span>
              <span className="truncate font-serif text-xs text-red-100">
                今日预警：{unreadWarningInsight.title} · 点击由 Agent 规划补救
              </span>
            </div>
            <span className="material-symbols-outlined shrink-0 text-[16px] text-[#fa5c38]">arrow_forward</span>
          </button>
        )}

        {isLoadingHistory && (
          <div className="text-center text-xs text-slate-500 my-4 font-serif font-bold tracking-wide">
            正在加载历史消息...
          </div>
        )}

        {!isLoadingHistory && messages.length === 0 && (
          <div className="my-2 space-y-3">
            <div className="rounded-2xl border border-primary/20 bg-surface-dark/90 p-4">
              <div className="flex items-center gap-2">
                <span className="material-symbols-outlined text-[18px] text-primary">auto_awesome</span>
                <h3 className="font-serif text-sm font-bold tracking-wide text-white">食鉴饮食管理 Agent</h3>
              </div>
              <p className="mt-1.5 font-serif text-xs leading-relaxed text-slate-400">
                直接说出饮食问题、想对比的食材或刚吃的一餐——Agent 会自主调度慢病护栏、158 项权威营养库、可视化图表或记餐引擎为你执行。
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={() => void sendTextPrompt('帮我复盘今天的代谢余额和饮食风险，下一餐怎么吃？')}
                className="rounded-2xl border border-white/[0.08] bg-surface-dark/80 p-3 text-left transition-colors hover:border-primary/40"
              >
                <span className="material-symbols-outlined text-[18px] text-primary">shield</span>
                <div className="mt-1.5 font-serif text-xs font-bold text-white">今日代谢与下餐规划</div>
                <div className="mt-0.5 font-serif text-[10px] text-white/45">自主核验余额与安全配餐</div>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('帮我看看最近 7 天的热量、钠和嘌呤趋势')}
                className="rounded-2xl border border-white/[0.08] bg-surface-dark/80 p-3 text-left transition-colors hover:border-ochre/40"
              >
                <span className="material-symbols-outlined text-[18px] text-ochre">show_chart</span>
                <div className="mt-1.5 font-serif text-xs font-bold text-white">近 7 天趋势洞察</div>
                <div className="mt-0.5 font-serif text-[10px] text-white/45">自动绘制多指标波动曲线</div>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('对比一下鸡蛋和咸鸭蛋，哪个更适合控钠？')}
                className="rounded-2xl border border-white/[0.08] bg-surface-dark/80 p-3 text-left transition-colors hover:border-emerald-400/40"
              >
                <span className="material-symbols-outlined text-[18px] text-emerald-400">compare_arrows</span>
                <div className="mt-1.5 font-serif text-xs font-bold text-white">权威食材对比</div>
                <div className="mt-0.5 font-serif text-[10px] text-white/45">5 维营养雷达与成分对比</div>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('中午吃了1碗白米饭和150克鸡胸肉')}
                className="rounded-2xl border border-white/[0.08] bg-surface-dark/80 p-3 text-left transition-colors hover:border-purple/40"
              >
                <span className="material-symbols-outlined text-[18px] text-purple">edit_note</span>
                <div className="mt-1.5 font-serif text-xs font-bold text-white">一句话智能记餐</div>
                <div className="mt-0.5 font-serif text-[10px] text-white/45">自动解析餐食并入账代谢</div>
              </button>
            </div>
          </div>
        )}

        {messages.map((msg, index) => {
          const prevMsg = messages[index - 1];
          const showTimestamp = !prevMsg || msg.timestamp - prevMsg.timestamp > 5 * 60 * 1000;

          return (
            <React.Fragment key={msg.id}>
              {showTimestamp && (
                <div className="text-center text-xs text-slate-500 my-4 font-serif font-bold tracking-wide">
                  {formatTime(msg.timestamp)}
                </div>
              )}

              {msg.role === 'SYSTEM' && (() => {
                const notice = getSystemNoticePresentation(msg.content);
                return (
                  <div className="flex justify-center my-1.5 px-2">
                    <div className={`w-full max-w-[20rem] rounded-2xl border px-3 py-2 ${notice.shellClass}`}>
                      <div className="flex items-start gap-2">
                        <span className={`material-symbols-outlined mt-0.5 text-[15px] ${notice.iconClass}`}>{notice.icon}</span>
                        <div className="min-w-0">
                          <div className={`text-[10px] font-bold tracking-[0.18em] font-serif ${notice.labelClass}`}>
                            {notice.label}
                          </div>
                          <div className="mt-0.5 text-xs leading-relaxed font-serif tracking-wide break-words">
                            {msg.content}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })()}

              {msg.role === 'USER' && (
                <div className="flex gap-2.5 flex-row-reverse">
                  <div className="w-8 h-8 rounded-full bg-ochre/20 flex items-center justify-center shrink-0 border border-ochre/30 overflow-hidden mt-0.5">
                    <img src="/images/user-avatar.png" alt="User" className="w-full h-full object-cover" />
                  </div>
                  <div className="flex flex-col gap-1 items-end max-w-[85%]">
                    <div className="bg-white/10 border border-white/5 rounded-xl rounded-tr-none px-3.5 py-2.5 text-white text-sm leading-relaxed font-serif tracking-wide whitespace-pre-wrap break-words">
                      {msg.content}
                    </div>
                    {msg.image && (
                      <div className="rounded-2xl overflow-hidden border border-white/10 w-48 h-32 relative mt-1">
                        <img src={msg.image} className="absolute inset-0 w-full h-full object-cover opacity-60" alt="Attachment" />
                      </div>
                    )}
                  </div>
                </div>
              )}

              {msg.role === 'AI' && (() => {
                const { cleanContent, inlineChart } = extractInlinePrismChart(msg.content);
                const chartData = (msg.attachments?.chart as PrismChartData | undefined) || inlineChart;
                const knowledge = msg.attachments?.knowledge as Record<string, any> | undefined;
                const originKey = String(msg.origin || knowledge?.origin || '');
                const originMeta = ORIGIN_BADGE_MAP[originKey];
                const citations: Array<Record<string, any>> = Array.isArray(knowledge?.citations) ? knowledge.citations : [];
                const isBlocked = (msg.fallbackStatus || knowledge?.fallback_status) === 'LOCAL_BLOCKED_NO_CLOUD';
                const isCiteOpen = Boolean(expandedCitations[msg.id]);
                const isTraceOpen = Boolean(expandedTraceMsgIds[msg.id]);
                const agentSteps: AgentStepItem[] = Array.isArray(msg.attachments?.agent_steps)
                  ? (msg.attachments!.agent_steps as AgentStepItem[])
                  : [];
                const pendingAction = msg.attachments?.pending_action as AgentPendingActionItem | undefined;

                return (
                  <div className="flex gap-2.5">
                    <div className="w-8 h-8 rounded-full bg-surface-dark flex items-center justify-center shrink-0 mt-0.5 border border-primary/25 shadow-[0_0_10px_rgba(17,196,212,0.18)]">
                      <svg className="w-4 h-4" viewBox="0 0 32 32" fill="none">
                        <path d="M16 4.5L5.2 23.6L16 18.2V4.5Z" fill="#4f7d80" />
                        <path d="M16 4.5L26.8 23.6L16 18.2V4.5Z" fill="#d4e4e5" />
                      </svg>
                    </div>

                    <div className="flex flex-col gap-2 min-w-0 flex-1 max-w-[88%] sm:max-w-[34rem]">
                      <div className="ml-1 flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-bold tracking-wide text-primary font-serif">
                          {msg.aiName || '食鉴AI'}
                        </span>
                        {originMeta && (
                          <span className={`rounded-full border px-1.5 py-0.5 text-[10px] font-serif font-bold ${originMeta.badgeClass}`}>
                            {originMeta.label}
                          </span>
                        )}
                        {isBlocked && (
                          <span className="rounded-full border border-[#fa5c38]/40 bg-[#fa5c38]/10 px-1.5 py-0.5 text-[10px] font-serif font-bold text-[#fa5c38]">
                            已触发安全护栏
                          </span>
                        )}
                        {msg.content && msg.isStreaming && (
                          <span className="ml-auto inline-flex items-center gap-1 text-[10px] text-primary/75 font-serif tracking-wide">
                            <span className="h-1.5 w-1.5 rounded-full bg-primary/70 animate-pulse"></span>
                            {msg.statusText || '生成中'}
                          </span>
                        )}
                      </div>

                      {agentSteps.length > 0 && (
                        <div className="space-y-1.5 px-0.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {agentSteps.map((step, idx) => {
                              const isRunning = step.status === 'running';
                              const isFailed = step.status === 'failed';
                              return (
                                <button
                                  key={`${step.tool}-${idx}`}
                                  type="button"
                                  onClick={() =>
                                    setExpandedTraceMsgIds((prev) => ({ ...prev, [msg.id]: !isTraceOpen }))
                                  }
                                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-serif transition-colors ${
                                    isRunning
                                      ? 'border-ochre/40 bg-ochre/10 text-ochre'
                                      : isFailed
                                        ? 'border-red-400/35 bg-red-500/10 text-red-300'
                                        : 'border-primary/20 bg-primary/[0.07] text-primary/90 hover:border-primary/40'
                                  }`}
                                >
                                  <span className={`material-symbols-outlined text-[12px] ${isRunning ? 'animate-spin' : ''}`}>
                                    {isRunning ? 'progress_activity' : isFailed ? 'error' : 'check_circle'}
                                  </span>
                                  <span>{step.label}</span>
                                  {step.detail && <span className="text-white/50">· {step.detail}</span>}
                                  {typeof step.latency_ms === 'number' && step.latency_ms > 0 && (
                                    <span className="text-white/40 tabular-nums">{Math.round(step.latency_ms)}ms</span>
                                  )}
                                </button>
                              );
                            })}
                          </div>
                          {isTraceOpen && (
                            <div className="rounded-[12px] border border-white/[0.06] bg-white/[0.02] p-2 text-[10px] font-serif text-slate-300 space-y-1">
                              {agentSteps.map((step, idx) => (
                                <div key={`trace-detail-${idx}`} className="leading-relaxed">
                                  <span className="text-primary font-bold">#{idx + 1} {step.label}</span>
                                  {step.summary ? `：${step.summary}` : '：已完成'}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}

                      {cleanContent ? (
                        <div
                          className="rounded-xl rounded-tl-none px-3.5 py-3 text-white text-sm leading-7 shadow-sm font-serif tracking-wide break-words [&_p]:my-1.5 [&_p:first-child]:mt-0 [&_p:last-child]:mb-0 [&_ul]:my-2 [&_ul]:pl-4 [&_ol]:my-2 [&_ol]:pl-4 [&_li]:my-1 [&_strong]:text-white [&_strong]:font-bold bg-[#0f282d] border border-primary/20"
                          dangerouslySetInnerHTML={{ __html: renderMarkdown(cleanContent) }}
                        />
                      ) : !chartData ? (
                        <div className="rounded-xl rounded-tl-none px-4 py-3 text-sm leading-relaxed shadow-sm font-serif tracking-wide flex items-center gap-2 bg-[#0f282d] border border-primary/20">
                          <div className="flex items-center gap-1">
                            <span className="w-1.5 h-1.5 rounded-full bg-primary/80 animate-bounce" style={{ animationDelay: '0ms', animationDuration: '1.2s' }}></span>
                            <span className="w-1.5 h-1.5 rounded-full bg-primary/60 animate-bounce" style={{ animationDelay: '200ms', animationDuration: '1.2s' }}></span>
                            <span className="w-1.5 h-1.5 rounded-full bg-primary/40 animate-bounce" style={{ animationDelay: '400ms', animationDuration: '1.2s' }}></span>
                          </div>
                          <span className="text-white/50 text-xs tracking-wider">{msg.statusText || '正在生成回复...'}</span>
                        </div>
                      ) : null}

                      {/* Interactive Visualization Card */}
                      {chartData && (
                        <PrismChartCard
                          chart={chartData}
                          onAskQuestion={(q) => void sendTextPrompt(q)}
                          onQuickLogFood={(food) => void handleQuickLog(food)}
                        />
                      )}

                      {/* HITL Confirmation Action Card */}
                      {pendingAction && (
                        <AgentActionCard
                          action={pendingAction}
                          onConfirm={(aid) => handleConfirmPendingAction(msg.id, aid)}
                          onReject={(aid) => handleRejectPendingAction(msg.id, aid)}
                        />
                      )}

                      {/* Evidence & Attribution Footer */}
                      {!msg.isStreaming && (citations.length > 0 || knowledge?.cloud_blocked_reason) && (
                        <div className="rounded-[12px] border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-[11px] font-serif text-slate-400">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-white/55">
                              {knowledge?.cloud_blocked_reason || '依据本地规则与权威营养档案生成'}
                            </span>
                            {citations.length > 0 && (
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedCitations((prev) => ({ ...prev, [msg.id]: !isCiteOpen }))
                                }
                                className="shrink-0 inline-flex items-center gap-0.5 font-bold text-primary hover:text-primary/80"
                              >
                                <span>权威依据 ({citations.length})</span>
                                <span className={`material-symbols-outlined text-[14px] transition-transform ${isCiteOpen ? 'rotate-180' : ''}`}>
                                  expand_more
                                </span>
                              </button>
                            )}
                          </div>
                          {isCiteOpen && citations.length > 0 && (
                            <ul className="mt-2 space-y-1 border-t border-white/[0.06] pt-2 text-[10px] text-slate-300">
                              {citations.map((c, idx) => (
                                <li key={`${c.source_code}-${idx}`} className="leading-relaxed">
                                  · {c.source_title}
                                  {c.issuing_body ? `（${c.issuing_body}）` : ''}
                                  {c.section_ref ? ` · ${c.section_ref}` : ''}
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}

                      {msg.recognizedFoods && msg.recognizedFoods.length > 0 && !pendingIntakeSession && (
                        <div className="mt-1 rounded-2xl border border-primary/20 bg-primary/[0.06] p-3">
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <p className="text-xs font-serif font-bold tracking-wide text-primary">
                                下一步：确认要写入日志的食物
                              </p>
                              <p className="mt-1 text-[11px] leading-relaxed text-slate-400 font-serif tracking-wide">
                                点选后会直接按当前时间归入对应餐次。
                              </p>
                            </div>
                            <span className="material-symbols-outlined shrink-0 text-[18px] text-primary/80">add_task</span>
                          </div>
                          <div className="mt-3 flex flex-col gap-2">
                            {msg.recognizedFoods.slice(0, 3).map((food, idx) => (
                              <button
                                key={`${food.food_name}-${idx}`}
                                onClick={() => handleQuickLog(food)}
                                className="flex w-full items-center justify-between gap-3 rounded-2xl border border-primary/25 bg-[#0f282d]/80 px-3 py-2.5 text-left transition-colors hover:bg-primary/10 active:scale-[0.99]"
                              >
                                <span className="min-w-0">
                                  <span className="block truncate text-sm font-serif font-bold tracking-wide text-white">
                                    {food.food_name}
                                  </span>
                                  <span className="mt-0.5 block truncate text-[11px] font-serif tracking-wide text-slate-400">
                                    {formatRecognizedFoodMeta(food) || '识别结果待补充分量'}
                                  </span>
                                </span>
                                <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-primary px-2.5 py-1 text-[11px] font-serif font-bold tracking-wide text-background-dark">
                                  写入
                                  <span className="material-symbols-outlined text-[14px]">arrow_forward</span>
                                </span>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })()}
            </React.Fragment>
          );
        })}

        <div ref={messagesEndRef} />
      </div>

      {/* Two-Row Diet Management Agent Composer */}
      <div className="shrink-0 relative z-30 px-3 sm:px-4 pt-2 pb-[90px] border-t border-white/[0.06] bg-gradient-to-t from-[#080c0d] via-[#0c1416]/95 to-[#0c1416]/85 backdrop-blur-xl">
        {composerBusyMessage && (
          <div className="mb-2 flex items-start gap-2 rounded-2xl border border-primary/25 bg-[#0f282d]/95 px-3 py-2.5 text-xs text-primary font-serif tracking-wide shadow-lg">
            <span className="material-symbols-outlined mt-0.5 text-[16px] animate-pulse">progress_activity</span>
            <span className="leading-relaxed">{composerBusyMessage}</span>
          </div>
        )}

        {intakeError && (
          <div className="mb-2 rounded-2xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200 font-serif tracking-wide">
            {intakeError}
          </div>
        )}

        {/* Quick Tools & Actions Popover (`+` Menu) */}
        {showPlusMenu && (
          <div
            ref={plusMenuRef}
            role="dialog"
            aria-label="快捷工具菜单"
            className="mb-2 rounded-2xl border border-[#1f272a] bg-[#0d1618]/98 p-3 shadow-2xl backdrop-blur-xl"
          >
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="font-serif text-xs font-bold tracking-wide text-primary">快捷工具与操作</div>
                <div className="font-serif text-[10px] text-white/45">日常直接打字提问，Agent 也会自主选择调用</div>
              </div>
              <button
                type="button"
                onClick={() => {
                  setShowPlusMenu(false);
                  setShowComparePicker(false);
                }}
                aria-label="关闭快捷工具菜单"
                className="rounded-full p-1 text-white/45 hover:bg-white/5 hover:text-white"
              >
                <span className="material-symbols-outlined text-[16px]">close</span>
              </button>
            </div>

            <div className="grid grid-cols-3 gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setExplicitTextLogMode((prev) => !prev);
                  setPendingTextClarification(null);
                  setShowPlusMenu(false);
                  setShowComparePicker(false);
                  textareaRef.current?.focus();
                }}
                className={`flex flex-col items-start gap-0.5 rounded-[12px] border px-2.5 py-2 text-left transition-colors ${
                  explicitTextLogMode
                    ? 'border-primary/50 bg-primary/15 text-primary'
                    : 'border-white/[0.08] bg-white/[0.03] text-slate-200 hover:border-primary/35'
                }`}
              >
                <span className="material-symbols-outlined text-[16px] text-primary">edit_note</span>
                <span className="font-serif text-xs font-bold">文本记餐</span>
                <span className="line-clamp-1 font-serif text-[9px] text-white/45">解析文字录入饮食</span>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('帮我复盘今天的代谢余额和饮食风险，下一餐怎么吃？')}
                className="flex flex-col items-start gap-0.5 rounded-[12px] border border-white/[0.08] bg-white/[0.03] px-2.5 py-2 text-left text-slate-200 transition-colors hover:border-primary/35"
              >
                <span className="material-symbols-outlined text-[16px] text-ochre">donut_large</span>
                <span className="font-serif text-xs font-bold">今日代谢配餐</span>
                <span className="line-clamp-1 font-serif text-[9px] text-white/45">余额仪表盘与配餐</span>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('帮我看看最近 7 天的热量、钠和嘌呤趋势')}
                className="flex flex-col items-start gap-0.5 rounded-[12px] border border-white/[0.08] bg-white/[0.03] px-2.5 py-2 text-left text-slate-200 transition-colors hover:border-primary/35"
              >
                <span className="material-symbols-outlined text-[16px] text-primary">show_chart</span>
                <span className="font-serif text-xs font-bold">7日趋势</span>
                <span className="line-clamp-1 font-serif text-[9px] text-white/45">近一周摄入曲线</span>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('分析我今日三大营养素供能比和膳食纤维')}
                className="flex flex-col items-start gap-0.5 rounded-[12px] border border-white/[0.08] bg-white/[0.03] px-2.5 py-2 text-left text-slate-200 transition-colors hover:border-primary/35"
              >
                <span className="material-symbols-outlined text-[16px] text-emerald-400">pie_chart</span>
                <span className="font-serif text-xs font-bold">供能比</span>
                <span className="line-clamp-1 font-serif text-[9px] text-white/45">宏量营养素评估</span>
              </button>

              <button
                type="button"
                onClick={() => setShowComparePicker((prev) => !prev)}
                className={`flex flex-col items-start gap-0.5 rounded-[12px] border px-2.5 py-2 text-left transition-colors ${
                  showComparePicker
                    ? 'border-primary/50 bg-primary/15 text-primary'
                    : 'border-white/[0.08] bg-white/[0.03] text-slate-200 hover:border-primary/35'
                }`}
              >
                <span className="material-symbols-outlined text-[16px] text-emerald-400">compare_arrows</span>
                <span className="font-serif text-xs font-bold">食物对比</span>
                <span className="line-clamp-1 font-serif text-[9px] text-white/45">158 项成分表 PK</span>
              </button>

              <button
                type="button"
                onClick={() => void sendTextPrompt('展示权威食物营养红黑榜')}
                className="flex flex-col items-start gap-0.5 rounded-[12px] border border-white/[0.08] bg-white/[0.03] px-2.5 py-2 text-left text-slate-200 transition-colors hover:border-primary/35"
              >
                <span className="material-symbols-outlined text-[16px] text-purple">leaderboard</span>
                <span className="font-serif text-xs font-bold">红黑榜</span>
                <span className="line-clamp-1 font-serif text-[9px] text-white/45">高嘌呤高钠排行榜</span>
              </button>
            </div>

            {showComparePicker && (
              <div className="mt-2.5 space-y-2 rounded-[12px] border border-white/10 bg-background-dark/80 p-2.5">
                <div className="font-serif text-[11px] font-bold text-slate-300">
                  从 158 项权威食物库任选两项交由 Agent 对比
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <select
                    aria-label="对比食物A"
                    value={compareLeftCode}
                    onChange={(e) => setCompareLeftCode(e.target.value)}
                    className="min-w-0 rounded-[10px] border border-white/10 bg-surface-dark px-2 py-1.5 font-serif text-xs text-white focus:border-primary/50 focus:outline-none"
                  >
                    {catalogFoods.length === 0 ? (
                      <option value="chicken_egg">鸡蛋</option>
                    ) : (
                      catalogFoods.map((f) => (
                        <option key={f.food_code} value={f.food_code}>
                          {f.name_zh}
                        </option>
                      ))
                    )}
                  </select>
                  <select
                    aria-label="对比食物B"
                    value={compareRightCode}
                    onChange={(e) => setCompareRightCode(e.target.value)}
                    className="min-w-0 rounded-[10px] border border-white/10 bg-surface-dark px-2 py-1.5 font-serif text-xs text-white focus:border-primary/50 focus:outline-none"
                  >
                    {catalogFoods.length === 0 ? (
                      <option value="salted_duck_egg">咸鸭蛋</option>
                    ) : (
                      catalogFoods.map((f) => (
                        <option key={f.food_code} value={f.food_code}>
                          {f.name_zh}
                        </option>
                      ))
                    )}
                  </select>
                </div>
                <button
                  type="button"
                  disabled={compareLeftCode === compareRightCode}
                  onClick={() => {
                    const leftName =
                      catalogFoods.find((f) => f.food_code === compareLeftCode)?.name_zh || '鸡蛋';
                    const rightName =
                      catalogFoods.find((f) => f.food_code === compareRightCode)?.name_zh || '咸鸭蛋';
                    void sendTextPrompt(`对比一下${leftName}和${rightName}`);
                  }}
                  className="w-full rounded-[10px] bg-primary py-1.5 font-serif text-xs font-bold text-background-dark disabled:opacity-45"
                >
                  {compareLeftCode === compareRightCode ? '请选择两种不同食物' : '让 Agent 生成 5 维对比'}
                </button>
              </div>
            )}
          </div>
        )}

        {/* Context Inspection Popover */}
        {showContextPopover && (
          <div
            role="dialog"
            aria-label="当前上下文情况"
            className="mb-2 rounded-2xl border border-[#1f272a] bg-[#0d1618]/98 p-3 shadow-2xl backdrop-blur-xl"
          >
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-serif text-xs font-bold text-white">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: contextRingColor }} />
                <span>当前上下文与引擎状态</span>
              </div>
              <button
                type="button"
                onClick={() => setShowContextPopover(false)}
                aria-label="关闭上下文详情"
                className="rounded-full p-1 text-white/45 hover:bg-white/5 hover:text-white"
              >
                <span className="material-symbols-outlined text-[16px]">close</span>
              </button>
            </div>
            <div className="space-y-1.5 font-serif text-[11px] text-slate-300">
              <div className="flex items-center justify-between">
                <span className="text-white/50">上下文 Token 占用</span>
                <span className="tabular-nums text-white">
                  {contextUsagePct}% ·{' '}
                  {liveUsage
                    ? `${liveUsage.prompt_tokens}/${liveUsage.context_budget_tokens} tok`
                    : `${messages.length} 条消息`}
                </span>
              </div>
              {(liveUsage?.tokens_per_sec || liveUsage?.has_rolling_summary) && (
                <div className="flex items-center justify-between">
                  <span className="text-white/50">引擎性能与压缩</span>
                  <span className="tabular-nums text-emerald-400">
                    {liveUsage?.tokens_per_sec ? `${liveUsage.tokens_per_sec} tok/s` : '已就绪'}
                    {liveUsage?.has_rolling_summary ? ' · 滚动摘要已启用' : ''}
                  </span>
                </div>
              )}
              <div className="flex items-center justify-between gap-2">
                <span className="shrink-0 text-white/50">已挂载健康档案</span>
                <span className="truncate text-right text-ochre">
                  {activeConditions.length > 0 ? activeConditions.map((c) => c.title).join('、') : '暂未设置慢病/过敏'}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-white/50">今日饮食记录</span>
                <span className="tabular-nums text-primary">
                  {todayMeals.length} 笔 · 剩余 {remCal === null ? '待算' : `${remCal} kcal`}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-white/50">Agent 工具与 MCP 生态</span>
                <span className="text-emerald-400">11 读 + 5 HITL 写 · 158 食物库</span>
              </div>
            </div>

            <div className="mt-2.5 border-t border-white/[0.07] pt-2">
              <div className="mb-1.5 flex items-center justify-between font-serif text-[11px]">
                <span className="font-bold text-slate-200">长期饮食记忆</span>
                <span className="text-white/45">{isLoadingMemories ? '加载中...' : `${userMemories.length} 条`}</span>
              </div>
              {userMemories.length === 0 ? (
                <div className="font-serif text-[10px] text-white/40">
                  暂无长期记忆，可在对话中说“记住我不吃香菜”由 Agent 保存。
                </div>
              ) : (
                <div className="max-h-24 space-y-1 overflow-y-auto pr-1">
                  {userMemories.map((mem) => (
                    <div
                      key={mem.id}
                      className="flex items-center justify-between gap-2 rounded-[8px] border border-white/[0.06] bg-white/[0.03] px-2 py-1 text-[10px] font-serif"
                    >
                      <span className="truncate text-slate-200">
                        <span className="text-primary">[{mem.category_label}]</span> {mem.content}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          void AgentAPI.deleteMemory(mem.id).then(() => loadUserMemories());
                        }}
                        aria-label={`删除记忆 ${mem.content}`}
                        className="shrink-0 text-white/40 hover:text-red-300"
                      >
                        <span className="material-symbols-outlined text-[14px]">delete_outline</span>
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={handleCreateNewSession}
              className="mt-2.5 w-full rounded-[10px] border border-primary/30 bg-primary/10 py-1.5 font-serif text-[11px] font-bold text-primary hover:bg-primary/20"
            >
              开启新会话（释放上下文）
            </button>
          </div>
        )}

        {pendingImage && (
          <div className="mb-2 flex items-center gap-3 rounded-2xl border border-primary/20 bg-surface-dark/95 p-2.5 shadow-lg">
            <div className="relative h-16 w-16 shrink-0 overflow-hidden rounded-2xl border border-white/10">
              <img src={pendingImage.url} alt="待发送图片" className="h-full w-full object-cover" />
            </div>
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="material-symbols-outlined text-[16px] text-primary">image</span>
                <p className="text-xs font-bold text-white font-serif tracking-wide">图片已准备好</p>
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-400 font-serif">
                可先补充提示词，也可直接发送识别。
              </p>
              <p className="mt-0.5 truncate text-[11px] text-slate-600 font-serif">{pendingImage.file.name}</p>
            </div>
            <button
              onClick={clearPendingImage}
              disabled={isParsingIntake || isSubmittingIntake}
              className="h-8 w-8 rounded-full bg-white/10 text-slate-300 hover:bg-white/20 hover:text-white disabled:opacity-50"
              aria-label="移除图片"
            >
              <span className="material-symbols-outlined text-base">close</span>
            </button>
          </div>
        )}

        {/* Unified Two-Row Agent Composer Card */}
        <div className="rounded-[22px] border border-[#1f272a] bg-surface-dark/95 shadow-[0_8px_28px_rgba(0,0,0,0.45)] transition-colors focus-within:border-primary/40">
          {/* Row 1: Full-width Input */}
          <div className="px-3.5 pt-2.5 pb-1">
            <textarea
              ref={textareaRef}
              value={inputValue}
              onChange={handleTextareaInput}
              onKeyDown={handleKeyDown}
              placeholder={composerPlaceholder}
              rows={1}
              className={`w-full resize-none bg-transparent text-sm leading-6 font-medium tracking-wide text-white caret-primary outline-none placeholder:text-slate-500 focus:ring-0 font-serif max-h-[112px] ${isListening ? 'animate-pulse' : ''}`}
            />
          </div>

          {/* Row 2: Left (`+`, Context Progress) & Right (Image, Mic, Send) */}
          <div className="flex items-center justify-between gap-2 px-2 pb-2 pt-1">
            <div className="flex items-center gap-1.5 min-w-0">
              <button
                type="button"
                onClick={() => {
                  setShowContextPopover(false);
                  setShowPlusMenu((prev) => !prev);
                }}
                aria-label="打开快捷工具菜单"
                aria-expanded={showPlusMenu}
                className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full border transition-colors ${
                  showPlusMenu
                    ? 'border-primary/50 bg-primary/15 text-primary'
                    : 'border-white/10 bg-white/[0.04] text-slate-300 hover:border-primary/35 hover:text-white'
                }`}
              >
                <span className={`material-symbols-outlined text-[18px] transition-transform duration-200 ${showPlusMenu ? 'rotate-45' : ''}`}>
                  add
                </span>
              </button>

              <button
                type="button"
                onClick={() => {
                  setShowPlusMenu(false);
                  setShowContextPopover((prev) => {
                    const next = !prev;
                    if (next) void loadUserMemories();
                    return next;
                  });
                }}
                aria-label="查看当前上下文情况"
                aria-expanded={showContextPopover}
                className={`inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border px-2.5 transition-colors ${
                  showContextPopover
                    ? 'border-primary/45 bg-primary/10 text-white'
                    : 'border-white/[0.08] bg-white/[0.03] text-slate-300 hover:border-white/20'
                }`}
              >
                <svg width="16" height="16" viewBox="0 0 16 16" className="-rotate-90 shrink-0" aria-hidden="true">
                  <circle cx="8" cy="8" r="6" fill="none" stroke="rgba(255,255,255,0.14)" strokeWidth="2" />
                  <circle
                    cx="8"
                    cy="8"
                    r="6"
                    fill="none"
                    stroke={contextRingColor}
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeDasharray={ringCircumference}
                    strokeDashoffset={ringOffset}
                  />
                </svg>
                <span className="font-serif text-[11px] font-bold tabular-nums">{contextUsagePct}%</span>
              </button>

              {explicitTextLogMode && (
                <button
                  type="button"
                  onClick={() => {
                    setExplicitTextLogMode(false);
                    setPendingTextClarification(null);
                  }}
                  aria-label="退出文本记餐模式"
                  className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-primary/40 bg-primary/15 px-2 font-serif text-[10px] font-bold text-primary hover:bg-primary/25"
                >
                  <span>文本记餐</span>
                  <span className="material-symbols-outlined text-[12px]">close</span>
                </button>
              )}
            </div>

            <div className="flex items-center gap-1 shrink-0">
              <button
                type="button"
                onClick={handleGalleryClick}
                disabled={isParsingIntake || isSubmittingIntake}
                className="flex h-8 w-8 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-white/[0.06] hover:text-white disabled:cursor-not-allowed disabled:opacity-50"
                aria-label="添加图片"
                title="上传食物图片"
              >
                <span className="material-symbols-outlined text-[19px]">add_photo_alternate</span>
              </button>

              <button
                type="button"
                onClick={startListening}
                disabled={isListening || isParsingIntake || isSubmittingIntake}
                className={`flex h-8 w-8 items-center justify-center rounded-full transition-all duration-300 ${
                  isListening
                    ? 'scale-110 bg-primary/15 text-primary'
                    : 'text-slate-400 hover:bg-white/[0.06] hover:text-white'
                } ${isParsingIntake || isSubmittingIntake ? 'opacity-50 cursor-not-allowed' : ''}`}
                title="语音录入饮食"
                aria-label="语音录入饮食"
              >
                <span className="material-symbols-outlined text-[19px]">mic</span>
              </button>

              {isSending ? (
                <button
                  type="button"
                  onClick={handleStopStreaming}
                  aria-label="停止生成"
                  title="停止生成"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-red-400/40 bg-red-500/20 text-red-300 transition-colors hover:bg-red-500/30"
                >
                  <span className="h-3 w-3 rounded-[2px] bg-red-400" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSendMessage}
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full font-bold transition-all duration-300 ${
                    canSendComposer
                      ? 'bg-primary text-background-dark shadow-[0_0_16px_rgba(17,196,212,0.3)] hover:bg-primary/90'
                      : 'bg-white/10 text-white/30'
                  }`}
                  disabled={!canSendComposer || isParsingIntake || isSubmittingIntake}
                  aria-label={sendButtonLabel}
                  title={sendButtonLabel}
                >
                  <span className="material-symbols-outlined text-[18px]">arrow_upward</span>
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* History Sessions Drawer */}
      {showSessionDrawer && (
        <div className="fixed inset-0 z-[80] flex justify-end bg-black/70 backdrop-blur-sm">
          <div className="flex-1" onClick={() => setShowSessionDrawer(false)} />
          <div
            ref={sessionDrawerRef}
            role="dialog"
            aria-modal="true"
            aria-label="历史会话"
            className="flex h-full w-72 flex-col border-l border-white/10 bg-[#0d1517] shadow-2xl"
          >
            <div className="flex items-center justify-between border-b border-white/10 px-4 py-3.5">
              <h3 className="font-serif text-base font-bold text-white">历史会话</h3>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={handleCreateNewSession}
                  className="rounded-lg border border-primary/35 bg-primary/15 px-2.5 py-1 font-serif text-xs font-bold text-primary hover:bg-primary/25"
                >
                  + 新建
                </button>
                <button
                  type="button"
                  onClick={() => setShowSessionDrawer(false)}
                  aria-label="关闭历史会话"
                  className="rounded-full p-1 text-white/50 hover:text-white"
                >
                  <span className="material-symbols-outlined text-[18px]">close</span>
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {isLoadingSessions ? (
                <div className="py-8 text-center font-serif text-xs text-slate-400">正在加载历史会话...</div>
              ) : sessions.length === 0 ? (
                <div className="py-8 text-center font-serif text-xs text-slate-500">暂无历史会话</div>
              ) : (
                sessions.map((s) => {
                  const active = s.id === sessionId;
                  return (
                    <div
                      key={s.id}
                      onClick={() => void handleSwitchSession(s.id)}
                      className={`flex cursor-pointer items-center justify-between gap-2 rounded-2xl border px-3 py-2.5 transition-colors ${
                        active
                          ? 'border-primary/45 bg-primary/10'
                          : 'border-white/[0.06] bg-white/[0.02] hover:border-white/15'
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-serif text-xs font-bold text-white">{s.title}</div>
                        <div className="mt-0.5 font-serif text-[10px] text-white/45">
                          {s.message_count} 条消息 · {new Date(s.updated_at).toLocaleDateString('zh-CN')}
                        </div>
                      </div>
                      <button
                        type="button"
                        aria-label={`删除会话 ${s.title}`}
                        onClick={(e) => void handleDeleteSession(s.id, e)}
                        className="rounded-lg p-1 text-white/35 hover:bg-red-500/10 hover:text-red-300"
                      >
                        <span className="material-symbols-outlined text-[16px]">delete</span>
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}

      {pendingIntakeSession && (
        <IntakeConfirmationSheet
          session={pendingIntakeSession}
          isSubmitting={isSubmittingIntake}
          error={intakeError}
          reevaluatingDraftIds={reevaluatingDraftIds}
          staleEvaluationDraftIds={staleEvaluationDraftIds}
          onClose={() => {
            setIntakeError(null);
            setReevaluatingDraftIds([]);
            setStaleEvaluationDraftIds([]);
            onPendingIntakeSessionChange(null);
          }}
          onChangeCandidate={handlePendingCandidateChange}
          onDeleteCandidate={handleDeletePendingCandidate}
          onAddCandidate={handleAddPendingCandidate}
          onReevaluateCandidate={handleReevaluatePendingCandidate}
          onConfirm={handleConfirmIntake}
        />
      )}
    </div>
  );
};

export default ChatView;
