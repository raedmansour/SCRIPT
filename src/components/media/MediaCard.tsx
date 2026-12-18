import { useI18n } from '../../i18n';
import { Link } from 'react-router-dom';
import type { Media } from '../../types/media';
import { mediaStatus, total } from '../../lib/formatters';
import { Poster } from './Poster';
import { Progress } from '../ui/Progress';
import { Status } from '../ui/Status';
export function MediaCard({ media: m }: {
    media: Media;
}) { const { t: tr } = useI18n();  return <Link to={`/${m.kind === 'series' ? 'series' : 'movies'}/${m.id}`} className="media-card"><div className="poster-wrap"><Poster media={m}/><span className="poster-studio">{["Manual import", "Drama", "Thriller"].includes(m.studio) ? tr(m.studio) : m.studio}</span></div><div className="media-info"><h3><bdi>{m.title}</bdi></h3><p>{m.year} · {m.kind === 'series' ? tr("{count} seasons", {count:m.seasons.length}) : tr("Movie")}</p><div className="media-meta"><Status kind={mediaStatus(m)}/><span className="media-count" dir="ltr" aria-label={tr("{done} / {total} refined", {done:m.completed.length,total:total(m)})}>{m.completed.length}/{total(m)}</span></div><Progress value={100 * m.completed.length / total(m)}/></div></Link>; }
