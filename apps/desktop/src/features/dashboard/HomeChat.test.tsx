import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { errorHint } from '../../lib/ipc'
import type { CommandResult, Transport } from '../../lib/ipc'

const core = vi.hoisted(() => ({ tauri: true }))
vi.mock('@tauri-apps/api/core', () => ({
  isTauri: () => core.tauri,
  convertFileSrc: (path: string) => `asset://localhost/${encodeURIComponent(path)}`,
}))

import { HomeChat, HomeNotes, composeReply, detectCommandLanguage, isRecordingRequest, screenshotSrc } from './HomeChat'

// v7.9 tabs persist to localStorage — every test starts with a clean desk
beforeEach(() => { window.localStorage.clear() })

const awaitingPlan = {
  task_id: 'task-1',
  state: 'awaiting_approval',
  plan: {
    provider: 'mock',
    steps: [
      { verb: 'read_file', args: { path: '~/notes.txt' }, verdict: 'ALLOW', risk_class: 'R0', scope: 'r0' },
      { verb: 'write_file', args: { path: '~/summary.md' }, verdict: 'CONFIRM', risk_class: 'R2', scope: 'r2' },
    ],
    blocked: ['run_shell: সম্পূর্ণ নিষিদ্ধ — এই verb কখনো চলে না'],
    question: null,
    needs_approval: 1,
    denied: 0,
  },
  approvals: [{ approval_id: 'a1', verb: 'write_file', args: {}, risk_class: 'R2', expires_at: 1_766_000_000 }],
}

const completedPlan = {
  task_id: 'task-2',
  state: 'completed',
  plan: {
    provider: 'mock',
    steps: [{ verb: 'read_file', args: {}, verdict: 'ALLOW', risk_class: 'R0', scope: 'r0' }],
    blocked: [],
    question: null,
    needs_approval: 0,
    denied: 0,
  },
  results: [{ verb: 'read_file', ok: true, data: { path: '~/notes.txt' }, ms: 12, verified: true }],
}

function transport(kind: Transport['kind'], handler: (op: string, payload: Record<string, unknown>) => unknown): { transport: Transport; call: ReturnType<typeof vi.fn> } {
  const call = vi.fn(async (op: string, payload: Record<string, unknown>) => handler(op, payload))
  return { transport: { kind, call: call as unknown as Transport['call'] }, call }
}

describe('chat language and persistence safety', () => {
  it('detects Bengali and English commands without forcing every request to Bengali', () => {
    expect(detectCommandLanguage('আজকের আবহাওয়া বলো')).toBe('bn')
    expect(detectCommandLanguage('Open Chrome and search for weather')).toBe('en')
    expect(detectCommandLanguage('Chrome খোলো please')).toBe('bn')
  })

  it('recovers safely from malformed conversation data in localStorage', () => {
    window.localStorage.setItem('aura.chat.conversations.v1', JSON.stringify([
      null,
      { id: 55, title: 'invalid', messages: [] },
      { id: 'safe', title: 'নতুন কথোপকথন', sessionId: null, messages: [
        { id: 1, role: 'user', text: 'valid message' },
        { id: 2, role: 'aura', text: 'invalid action', action: { label: 'bad', view: 'arbitrary-route' } },
      ] },
    ]))
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    expect(screen.getByText('valid message')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /bad/ })).toBeNull()
  })
})

