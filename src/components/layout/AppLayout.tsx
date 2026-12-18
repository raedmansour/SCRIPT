import { useState, useEffect } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { CheckCircle2, FlaskConical, X } from 'lucide-react';
import { Sidebar } from './Sidebar';
import { useWorkspace } from '../../hooks/useWorkspace';
import { useI18n } from '../../i18n';
import { Button } from '../ui/Button';
const names: Record<string, string> = { series:'TV Shows', movies:'Movies', queue:'Queue', history:'History', integrations:'Integrations', engine:'AI Engine', settings:'Settings', logs:'Logs' };
export function AppLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const { toast, notify } = useWorkspace(); const { t, display } = useI18n(); const location = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [location.pathname]);
  return <div className={`app-shell ${collapsed ? 'collapsed' : ''}`}><Sidebar collapsed={collapsed} onToggle={() => setCollapsed(v => !v)}/><main className="main">
    <div className="topbar"><div className="breadcrumbs"><span>{t('Workspace')}</span><span>/</span><strong>{t(names[location.pathname.split('/')[1]] || 'Dashboard')}</strong></div><span className="preview-tag"><FlaskConical size={15}/>{t('Design preview')}</span></div>
    <div className="page" key={location.pathname}><Outlet/></div></main>
    {toast && <div className="toast" role="status"><CheckCircle2 size={21}/><span>{display(toast)}</span><Button variant="ghost" className="icon-btn" aria-label={t('Dismiss notification')} onClick={() => notify('')}><X size={18}/></Button></div>}
  </div>;
}
