import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
export function Panel({ title, icon: Icon, action, children, className = '' }: {
    title: string;
    icon?: LucideIcon;
    action?: ReactNode;
    children: ReactNode;
    className?: string;
}) { return <section className={`panel ${className}`}><div className="panel-head"><h2>{Icon && <Icon size={20}/>} {title}</h2>{action}</div>{children}</section>; }
