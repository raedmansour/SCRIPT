import { createContext, useContext, useEffect, useReducer, useState, useRef, type ReactNode } from 'react';
import { defaults, reducer, type State } from '../services/workspace.service';
import { normalizePreferences } from '../services/preferences.service';
import { scanDelay } from '../lib/durations';
const KEY = 'script-v3-workspace';
function load(): State { try {
    const data = JSON.parse(localStorage.getItem(KEY) || 'null');
    let settings = defaults().settings;
    try { if (data?.settings) settings = normalizePreferences(data.settings); } catch { /* retain workspace with safe defaults */ }
    return data?.media && data?.settings ? { ...defaults(), ...data, settings, usage: Array.isArray(data.usage) ? data.usage : [] } : defaults();
}
catch {
    return defaults();
} }
function useController() { const [state, dispatch] = useReducer(reducer, undefined, load); const [toast, setToast] = useState(''); useEffect(() => { try {
    localStorage.setItem(KEY, JSON.stringify(state));
}
catch { /* storage unavailable */ } }, [state]); useEffect(() => { const t = setInterval(() => dispatch({ type: 'tick' }), 1600); return () => clearInterval(t); }, []); useEffect(() => { const interval = state.settings.scanMinutes * 60_000;
    let dueAt = Date.now() + interval;
    let timer: ReturnType<typeof setTimeout>;
    const check = () => {
      const now = Date.now();
      if (now >= dueAt) { dispatch({type:'scan', reason:'periodic'}); dueAt = now + interval; }
      timer = setTimeout(check, scanDelay(dueAt, Date.now()));
    };
    timer = setTimeout(check, scanDelay(dueAt, Date.now()));
    return () => clearTimeout(timer);
}, [state.settings.scanMinutes]);
const startupDone = useRef(false);
useEffect(() => {
  if (startupDone.current) return;
  startupDone.current = true;
  if (state.settings.startupScan) dispatch({type:'scan', reason:'startup'});
}, [state.settings.startupScan]); useEffect(() => { if (!toast)
    return; const t = setTimeout(() => setToast(''), 4200); return () => clearTimeout(t); }, [toast]); return { state, dispatch, toast, notify: setToast }; }
const Context = createContext<ReturnType<typeof useController> | null>(null);
export function WorkspaceProvider({ children }: {
    children: ReactNode;
}) { const value = useController(); return <Context.Provider value={value}>{children}</Context.Provider>; }
export function useWorkspace() { const c = useContext(Context); if (!c)
    throw Error('Workspace provider missing'); return c; }
