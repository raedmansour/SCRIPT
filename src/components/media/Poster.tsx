import {useState} from 'react';
import { useI18n } from '../../i18n';
import { Clapperboard } from 'lucide-react';
import type { Media } from '../../types/media';
import { asset } from '../../lib/assets';
export function Poster({ media, className = '' }: {
    media: Media;
    className?: string;
}) { const { t: tr } = useI18n(); const [failed,setFailed]=useState<string>(); return <div className={`poster ${className}`}>{media.poster&&failed!==media.poster ? <img onError={()=>setFailed(media.poster)} src={asset(media.poster)} alt={tr("{name} poster", {name:media.title})} loading="lazy"/> : <div className={`art-placeholder art-${media.id}`}><Clapperboard size={24}/><strong><bdi>{media.title}</bdi></strong><small>{tr("Artwork placeholder")}</small></div>}</div>; }
