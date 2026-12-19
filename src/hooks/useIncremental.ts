import {useCallback,useEffect,useRef,useState} from 'react';
import {ApiError} from '../services/api';

export function useIncremental<T>(load:(offset:number)=>Promise<T[]>,key:string,poll=0,restoreCount=0){
 const [result,setResult]=useState<{key:string;rows:T[];more:boolean}>();
 const [error,setError]=useState('');
 const [revision,setRevision]=useState(0);
 const sentinel=useRef<HTMLDivElement>(null);
 const refresh=useCallback(()=>setRevision(v=>v+1),[]);
 useEffect(()=>{
  let active=true,busy=false,more=true,offset=0;
  let rows:T[]=[];
  const next=async()=>{
   if(!active||busy||!more)return;
   busy=true;
   try{const page=await load(offset);if(!active)return;rows=[...rows,...page];offset+=page.length;more=page.length===50;setResult({key,rows,more});setError('')}
   catch(e){if(active)setError(e instanceof ApiError?e.code:'request_failed')}
   finally{busy=false;if(active&&more&&sentinel.current){const rect=sentinel.current.getBoundingClientRect();if((offset<restoreCount||rect.top<=innerHeight+180&&rect.bottom>=0)&&offset>0)requestAnimationFrame(()=>void next())}}
  };
  void next();
  const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting))void next()},{rootMargin:'180px'});
  if(sentinel.current)observer.observe(sentinel.current);
  const timer=poll?setInterval(async()=>{if(busy||!active||offset!==rows.length||offset>50)return;busy=true;try{const page=await load(0);if(active){rows=page;offset=page.length;more=page.length===50;setResult({key,rows,more})}}catch{}finally{busy=false}},poll):undefined;
  return()=>{active=false;observer.disconnect();clearInterval(timer)};
 },[key,revision,poll]);
 return {data:result?.key===key?result.rows:undefined,more:result?.key===key?result.more:true,error,refresh,sentinel};
}
