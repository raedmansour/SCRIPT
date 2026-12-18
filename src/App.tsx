import { RouterProvider } from 'react-router-dom';
import { WorkspaceProvider } from './hooks/useWorkspace';
import { LanguageProvider } from './i18n';
import { router } from './router';
export default function App() {
  return <LanguageProvider><WorkspaceProvider><RouterProvider router={router}/></WorkspaceProvider></LanguageProvider>;
}
