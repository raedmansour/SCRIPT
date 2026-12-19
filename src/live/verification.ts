import {useEffect,useState} from 'react';
export function useVerification(){
 const [proof,setProof]=useState('');
 useEffect(()=>{if(!proof)return;const timer=setTimeout(()=>setProof(''),Math.max(0,Number(proof.split('.')[0])*1000-Date.now()));return()=>{clearTimeout(timer)}},[proof]);
 return [proof,setProof] as const;
}
