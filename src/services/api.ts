export class ApiError extends Error {
  constructor(public code:string,public status:number){super(code)}
}
let authenticated=false;
let generation=0;
let onExpired=()=>{};
const pending=new Map<string,Promise<unknown>>();
const jobLists=new Map<string,{tag:string;value:unknown}>();
export function setAuthenticated(value:boolean){
  authenticated=value;
  generation++;
  pending.clear();
  jobLists.clear();
}
export function onSessionExpired(handler:()=>void){onExpired=handler}
export async function api<T>(path:string,method='GET',body?:unknown,signal?:AbortSignal):Promise<T>{
  const current=generation;
  const cached=method==='GET'&&path.startsWith('/jobs?')?jobLists.get(path):undefined;
  const controller=new AbortController();
  const abort=()=>controller.abort();
  signal?.addEventListener('abort',abort,{once:true});
  if(signal?.aborted)abort();
  const timeout=setTimeout(abort,method==='GET'?15000:120000);
  try {
    const response=await fetch('/api/v1'+path,{
      method,credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-Script-Request':'1',...(cached?{'If-None-Match':cached.tag}:{})},
      body:body===undefined?undefined:JSON.stringify(body),
      signal:controller.signal,cache:'no-store'
    });
    if(response.status===304&&cached)return cached.value as T;
    if(!response.ok){
      const data=await response.json().catch(()=>null);
      if(response.status===401&&authenticated&&generation===current&&data?.error?.code!=='invalid_credentials'){
        setAuthenticated(false);
        onExpired();
      }
      throw new ApiError(data?.error?.code||(response.status>=500?'backend_unavailable':'request_failed'),response.status);
    }
    const value=await response.json() as T;
    const tag=response.headers.get('ETag');
    if(tag&&method==='GET'&&path.startsWith('/jobs?')&&generation===current){
      if(jobLists.size>=5)jobLists.clear();
      jobLists.set(path,{tag,value});
    }
    return value;
  }catch(error){
    if(error instanceof ApiError)throw error;
    throw new ApiError(controller.signal.aborted?'request_cancelled':'backend_unavailable',0);
  }finally{
    clearTimeout(timeout);
    signal?.removeEventListener('abort',abort);
  }
}
export function get<T>(path:string,signal?:AbortSignal):Promise<T>{
  if(signal)return api<T>(path,'GET',undefined,signal);
  if(pending.has(path))return pending.get(path) as Promise<T>;
  const promise=api<T>(path);
  pending.set(path,promise);
  void promise.finally(()=>{if(pending.get(path)===promise)pending.delete(path)}).catch(()=>{});
  return promise;
}
export const segment=encodeURIComponent;
export const auth={
  status:(signal?:AbortSignal)=>api<{initialized:boolean;setup_available:boolean}>('/auth/status','GET',undefined,signal),
  session:(signal?:AbortSignal)=>api<{authenticated:boolean}>('/auth/session','GET',undefined,signal),
  setup:(username:string,password:string,confirmation:string)=>api('/auth/setup','POST',{username,password,confirmation}),
  login:(username:string,password:string,remember:boolean)=>api('/auth/login','POST',{username,password,remember}),
  logout:()=>api('/auth/session','DELETE'),
  account:()=>get<{username:string}>('/auth/account'),
  change:(current_password:string,changes:{username?:string;password?:string;confirmation?:string})=>api('/auth/account','PUT',{current_password,...changes})
};
