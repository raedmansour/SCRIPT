import {RouterProvider} from 'react-router-dom';
import {WorkspaceProvider} from './hooks/useWorkspace';
import {router} from './router';
export default function PreviewApp(){return <WorkspaceProvider><RouterProvider router={router}/></WorkspaceProvider>}
