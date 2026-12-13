import { Languages } from 'lucide-react'
import { setLanguage, tr, useLanguage, type Language } from './i18n'
import PreferencePair from './PreferencePair'

export default function LanguageSwitcher({ focus }: { focus: boolean }) {
  const language = useLanguage()
  const english = language === 'en'
  const switchLabel = english ? '切换到中文' : 'Switch to English'
  return (
    <>
      <PreferencePair<Language>
        label={tr('语言', 'Language')}
        value={language}
        onSelect={setLanguage}
        options={[
          { value: 'zh-CN', label: '简体中文', lang: 'zh-CN', content: '中文' },
          { value: 'en', label: 'English', lang: 'en', content: 'EN' },
        ]}
      />
      {focus && (
        <button
          type="button"
          className="preference-shortcut"
          lang={english ? 'zh-CN' : 'en'}
          title={switchLabel}
          aria-label={switchLabel}
          onClick={() => setLanguage(english ? 'zh-CN' : 'en')}
        >
          <Languages size={16} />
        </button>
      )}
    </>
  )
}
