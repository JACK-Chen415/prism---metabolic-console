import { apiClient } from './api';

export const nutrients = [
  ['calories_per_100g', '能量', '千卡'],
  ['protein_per_100g', '蛋白质', '克'],
  ['carbs_per_100g', '碳水化合物', '克'],
  ['fat_per_100g', '脂肪', '克'],
  ['fiber_per_100g', '膳食纤维', '克'],
  ['sodium_per_100g', '钠', '毫克'],
  ['purine_per_100g', '嘌呤', '毫克'],
] as const;

export interface CatalogCategory {
  category_code: string;
  name_zh: string;
}

export type FoodFields = {
  name_zh: string;
  category: string;
  aliases: string[];
  nutrition_source: string | null;
} & Record<typeof nutrients[number][0], number | null>;

export type CatalogFood = FoodFields & { food_code: string };

const categoriesPath = '/knowledge/categories';
const foodsPath = '/knowledge/foods';

export const CatalogAPI = {
  categories: () => apiClient.get<CatalogCategory[]>(categoriesPath),
  foods: (q: string, category: string) => {
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (category) params.set('category', category);
    return apiClient.get<CatalogFood[]>(`${foodsPath}?${params}`);
  },
  food: (code: string) => apiClient.get<CatalogFood>(`${foodsPath}/${encodeURIComponent(code)}`),
  saveCategory: (data: CatalogCategory, editing: boolean) => editing
    ? apiClient.put<CatalogCategory>(`${categoriesPath}/${encodeURIComponent(data.category_code)}`, { name_zh: data.name_zh })
    : apiClient.post<CatalogCategory>(categoriesPath, data),
  deleteCategory: (code: string) => apiClient.delete<void>(`${categoriesPath}/${encodeURIComponent(code)}`),
  saveFood: (code: string, fields: FoodFields, editing: boolean) => editing
    ? apiClient.put<CatalogFood>(`${foodsPath}/${encodeURIComponent(code)}`, fields)
    : apiClient.post<CatalogFood>(foodsPath, { ...fields, food_code: code }),
  deleteFood: (code: string) => apiClient.delete<void>(`${foodsPath}/${encodeURIComponent(code)}`),
};
