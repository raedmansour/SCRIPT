import {useEffect} from 'react';
import {useBlocker} from 'react-router-dom';
import {useI18n} from '../i18n';
import {Dialog} from '../components/ui/Dialog';
import {Button} from '../components/ui/Button';
export function UnsavedGuard({dirty}:{dirty:boolean}){
 const {t}=useI18n();const blocker=useBlocker(dirty);
 useEffect(()=>{if(!dirty)return;const warn=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue=''};window.addEventListener('beforeunload',warn);return()=>{window.removeEventListener('beforeunload',warn)}},[dirty]);
 return <Dialog open={blocker.state==='blocked'} onChange={open=>{if(!open&&blocker.state==='blocked')blocker.reset()}} title={t('Unsaved changes')} description={t('Discard unsaved changes and leave this page?')}><div className="dialog-actions"><Button onClick={()=>{if(blocker.state==='blocked')blocker.reset()}}>{t('Cancel')}</Button><Button variant="danger" onClick={()=>{if(blocker.state==='blocked')blocker.proceed()}}>{t('Discard changes')}</Button></div></Dialog>
}
