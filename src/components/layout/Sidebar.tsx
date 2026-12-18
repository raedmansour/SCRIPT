import { LayoutDashboard, Tv, Clapperboard, ListOrdered, History, Plug, Sparkles, Settings, ScrollText, Subtitles, PanelLeftClose, PanelLeftOpen, Languages } from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { useWorkspace } from '../../hooks/useWorkspace';
import { useI18n } from '../../i18n';
const groups = [
  { label: 'Library', items: [ { to: '/', name: 'Dashboard', icon: LayoutDashboard }, { to: '/series', name: 'TV Shows', icon: Tv }, { to: '/movies', name: 'Movies', icon: Clapperboard } ] },
  { label: 'Activity', items: [ { to: '/queue', name: 'Queue', icon: ListOrdered }, { to: '/history', name: 'History', icon: History } ] },
  { label: 'System', items: [ { to: '/integrations', name: 'Integrations', icon: Plug }, { to: '/engine', name: 'AI Engine', icon: Sparkles }, { to: '/settings', name: 'Settings', icon: Settings }, { to: '/logs', name: 'Logs', icon: ScrollText } ] },
];
export function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  const { state } = useWorkspace();
  const { t, language, setLanguage } = useI18n();
  return <aside className="sidebar">
    <NavLink to="/" className="brand" aria-label={t('Dashboard')}>
      <div className="brand-icon"><Subtitles size={23} strokeWidth={1.8} aria-hidden="true"/></div>
      <div className="brand-copy"><strong dir="ltr">Script<span>.</span></strong><small>{t('SUBTITLE MANAGER')}</small></div>
    </NavLink>
    <nav className="sidebar-nav" aria-label={t('Main navigation')}>
      {groups.map(group => <section key={group.label} className="nav-group" aria-label={t(group.label)}>
        <div className="nav-label">{t(group.label)}</div>
        <ul className="nav-list">{group.items.map(({ to, name, icon: Icon }) => <li key={to}>
          <NavLink to={to} end={to === '/'} className="nav-link" aria-label={t(name)}>
            <Icon size={20} strokeWidth={1.8} aria-hidden="true"/><span className="nav-text">{t(name)}</span>
            {name === 'Queue' && state.queue.length > 0 && <span className="nav-count">{state.queue.length}</span>}
          </NavLink>
        </li>)}</ul>
      </section>)}
    </nav>
    <div className="sidebar-footer">
      <div className="language-control" role="group" aria-label={t('Interface language')}>
        <Languages className="language-icon" size={18} aria-hidden="true"/>
        <div className="language-options">
          <button type="button" lang="en" aria-pressed={language === 'en'} onClick={() => setLanguage('en')}>EN</button>
          <button type="button" lang="ar" aria-pressed={language === 'ar'} onClick={() => setLanguage('ar')}>عربي</button>
        </div>
        <button type="button" className="compact-language" aria-label={t('Interface language')} onClick={() => setLanguage(language === 'en' ? 'ar' : 'en')}>{language === 'en' ? 'ع' : 'EN'}</button>
      </div>
      <div className="sidebar-bottom"><div className="engine-indicator"><i className={state.paused ? 'amber-dot' : 'green-dot'}/><span className="nav-text">{t(state.paused ? 'Queue paused' : 'Local workspace')}</span></div>
        <button type="button" className="sidebar-toggle" onClick={onToggle} aria-expanded={!collapsed} aria-label={t(collapsed ? 'Expand sidebar' : 'Collapse sidebar')}>{collapsed ? <PanelLeftOpen size={19}/> : <PanelLeftClose size={19}/>}</button>
      </div>
    </div>
  </aside>;
}
