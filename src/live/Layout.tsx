import {useState,useEffect,useRef} from 'react';
import {Outlet,NavLink,useLocation} from 'react-router-dom';
import {LayoutDashboard,Tv,Clapperboard,ListOrdered,History,Plug,Sparkles,Settings,ScrollText,PanelLeftClose,PanelLeftOpen,LogOut} from 'lucide-react';
import {useI18n} from '../i18n';
import {useSession} from './Session';
import {Button} from '../components/ui/Button';
import {backend} from '../services/backend.service';
import {useRemote} from '../hooks/useRemote';
import {ActionNotice,useAction} from './common';
const groups=[{label:'Library',items:[['/','Dashboard',LayoutDashboard],['/series','TV Shows',Tv],['/movies','Movies',Clapperboard]]},{label:'Activity',items:[['/queue','Queue',ListOrdered],['/history','History',History]]},{label:'System',items:[['/integrations','Integrations',Plug],['/engine','AI Engine',Sparkles],['/settings','Settings',Settings],['/logs','Logs',ScrollText]]}] as const;
export type LibraryPresentation={query:string;sort:string;filter:string;view:string;scroll:number;loaded:number};
const initialLibrary=():LibraryPresentation=>({query:'',sort:'library',filter:'all',view:'Grid',scroll:0,loaded:0});
function VersionIndicator(){
 const {t}=useI18n();
 const {data}=useRemote(backend.version,'version',3600000);
 if(!data)return null;
 return <div className="sidebar-version">
   <span dir="ltr">v{data.version}</span>
   {data.update_available&&<span className="sidebar-update">{t('Update available')}</span>}
 </div>;
}
export function LiveLayout(){
 const {t}=useI18n();const {logout}=useSession();const action=useAction();const location=useLocation();const [collapsed,setCollapsed]=useState(false);
 const libraries=useRef({series:initialLibrary(),movies:initialLibrary()});
 const {data,error,refresh}=useRemote(backend.automation,'shell',15000);
 const pending=(data?.queue_active||0)+(data?.queue_waiting||0);
 useEffect(()=>{window.addEventListener('script-queue-change',refresh);return()=>window.removeEventListener('script-queue-change',refresh)},[refresh]);
 // Newer browsers may return a Promise from scrollTo. React effects must
 // return only a cleanup function or undefined.
 useEffect(()=>{if(!['/series','/movies'].includes(location.pathname))void window.scrollTo(0,0); },[location.pathname]);
 const name=groups.flatMap(g=>[...g.items]).find(([path])=>path==='/'?location.pathname==='/':location.pathname.startsWith(path))?.[1]||'Dashboard';
 return <div className={`app-shell ${collapsed?'collapsed':''}`}><aside className="sidebar"><NavLink to="/" className="brand"><img className="brand-icon" src="/script-icon-192.png" alt=""/><div className="brand-copy"><strong dir="ltr">Script<span>.</span></strong><small>{t('SUBTITLE MANAGER')}</small></div></NavLink><nav className="sidebar-nav" aria-label={t('Main navigation')}>{groups.map(g=><section className="nav-group" key={g.label}><div className="nav-label">{t(g.label)}</div><ul className="nav-list">{g.items.map(([path,label,Icon])=><li key={path}><NavLink to={path} end={path==='/'} className="nav-link" aria-label={t(label)}><Icon size={20}/><span className="nav-text">{t(label)}</span>{path==='/queue'&&pending>0&&<span className="nav-badge" aria-label={t('{count} pending jobs',{count:pending})}>{pending}</span>}</NavLink></li>)}</ul></section>)}</nav><div className="sidebar-footer"><div className="sidebar-bottom"><div className="engine-indicator"><i className={error?'amber-dot':'green-dot'}/><span className="nav-text">{t(error?'backend_unavailable':data?.mode==='automatic'?'Automatic Processing':'Manual Processing')}</span></div><button className="sidebar-toggle" onClick={()=>setCollapsed(v=>!v)} aria-label={t('Toggle sidebar')}>{collapsed?<PanelLeftOpen size={19}/>:<PanelLeftClose size={19}/>}</button></div><VersionIndicator/></div></aside><main className="main"><div className="topbar"><div className="breadcrumbs"><span>{t('Workspace')}</span><span>/</span><strong>{t(name)}</strong></div><Button small busy={action.busy} onClick={()=>action.run(logout)}><LogOut size={16}/>{t('Sign out')}</Button></div><div className="page" key={location.pathname}><ActionNotice {...action}/><Outlet context={{active:data?.queue_active,waiting:data?.queue_waiting,refresh,libraries:libraries.current}}/></div></main></div>
}
