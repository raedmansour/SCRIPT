import { useWorkspace } from './useWorkspace';
export function useQueue() { const w = useWorkspace(); return { ...w, enqueue: (mediaId: string, codes: string[], force = false) => { w.dispatch({ type: 'enqueue', mediaId, codes, force }); w.notify('Eligible files added to demo queue'); } }; }
