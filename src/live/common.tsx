import {createContext,useCallback,useContext,useEffect,useRef,useState,type ReactNode} from 'react';
import {AlertCircle,AlertTriangle,CheckCircle2,Info,LoaderCircle,X} from 'lucide-react';
import {useI18n} from '../i18n';
import {Button} from '../components/ui/Button';
import {ApiError} from '../services/api';

type ToastKind='progress'|'success'|'info'|'warning'|'error';
type Toast={id:number;kind:ToastKind;message:string;leaving?:boolean};
const ToastContext=createContext<{show:(id:number,kind:ToastKind,message:string)=>void;dismiss:(id:number)=>void}|null>(null);
let operation=0;
const icons={progress:LoaderCircle,success:CheckCircle2,info:Info,warning:AlertTriangle,error:AlertCircle};
export function ToastProvider({children}:{children:ReactNode}){
 const {t}=useI18n();const [items,setItems]=useState<Toast[]>([]);const timers=useRef(new Map<number,ReturnType<typeof setTimeout>>());
 const dismiss=useCallback((id:number)=>{clearTimeout(timers.current.get(id));setItems(v=>v.map(x=>x.id===id?{...x,leaving:true}:x));timers.current.set(id,setTimeout(()=>{timers.current.delete(id);setItems(v=>v.filter(x=>x.id!==id))},180))},[]);
 const show=useCallback((id:number,kind:ToastKind,message:string)=>{
  clearTimeout(timers.current.get(id));timers.current.delete(id);
  setItems(v=>[...v.filter(x=>x.id!==id&&!(kind!=='progress'&&x.kind===kind&&x.message===message)),{id,kind,message}].slice(-4));
  if(kind!=='progress')timers.current.set(id,setTimeout(()=>dismiss(id),kind==='error'||kind==='warning'?14000:4200));
 },[dismiss]);
 useEffect(()=>()=>{for(const timer of timers.current.values())clearTimeout(timer);timers.current.clear()},[]);
 return <ToastContext.Provider value={{show,dismiss}}>{children}<div className="toast-stack" aria-label={t('Notifications')}>{items.map(item=>{const Icon=icons[item.kind];return <div className={`toast live-toast toast-${item.kind}${item.leaving?' toast-leaving':''}`} key={item.id} role={item.kind==='error'?'alert':'status'} aria-live={item.kind==='error'?'assertive':'polite'}><Icon size={20} className={item.kind==='progress'?'spin':''}/><span>{t(item.message)}</span><Button variant="ghost" className="icon-btn" aria-label={t('Dismiss notification')} onClick={()=>dismiss(item.id)}><X size={17}/></Button></div>})}</div></ToastContext.Provider>
}
export function Notice({error,loading=false}:{error?:string;loading?:boolean}){const {t}=useI18n();return error?<p role="alert" className="warning-banner">{t(error)}</p>:loading?<p role="status" className="muted">{t('Loading')}</p>:null}
export function useAction(refresh?:()=>void){
 const notify=useContext(ToastContext);const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');const pending=useRef(false);
 const run=async<T,>(action:()=>Promise<T>,success:string|((result:T)=>string)='Saved',progress='Working...')=>{
  if(pending.current)return undefined;
  pending.current=true;setBusy(true);setError('');setMessage('');const id=++operation;notify?.show(id,'progress',progress);
  try{const result=await action();const text=typeof success==='function'?success(result):success;setMessage(text);if(text)notify?.show(id,'success',text);else notify?.dismiss(id);refresh?.();return result}
  catch(e){
   const code=e instanceof ApiError?e.code:'client_action_failed';
   if(!(e instanceof ApiError))console.warn('SCRIPT action failed in the browser.');
   setError(code);notify?.show(id,'error',code);refresh?.();return undefined;
  }
  finally{pending.current=false;setBusy(false)}
 };return {busy,error,message,run}
}
// Legacy action slots are intentionally empty: the global provider handles ordinary feedback.
export function ActionNotice(_props:{error:string;message:string}){return null}