describe('AURA side chat box', () => {
  it('greets with SYSTEM READY and labels the mode instead of inventing a conversation', () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    expect(screen.getByText('SYSTEM READY')).toBeTruthy()
    expect(screen.getByText(/AURA তোমার ব্যক্তিগত সহকারী/)).toBeTruthy()
    expect(screen.getByText('AURA HOST')).toBeTruthy()
    expect(screen.queryByText(/সম্পন্ন/)).toBeNull()
  })

  it('says MOCK out loud in browser preview', () => {
    const { transport: t } = transport('mock', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    render(<HomeChat transport={t} offline onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    expect(screen.getByText('MOCK · ডেমো উত্তর')).toBeTruthy()
  })

  it('sends a message and replies only with what the runtime returned, pointing at the approval card', async () => {
    const { transport: t, call } = transport('tauri', () => ({ v: 7, id: 'r1', op: 'UserCommand', ok: true, result: awaitingPlan }))
    const navigate = vi.fn()
    render(<HomeChat transport={t} offline={false} onNavigate={navigate} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'নোট পড়ে সারসংক্ষেপ লিখো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    expect(await screen.findByText('নোট পড়ে সারসংক্ষেপ লিখো')).toBeTruthy()
    expect(await screen.findByText(/২ ধাপের পরিকল্পনা · ALLOW ১ · CONFIRM ১ · DENY ০/)).toBeTruthy()
    expect(screen.getByText(/run_shell: সম্পূর্ণ নিষিদ্ধ/)).toBeTruthy()
    expect(screen.getByText(/১টি ধাপে তোমার অনুমোদন লাগবে/)).toBeTruthy()
    expect(screen.getByText(/কিছুই এখনো চলেনি/)).toBeTruthy()

    expect(call).toHaveBeenCalledWith('UserCommand', expect.objectContaining({
      text: 'নোট পড়ে সারসংক্ষেপ লিখো', lang: 'bn',
    }))

    fireEvent.click(screen.getByRole('button', { name: /কমান্ড সেন্টারে সিদ্ধান্ত নাও/ }))
    expect(navigate).toHaveBeenCalledWith('assistant')
  })

  it('sends English commands with the English language hint', async () => {
    const { transport: t, call } = transport('tauri', () => ({ v: 7, id: 'en1', op: 'UserCommand', ok: true, result: completedPlan }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'Open Chrome and search for weather' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))
    await waitFor(() => expect(call).toHaveBeenCalledWith('UserCommand', expect.objectContaining({
      text: 'Open Chrome and search for weather', lang: 'en',
    })))
  })

  it('shows the completion evidence the runtime reported', async () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'r2', op: 'UserCommand', ok: true, result: completedPlan }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'নোটটা পড়ো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    expect(await screen.findByText(/✓ সম্পন্ন — read_file/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /কমান্ড সেন্টারে সিদ্ধান্ত নাও/ })).toBeNull()
  })

  it('surfaces the error code instead of pretending the task ran', async () => {
    const { transport: t } = transport('tauri', () => ({
      v: 7, id: 'r3', op: 'UserCommand', ok: false,
      error: { code: 'E_TIMEOUT', message: 'সময় শেষ হয়েছে' },
    }))
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'কিছু করো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    expect(await screen.findByText(/E_TIMEOUT — সময় শেষ হয়েছে/)).toBeTruthy()
    expect(screen.queryByText(/✓ সম্পন্ন/)).toBeNull()
  })

  it('shows a typing indicator while the plan is pending and removes it after the reply', async () => {
    let settle: (reply: unknown) => void = () => {}
    const pending = new Promise((resolve) => { settle = resolve })
    const { transport: t } = transport('tauri', () => pending)
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'পড়ো' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))

    const typing = await screen.findByRole('status')
    expect(typing.textContent).toContain('AURA পরিকল্পনা করছে')

    settle({ v: 7, id: 'r4', op: 'UserCommand', ok: true, result: completedPlan })
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
    expect(await screen.findByText(/✓ সম্পন্ন — read_file/)).toBeTruthy()
  })

  it('opens live voice from the composer button', () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'x', ok: true, result: {} }))
    const openVoice = vi.fn()
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={openVoice} />)
    fireEvent.click(screen.getByRole('button', { name: 'লাইভ ভয়েস খোলো' }))
    expect(openVoice).toHaveBeenCalledTimes(1)
  })
})

describe('AURA notes tab', () => {
  it('lists only user-saved notes', async () => {
    const { transport: t, call } = transport('tauri', () => ({
      v: 7, id: 'n1', op: 'MemoryManage', ok: true,
      result: { items: [{ id: 'm1', kind: 'fact', text: 'AURA-র ড্যাশবোর্ড কাজ চলছে', created_at: 1, provenance: 'user_explicit', consent_at: 1 }] },
    }))
    render(<HomeNotes transport={t} onNavigate={vi.fn()} />)
    expect(await screen.findByText('AURA-র ড্যাশবোর্ড কাজ চলছে')).toBeTruthy()
    expect(call).toHaveBeenCalledWith('MemoryManage', { action: 'list' })
  })

  it('reports a failed read instead of showing an empty list', async () => {
    const { transport: t } = transport('tauri', () => ({ v: 7, id: 'n2', op: 'MemoryManage', ok: false, error: { code: 'E_TOOL_FAILED' } }))
    render(<HomeNotes transport={t} onNavigate={vi.fn()} />)
    expect(await screen.findByRole('alert')).toBeTruthy()
  })
})


