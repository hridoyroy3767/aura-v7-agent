import { afterEach, beforeAll, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import CommandCenter from './CommandCenter'
import type { Transport } from '../../lib/ipc'

function stub() {
  const calls: { op: string; payload: Record<string, unknown> }[] = []
  const transport: Transport = {
    kind: 'runtime',
    async call(op, payload) {
      calls.push({ op, payload })
      if (op === 'MemoryManage') return { v: 7, id: 'test', op, ok: true,
        result: { items: [{ id: 'm1', kind: 'preference', text: 'আমাকে বাংলায় উত্তর দাও',
          created_at: 1, provenance: 'user_explicit', consent_at: 1 }] } } as never
      return { v: 7, id: 'test', op, ok: true,
        result: { task_id: 't1', session_id: 's1', state: 'completed' } } as never
    },
  }
  return { transport, calls }
}

beforeAll(() => { HTMLElement.prototype.scrollIntoView = () => {} })
afterEach(() => localStorage.clear())

describe('command persona preference', () => {
  it('offers a fixed style choice, saves it locally, and sends only its id', async () => {
    const { transport, calls } = stub()
    render(<CommandCenter transport={transport} offline={false} runtime />)
    const picker = screen.getByLabelText('উত্তরের ধরন')
    fireEvent.change(picker, { target: { value: 'concise' } })
    fireEvent.change(screen.getByLabelText('কী করতে হবে লিখো'), { target: { value: 'নোটস পড়ো' } })
    fireEvent.click(screen.getByRole('button', { name: 'প্ল্যান করো' }))
    await waitFor(() => expect(calls.some((c) => c.op === 'UserCommand')).toBe(true))
    const cmd = calls.find((c) => c.op === 'UserCommand')
    expect(cmd?.payload.persona_id).toBe('concise')
    expect(cmd?.payload.use_memory_context).toBe(false)
    expect(cmd?.payload.memory_ids).toBeUndefined()
    expect(localStorage.getItem('aura.persona.v1')).toBe('concise')
  })

  it('loads and sends only individually selected memories with per-request consent', async () => {
    const { transport, calls } = stub()
    render(<CommandCenter transport={transport} offline={false} runtime />)
    fireEvent.click(screen.getByLabelText('এই অনুরোধে নির্বাচিত স্মৃতি ব্যবহার করতে সম্মতি দিচ্ছি'))
    await screen.findByText('আমাকে বাংলায় উত্তর দাও')
    fireEvent.click(screen.getByLabelText('স্মৃতি ব্যবহার: আমাকে বাংলায় উত্তর দাও'))
    fireEvent.change(screen.getByLabelText('কী করতে হবে লিখো'), { target: { value: 'নোটস পড়ো' } })
    fireEvent.click(screen.getByRole('button', { name: 'প্ল্যান করো' }))
    await waitFor(() => expect(calls.some((c) => c.op === 'UserCommand')).toBe(true))
    const command = calls.find((c) => c.op === 'UserCommand')
    expect(command?.payload.use_memory_context).toBe(true)
    expect(command?.payload.memory_ids).toEqual(['m1'])
    expect(calls.some((c) => c.op === 'MemoryManage' && c.payload.action === 'list')).toBe(true)
    expect((screen.getByLabelText('এই অনুরোধে নির্বাচিত স্মৃতি ব্যবহার করতে সম্মতি দিচ্ছি') as HTMLInputElement).checked).toBe(false)
  })
})

describe('screen context consent (G2)', () => {
  function screenStub() {
    const calls: { op: string; payload: Record<string, unknown> }[] = []
    const transport: Transport = {
      kind: 'runtime',
      async call(op, payload) {
        calls.push({ op, payload })
        if (op === 'UserCommand') {
          return { v: 7, id: 't', op, ok: true, result: {
            task_id: 't1', session_id: 's1', state: 'completed',
            plan: { provider: 'fixture', steps: [], blocked: [], needs_approval: 0, denied: 0 },
            screen: { window: 'Notepad', kind: 'ocr', chars: 42, untrusted: true, suspicious: false },
          } } as never
        }
        return { v: 7, id: 't', op, ok: true, result: {} } as never
      },
    }
    return { transport, calls }
  }

  it('sends the consent fields only when ticked and shows what the runtime saw', async () => {
    const { transport, calls } = screenStub()
    render(<CommandCenter transport={transport} offline={false} runtime />)
    fireEvent.change(screen.getByLabelText('কী করতে হবে লিখো'), { target: { value: 'স্ক্রিনে কী আছে বলো' } })
    fireEvent.click(screen.getByLabelText(/^স্ক্রিন কনটেক্সট ব্যবহার করো/))
    fireEvent.change(screen.getByLabelText('window'), { target: { value: 'Notepad' } })
    fireEvent.click(screen.getByRole('button', { name: 'প্ল্যান করো' }))

    await screen.findByText(/স্ক্রিন কনটেক্সট/)
    const cmd = calls.find((c) => c.op === 'UserCommand')
    expect(cmd?.payload.use_screen_context).toBe(true)
    expect(cmd?.payload.screen_window).toBe('Notepad')
    expect(screen.getByText(/42 অক্ষর · untrusted/)).toBeTruthy()
  })

  it('refuses to plan when consent is ticked but no window is named', async () => {
    const { transport, calls } = screenStub()
    render(<CommandCenter transport={transport} offline={false} runtime />)
    fireEvent.change(screen.getByLabelText('কী করতে হবে লিখো'), { target: { value: 'স্ক্রিনে কী আছে' } })
    fireEvent.click(screen.getByLabelText(/^স্ক্রিন কনটেক্সট ব্যবহার করো/))
    fireEvent.click(screen.getByRole('button', { name: 'প্ল্যান করো' }))

    await screen.findByText('স্ক্রিন কনটেক্সটের জন্য window-এর নাম লিখুন')
    expect(calls.some((c) => c.op === 'UserCommand')).toBe(false)
  })
})
