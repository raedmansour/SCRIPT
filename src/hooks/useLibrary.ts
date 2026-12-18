import { useWorkspace } from './useWorkspace';
import { libraryService } from '../services/library.service';
export function useLibrary() { const w = useWorkspace(); return { ...w, scan: async (mediaId?: string) => { const result = await libraryService.scan(mediaId ? w.state.media.filter(m=>m.id===mediaId) : w.state.media); w.dispatch({ type: 'scan', mediaId }); w.notify(`Demo scan complete · ${result.titles} titles checked`); } }; }