/* ---------------- v7.6: the chat shows what really happened ---------------- */

const screenshotResult = {
  v: 7, id: 't', op: 'UserCommand', ok: true,
  result: {
    state: 'completed',
    plan: { steps: [{ verb: 'take_screenshot', args: {} }], blocked: [] },
    results: [{ verb: 'take_screenshot', data: { path: 'C:\\.aura\\screenshots\\shot-1.png', width: 8, height: 4, bytes: 12 } }],
    approvals: [],
  },
} as unknown as { ok: boolean; result: CommandResult }

describe('composeReply shows the picture, not just the path (v7.6)', () => {
  it('attaches the saved screenshot as the inline image', () => {
    const reply = composeReply(screenshotResult.result)
    expect(reply.image).toContain('shot-1.png')
    expect(reply.text).toContain('স্ক্রিনশট সেভ হয়েছে')
  })

  it('attaches the explained screenshot image too', () => {
    const result = {
      state: 'completed',
      plan: { steps: [{ verb: 'explain_screenshot', args: {} }], blocked: [] },
      results: [{ verb: 'explain_screenshot', data: { description: 'পর্দায় একটি ইমেইল', path: '/home/u/.aura/screenshots/shot-2.png', label: 'AI-উৎপন্ন বর্ণনা' } }],
      approvals: [],
    } as unknown as CommandResult
    const reply = composeReply(result)
    expect(reply.image).toContain('shot-2.png')
    expect(reply.text).toContain('ইমেইল')
  })
})

describe('the visible recording indicator (v7.6)', () => {
  it('recognises recording requests and nothing else', () => {
    expect(isRecordingRequest('স্ক্রিন রেকর্ড কর')).toBe(true)
    expect(isRecordingRequest('screen record kar')).toBe(true)
    expect(isRecordingRequest('স্ক্রিনশট নাও')).toBe(false)
    expect(isRecordingRequest('আবহাওয়া বলো')).toBe(false)
  })

  it('is shown while the recording command runs and cleared afterwards', async () => {
    const holder: { resolve?: (value: unknown) => void } = {}
    const transport = {
      kind: 'mock',
      async call() {
        return await new Promise((resolve) => {
          holder.resolve = resolve as unknown as (value: unknown) => void
        })
      },
    } as unknown as Transport
    render(<HomeChat transport={transport} offline={false} onNavigate={() => {}} onOpenVoice={() => {}} />)
    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'স্ক্রিন রেকর্ড কর' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))
    await screen.findByText(/রেকর্ডিং চলছে/)
    await waitFor(() => holder.resolve?.(screenshotResult))
    await waitFor(() => expect(screen.queryByText(/রেকর্ডিং চলছে/)).toBeNull())
  })
})

describe('screenshotSrc (v7.6)', () => {
  it('uses the Tauri asset protocol inside the app and nothing in a dev browser', () => {
    core.tauri = true
    expect(screenshotSrc('/x/shot.png')).toContain('asset://localhost/')
    core.tauri = false
    expect(screenshotSrc('/x/shot.png')).toBeNull()
    core.tauri = true
  })
})


describe('the memory replies say what was remembered (v7.7)', () => {
  it('shows which saved memories it used', () => {
    const result = {
      state: 'completed',
      plan: { steps: [], blocked: [] },
      results: [],
      approvals: [],
      memory: { auto: ['আমার নাম হৃদয়'] },
    } as unknown as CommandResult
    const reply = composeReply(result)
    expect(reply.text).toContain('মনে আছে')
    expect(reply.text).toContain('হৃদয়')
  })

  it('confirms a remember and a forget in plain words', () => {
    const result = {
      state: 'completed',
      plan: { steps: [{ verb: 'remember_memory', args: {} }], blocked: [] },
      results: [
        { verb: 'remember_memory', data: { memory_id: 'm1', text: 'আমার প্রিয় রং সবুজ', saved: true } },
        { verb: 'forget_memory', data: { forgotten: true, text: 'পুরনো ঠিকানা' } },
      ],
      approvals: [],
    } as unknown as CommandResult
    const reply = composeReply(result)
    expect(reply.text).toContain('মনে রাখলাম: আমার প্রিয় রং সবুজ')
    expect(reply.text).toContain('ভুলে গেছি: পুরনো ঠিকানা')
  })
})


