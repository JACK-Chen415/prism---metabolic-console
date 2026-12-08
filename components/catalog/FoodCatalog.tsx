import React, { FormEvent, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { CatalogAPI, CatalogCategory, CatalogFood, FoodFields, nutrients } from '../../services/catalog';
import { Flip, gsap, useGSAP } from '../../utils/gsap';

const field =
  'block w-full rounded-[12px] border border-white/10 bg-background-dark/80 px-3.5 py-2.5 text-sm text-white placeholder:text-white/30 focus:border-primary/60 focus:outline-none focus:ring-1 focus:ring-primary/30 transition-colors';
const ghostButton =
  'inline-flex items-center justify-center gap-1.5 rounded-[10px] border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-serif font-bold tracking-wide text-slate-200 hover:border-primary/40 hover:bg-primary/10 hover:text-primary active:scale-95 transition-all disabled:opacity-45';
const dangerButton =
  'inline-flex items-center justify-center gap-1 rounded-[10px] border border-red-400/20 bg-red-500/10 px-2.5 py-1.5 text-xs font-serif font-bold tracking-wide text-red-300 hover:border-red-400/45 hover:bg-red-500/20 active:scale-95 transition-all disabled:opacity-45';
const primaryButton =
  'inline-flex items-center justify-center gap-1.5 rounded-[10px] bg-primary px-4 py-2 text-xs font-serif font-bold tracking-wide text-background-dark shadow-glow-cyan hover:bg-primary/90 active:scale-95 transition-all disabled:opacity-45';

const errorMessage = (error: unknown) => error instanceof Error ? error.message : '请求失败，请重试';

type Editor = { type: 'category'; item?: CatalogCategory } | { type: 'food'; item?: CatalogFood };

type CategoryVisual = {
  icon: string;
  iconBg: string;
  iconColor: string;
  badge: string;
};

const getCategoryVisual = (code: string, label: string): CategoryVisual => {
  const key = `${code} ${label}`.toLowerCase();
  if (/staple|grain|rice|主食|谷物|面/.test(key)) {
    return {
      icon: 'rice_bowl',
      iconBg: 'bg-ochre/10 border-ochre/20',
      iconColor: 'text-ochre',
      badge: 'border-ochre/25 bg-ochre/10 text-ochre',
    };
  }
  if (/fish|seafood|aqua|水产|鱼|虾|贝/.test(key)) {
    return {
      icon: 'set_meal',
      iconBg: 'bg-primary/10 border-primary/20',
      iconColor: 'text-primary',
      badge: 'border-primary/25 bg-primary/10 text-primary',
    };
  }
  if (/egg|蛋/.test(key)) {
    return {
      icon: 'egg',
      iconBg: 'bg-amber-400/10 border-amber-400/20',
      iconColor: 'text-amber-300',
      badge: 'border-amber-400/25 bg-amber-400/10 text-amber-300',
    };
  }
  if (/meat|poultry|肉|禽/.test(key)) {
    return {
      icon: 'kebab_dining',
      iconBg: 'bg-[#fa5c38]/10 border-[#fa5c38]/20',
      iconColor: 'text-[#fa5c38]',
      badge: 'border-[#fa5c38]/25 bg-[#fa5c38]/10 text-[#fa5c38]',
    };
  }
  if (/nut|seed|坚果|种子|核桃|芝麻/.test(key)) {
    return {
      icon: 'grain',
      iconBg: 'bg-ochre/10 border-ochre/20',
      iconColor: 'text-ochre',
      badge: 'border-ochre/25 bg-ochre/10 text-ochre',
    };
  }
  if (/fungi|mushroom|algae|菌|藻|菇|木耳|海带|紫菜/.test(key)) {
    return {
      icon: 'forest',
      iconBg: 'bg-teal-400/10 border-teal-400/20',
      iconColor: 'text-teal-300',
      badge: 'border-teal-400/25 bg-teal-400/10 text-teal-300',
    };
  }
  if (/veg|green|蔬菜|青菜/.test(key)) {
    return {
      icon: 'eco',
      iconBg: 'bg-emerald-500/10 border-emerald-500/20',
      iconColor: 'text-emerald-400',
      badge: 'border-emerald-500/25 bg-emerald-500/10 text-emerald-400',
    };
  }
  if (/fruit|水果|果/.test(key)) {
    return {
      icon: 'nutrition',
      iconBg: 'bg-emerald-400/10 border-emerald-400/20',
      iconColor: 'text-emerald-300',
      badge: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-300',
    };
  }
  if (/drink|tea|coffee|beverage|饮|茶|水|酒/.test(key)) {
    return {
      icon: 'local_cafe',
      iconBg: 'bg-sky-400/10 border-sky-400/20',
      iconColor: 'text-sky-300',
      badge: 'border-sky-400/25 bg-sky-400/10 text-sky-300',
    };
  }
  if (/dairy|milk|乳|奶/.test(key)) {
    return {
      icon: 'water_drop',
      iconBg: 'bg-mineral/15 border-mineral/25',
      iconColor: 'text-mineral',
      badge: 'border-mineral/30 bg-mineral/15 text-mineral',
    };
  }
  if (/bean|soy|tofu|豆/.test(key)) {
    return {
      icon: 'spa',
      iconBg: 'bg-teal-400/10 border-teal-400/20',
      iconColor: 'text-teal-300',
      badge: 'border-teal-400/25 bg-teal-400/10 text-teal-300',
    };
  }
  if (/snack|dessert|cake|零食|甜|点/.test(key)) {
    return {
      icon: 'cookie',
      iconBg: 'bg-purple/10 border-purple/20',
      iconColor: 'text-purple',
      badge: 'border-purple/25 bg-purple/10 text-purple',
    };
  }
  return {
    icon: 'restaurant',
    iconBg: 'bg-white/[0.06] border-white/10',
    iconColor: 'text-mineral',
    badge: 'border-white/15 bg-white/[0.06] text-slate-300',
  };
};

export default function FoodCatalog({ admin }: { admin: boolean }) {
  const [categories, setCategories] = useState<CatalogCategory[]>([]);
  const [foods, setFoods] = useState<CatalogFood[]>([]);
  const [category, setCategory] = useState('');
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState('');
  const [detail, setDetail] = useState<CatalogFood>();
  const [editor, setEditor] = useState<Editor>();
  const [managing, setManaging] = useState(false);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [detailError, setDetailError] = useState('');

  const catalogRef = useRef<HTMLElement>(null);
  const catGroupRef = useRef<HTMLDivElement>(null);
  const catFlipStateRef = useRef<Flip.FlipState | null>(null);
  const reduceMotionRef = useRef(false);

  const captureCatFlip = () => {
    if (!catGroupRef.current || reduceMotionRef.current) return;
    const targets = catGroupRef.current.querySelectorAll('[data-flip-id="catalog-cat-pill"]');
    if (targets.length > 0) {
      catFlipStateRef.current = Flip.getState(targets);
    }
  };

  useLayoutEffect(() => {
    const state = catFlipStateRef.current;
    catFlipStateRef.current = null;
    if (!state || !catGroupRef.current || reduceMotionRef.current) return;
    const targets = catGroupRef.current.querySelectorAll('[data-flip-id="catalog-cat-pill"]');
    if (targets.length === 0) return;

    const ctx = gsap.context(() => {
      Flip.from(state, {
        targets,
        duration: 0.36,
        ease: 'power3.out',
        simple: true,
        clearProps: 'transform',
      });
    }, catGroupRef);

    return () => ctx.revert();
  }, [category]);

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        const reduceMotion = Boolean(context.conditions?.reduceMotion);
        reduceMotionRef.current = reduceMotion;
        if (reduceMotion || loading || foods.length === 0) return;
        const rows = catalogRef.current?.querySelectorAll('.catalog-food-row');
        if (!rows || rows.length === 0) return;
        gsap.fromTo(
          Array.from(rows).slice(0, 14),
          { y: 10, opacity: 0 },
          { y: 0, opacity: 1, duration: 0.3, stagger: 0.03, ease: 'power2.out', clearProps: 'transform,opacity' }
        );
      });
      return () => mm.revert();
    },
    { scope: catalogRef, dependencies: [loading, foods.length, query, category, revision] }
  );

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        if (context.conditions?.reduceMotion || !detail) return;
        const card = catalogRef.current?.querySelector('.catalog-detail-card');
        if (!card) return;
        const metrics = card.querySelectorAll('.catalog-metric-tile');
        const macros = card.querySelectorAll('.catalog-macro-chip');
        const tl = gsap.timeline();
        tl.fromTo(
          card,
          { y: 12, opacity: 0, scale: 0.985 },
          { y: 0, opacity: 1, scale: 1, duration: 0.32, ease: 'power3.out', clearProps: 'transform,opacity' },
          0
        );
        if (metrics.length > 0) {
          tl.fromTo(
            metrics,
            { y: 8, opacity: 0 },
            { y: 0, opacity: 1, duration: 0.24, stagger: 0.05, ease: 'power2.out', clearProps: 'transform,opacity' },
            0.08
          );
        }
        if (macros.length > 0) {
          tl.fromTo(
            macros,
            { y: 6, opacity: 0 },
            { y: 0, opacity: 1, duration: 0.22, stagger: 0.025, ease: 'power2.out', clearProps: 'transform,opacity' },
            0.14
          );
        }
      });
      return () => mm.revert();
    },
    { scope: catalogRef, dependencies: [detail?.food_code, detail] }
  );

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        if (context.conditions?.reduceMotion || !managing) return;
        const panel = catalogRef.current?.querySelector('.catalog-admin-panel');
        if (panel) {
          gsap.fromTo(
            panel,
            { y: -8, opacity: 0 },
            { y: 0, opacity: 1, duration: 0.28, ease: 'power2.out', clearProps: 'transform,opacity' }
          );
        }
      });
      return () => mm.revert();
    },
    { scope: catalogRef, dependencies: [managing] }
  );

  useGSAP(
    () => {
      const mm = gsap.matchMedia();
      mm.add({ reduceMotion: '(prefers-reduced-motion: reduce)' }, (context) => {
        if (context.conditions?.reduceMotion || !editor) return;
        const form = catalogRef.current?.querySelector('.catalog-editor-form');
        if (form) {
          gsap.fromTo(
            form,
            { y: 10, opacity: 0, scale: 0.985 },
            { y: 0, opacity: 1, scale: 1, duration: 0.28, ease: 'power2.out', clearProps: 'transform,opacity' }
          );
        }
      });
      return () => mm.revert();
    },
    { scope: catalogRef, dependencies: [editor] }
  );

  useEffect(() => {
    let active = true;
    CatalogAPI.categories().then(items => {
      if (active) setCategories(items);
    }).catch(cause => {
      if (active) setError(errorMessage(cause));
    });
    return () => { active = false; };
  }, [revision]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    CatalogAPI.foods(query, category).then(items => {
      if (active) setFoods(items);
    }).catch(cause => {
      if (active) {
        setFoods([]);
        setError(errorMessage(cause));
      }
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [query, category, revision]);

  useEffect(() => {
    if (!selected) return;
    let active = true;
    CatalogAPI.food(selected).then(item => {
      if (active) setDetail(item);
    }).catch(cause => {
      if (active) setDetailError(errorMessage(cause));
    });
    return () => { active = false; };
  }, [selected, revision]);

  const changeFilter = () => {
    setSelected('');
    setDetail(undefined);
    setDetailError('');
    setError('');
  };

  async function mutate(operation: () => Promise<unknown>, success: string) {
    setSaving(true);
    setStatus('');
    setError('');
    try {
      await operation();
      setStatus(success);
      setEditor(undefined);
      setRevision(value => value + 1);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setSaving(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editor) return;
    const data = new FormData(event.currentTarget);
    const read = (name: string) => String(data.get(name) ?? '').trim();
    const editing = Boolean(editor.item);
    if (editor.type === 'category') {
      const code = editor.item?.category_code ?? read('code');
      void mutate(() => CatalogAPI.saveCategory({ category_code: code, name_zh: read('name') }, editing), '分类已保存');
      return;
    }
    const amounts = Object.fromEntries(nutrients.map(([key]) => {
      const value = read(key);
      return [key, value === '' ? null : Number(value)];
    })) as Pick<FoodFields, typeof nutrients[number][0]>;
    const code = editor.item?.food_code ?? read('code');
    void mutate(() => CatalogAPI.saveFood(code, {
      ...amounts,
      name_zh: read('name'),
      category: read('category'),
      aliases: read('aliases').split(/[,，]/).map(item => item.trim()).filter(Boolean),
      nutrition_source: read('nutrition_source') || null,
    }, editing), '食物已保存');
  }

  const categoryName = (code: string) => categories.find(item => item.category_code === code)?.name_zh ?? code;
  const secondaryNutrients = nutrients.filter(([key]) => (
    key !== 'calories_per_100g' && key !== 'sodium_per_100g' && key !== 'purine_per_100g'
  ));

  return (
    <section ref={catalogRef} className="px-4 mt-2 flex flex-col gap-3.5" aria-labelledby="food-catalog-heading">
      {/* Section Header matching AI Insights */}
      <div className="flex items-center justify-between px-2">
        <div className="flex items-center gap-2.5">
          <h2 id="food-catalog-heading" className="text-white font-serif font-bold text-xl tracking-wide">食物目录</h2>
          <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10px] font-serif font-bold tracking-wider text-mineral">
            {loading ? '加载中' : `${foods.length} 项`}
          </span>
        </div>
        {admin && (
          <button
            type="button"
            aria-expanded={managing}
            onClick={() => { setManaging(!managing); setEditor(undefined); }}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-serif font-bold tracking-wide transition-all active:scale-95 ${
              managing
                ? 'border-primary/45 bg-primary/15 text-primary shadow-glow-cyan'
                : 'border-white/10 bg-white/[0.04] text-slate-300 hover:border-primary/40 hover:text-white'
            }`}
          >
            <span className="material-symbols-outlined text-[15px]">tune</span>
            <span>目录管理</span>
          </button>
        )}
      </div>

      {/* Main Glass Card */}
      <div className="relative overflow-hidden rounded-2xl border border-white/[0.08] bg-surface-dark/95 p-4 shadow-lg">
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-br from-white/[0.04] to-transparent opacity-60"></div>
        <div className="pointer-events-none absolute -top-12 -right-12 h-36 w-36 rounded-full bg-primary/10 blur-[64px]"></div>

        <div className="relative z-10 space-y-3.5">
          {/* Integrated Search Bar */}
          <form
            className="flex items-center gap-2 rounded-[14px] border border-white/10 bg-background-dark/85 px-3 py-1.5 focus-within:border-primary/50 focus-within:shadow-glow-cyan transition-all"
            onSubmit={event => { event.preventDefault(); changeFilter(); setQuery(search.trim()); }}
          >
            <span className="material-symbols-outlined text-[18px] text-white/40">search</span>
            <input
              className="min-w-0 flex-1 bg-transparent py-1 text-sm font-serif text-white placeholder:text-white/35 focus:outline-none"
              type="search"
              value={search}
              onChange={event => setSearch(event.target.value)}
              aria-label="搜索食物"
              placeholder="搜索食物名称或别名（如：米饭、西兰花）"
            />
            {query && (
              <button
                type="button"
                onClick={() => { setSearch(''); setQuery(''); changeFilter(); }}
                className="inline-flex items-center gap-0.5 rounded-lg border border-white/10 bg-white/[0.05] px-2 py-1 text-xs font-serif text-slate-300 hover:text-white transition-colors"
              >
                <span className="material-symbols-outlined text-[14px]">close</span>
                <span>清空</span>
              </button>
            )}
            <button
              type="submit"
              className="rounded-lg border border-primary/35 bg-primary/15 px-3 py-1 text-xs font-serif font-bold tracking-wide text-primary hover:bg-primary hover:text-background-dark active:scale-95 transition-all"
            >
              搜索
            </button>
          </form>

          {/* Category Filter Chips (Replaces raw native select) */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between px-0.5">
              <span className="text-[11px] font-serif font-bold tracking-widest text-white/45">食物分类</span>
              {category && (
                <button
                  type="button"
                  onClick={() => { captureCatFlip(); changeFilter(); setCategory(''); }}
                  className="text-[11px] font-serif text-primary/80 hover:text-primary transition-colors"
                >
                  查看全部
                </button>
              )}
            </div>
            <div ref={catGroupRef} className="flex items-center gap-2 overflow-x-auto pb-1" role="group" aria-label="食物分类">
              <button
                type="button"
                aria-pressed={category === ''}
                onClick={() => { if (category !== '') captureCatFlip(); changeFilter(); setCategory(''); }}
                className={`relative shrink-0 overflow-hidden whitespace-nowrap rounded-full border px-3.5 py-1.5 text-xs font-serif tracking-wide transition-colors active:scale-95 ${
                  category === ''
                    ? 'border-transparent font-bold text-primary'
                    : 'border-white/[0.08] bg-white/[0.03] text-white/60 hover:border-white/20 hover:text-white'
                }`}
              >
                {category === '' && (
                  <span
                    data-flip-id="catalog-cat-pill"
                    className="pointer-events-none absolute inset-0 rounded-full border border-primary/45 bg-primary/15 shadow-glow-cyan"
                  />
                )}
                <span className="relative z-10">全部分类</span>
              </button>
              {categories.map(item => {
                const active = category === item.category_code;
                return (
                  <button
                    key={item.category_code}
                    type="button"
                    aria-pressed={active}
                    onClick={() => { if (category !== item.category_code) captureCatFlip(); changeFilter(); setCategory(item.category_code); }}
                    className={`relative shrink-0 overflow-hidden whitespace-nowrap rounded-full border px-3.5 py-1.5 text-xs font-serif tracking-wide transition-colors active:scale-95 ${
                      active
                        ? 'border-transparent font-bold text-primary'
                        : 'border-white/[0.08] bg-white/[0.03] text-white/60 hover:border-white/20 hover:text-white'
                    }`}
                  >
                    {active && (
                      <span
                        data-flip-id="catalog-cat-pill"
                        className="pointer-events-none absolute inset-0 rounded-full border border-primary/45 bg-primary/15 shadow-glow-cyan"
                      />
                    )}
                    <span className="relative z-10">{item.name_zh}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Alerts / Status */}
          {error && (
            <div role="alert" className="flex items-center gap-2 rounded-[12px] border border-red-400/25 bg-red-500/10 px-3 py-2 text-xs text-red-200">
              <span className="material-symbols-outlined text-[16px] text-red-400">error</span>
              <span>{error}</span>
            </div>
          )}
          {status && (
            <div role="status" className="flex items-center gap-2 rounded-[12px] border border-emerald-400/25 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
              <span className="material-symbols-outlined text-[16px] text-emerald-400">check_circle</span>
              <span>{status}</span>
            </div>
          )}

          {/* Admin Management Panel */}
          {managing && admin && (
            <div className="catalog-admin-panel space-y-3 rounded-2xl border border-primary/20 bg-background-dark/65 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-serif font-bold tracking-wider text-primary">目录维护工作台</span>
                <div className="flex flex-wrap gap-2">
                  <button className={ghostButton} disabled={saving} onClick={() => setEditor({ type: 'category' })}>
                    <span className="material-symbols-outlined text-[15px] text-primary">create_new_folder</span>
                    <span>新增分类</span>
                  </button>
                  <button className={ghostButton} disabled={saving || categories.length === 0} onClick={() => setEditor({ type: 'food' })}>
                    <span className="material-symbols-outlined text-[15px] text-primary">add_circle</span>
                    <span>新增食物</span>
                  </button>
                </div>
              </div>

              <ul className="max-h-44 space-y-1.5 overflow-y-auto pr-0.5">
                {categories.map(item => (
                  <li
                    key={item.category_code}
                    className="flex items-center justify-between gap-2 rounded-[10px] border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs text-white"
                  >
                    <div className="min-w-0 flex-1">
                      <span className="font-serif font-semibold text-white">{item.name_zh}</span>
                      <span className="ml-2 text-[11px] text-white/35">{item.category_code}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button className={ghostButton} disabled={saving} aria-label={`编辑分类 ${item.name_zh}`} onClick={() => setEditor({ type: 'category', item })}>
                        编辑
                      </button>
                      <button
                        className={dangerButton}
                        disabled={saving}
                        aria-label={`删除分类 ${item.name_zh}`}
                        onClick={() => {
                          if (!window.confirm(`删除分类「${item.name_zh}」？`)) return;
                          void mutate(async () => {
                            await CatalogAPI.deleteCategory(item.category_code);
                            if (category === item.category_code) setCategory('');
                          }, '分类已删除');
                        }}
                      >
                        删除
                      </button>
                    </div>
                  </li>
                ))}
              </ul>

              {editor && (
                <form
                  key={`${editor.type}:${editor.type === 'food' ? editor.item?.food_code ?? 'new' : editor.item?.category_code ?? 'new'}`}
                  onSubmit={save}
                  className="catalog-editor-form space-y-3 rounded-2xl border border-white/15 bg-surface-dark/90 p-3.5"
                >
                  <div className="flex items-center justify-between">
                    <div className="font-serif text-sm font-bold text-white">
                      {editor.item ? '编辑' : '新增'}{editor.type === 'category' ? '分类' : '食物'}
                    </div>
                    <button type="button" onClick={() => setEditor(undefined)} className="text-white/40 hover:text-white">
                      <span className="material-symbols-outlined text-[18px]">close</span>
                    </button>
                  </div>

                  {!editor.item && (
                    <label className="block space-y-1 text-xs font-serif text-slate-300">
                      <span>编码</span>
                      <input
                        className={field}
                        name="code"
                        required
                        maxLength={editor.type === 'category' ? 50 : 100}
                        pattern={editor.type === 'category' ? '[A-Z][A-Z0-9_]*' : '[a-z0-9][a-z0-9_\\-]*'}
                        placeholder={editor.type === 'category' ? '如 LOCAL_FRUIT' : '如 local-pear'}
                      />
                    </label>
                  )}

                  <label className="block space-y-1 text-xs font-serif text-slate-300">
                    <span>中文名称</span>
                    <input className={field} name="name" required maxLength={100} defaultValue={editor.item?.name_zh} />
                  </label>

                  {editor.type === 'food' && (
                    <>
                      <label className="block space-y-1 text-xs font-serif text-slate-300">
                        <span>所属分类</span>
                        <div className="relative">
                          <select
                            className={`${field} appearance-none pr-9`}
                            aria-label="所属分类"
                            name="category"
                            required
                            defaultValue={editor.item?.category ?? category}
                          >
                            <option value="">请选择分类</option>
                            {categories.map(item => (
                              <option key={item.category_code} value={item.category_code}>{item.name_zh}</option>
                            ))}
                          </select>
                          <span className="material-symbols-outlined pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[18px] text-white/45">
                            expand_more
                          </span>
                        </div>
                      </label>

                      <label className="block space-y-1 text-xs font-serif text-slate-300">
                        <span>别名（逗号分隔）</span>
                        <input className={field} name="aliases" defaultValue={editor.item?.aliases.join('，')} />
                      </label>

                      <div className="grid grid-cols-2 gap-2.5">
                        {nutrients.map(([key, label, unit]) => (
                          <label key={key} className="block space-y-1 text-xs text-slate-300">
                            <span>{label}（{unit}/100g）</span>
                            <input
                              className={field}
                              name={key}
                              type="number"
                              min="0"
                              max="100000"
                              step="any"
                              defaultValue={editor.item?.[key] ?? ''}
                            />
                          </label>
                        ))}
                      </div>

                      <label className="block space-y-1 text-xs font-serif text-slate-300">
                        <span>营养数据来源</span>
                        <input
                          className={field}
                          name="nutrition_source"
                          maxLength={500}
                          defaultValue={editor.item?.nutrition_source ?? ''}
                        />
                      </label>
                    </>
                  )}

                  <div className="flex items-center justify-end gap-2 pt-1">
                    <button className={ghostButton} type="button" disabled={saving} onClick={() => setEditor(undefined)}>取消</button>
                    <button className={primaryButton} type="submit" disabled={saving}>保存</button>
                  </div>
                </form>
              )}
            </div>
          )}

          {/* Food List */}
          {loading ? (
            <div role="status" className="flex items-center justify-center gap-2 py-8 text-sm font-serif text-slate-400">
              <span className="material-symbols-outlined animate-spin text-[18px] text-primary">progress_activity</span>
              <span>正在加载食物…</span>
            </div>
          ) : foods.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-1.5 rounded-2xl border border-dashed border-white/10 bg-white/[0.02] py-8 text-center">
              <span className="material-symbols-outlined text-[28px] text-white/25">search_off</span>
              <span className="text-sm font-serif text-slate-300">{error ? '食物未能加载' : '没有匹配的食物'}</span>
            </div>
          ) : (
            <ul className="max-h-80 space-y-2 overflow-y-auto pr-0.5">
              {foods.map(item => {
                const label = categoryName(item.category);
                const visual = getCategoryVisual(item.category, label);
                const isSelected = selected === item.food_code;
                return (
                  <li
                    key={item.food_code}
                    className={`catalog-food-row group flex items-center gap-2.5 rounded-[14px] border px-3 py-2.5 transition-colors ${
                      isSelected
                        ? 'border-primary/45 bg-primary/[0.09] shadow-glow-cyan'
                        : 'border-white/[0.06] bg-background-dark/55 hover:border-white/15 hover:bg-white/[0.04]'
                    }`}
                  >
                    <button
                      type="button"
                      className="flex min-w-0 flex-1 items-center gap-3 text-left focus:outline-none"
                      aria-pressed={isSelected}
                      onClick={() => {
                        setDetail(undefined);
                        setDetailError('');
                        setSelected(isSelected ? '' : item.food_code);
                      }}
                    >
                      <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] border ${visual.iconBg}`}>
                        <span className={`material-symbols-outlined text-[18px] ${visual.iconColor}`}>{visual.icon}</span>
                      </div>

                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-serif text-[15px] font-bold tracking-wide text-white group-hover:text-primary transition-colors">
                            {item.name_zh}
                          </span>
                          <span className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-serif font-bold tracking-wider ${visual.badge}`}>
                            {label}
                          </span>
                        </div>
                        {item.aliases.length > 0 && (
                          <div className="mt-0.5 truncate text-[11px] font-serif text-white/40">
                            别名：{item.aliases.slice(0, 3).join(' · ')}
                          </div>
                        )}
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5 text-right">
                        <div>
                          <div className={`font-serif text-sm font-bold tabular-nums ${item.calories_per_100g == null ? 'text-white/35' : 'text-ochre'}`}>
                            {item.calories_per_100g == null ? '未知' : `${Math.round(item.calories_per_100g)} 千卡`}
                          </div>
                          <div className="text-[10px] font-serif text-white/35">每 100 克</div>
                        </div>
                        <span
                          className={`material-symbols-outlined text-[18px] transition-transform duration-200 ${
                            isSelected ? 'rotate-180 text-primary' : 'text-white/30 group-hover:text-white/60'
                          }`}
                        >
                          expand_more
                        </span>
                      </div>
                    </button>

                    {managing && admin && (
                      <div className="flex shrink-0 items-center gap-1 border-l border-white/10 pl-2">
                        <button className={ghostButton} disabled={saving} aria-label={`编辑食物 ${item.name_zh}`} onClick={() => setEditor({ type: 'food', item })}>
                          编辑
                        </button>
                        <button
                          className={dangerButton}
                          disabled={saving}
                          aria-label={`删除食物 ${item.name_zh}`}
                          onClick={() => {
                            if (!window.confirm(`删除食物「${item.name_zh}」？`)) return;
                            void mutate(async () => {
                              await CatalogAPI.deleteFood(item.food_code);
                              if (selected === item.food_code) changeFilter();
                            }, '食物已删除');
                          }}
                        >
                          删除
                        </button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          {/* Food Detail Card */}
          {selected && (
            <article aria-label="食物详情" className="catalog-detail-card space-y-3.5 rounded-2xl border border-primary/30 bg-background-dark/90 p-4 text-sm text-slate-200 shadow-lg">
              {detailError ? (
                <div role="alert" className="flex items-center gap-2 text-xs text-red-300">
                  <span className="material-symbols-outlined text-[16px]">error</span>
                  <span>{detailError}</span>
                </div>
              ) : detail ? (
                <>
                  {(() => {
                    const label = categoryName(detail.category);
                    const visual = getCategoryVisual(detail.category, label);
                    return (
                      <div className="flex items-start justify-between gap-3">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] border ${visual.iconBg}`}>
                            <span className={`material-symbols-outlined text-[18px] ${visual.iconColor}`}>{visual.icon}</span>
                          </div>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <h3 className="font-serif text-base font-bold tracking-wide text-white">{detail.name_zh}</h3>
                              <span className={`rounded-md border px-2 py-0.5 text-[10px] font-serif font-bold tracking-wider ${visual.badge}`}>
                                {label}
                              </span>
                            </div>
                            <div className="mt-0.5 text-xs font-serif text-white/45">
                              每 100 克营养成分
                              {detail.aliases.length > 0 && ` · 别名：${detail.aliases.join('、')}`}
                            </div>
                          </div>
                        </div>
                        <button
                          type="button"
                          aria-label="关闭食物详情"
                          onClick={() => { setSelected(''); setDetail(undefined); }}
                          className="rounded-lg p-1 text-white/40 hover:bg-white/[0.06] hover:text-white transition-colors"
                        >
                          <span className="material-symbols-outlined text-[18px]">close</span>
                        </button>
                      </div>
                    );
                  })()}

                  {/* Primary 3 Metabolic Metrics matching Home Rings */}
                  <div className="grid grid-cols-3 gap-2">
                    <div className="catalog-metric-tile rounded-[12px] border border-ochre/20 bg-ochre/[0.07] px-2.5 py-2 text-center">
                      <div className="flex items-center justify-center gap-1 text-[11px] font-serif text-ochre/90">
                        <span className="material-symbols-outlined text-[14px]">local_fire_department</span>
                        <span>能量</span>
                      </div>
                      <div className="mt-1 font-serif text-sm font-bold text-white tabular-nums">
                        {detail.calories_per_100g == null ? '未知' : `${detail.calories_per_100g} 千卡`}
                      </div>
                    </div>

                    <div className="catalog-metric-tile rounded-[12px] border border-primary/20 bg-primary/[0.07] px-2.5 py-2 text-center">
                      <div className="flex items-center justify-center gap-1 text-[11px] font-serif text-primary/90">
                        <span className="material-symbols-outlined text-[14px]">science</span>
                        <span>钠</span>
                      </div>
                      <div className="mt-1 font-serif text-sm font-bold text-white tabular-nums">
                        {detail.sodium_per_100g == null ? '未知' : `${detail.sodium_per_100g} 毫克`}
                      </div>
                    </div>

                    <div className="catalog-metric-tile rounded-[12px] border border-purple/20 bg-purple/[0.07] px-2.5 py-2 text-center">
                      <div className="flex items-center justify-center gap-1 text-[11px] font-serif text-purple/90">
                        <span className="material-symbols-outlined text-[14px]">water_drop</span>
                        <span>嘌呤</span>
                      </div>
                      <div className="mt-1 font-serif text-sm font-bold text-white tabular-nums">
                        {detail.purine_per_100g == null ? '未知' : `${detail.purine_per_100g} 毫克`}
                      </div>
                    </div>
                  </div>

                  {/* Secondary 4 Macronutrients */}
                  <dl className="grid grid-cols-2 gap-2">
                    {secondaryNutrients.map(([key, label, unit]) => (
                      <div
                        key={key}
                        className="catalog-macro-chip flex items-center justify-between gap-2 rounded-[10px] border border-white/[0.06] bg-white/[0.03] px-3 py-2"
                      >
                        <dt className="text-xs font-serif text-white/55">{label}</dt>
                        <dd className={`font-serif text-xs font-bold tabular-nums ${detail[key] == null ? 'text-white/35' : 'text-slate-100'}`}>
                          {detail[key] == null ? '未知' : `${detail[key]} ${unit}`}
                        </dd>
                      </div>
                    ))}
                  </dl>

                  <div className="flex items-start gap-1.5 border-t border-white/[0.08] pt-2.5 text-xs font-serif text-white/60">
                    <span className="material-symbols-outlined mt-0.5 shrink-0 text-[15px] text-mineral">
                      {detail.nutrition_source ? 'verified' : 'info'}
                    </span>
                    <span className="leading-relaxed">数据来源：{detail.nutrition_source || '未记录'}</span>
                  </div>
                </>
              ) : (
                <div role="status" className="flex items-center gap-2 py-2 text-xs font-serif text-slate-400">
                  <span className="material-symbols-outlined animate-spin text-[16px] text-primary">progress_activity</span>
                  <span>正在加载详情…</span>
                </div>
              )}
            </article>
          )}
        </div>
      </div>
    </section>
  );
}
