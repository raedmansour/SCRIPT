import {useEffect,useState,useCallback} from 'react';
import {ApiError} from '../services/api';
export function useRemote<T>(load:()=>Promise<T>,key:string,poll=0){
 const [result,setResult]=useState<{key:string;value:T}>();const [error,setError]=useState('');const [revision,setRevision]=useState(0);
 const refresh=useCallback(()=>setRevision(x=>x+1),[]);
 useEffect(()=>{let active=true;let busy=false;let timer:ReturnType<typeof setTimeout>;
 async function run(){if(!active||busy||document.hidden)return;busy=true;try{const value=await load();if(active){setResult({key,value});setError('')}}catch(e){if(active)setError(e instanceof ApiError?e.code:'request_failed')}finally{busy=false;if(active&&poll)timer=setTimeout(run,poll)}}
 const visible=()=>{if(!document.hidden){clearTimeout(timer);void run()}};void run();document.addEventListener('visibilitychange',visible);
 return()=>{active=false;clearTimeout(timer);document.removeEventListener('visibilitychange',visible)};
 },[key,revision,poll]);
 return {data:result?.key===key?result.value:undefined,error,refresh};
}
