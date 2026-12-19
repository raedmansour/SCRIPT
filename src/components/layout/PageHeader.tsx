import type { LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
export function PageHeader({ title, description, icon: Icon, action }: {
    title: string;
    description?: string;
    icon: LucideIcon;
    action?: ReactNode;
}) { return <div className="page-heading"><div className="heading-left"><div className="heading-icon"><Icon size={27}/></div><div><h1>{title}</h1>{description&&<p>{description}</p>}</div></div>{action && <div className="heading-actions">{action}</div>}</div>; }
