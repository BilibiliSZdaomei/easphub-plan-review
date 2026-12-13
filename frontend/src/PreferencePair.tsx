import { useId, type ReactNode } from 'react'

type Option<T> = {
  value: T
  label: string
  lang?: string
  content: ReactNode
}

type Props<T extends string> = {
  label: string
  value: T
  options: [Option<T>, Option<T>]
  onSelect: (next: T) => void
}

// Unique names keep the app bar and the focus toolbar independent radio groups.
export default function PreferencePair<T extends string>({ label, value, options, onSelect }: Props<T>) {
  const name = useId()
  return (
    <div className="preference-pair" role="radiogroup" aria-label={label} data-right={value === options[1].value}>
      {options.map((option) => (
        <label key={option.value} lang={option.lang} title={option.label}>
          <input
            type="radio"
            name={name}
            value={option.value}
            aria-label={option.label}
            checked={option.value === value}
            onChange={() => onSelect(option.value)}
          />
          <span aria-hidden="true">{option.content}</span>
        </label>
      ))}
    </div>
  )
}
