import {useState} from 'react';
import {useI18n} from '../i18n';
import {ApiError} from '../services/api';
export function Notice({error,loading=false}:{error?:string;loading?:boolean}){const {t}=useI18n();return error?<p role="alert" className="warning-banner">{t(error)}</p>:loading?<p role="status" className="muted">{t('Loading')}</p>:null}
export function useAction(refresh?:()=>void){const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');const run=async<T,>(action:()=>Promise<T>,success='Saved')=>{setBusy(true);setError('');setMessage('');try{const result=await action();setMessage(success);refresh?.();return result}catch(e){setError(e instanceof ApiError?e.code:'request_failed');return undefined}finally{setBusy(false)}};return {busy,error,message,run}}
export function ActionNotice({error,message}:{error:string;message:string}){const {t}=useI18n();return <><Notice error={error}/>{message&&<p role="status" className="inline-notice">{t(message)}</p>}</>}
