/**
 * Character + voice system (Maya-style personas).
 *
 * A character is the *identity* AURA speaks as: name, voice engine mapping,
 * language and tone. It never changes permissions or safety rules — the
 * reviewed communication-style profile (lib/persona.ts) is still what shapes
 * wording. Characters pick a default style; the user can override it.
 */
import { DEFAULT_PERSONA_ID, isPersonaId } from './persona'
import type { PersonaId } from './ipc'

export const CHARACTER_IDS = ['aura', 'friday', 'venom', 'jarvis', 'ultron', 'companion', 'custom'] as const
export type CharacterId = typeof CHARACTER_IDS[number]

export const VOICE_ENGINES = ['gemini-live', 'elevenlabs', 'built-in'] as const
export type VoiceEngine = typeof VOICE_ENGINES[number]

export const VOICE_NAMES = [
  'AURA-Breezy', 'FRIDAY-Firm', 'VENOM-Youthful', 'JARVIS-Bright', 'ULTRON-Upbeat',
  'COMFORT-Soft', 'NEUTRAL-Calm',
] as const
export type VoiceName = typeof VOICE_NAMES[number]

export interface Character {
  id: CharacterId
  name: string
  title: string
  description: string
  tone: string
  defaultStyle: PersonaId
  defaultVoice: VoiceName
  defaultEngine: VoiceEngine
  language: string
  accent: string
  wakeLine: string
}

export const CHARACTERS: Record<CharacterId, Character> = {
  aura: {
    id: 'aura', name: 'AURA', title: 'ব্যালান্সড সঙ্গী',
    description: 'পরিষ্কার, উষ্ণ ও স্বাভাবিক বাংলা — দৈনন্দিন কাজের জন্য।',
    tone: 'উষ্ণ ও পরিষ্কার', defaultStyle: 'friendly_clear', defaultVoice: 'AURA-Breezy',
    defaultEngine: 'gemini-live', language: 'বাংলা (bn)', accent: '#22d3ee',
    wakeLine: 'আমি তৈরি, বলো কী করব?',
  },
  friday: {
    id: 'friday', name: 'FRIDAY', title: 'প্রফেশনাল অ্যাসিস্ট্যান্ট',
    description: 'সংক্ষিপ্ত, দৃঢ় ও অফিসিয়াল — কাজ দ্রুত এগিয়ে নেয়।',
    tone: 'দৃঢ় ও প্রফেশনাল', defaultStyle: 'concise', defaultVoice: 'FRIDAY-Firm',
    defaultEngine: 'gemini-live', language: 'English + বাংলা', accent: '#60a5fa',
    wakeLine: 'Systems ready. কী নিয়ে কাজ করব?',
  },
  venom: {
    id: 'venom', name: 'VENOM', title: 'যত্নশীল বন্ধু',
    description: 'কোমল, যত্নশীল গলা — স্বাস্থ্য, পড়াশোনা ও দৈনন্দিন সহায়তায়।',
    tone: 'কোমল ও যত্নশীল', defaultStyle: 'friendly_clear', defaultVoice: 'VENOM-Youthful',
    defaultEngine: 'elevenlabs', language: 'বাংলা (bn)', accent: '#34d399',
    wakeLine: 'আমি আছি তোমার পাশে। আজ কেমন লাগছে?',
  },
  jarvis: {
    id: 'jarvis', name: 'JARVIS', title: 'ফরমাল বাটলার',
    description: 'ভদ্র, ঔপচারিক ইংরেজি টোন — রিসার্চ ও প্রযুক্তির কাজে।',
    tone: 'ভদ্র ও ঔপচারিক', defaultStyle: 'detailed', defaultVoice: 'JARVIS-Bright',
    defaultEngine: 'gemini-live', language: 'English (en)', accent: '#a78bfa',
    wakeLine: 'At your service. বলুন কী সাহায্য করতে পারি?',
  },
  ultron: {
    id: 'ultron', name: 'ULTRON', title: 'দেশি এনার্জি',
    description: 'মজার, দ্রুত, হিংলিশ-বাংলা মিক্স — বন্ধুর মতো আড্ডা।',
    tone: 'প্রাণবন্ত ও মজার', defaultStyle: 'friendly_clear', defaultVoice: 'ULTRON-Upbeat',
    defaultEngine: 'gemini-live', language: 'বাংলা + Hinglish', accent: '#f59e0b',
    wakeLine: 'হ্যাঁ বস! বলো আজ কী ধমাল করব?',
  },
  companion: {
    id: 'companion', name: 'COMPANION', title: 'কমফোর্ট ভয়েস',
    description: 'শান্ত, ধীর ও আরামদায়ক গলা — পড়া, ঘুম ও মনের জন্য।',
    tone: 'শান্ত ও আরামদায়ক', defaultStyle: 'friendly_clear', defaultVoice: 'COMFORT-Soft',
    defaultEngine: 'built-in', language: 'বাংলা (bn)', accent: '#f472b6',
    wakeLine: 'আস্তে আস্তে বলো, আমি শুনছি।',
  },
  custom: {
    id: 'custom', name: 'CUSTOM', title: 'নিজের পার্সোনা',
    description: 'নিজের মতো নাম, গলা, ভাষা ও টোন বানাও।',
    tone: 'তোমার পছন্দমতো', defaultStyle: 'friendly_clear', defaultVoice: 'NEUTRAL-Calm',
    defaultEngine: 'built-in', language: 'বাংলা (bn)', accent: '#94a3b8',
    wakeLine: 'বলো, আমি কেমন হতে চাই?',
  },
}

