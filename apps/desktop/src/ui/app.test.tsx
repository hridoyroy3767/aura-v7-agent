import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { setTransport } from '../bridge/backend';
import { installBridge } from '../bridge/shims';
import type { Transport } from '../lib/ipc';
import App from './App';

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: {
        alive: true, checks: { store: true, policy: true, providers_configured: 1 }, mode: 'test',
      } } as never;
    }
    if (op === 'ToolInvoke') {
      return { v: 7, id: 't', op, ok: true, result: {
        verb: payload.verb, ok: true, data: { cpu_percent: 12, memory_percent: 34, memory_used_gb: 4,
          memory_total_gb: 16, disk_percent: 50 }, ms: 1, verified: true,
      } } as never;
    }
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: {
        task_id: 'task-1', state: 'completed',
        evidence: { verb: 'answer', ok: true, data: { message: 'এটি একটি টেস্ট উত্তর' }, ms: 1, verified: true },
      } } as never;
    }
    if (op === 'MemoryManage') {
      return { v: 7, id: 'm', op, ok: true, result: { items: [], memory_id: 'mem-1' } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: {} } as never;
  },
};

function mount() {
  installBridge();
  setTransport(stub);
  return render(<App />);
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  setTransport(null as unknown as Transport);
});

describe('AURA — the STONIC-clone shell', () => {
  it('renders the brand, workspace label and the composer in place', async () => {
    mount();
    expect(screen.getAllByText('AURA').length).toBeGreaterThan(0);
    expect(screen.getByText('PERSONAL INTELLIGENCE')).toBeTruthy();
    const composer = await screen.findByLabelText('Message AURA', {}, { timeout: 3000 });
    expect(composer).toBeTruthy();
  });

  it('shows the chat welcome with suggestions before any message', async () => {
    mount();
    expect(await screen.findByText(/A space to think/, {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getByText('How is my system doing?')).toBeTruthy();
  });

  it('sends a message and shows the conversation in the chat panel', async () => {
    mount();
    await screen.findByPlaceholderText('Type an instruction…', {}, { timeout: 3000 });
    const composer = await screen.findByLabelText('Message AURA', {}, { timeout: 3000 });
    fireEvent.change(composer, { target: { value: 'হ্যালো' } });
    fireEvent.keyDown(composer, { key: 'Enter' });
    expect(await screen.findByText('হ্যালো', {}, { timeout: 3000 })).toBeTruthy();
    expect(await screen.findByText('এটি একটি টেস্ট উত্তর', {}, { timeout: 3000 })).toBeTruthy();
  });

  it('opens the command palette with Ctrl+K', async () => {
    mount();
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    const dialog = await screen.findByRole('dialog', { name: 'Command center' }, { timeout: 3000 });
    expect(within(dialog).getByLabelText('Search commands')).toBeTruthy();
  });

  it('opens Configuration with all eleven of STONIC’s categories', async () => {
    mount();
    fireEvent.click(screen.getByText('Commands'));
    fireEvent.click(await screen.findByText('Open configuration', {}, { timeout: 3000 }));
    const dialog = await screen.findByRole('dialog', { name: 'Configuration' }, { timeout: 3000 });
    for (const name of ['AI & Providers', 'Agent', 'Appearance', 'Personalization', 'Privacy',
      'Memory', 'Tasks & Automation', 'Computer Control', 'Events & Proactive', 'Gaming', 'Voice']) {
      expect(within(dialog).getAllByText(name).length).toBeGreaterThan(0);
    }
  });

  it('shows the settings fields with STONIC’s option titles', async () => {
    mount();
    fireEvent.click(screen.getByText('Commands'));
    fireEvent.click(await screen.findByText('Open configuration', {}, { timeout: 3000 }));
    const dialog = await screen.findByRole('dialog', { name: 'Configuration' }, { timeout: 3000 });
    fireEvent.click(within(dialog).getByText('Personalization'));
    expect(await within(dialog).findByLabelText('Your name', {}, { timeout: 3000 })).toBeTruthy();
    expect(within(dialog).getByLabelText('Response style')).toBeTruthy();
  });

  it('switches the right panel to notes and offers the empty state', async () => {
    mount();
    fireEvent.click(screen.getAllByRole('button', { name: /notes/i })[0] as HTMLElement);
    expect(await screen.findByText('Room for a thought', {}, { timeout: 3000 })).toBeTruthy();
  });

  it('starts first-run onboarding once, then stores the flag', async () => {
    (window as unknown as { stonicDesktop?: unknown }).stonicDesktop = {
      windowAction: () => {}, captureScreen: async () => null,
      notify: () => {}, onBackendStatus: () => () => {},
    };
    mount();
    const dialog = await screen.findByRole('dialog', { name: /Welcome to AURA/i }, { timeout: 3000 });
    fireEvent.click(within(dialog).getByText('Start workspace'));
    expect(window.localStorage.getItem('stonic.onboarded')).toBe('1');
  });
});
