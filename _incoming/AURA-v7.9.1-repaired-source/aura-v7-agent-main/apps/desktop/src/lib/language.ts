/** Language hint for text commands. Keep mixed Bengali/English input with Bengali. */
export function detectCommandLanguage(text: string): 'bn' | 'en' {
  return /[\u0980-\u09FF]/u.test(text) ? 'bn' : 'en'
}
