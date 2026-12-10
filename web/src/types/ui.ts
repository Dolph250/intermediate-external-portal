// Shared UI types (props of the components in src/components/ui).
export type ButtonVariant = 'default' | 'primary' | 'outline' | 'light' | 'ghost'
export type ButtonSize = 'sm' | 'md' | 'lg'
/** A tab: its key and label, or one string used as both. */
export type TabItem = string | readonly [key: string, label: string]
