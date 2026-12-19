import {createHashRouter,RouterProvider} from 'react-router-dom';
import {SessionGate} from './Session';
import {LiveLayout} from './Layout';
import {Dashboard,Library,Details} from './Library';
import {Engine,Integrations,SettingsPage} from './Configuration';
import {Queue,HistoryPage,Logs} from './Activity';
import {ToastProvider} from './common';
const router=createHashRouter([{element:<LiveLayout/>,children:[
 {index:true,element:<Dashboard/>},{path:'series',element:<Library kind="series"/>},{path:'movies',element:<Library kind="movies"/>},
 {path:'series/:id',element:<Details kind="series"/>},{path:'movies/:id',element:<Details kind="movies"/>},
 {path:'engine',element:<Engine/>},{path:'integrations',element:<Integrations/>},{path:'settings',element:<SettingsPage/>},
 {path:'queue',element:<Queue/>},{path:'history',element:<HistoryPage/>},{path:'logs',element:<Logs/>},{path:'*',element:<Dashboard/>}
]}]);
export default function LiveApp(){return <SessionGate><ToastProvider><RouterProvider router={router}/></ToastProvider></SessionGate>}
