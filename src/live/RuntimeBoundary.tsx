import {Component,type ReactNode} from 'react';
import {useI18n} from '../i18n';
import {Panel} from '../components/ui/Panel';
import {Button} from '../components/ui/Button';

class Boundary extends Component<{children:ReactNode;fallback:ReactNode},{failed:boolean}>{
  state={failed:false};
  static getDerivedStateFromError(){return {failed:true};}
  render(){return this.state.failed?this.props.fallback:this.props.children;}
}

export function RuntimeBoundary({children}:{children:ReactNode}){
  const {t}=useI18n();
  return <Boundary fallback={<main className="auth-page">
    <Panel title={t('Application error')}>
      <div className="form-body" role="alert">
        <p>{t('The interface encountered an unexpected error. Reload to continue.')}</p>
        <Button variant="primary" onClick={()=>window.location.reload()}>{t('Reload application')}</Button>
      </div>
    </Panel>
  </main>}>{children}</Boundary>;
}
