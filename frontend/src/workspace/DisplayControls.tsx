import { Moon, Sun } from 'lucide-react'
import { tr } from '../i18n'
import LanguageSwitcher from '../LanguageSwitcher'
import PreferencePair from '../PreferencePair'

type Theme = 'light' | 'dark'

export default function DisplayControls({
  theme,
  onThemeChange,
  focus = false,
}: {
  theme: Theme
  onThemeChange: (next: Theme) => void
  focus?: boolean
}) {
  const dark = theme === 'dark'
  const switchLabel = dark ? tr('切换到浅色', 'Switch to light mode') : tr('切换到深色', 'Switch to dark mode')
  return (
    <div className="display-controls">
      <LanguageSwitcher focus={focus} />
      <PreferencePair<Theme>
        label={tr('主题', 'Theme')}
        value={theme}
        onSelect={onThemeChange}
        options={[
          { value: 'light', label: tr('浅色', 'Light'), content: <Sun size={16} /> },
          { value: 'dark', label: tr('深色', 'Dark'), content: <Moon size={16} /> },
        ]}
      />
      {focus && (
        <button
          className="preference-shortcut"
          type="button"
          title={switchLabel}
          aria-label={switchLabel}
          onClick={() => onThemeChange(dark ? 'light' : 'dark')}
        >
          {dark ? <Sun size={16} /> : <Moon size={16} />}
        </button>
      )}
    </div>
  )
}
