import { forwardRef } from 'react'
import Icon from '../Icon'

// A text input with its icon inside, on the left (e-mail, phone, name, institution ...).
const InputIcon = forwardRef<HTMLInputElement, any>(function InputIcon({ icon, ...props }, ref) {
  return (
    <span className="in-ic">
      <Icon name={icon} size={18} />
      <input ref={ref} {...props} />
    </span>
  )
})
export default InputIcon
