import { PERSONA_IDS, type PersonaId } from './ipc'

export const PERSONA_OPTIONS: { id: PersonaId; label: string; description: string }[] = [
  { id: 'friendly_clear', label: 'বন্ধুত্বপূর্ণ ও পরিষ্কার', description: 'মূল কথা আগে, তারপর দরকারি ধাপ' },
  { id: 'concise', label: 'সংক্ষিপ্ত', description: 'সরাসরি উত্তর; জরুরি সতর্কতা বাদ নয়' },
  { id: 'detailed', label: 'বিস্তারিত', description: 'প্রেক্ষাপটসহ ধাপে ধাপে ব্যাখ্যা' },
]

const STORAGE_KEY = 'aura.persona.v1'
export const DEFAULT_PERSONA_ID: PersonaId = 'friendly_clear'

export function isPersonaId(value: unknown): value is PersonaId {
  return typeof value === 'string' && (PERSONA_IDS as readonly string[]).includes(value)
}

export function loadPersona(storage: Pick<Storage, 'getItem'> | null = safeStorage()): PersonaId {
  try {
    const saved = storage?.getItem(STORAGE_KEY)
    return isPersonaId(saved) ? saved : DEFAULT_PERSONA_ID
  } catch {
    return DEFAULT_PERSONA_ID
  }
}

export function savePersona(value: PersonaId, storage: Pick<Storage, 'setItem'> | null = safeStorage()): void {
  try { storage?.setItem(STORAGE_KEY, value) } catch { /* storage may be disabled; in-memory choice still works */ }
}

function safeStorage(): Storage | null {
  try { return typeof localStorage === 'undefined' ? null : localStorage } catch { return null }
}