describe('the recording stop button (v7.8)', () => {
  it('says the recording was stopped early', () => {
    const result = {
      state: 'completed',
      plan: { steps: [{ verb: 'record_screen', args: {} }], blocked: [] },
      results: [{ verb: 'record_screen', data: {
        path: '/home/u/.aura/recordings/record-1.mp4', frames: 12, seconds: 3,
        mime: 'video/mp4', stopped_early: true, note: 'থামানো হয়েছে — যতটুকু হয়েছে সেটুকুই সেভ আছে।' } }],
      approvals: [],
    } as unknown as CommandResult
    const reply = composeReply(result)
    expect(reply.text).toContain('থামানো হয়েছে')
    expect(reply.text).toContain('৩ সে.')
  })

  it('offers a stop button while a recording request runs (Tauri only)', async () => {
    const invokeCalls: string[] = []
    const g = globalThis as unknown as { __TAURI__?: unknown }
    g.__TAURI__ = { core: { invoke: async (cmd: string) => { invokeCalls.push(cmd); return { ok: true } } } }
    const holder: { resolve?: (value: unknown) => void } = {}
    const transport = {
      kind: 'mock',
      async call() {
        return await new Promise((resolve) => {
          holder.resolve = resolve as unknown as (value: unknown) => void
        })
      },
    } as unknown as Transport
    render(<HomeChat transport={transport} offline={false} onNavigate={() => {}} onOpenVoice={() => {}} />)
    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'স্ক্রিন রেকর্ড কর' } })
    fireEvent.click(screen.getByRole('button', { name: 'বার্তা পাঠাও' }))
    const stop = await screen.findByRole('button', { name: /থামাও/ })
    fireEvent.click(stop)
    await waitFor(() => expect(invokeCalls).toContain('mark_recording_stop'))
    await waitFor(() => holder.resolve?.(screenshotResult))
    await waitFor(() => expect(screen.queryByRole('button', { name: /থামাও/ })).toBeNull())
    delete g.__TAURI__
  })
})

describe('v7.9 · conversation tabs', () => {
  const messageTexts = () =>
    Array.from(document.querySelectorAll('.home-chat-msg')).map((n) => n.textContent ?? '')

  it('keeps every tab its own conversation and comes back after a restart', async () => {
    const { transport: t } = transport('tauri', (op) => {
      if (op === 'UserCommand') return { v: 7, id: 'x', ok: true, result: { ...completedPlan } }
      return { v: 7, id: 'x', ok: true, result: {} }
    })
    const first = render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'আমার নোট দেখাও' } })
    fireEvent.click(screen.getByLabelText('বার্তা পাঠাও'))
    await waitFor(() => expect(messageTexts().some((t) => t.includes('আমার নোট দেখাও'))).toBe(true))

    fireEvent.click(screen.getByLabelText('নতুন কথোপকথন'))
    expect(messageTexts().some((t) => t.includes('আমার নোট দেখাও'))).toBe(false)  // new tab: clean

    fireEvent.click(screen.getByRole('tab', { name: /আমার নোট/ }))
    expect(messageTexts().some((t) => t.includes('আমার নোট দেখাও'))).toBe(true)   // old tab: remembers

    first.unmount()                                             // "restart"
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    fireEvent.click(screen.getByRole('tab', { name: /আমার নোট/ }))
    expect(messageTexts().some((t) => t.includes('আমার নোট দেখাও'))).toBe(true)   // persisted
  })

  it('sends each message with that tab session id so the engine remembers the thread', async () => {
    const seen: Array<Record<string, unknown>> = []
    const { transport: t } = transport('tauri', (op, payload) => {
      if (op === 'UserCommand') {
        seen.push(payload)
        return { v: 7, id: 'x', ok: true, result: { ...completedPlan, session_id: `s-${seen.length}` } }
      }
      return { v: 7, id: 'x', ok: true, result: {} }
    })
    render(<HomeChat transport={t} offline={false} onNavigate={vi.fn()} onOpenVoice={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'এক' } })
    fireEvent.click(screen.getByLabelText('বার্তা পাঠাও'))
    await waitFor(() => expect(seen).toHaveLength(1))
    await screen.findByText(/✓ সম্পন্ন — read_file/)
    fireEvent.change(screen.getByLabelText('বার্তা লিখো'), { target: { value: 'দুই' } })
    fireEvent.click(screen.getByLabelText('বার্তা পাঠাও'))
    await waitFor(() => expect(seen).toHaveLength(2))
    expect(seen[0]).not.toHaveProperty('session_id')            // first turn starts a session
    expect(seen[1]).toMatchObject({ session_id: 's-1' })        // the tab keeps its thread
  })
})

