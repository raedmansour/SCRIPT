import {createContext,useContext,useState,useEffect,useCallback,type FormEvent,type ReactNode} from 'react';
import {auth,onSessionExpired,setAuthenticated,ApiError} from '../services/api';
import {useI18n} from '../i18n';
import {Panel} from '../components/ui/Panel';
import {Input} from '../components/ui/Input';
import {Button} from '../components/ui/Button';
import {Subtitles,LogIn} from 'lucide-react';

const Session=createContext<{logout:()=>Promise<void>;signInAgain:()=>void}|null>(null);
export const useSession=()=>useContext(Session)!;
type View='loading'|'setup'|'login'|'unavailable'|'signed'|'migration';

export function SessionGate({children}:{children:ReactNode}){
  const {t}=useI18n();
  const [view,setView]=useState<View>('loading');
  const [username,setUsername]=useState(''),[password,setPassword]=useState('');
  const [confirmation,setConfirmation]=useState(''),[remember,setRemember]=useState(false);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false);
  const [revision,setRevision]=useState(0);
  const signInAgain=useCallback(()=>{
    setAuthenticated(false);
    setPassword('');
    setConfirmation('');
    setView('login');
  },[]);
  useEffect(()=>{
    onSessionExpired(()=>{signInAgain();setError('session_expired')});
    return()=>{onSessionExpired(()=>{});};
  },[signInAgain]);
  useEffect(()=>{
    let alive=true;
    const controller=new AbortController();
    async function load(){
      setView('loading');
      setError('');
      try{
        const status=await auth.status(controller.signal);
        if(!alive)return;
        if(!status.initialized){
          setView(status.setup_available?'setup':'migration');
          return;
        }
        try{
          await auth.session(controller.signal);
          if(alive){setAuthenticated(true);setView('signed')}
        }catch(e){
          if(!alive)return;
          if(e instanceof ApiError&&e.status===401){setView('login');return}
          throw e;
        }
      }catch(e){
        if(alive){setError(e instanceof ApiError?e.code:'request_failed');setView('unavailable')}
      }
    }
    void load();
    return()=>{alive=false;controller.abort()};
  },[revision]);
  const submit=async(e:FormEvent)=>{
    e.preventDefault();
    if(!password||[...password].length>128){setError('invalid_password');return}
    setBusy(true);setError('');
    try{
      if(view==='setup'){
        if(password!==confirmation){setError('password_mismatch');return}
        await auth.setup(username,password,confirmation);
        setPassword('');setConfirmation('');setView('login');
      }else{
        await auth.login(username,password,remember);
        setPassword('');setAuthenticated(true);setView('signed');
      }
    }catch(e){setError(e instanceof ApiError?e.code:'request_failed')}
    finally{setBusy(false)}
  };
  const logout=useCallback(async()=>{
    await auth.logout();
    setError('');signInAgain();
  },[signInAgain]);
  if(view==='signed')return <Session.Provider value={{logout,signInAgain}}>{children}</Session.Provider>;
  const setup=view==='setup';
  return <main className="auth-page">
    <div className="brand"><div className="brand-icon"><Subtitles size={24}/></div><div className="brand-copy"><strong dir="ltr">Script<span>.</span></strong><small>{t('SUBTITLE MANAGER')}</small></div></div>
    <Panel title={t(setup?'Create owner account':'Owner login')}>
      <div className="form-body">
        {error&&<p role="alert" className="warning-banner">{t(error)}</p>}
        {view==='loading'?<p role="status">{t('Loading')}</p>:view==='unavailable'||view==='migration'?<>
          {view==='migration'&&<p>{t('Account setup requires trusted local initialization. See the account recovery instructions.')}</p>}
          <Button onClick={()=>setRevision(x=>x+1)}>{t('Retry')}</Button>
        </>:<form className="auth-form" onSubmit={submit}>
          {setup&&<p className="muted">{t('Create the single SCRIPT owner account.')}</p>}
          <Input label={t('Username')} autoComplete="username" value={username} required maxLength={64} minLength={setup?3:undefined} pattern={setup?'[A-Za-z0-9_.-]{3,64}':undefined} onChange={e=>setUsername(e.target.value)}/>
          <Input label={t('Password')} type="password" autoComplete={setup?'new-password':'current-password'} value={password} required minLength={1} error={[...password].length>128?t("invalid_password"):undefined} hint={setup?t('Weak passwords are risky, especially outside a trusted local network.'):undefined} onChange={e=>setPassword(e.target.value)}/>
          {setup?<Input label={t('Confirm password')} type="password" value={confirmation} autoComplete="new-password" required minLength={1} error={[...confirmation].length>128?t("invalid_password"):undefined} onChange={e=>setConfirmation(e.target.value)}/>:<label className="auth-check"><input type="checkbox" checked={remember} onChange={e=>setRemember(e.target.checked)}/>{t('Remember me')}</label>}
          <Button variant="primary" busy={busy} type="submit"><LogIn size={18}/>{t(setup?'Create account':'Sign in')}</Button>
        </form>}
      </div>
    </Panel>
  </main>
}
