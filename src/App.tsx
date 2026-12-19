import {lazy,Suspense} from 'react';
import {LanguageProvider} from './i18n';
import LiveApp from './live/LiveApp';
const Preview=import.meta.env.DEV?lazy(()=>import('./PreviewApp')):null;
export default function App(){return <LanguageProvider>{Preview&&new URLSearchParams(location.search).get('preview')==='1'?<Suspense><Preview/></Suspense>:<LiveApp/>}</LanguageProvider>}