describe('v7.9 · composeReply local voice of the machine', () => {
  it('renders a doctor report as problems, not raw json', () => {
    const result = {
      ...completedPlan,
      plan: { ...completedPlan.plan, steps: [{ verb: 'system_doctor', args: {}, verdict: 'ALLOW', risk_class: 'R0', scope: 'r0' }] },
      results: [{
        verb: 'system_doctor', ok: true, ms: 3, verified: true,
        data: {
          ok: false, problems: ['capture', 'radio'], summary: '২টি সমস্যা: capture, radio',
          checks: [
            { name: 'capture', ok: false, detail: 'screenshot backend not wired' },
            { name: 'radio', ok: false, detail: 'netsh refused (exit 1)' },
          ],
        },
      }],
    }
    const { text } = composeReply(result as unknown as CommandResult)
    expect(text).toContain('🩺 ডায়াগনস্টিক')
    expect(text).toContain('✗ capture: screenshot backend not wired')
  })

  it('speaks local chatter as a plain reply, never a question or a state dump', () => {
    const result = {
      ...completedPlan,
      plan: { ...completedPlan.plan, steps: [], question: 'হাই! আমি ঠিক আছি।', needs_approval: 0 },
      results: [],
    }
    const { text } = composeReply(result as unknown as CommandResult)
    expect(text).toContain('হাই! আমি ঠিক আছি।')
    expect(text).not.toContain('❓')
    expect(text).not.toContain('অবস্থা')
    // conversation is not a task: no "done" stamp either
    expect(text).not.toContain('✓ সম্পন্ন')
  })
})


describe('v7.9.2 tab inventory, app launch, and proactive error guidance', () => {
  const shell = (results: unknown[]) => ({
    state: 'completed',
    plan: { steps: [], blocked: [] },
    results,
    approvals: [],
  }) as unknown as CommandResult

  it('lists every open browser window and what is on its tabs', () => {
    const reply = composeReply(shell([{
      verb: 'list_browser_tabs',
      data: {
        windows: [
          { title: 'Chrome', tabs: ['Gmail', 'YouTube', 'হাত পাখা — উইকিপিডিয়া'] },
          { title: 'Edge', tabs: ['AURA'] },
        ],
        count: 4,
      },
    }]))
    expect(reply.text).toContain('ট্যাব')
    expect(reply.text).toContain('Gmail')
    expect(reply.text).toContain('হাত পাখা')
    expect(reply.text).toContain('Edge')
  })

  it('says which app opened and in which named profile', () => {
    const reply = composeReply(shell([{
      verb: 'open_app',
      data: { exe_id: 'chrome', window_title: 'Chrome', profile: 'হৃদয় রায়', pid: 7, launched: true },
    }]))
    expect(reply.text).toContain('খুলেছি: chrome')
    expect(reply.text).toContain('হৃদয় রায় প্রোফাইলে')
  })

  it('a failed step says what to fix and offers the doctor', () => {
    const result = shell([]) as unknown as { error?: unknown }
    result.error = { code: 'E_TOOL_FAILED', message: 'ভিডিও পাওয়া যায়নি' }
    const reply = composeReply(result as unknown as CommandResult)
    expect(reply.text).toContain('E_TOOL_FAILED')
    expect(reply.text).toContain('ভিডিও পাওয়া যায়নি')
    expect(reply.text).toContain('ডায়াগনস্টিক')
    expect(reply.text).toContain('কাজটা করা যায়নি')      // the E_TOOL_FAILED hint
  })

  it('every core error code carries a human fix hint', () => {
    for (const code of ['E_TIMEOUT', 'E_RUNTIME_DOWN', 'E_TOOL_FAILED', 'E_POLICY_DENY',
      'E_APPROVAL_MISMATCH', 'E_SCHEMA_INVALID', 'E_VERIFY_FAILED', 'E_SCOPE_DENIED',
      'E_STEP_BUDGET']) {
      expect(errorHint(code), code).toBeTruthy()
    }
    expect(errorHint('E_SOMETHING_NEW')).toBeNull()
  })
})
