import { useI18n } from '../../i18n';
import * as Primitive from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import type { ReactNode } from 'react';
import { Button } from './Button';
export function Dialog({ open, onChange, title, description, children, className }: {
    open: boolean;
    onChange: (b: boolean) => void;
    title: string;
    description: string;
    children: ReactNode;
    className?: string;
}) { const { t: tr } = useI18n();  return <Primitive.Root open={open} onOpenChange={onChange}><Primitive.Portal><Primitive.Overlay className="dialog-overlay"/><Primitive.Content className={`dialog-content ${className||''}`}><div className="dialog-head"><div><Primitive.Title>{title}</Primitive.Title><Primitive.Description>{description}</Primitive.Description></div><Primitive.Close asChild><Button variant="ghost" aria-label={tr("Close dialog")} className="icon-btn"><X size={21}/></Button></Primitive.Close></div>{children}</Primitive.Content></Primitive.Portal></Primitive.Root>; }
export function Confirm({ open, onChange, title, description, action, onConfirm }: {
    open: boolean;
    onChange: (b: boolean) => void;
    title: string;
    description: string;
    action: string;
    onConfirm: () => void;
}) { const { t: tr } = useI18n();  return <Dialog open={open} onChange={onChange} title={title} description={description}><div className="dialog-actions"><Button onClick={() => onChange(false)}>{tr("Cancel")}</Button><Button variant="danger" onClick={() => { onConfirm(); onChange(false); }}>{action}</Button></div></Dialog>; }
