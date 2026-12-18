import { useI18n } from "../../i18n";
import * as Primitive from '@radix-ui/react-switch';
export function Switch({ checked, onChange, label, disabled }: {
    checked: boolean;
    onChange: (v: boolean) => void;
    label: string;
    disabled?: boolean;
}) { const { display } = useI18n(); return <Primitive.Root className="switch" checked={checked} onCheckedChange={onChange} aria-label={display(label)} disabled={disabled}><Primitive.Thumb className="switch-thumb"/></Primitive.Root>; }
