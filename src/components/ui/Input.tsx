import { useI18n } from '../../i18n';
import { useId, useState, type InputHTMLAttributes, type ReactNode } from 'react';
import { Eye, EyeOff, Search } from 'lucide-react';
export function Input({ label, hint, error, icon, type = 'text', ...props }: InputHTMLAttributes<HTMLInputElement> & {
    label?: string;
    hint?: string;
    error?: string;
    icon?: ReactNode;
}) { const { t: tr, display } = useI18n();  const id = useId(); const [show, setShow] = useState(false); return <div className="input-group">{label && <label htmlFor={id}>{label}</label>}<div className={`input-wrap ${error || props['aria-invalid'] ? 'invalid' : ''}`}>{icon}<input {...props} dir={props.dir || (type === "password" ? "ltr" : "auto")} id={id} type={type === 'password' && show ? 'text' : type} aria-invalid={!!error || props['aria-invalid']} aria-describedby={error || hint ? `${id}-help` : undefined}/>{type === 'password' && <button type="button" className="plain-icon" aria-label={show ? tr("Hide password") : tr("Show password")} onClick={() => setShow(x => !x)}>{show ? <EyeOff size={18}/> : <Eye size={18}/>}</button>}</div>{(hint || error) && <small id={`${id}-help`} className={error ? 'error-text' : 'muted'}>{display(error || hint || "")}</small>}</div>; }
export function SearchInput({ value, onChange, placeholder = 'Search…' }: {
    value: string;
    onChange: (s: string) => void;
    placeholder?: string;
}) { const { t } = useI18n(); return <Input aria-label={t(placeholder)} placeholder={t(placeholder)} icon={<Search size={19}/>} value={value} onChange={e => onChange(e.target.value)}/>; }
