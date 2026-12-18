import { useWorkspace } from './useWorkspace';
import type { Settings } from '../types/settings';
export function useSettings() { const w = useWorkspace(); return { ...w, save: (value: Settings) => { w.dispatch({ type: 'settings', value }); w.notify('Preferences saved locally'); } }; }
