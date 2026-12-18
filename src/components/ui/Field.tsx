import { useI18n } from "../../i18n";
import type { ReactNode } from 'react';
export function Field({ label, description, children }: {
    label: string;
    description?: string;
    children: ReactNode;
}) { const { t } = useI18n(); return <div className="field-row"><div><h3>{t(label)}</h3>{description && <p>{t(description)}</p>}</div><div className="field-control">{children}</div></div>; }
