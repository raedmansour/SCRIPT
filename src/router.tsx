import { useI18n } from "./i18n";
import { createHashRouter, Link } from 'react-router-dom';
import { AppLayout } from './components/layout/AppLayout';
import Dashboard from './pages/Dashboard';
import TVShows from './pages/TVShows';
import Movies from './pages/Movies';
import SeriesDetails from './pages/SeriesDetails';
import MovieDetails from './pages/MovieDetails';
import Queue from './pages/Queue';
import History from './pages/History';
import Settings from './pages/Settings';
import Integrations from './pages/Integrations';
import AIEngine from './pages/AIEngine';
import Logs from './pages/Logs';
function NotFound() { const {t}=useI18n(); return <div className="empty-state"><h2>{t("Page not found")}</h2><Link to="/" className="btn primary">{t("Dashboard")}</Link></div>; }
export const router = createHashRouter([{ path: '/', element: <AppLayout />, children: [{ index: true, element: <Dashboard /> }, { path: 'series', element: <TVShows /> }, { path: 'series/:id', element: <SeriesDetails /> }, { path: 'movies', element: <Movies /> }, { path: 'movies/:id', element: <MovieDetails /> }, { path: 'queue', element: <Queue /> }, { path: 'history', element: <History /> }, { path: 'settings', element: <Settings /> }, { path: 'integrations', element: <Integrations /> }, { path: 'engine', element: <AIEngine /> }, { path: 'logs', element: <Logs /> }, { path: '*', element: <NotFound/> }] }]);
