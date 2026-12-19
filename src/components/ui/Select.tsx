import { useI18n } from "../../i18n";
import * as SelectPrimitive from '@radix-ui/react-select';
import { Check, ChevronDown, ChevronUp } from 'lucide-react';
export function Select({ value, onChange, options, label, placeholder }: {
    value: string;
    onChange: (v: string) => void;
    options: string[];
    label: string;
    placeholder?: string;
}) { const { t, dir } = useI18n(); return <SelectPrimitive.Root dir={dir} value={value} onValueChange={onChange}><SelectPrimitive.Trigger className="select-trigger" aria-label={t(label)}><SelectPrimitive.Value placeholder={placeholder?t(placeholder):undefined}>{value?t(value):undefined}</SelectPrimitive.Value><SelectPrimitive.Icon><ChevronDown size={17}/></SelectPrimitive.Icon></SelectPrimitive.Trigger><SelectPrimitive.Portal><SelectPrimitive.Content className="select-menu" position="popper" sideOffset={6}><SelectPrimitive.ScrollUpButton className="select-scroll"><ChevronUp size={16}/></SelectPrimitive.ScrollUpButton><SelectPrimitive.Viewport>{options.map(v => <SelectPrimitive.Item key={v} value={v} className="select-item"><SelectPrimitive.ItemText>{t(v)}</SelectPrimitive.ItemText><SelectPrimitive.ItemIndicator><Check size={16}/></SelectPrimitive.ItemIndicator></SelectPrimitive.Item>)}</SelectPrimitive.Viewport><SelectPrimitive.ScrollDownButton className="select-scroll"><ChevronDown size={16}/></SelectPrimitive.ScrollDownButton></SelectPrimitive.Content></SelectPrimitive.Portal></SelectPrimitive.Root>; }
