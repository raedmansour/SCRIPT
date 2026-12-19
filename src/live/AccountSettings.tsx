import {useState} from 'react';
import {Panel} from '../components/ui/Panel';
import {Input} from '../components/ui/Input';
import {Button} from '../components/ui/Button';
import {useI18n} from '../i18n';
import {useRemote} from '../hooks/useRemote';
import {auth} from '../services/api';
import {Notice,ActionNotice,useAction} from './common';
import {useSession} from './Session';

export function AccountSettings(){
  const {t,language,setLanguage}=useI18n();
  const {signInAgain,logout}=useSession();
  const account=useRemote(auth.account,'account');
  const action=useAction();
  const [username,setUsername]=useState(''),[current,setCurrent]=useState('');
  const [password,setPassword]=useState(''),[confirmation,setConfirmation]=useState('');
  async function change(){
    const changed=await action.run(()=>auth.change(current,{
      ...(username?{username}:{}),...(password?{password,confirmation}:{})
    }));
    if(changed){setCurrent('');setPassword('');setConfirmation('');signInAgain()}
  }
  return <>
    <Panel title={t('Account')}>
      <div className="form-body">
        <Notice error={account.error} loading={!account.data}/>
        {account.data&&<p>{t('Current username')}: <bdi>{account.data.username}</bdi></p>}
        <Input label={t('New username')} value={username} autoComplete="off" onChange={e=>setUsername(e.target.value)}/>
        <Input label={t('Current password')} type="password" value={current} autoComplete="current-password" onChange={e=>setCurrent(e.target.value)}/>
        <Input label={t('New password')} type="password" error={[...password].length>128?t("invalid_password"):undefined} hint={t("Weak passwords are risky, especially outside a trusted local network.")} value={password} autoComplete="new-password" onChange={e=>setPassword(e.target.value)}/>
        <Input label={t('Confirm password')} type="password" error={[...confirmation].length>128?t("invalid_password"):undefined} value={confirmation} autoComplete="new-password" onChange={e=>setConfirmation(e.target.value)}/>
        <p className="muted">{t('Account changes sign out all existing sessions.')}</p>
        <div className="heading-actions">
          <Button variant="primary" busy={action.busy} disabled={!current||[...current].length>128||[...password].length>128||(!username&&!password)||password!==confirmation} onClick={change}>{t('Save account changes')}</Button>
          <Button busy={action.busy} onClick={()=>action.run(logout)}>{t('Sign out')}</Button>
        </div>
        <ActionNotice {...action}/>
      </div>
    </Panel>
    <Panel title={t('Language')}>
      <div className="form-body">
        <div className="segmented"><button lang="en" aria-pressed={language==='en'} onClick={()=>setLanguage('en')}>English</button><button lang="ar" aria-pressed={language==='ar'} onClick={()=>setLanguage('ar')}>العربية</button></div>
      </div>
    </Panel>
  </>
}
