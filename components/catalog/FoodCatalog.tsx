import React, { FormEvent, useEffect, useState } from 'react';
import { CatalogAPI, CatalogCategory, CatalogFood, FoodFields, nutrients } from '../../services/catalog';

const field = 'block w-full rounded-xl border border-white/20 bg-background-dark px-3 py-2 text-white focus:border-primary focus:outline-none';
const button = 'rounded-lg border border-white/20 px-3 py-2 text-sm text-white hover:border-primary disabled:opacity-50';
const errorMessage = (error: unknown) => error instanceof Error ? error.message : '请求失败，请重试';

type Editor = { type: 'category'; item?: CatalogCategory } | { type: 'food'; item?: CatalogFood };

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

  return (
    <section className="mx-4 mt-5 space-y-4 rounded-2xl border border-white/10 bg-surface-dark p-4" aria-labelledby="food-catalog-heading">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="food-catalog-heading" className="text-lg font-bold text-white">食物目录</h2>
        {admin && <button className={button} aria-expanded={managing} onClick={() => { setManaging(!managing); setEditor(undefined); }}>目录管理</button>}
      </div>

      <form className="flex flex-wrap gap-2" onSubmit={event => { event.preventDefault(); changeFilter(); setQuery(search.trim()); }}>
        <input className={`${field} min-w-32 flex-1`} type="search" value={search} onChange={event => setSearch(event.target.value)}
          aria-label="搜索食物" placeholder="输入食物名称或别名" />
        <button className={button} type="submit">搜索</button>
        {query && <button className={button} type="button" onClick={() => { setSearch(''); setQuery(''); changeFilter(); }}>清空</button>}
      </form>
      <label className="block space-y-1 text-sm text-slate-300">
        <span>食物分类</span>
        <select className={field} aria-label="食物分类" value={category} onChange={event => { changeFilter(); setCategory(event.target.value); }}>
          <option value="">全部分类</option>
          {categories.map(item => <option key={item.category_code} value={item.category_code}>{item.name_zh}</option>)}
        </select>
      </label>

      {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
      {status && <p role="status" className="text-sm text-emerald-300">{status}</p>}

      {managing && admin && (
        <div className="space-y-3 border-y border-white/10 py-4">
          <div className="flex flex-wrap gap-2">
            <button className={button} disabled={saving} onClick={() => setEditor({ type: 'category' })}>新增分类</button>
            <button className={button} disabled={saving || categories.length === 0} onClick={() => setEditor({ type: 'food' })}>新增食物</button>
          </div>
          <ul className="space-y-2">
            {categories.map(item => (
              <li className="flex flex-wrap items-center gap-2 text-sm text-white" key={item.category_code}>
                <span className="flex-1">{item.name_zh}</span>
                <button className={button} disabled={saving} aria-label={`编辑分类 ${item.name_zh}`} onClick={() => setEditor({ type: 'category', item })}>编辑</button>
                <button className={button} disabled={saving} aria-label={`删除分类 ${item.name_zh}`} onClick={() => {
                  if (!window.confirm(`删除分类「${item.name_zh}」？`)) return;
                  void mutate(async () => {
                    await CatalogAPI.deleteCategory(item.category_code);
                    if (category === item.category_code) setCategory('');
                  }, '分类已删除');
                }}>删除</button>
              </li>
            ))}
          </ul>
          {editor && (
            <form key={`${editor.type}:${editor.type === 'food' ? editor.item?.food_code ?? 'new' : editor.item?.category_code ?? 'new'}`} onSubmit={save} className="space-y-3 rounded-xl border border-white/15 p-3">
              <h3 className="font-semibold text-white">{editor.item ? '编辑' : '新增'}{editor.type === 'category' ? '分类' : '食物'}</h3>
              {!editor.item && <label className="block text-sm text-slate-300">编码
                <input className={field} name="code" required maxLength={editor.type === 'category' ? 50 : 100}
                  pattern={editor.type === 'category' ? '[A-Z][A-Z0-9_]*' : '[a-z0-9][a-z0-9_\\-]*'}
                  placeholder={editor.type === 'category' ? '如 LOCAL_FRUIT' : '如 local-pear'} />
              </label>}
              <label className="block text-sm text-slate-300">中文名称<input className={field} name="name" required maxLength={100} defaultValue={editor.item?.name_zh} /></label>
              {editor.type === 'food' && <>
                <label className="block text-sm text-slate-300">所属分类
                  <select className={field} aria-label="所属分类" name="category" required defaultValue={editor.item?.category ?? category}>
                    <option value="">请选择分类</option>
                    {categories.map(item => <option key={item.category_code} value={item.category_code}>{item.name_zh}</option>)}
                  </select>
                </label>
                <label className="block text-sm text-slate-300">别名（逗号分隔）<input className={field} name="aliases" defaultValue={editor.item?.aliases.join('，')} /></label>
                <div className="grid grid-cols-2 gap-2">
                  {nutrients.map(([key, label, unit]) => (
                    <label key={key} className="block text-sm text-slate-300">{label}（{unit}/100 克）
                      <input className={field} name={key} type="number" min="0" max="100000" step="any" defaultValue={editor.item?.[key] ?? ''} />
                    </label>
                  ))}
                </div>
                <label className="block text-sm text-slate-300">营养数据来源<input className={field} name="nutrition_source" maxLength={500} defaultValue={editor.item?.nutrition_source ?? ''} /></label>
              </>}
              <div className="flex gap-2">
                <button className={button} type="submit" disabled={saving}>保存</button>
                <button className={button} type="button" disabled={saving} onClick={() => setEditor(undefined)}>取消</button>
              </div>
            </form>
          )}
        </div>
      )}

      {loading ? <p role="status" className="text-sm text-slate-300">正在加载食物…</p> : foods.length === 0
        ? <p className="text-sm text-slate-300">{error ? '食物未能加载' : '没有匹配的食物'}</p>
        : <ul className="max-h-72 divide-y divide-white/10 overflow-y-auto">
          {foods.map(item => <li key={item.food_code} className="flex flex-wrap items-center gap-2 py-2">
            <button className="flex-1 rounded text-left text-white hover:text-primary" aria-pressed={selected === item.food_code}
              onClick={() => { setDetail(undefined); setDetailError(''); setSelected(selected === item.food_code ? '' : item.food_code); }}>
              {item.name_zh} <span className="ml-2 text-xs text-slate-300">{categoryName(item.category)}</span>
            </button>
            {managing && admin && <>
              <button className={button} disabled={saving} aria-label={`编辑食物 ${item.name_zh}`} onClick={() => setEditor({ type: 'food', item })}>编辑</button>
              <button className={button} disabled={saving} aria-label={`删除食物 ${item.name_zh}`} onClick={() => {
                if (!window.confirm(`删除食物「${item.name_zh}」？`)) return;
                void mutate(async () => {
                  await CatalogAPI.deleteFood(item.food_code);
                  if (selected === item.food_code) changeFilter();
                }, '食物已删除');
              }}>删除</button>
            </>}
          </li>)}
        </ul>}
      {selected && <article aria-label="食物详情" className="space-y-3 rounded-xl border border-white/15 p-3 text-sm text-slate-200">
        {detailError ? <p role="alert">{detailError}</p> : detail ? <>
          <h3 className="font-semibold text-white">{detail.name_zh} · {categoryName(detail.category)}</h3>
          <p>每 100 克营养数据</p>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
            {nutrients.map(([key, label, unit]) => (
              <div key={key} className="flex flex-wrap justify-between gap-1"><dt>{label}</dt><dd>{detail[key] == null ? '未知' : `${detail[key]} ${unit}`}</dd></div>
            ))}
          </dl>
          <p>数据来源：{detail.nutrition_source || '未记录'}</p>
        </> : <p role="status">正在加载详情…</p>}
      </article>}
    </section>
  );
}
