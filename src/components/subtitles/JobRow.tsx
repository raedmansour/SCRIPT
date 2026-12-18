import { useI18n } from '../../i18n';
import { X, ArrowUp } from 'lucide-react';
import type { Job } from '../../types/subtitle';
import { queueBlock } from '../../services/usage.service';
import { useWorkspace } from '../../hooks/useWorkspace';
import { Poster } from '../media/Poster';
import { Progress } from '../ui/Progress';
import { Status } from '../ui/Status';
import { Button } from '../ui/Button';
export function JobRow({ job, index, controls = false }: {
    job: Job;
    index: number;
    controls?: boolean;
}) { const { t } = useI18n();  const { state, dispatch, notify } = useWorkspace(); const m = state.media.find(x => x.id === job.mediaId); return <div className="job-row">{m && <Poster media={m} className="mini-poster"/>}<div className="grow"><h3><bdi>{job.title}</bdi></h3><p><bdi>{t(job.episode)}</bdi> · {t("Arabic + English")} {job.provider && <>· <bdi>{job.provider}</bdi></>} {job.priority && <>· {t("Priority")}</>}</p>{job.status === 'processing' && <div className="job-progress"><Progress value={job.progress}/><span>{job.progress}%</span></div>}</div><Status kind={job.status === 'processing' ? (state.paused || !!queueBlock(state.settings,state.usage,state.queue,0) ? 'paused' : 'processing') : 'queued'}/>{controls && job.status === 'queued' && <Button className="icon-btn" variant="ghost" aria-label={t("Prioritize")} onClick={()=>dispatch({type:"prioritize",id:job.id})}><ArrowUp size={18}/></Button>}{controls && <Button className="icon-btn" variant="ghost" aria-label={t("Remove {name} {episode}", {name:job.title,episode:job.episode})} onClick={() => { dispatch({ type: 'remove', id: job.id }); notify('Job removed'); }}><X size={18}/></Button>}</div>; }
