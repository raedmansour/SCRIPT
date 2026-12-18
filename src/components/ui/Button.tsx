import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { LoaderCircle } from 'lucide-react';
export const Button = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
    busy?: boolean;
    small?: boolean;
}>(({ variant = 'secondary', busy, small, className = '', children, disabled, ...props }, ref) => <button ref={ref} type="button" {...props} disabled={disabled || busy} className={`btn ${variant} ${small ? 'small' : ''} ${className}`}>{busy && <LoaderCircle className="spin" size={17}/>} {children}</button>);
Button.displayName = 'Button';
