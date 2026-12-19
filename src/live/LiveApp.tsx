import {HashRouter,Routes,Route} from 'react-router-dom';
import {SessionGate} from './Session';
import {LiveLayout} from './Layout';
import {Dashboard,Library,Details} from './Library';
import {Engine,Integrations,SettingsPage} from './Configuration';
import {Queue,HistoryPage,Logs} from './Activity';
export default function LiveApp(){return <SessionGate><HashRouter><Routes><Route element={<LiveLayout/>}><Route index element={<Dashboard/>}/><Route path="series" element={<Library kind="series"/>}/><Route path="movies" element={<Library kind="movies"/>}/><Route path="series/:id" element={<Details kind="series"/>}/><Route path="movies/:id" element={<Details kind="movies"/>}/><Route path="engine" element={<Engine/>}/><Route path="integrations" element={<Integrations/>}/><Route path="settings" element={<SettingsPage/>}/><Route path="queue" element={<Queue/>}/><Route path="history" element={<HistoryPage/>}/><Route path="logs" element={<Logs/>}/><Route path="*" element={<Dashboard/>}/></Route></Routes></HashRouter></SessionGate>}
