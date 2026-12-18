import { createContext, useContext, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from 'react';
import ar from '../locales/ar.json';
import en from '../locales/en.json';
export type Language = 'en' | 'ar';
type Params = Record<string, string | number>;
type Dictionary = Record<string, string>;
const dictionaries: Record<Language, Dictionary> = { en, ar };
const KEY = 'script-interface-language';
const initialLanguage = (): Language => { try { return localStorage.getItem(KEY) === 'ar' ? 'ar' : 'en'; } catch { return 'en'; } };
export function translate(language: Language, key: string, params?: Params): string {
  const text = Object.hasOwn(dictionaries[language], key) ? dictionaries[language][key] : key;
  return params ? text.replace(/\{(\w+)\}/g, (whole, name: string) => Object.hasOwn(params, name) ? String(params[name]) : whole) : text;
}
// Older preview state contains English log/notification text. Localize at display time, not storage time.
const legacyPatterns = Object.keys(en).filter(k => k.includes('{')).map(key => {
  const names: string[] = [];
  const regex = key.split(/(\{\w+\})/).map(part => {
    if (/^\{\w+\}$/.test(part)) { names.push(part.slice(1, -1)); return '(.+?)'; }
    return part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }).join('');
  return { key, names, regex: new RegExp('^' + regex + '$') };
});
export function translateDisplay(language: Language, value: string): string {
  if (language === 'en') return value;
  if (Object.hasOwn(ar, value)) return dictionaries.ar[value];
  for (const p of legacyPatterns) { const m = value.match(p.regex); if (m) return translate(language, p.key, Object.fromEntries(p.names.map((n, i) => [n, m[i+1]]))); }
  return value;
}
function formatDate(iso: string, language: Language): string { return new Date(iso).toLocaleString(language === 'ar' ? 'ar-SA-u-ca-gregory-nu-latn' : 'en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }); }
type Locale = { language: Language; dir: 'ltr' | 'rtl'; setLanguage: (value: Language) => void; t: (key: string, params?: Params) => string; display: (text: string) => string; date: (iso: string) => string };
const Context = createContext<Locale | null>(null);
export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState<Language>(initialLanguage);
  const dir = language === 'ar' ? 'rtl' : 'ltr';
  useLayoutEffect(() => { document.documentElement.lang = language; document.documentElement.dir = dir; document.title = language === 'ar' ? 'Script · إدارة الترجمات' : 'Script · Subtitle Manager'; }, [language, dir]);
  useEffect(() => { try { localStorage.setItem(KEY, language); } catch { /* private browsing */ } }, [language]);
  const value = useMemo<Locale>(() => ({ language, dir, setLanguage, t: (key, params) => translate(language,key,params), display: (text) => translateDisplay(language,text), date: (iso) => formatDate(iso,language) }), [language, dir]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
export function useI18n() { const value = useContext(Context); if (!value) throw new Error('LanguageProvider is required'); return value; }
