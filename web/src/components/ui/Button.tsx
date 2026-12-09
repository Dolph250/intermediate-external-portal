import type { ButtonHTMLAttributes, ReactNode } from 'react'
import type { ButtonSize, ButtonVariant } from '../../types/ui'

// The portal's one button style, in Tailwind. Pick the look with props instead of class names:
//   <Button variant="primary" size="lg" block onClick={...}>Request data</Button>
// Links and other elements that must look like a button use buttonClass():
//   <Link className={buttonClass({ variant: 'outline', size: 'sm' })} to="...">Preview</Link>
// Text colours are !important so the global link colour (a { color }) cannot override a
// link styled as a button.
// Like a plain <button>, it submits a surrounding form unless type="button" is given.
// "btn" stays on the element as a hook for the few layout rules that place buttons (e.g. .codebox .btn).

const BASE = 'btn inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-btn border-[1.5px] border-solid ' +
  '[font-family:inherit] leading-[inherit] cursor-pointer no-underline! ' +
  'transition-[transform,box-shadow,background-color,color,border-color] duration-200 ' +
  'disabled:opacity-60 disabled:cursor-default'

const VARIANTS: Record<ButtonVariant, string> = {
  default: 'bg-surface-2 text-ink! border-transparent',
  primary: 'bg-rsa-blue-dark border-rsa-blue-dark text-white! hover:enabled:bg-rsa-blue-hover hover:enabled:border-rsa-blue-hover',
  outline: 'bg-transparent border-rsa-blue text-rsa-blue! hover:enabled:bg-[rgba(0,121,168,.08)]',
  light: 'bg-white border-white text-rsa-blue-dark! hover:enabled:bg-[#EAF6FC]',
  ghost: 'bg-transparent border-white/80 text-white! hover:enabled:bg-white/12',
}

const SIZES: Record<ButtonSize, string> = {
  sm: 'px-[11px] py-[5px] text-[.82rem] font-semibold',
  md: 'px-[18px] py-[10px] text-[.95rem] font-[650]',
  lg: 'px-[22px] py-[13px] text-base font-[650]',
}

export interface ButtonStyle {
  variant?: ButtonVariant
  size?: ButtonSize
  block?: boolean
  className?: string
}

export const buttonClass = ({ variant = 'default', size = 'md', block = false, className = '' }: ButtonStyle = {}): string =>
  [BASE, VARIANTS[variant], SIZES[size], block ? 'w-full' : '', className].filter(Boolean).join(' ')

export interface ButtonProps extends ButtonStyle, Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'className'> {
  children?: ReactNode
}

export default function Button({ variant, size, block, className, children, ...rest }: ButtonProps) {
  return (
    <button className={buttonClass({ variant, size, block, className })} {...rest}>
      {children}
    </button>
  )
}