export interface CharacterSettings {
  characterId: CharacterId
  customName: string
  voiceEngine: VoiceEngine
  voiceName: VoiceName
  language: string
  style: PersonaId
}

export const DEFAULT_CHARACTER: CharacterSettings = {
  characterId: 'aura',
  customName: '',
  voiceEngine: CHARACTERS.aura.defaultEngine,
  voiceName: CHARACTERS.aura.defaultVoice,
  language: CHARACTERS.aura.language,
  style: CHARACTERS.aura.defaultStyle,
}

const STORAGE_KEY = 'aura.character.v1'

export function isCharacterId(value: unknown): value is CharacterId {
  return typeof value === 'string' && (CHARACTER_IDS as readonly string[]).includes(value)
}

function clampSettings(raw: Record<string, unknown>): CharacterSettings {
  const characterId = isCharacterId(raw.characterId) ? raw.characterId : DEFAULT_CHARACTER.characterId
  const base = CHARACTERS[characterId]
  const voiceEngine = (VOICE_ENGINES as readonly string[]).includes(String(raw.voiceEngine))
    ? raw.voiceEngine as VoiceEngine : base.defaultEngine
  const voiceName = (VOICE_NAMES as readonly string[]).includes(String(raw.voiceName))
    ? raw.voiceName as VoiceName : base.defaultVoice
  const style = isPersonaId(raw.style) ? raw.style : base.defaultStyle
  const language = typeof raw.language === 'string' && raw.language.trim() && raw.language.length <= 40
    ? raw.language.trim() : base.language
  const customName = typeof raw.customName === 'string' && raw.customName.length <= 40
    ? raw.customName.trim() : ''
  return { characterId, customName, voiceEngine, voiceName, language, style }
}

export function loadCharacter(storage: Pick<Storage, 'getItem'> | null = safeStorage()): CharacterSettings {
  try {
    const saved = storage?.getItem(STORAGE_KEY)
    if (!saved) return { ...DEFAULT_CHARACTER }
    return clampSettings(JSON.parse(saved) as Record<string, unknown>)
  } catch {
    return { ...DEFAULT_CHARACTER }
  }
}

export function saveCharacter(value: CharacterSettings, storage: Pick<Storage, 'setItem'> | null = safeStorage()): CharacterSettings {
  const clean = clampSettings(value as unknown as Record<string, unknown>)
  try { storage?.setItem(STORAGE_KEY, JSON.stringify(clean)) } catch { /* in-memory choice still works */ }
  return clean
}

/** The display name of the active character (custom name allowed, bounded). */
export function characterDisplayName(settings: CharacterSettings): string {
  if (settings.characterId === 'custom') return settings.customName || 'CUSTOM'
  return CHARACTERS[settings.characterId].name
}

/** The reviewed style profile this character speaks with. */
export function characterStyle(settings: CharacterSettings): PersonaId {
  return isPersonaId(settings.style) ? settings.style : DEFAULT_PERSONA_ID
}

function safeStorage(): Storage | null {
  try { return typeof localStorage === 'undefined' ? null : localStorage } catch { return null }
}
