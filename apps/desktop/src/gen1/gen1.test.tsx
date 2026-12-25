/**
 * Gen-1 interface smoke tests — the dashboard must show every element the
 * reference build shows (left feed column, node graph, core orb + START AI,
 * visual hub, sub agents, right chat panel with its tabs and composer).
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { App } from './App';
import { SkillsPage } from './pages/pages';
import { installGen1Bridge } from './lib/shim';
import { store } from './lib/store';
import { setTransport } from '../bridge/backend';
import type { Transport } from '../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];
const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'UserCommand') {
      return { v: 7, id: 'u', op, ok: true, result: { task_id: 't', state: 'completed', evidence: { verb: 'answer', ok: true, data: { message: 'ঠিক আছে' }, ms: 1, verified: true } } } as never;
    }
    if (op === 'HealthProbe') {
      return { v: 7, id: 'h', op, ok: true, result: { alive: true, checks: { store: true, policy: true, providers_configured: 0 }, mode: 'test' } } as never;
    }
    return { v: 7, id: 'x', op, ok: true, result: { ok: true, configured: false, data: {} } } as never;
  },
};

beforeAll(() => {
  setTransport(stub);
  installGen1Bridge();
});

beforeEach(() => {
  calls.length = 0;
  store.set({ route: 'home', routeArg: null, messages: [], conversationId: null, sending: false, tab: 'CHATS' });
});

describe('Gen-1 dashboard', () => {
  it('shows the full hub layout: left column, nodes, core, dock, chat panel', async () => {
    render(<App />);
    // title bar
    expect(screen.getByText('Aura AI')).toBeTruthy();
    // left column
    expect(screen.getByText('MEDIA LINK')).toBeTruthy();
    expect(screen.getByText('SYSTEM OFFLINE')).toBeTruthy();
    expect(screen.getByText('SAT-LINK FEED')).toBeTruthy();
    expect(screen.getByText('GLOBAL DATA STREAM')).toBeTruthy();
    expect(screen.getByText('TODAY HEADLINES')).toBeTruthy();
    expect(await screen.findByText(/Headlines need an OpenRouter API key/, {}, { timeout: 3000 })).toBeTruthy();
    // node graph cards
    for (const label of ['Memory', 'Soul', 'Skills', 'Settings']) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    // core: orb + standby + START AI
    expect(screen.getByText(/SYSTEM STANDBY/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Start AI' })).toBeTruthy();
    // dock
    expect(screen.getByText('VISUAL HUB')).toBeTruthy();
    expect(screen.getByText('Visual Intelligence Hub')).toBeTruthy();
    expect(screen.getByText('FLOWCHART')).toBeTruthy();
    expect(screen.getByText('PIE')).toBeTruthy();
    expect(screen.getByText('SYSTEM READY — AWAITING DATA INPUT')).toBeTruthy();
    expect(screen.getByText('SUB AGENTS')).toBeTruthy();
    expect(screen.getByText('STANDBY')).toBeTruthy();
    expect(screen.getByText('No agents deployed')).toBeTruthy();
    // right panel: tabs + composer + foot
    expect(screen.getByText('CHATS')).toBeTruthy();
    expect(screen.getByText('LOGS')).toBeTruthy();
    expect(screen.getByText('NOTES')).toBeTruthy();
    expect(screen.getByText('TASKS')).toBeTruthy();
    expect(screen.getByPlaceholderText('Type instruction...')).toBeTruthy();
    expect(screen.getByText('Auto-connect on send')).toBeTruthy();
    expect(screen.getByText('Main Assistant')).toBeTruthy();
  });

  it('sends a chat instruction through the AURA bridge and shows the reply', async () => {
    render(<App />);
    const input = screen.getByPlaceholderText('Type instruction...');
    fireEvent.change(input, { target: { value: 'hi' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => {
      expect(calls.some((c) => c.op === 'UserCommand' && c.payload.text === 'hi')).toBe(true);
    }, { timeout: 3000 });
    await waitFor(() => {
      expect(screen.getAllByText('ঠিক আছে').length).toBeGreaterThan(0);
    }, { timeout: 3000 });
  });

  it('navigates to the Memory page and back', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Open Memory' }));
    expect(await screen.findByPlaceholderText('Add a memory manually…', {}, { timeout: 3000 })).toBeTruthy();
    const back = screen.getByRole('button', { name: /Back/ });
    fireEvent.click(back);
    expect(screen.getByText('MEDIA LINK')).toBeTruthy();
  });

  it('opens Settings with every Gen-1 section', () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Open Settings' }));
    for (const label of ['Providers', 'Voice', 'Memory', 'PC control', 'Agent limits', 'Startup', 'Interface', 'Storage & privacy', 'Diagnostics', 'About & updates']) {
      expect(within(document.body).getAllByText(label).length).toBeGreaterThan(0);
    }
    // provider option cards exist WITH their headings — the v10.0 field lesson:
    // image-11 was the AURA reference app, and images 3 & 4 re-sent by the
    // user show the h4 headings as the design to match ("aura er moto amr ta
    // configer korbe"). The v9.8 "no headings" pin was wrong and is inverted.
    expect(screen.getAllByText(/Endpoint \(OpenAI-compatible base URL\)/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Live model ID/).length).toBeGreaterThan(0);
    // v11.0 — Tavily's card (Search depth / Include domains) was replaced by
    // the OpenRouter research card (the user's call); Max results is the knob now.
    expect(screen.getAllByText(/Max results/).length).toBeGreaterThan(0);
    expect(screen.getByText('Nemotron — reasoning brain')).toBeTruthy();
    expect(screen.getByText('Groq — fast reasoning')).toBeTruthy();
    expect(screen.getByText('OpenRouter — free & many models')).toBeTruthy();
    expect(screen.getByText('Gemini Live — voice')).toBeTruthy();
    expect(screen.getByText('Internet research — OpenRouter')).toBeTruthy();
    // v11.0 — the user replaced Tavily with OpenRouter for internet research:
    // "Tavily recharch er jaygay openrouter er API boasate cai".
    expect(screen.queryByText('Tavily — internet research')).toBeNull();
  });
});

describe('Skills page (capability registry)', () => {
  it('shows friendly counts: runs instantly + not allowed = 76, plus by voice (v13.15; v13.17: +set_window_state)', async () => {
    render(<SkillsPage />);
    expect(await screen.findByText('78 things AURA can do')).toBeTruthy();
    expect(screen.getByText('77 run instantly · 1 not allowed · 77 by voice')).toBeTruthy();
    // human titles first, technical verb id small beside them
    expect(screen.getByText('Run shell')).toBeTruthy();
    expect(screen.getByText('not allowed')).toBeTruthy();
    const explainRow = screen.getByText('Explain screenshot').closest('.row-item') as HTMLElement;
    expect(within(explainRow).getByText('runs instantly')).toBeTruthy();
  });

  it('filters: By voice hides silent verbs; Runs instantly hides run_shell; search narrows', async () => {
    render(<SkillsPage />);
    await screen.findByText('78 things AURA can do');
    fireEvent.click(screen.getByText('By voice'));
    expect(screen.getByText('Get weather')).toBeTruthy();
    expect(screen.queryByText('Run shell')).toBeNull();
    fireEvent.click(screen.getByText('Runs instantly'));
    expect(screen.getByText('Get weather')).toBeTruthy();
    expect(screen.queryByText('Run shell')).toBeNull();
    fireEvent.click(screen.getByText('Everything'));
    fireEvent.change(screen.getByPlaceholderText('Search what AURA can do…'), { target: { value: 'weather' } });
    expect(await screen.findByText('Get weather')).toBeTruthy();
    expect(screen.queryByText('Run shell')).toBeNull();
  });

  it('groups render with plain subtitles and there is no leftover Other group', async () => {
    render(<SkillsPage />);
    await screen.findByText('78 things AURA can do');
    expect(screen.getByText('Apps & windows')).toBeTruthy();
    expect(screen.getByText('Open apps and bring windows to the front.')).toBeTruthy();
    expect(screen.getByText('Files & folders')).toBeTruthy();
    expect(screen.getByText('Create, read, move and tidy files.')).toBeTruthy();
    expect(screen.queryByText('Other useful jobs.')).toBeNull();
    expect(screen.getByText('Connect Wi-Fi')).toBeTruthy();
    expect(screen.getByText('Open folder')).toBeTruthy();
  });

  it('shows the Needs line only when a verb takes arguments; voice chip is per-row', async () => {
    render(<SkillsPage />);
    await screen.findByText('78 things AURA can do');
    const newsRow = screen.getByText('Get latest news').closest('.row-item') as HTMLElement;
    expect(within(newsRow).getByText(/Needs: topic/)).toBeTruthy();
    const volRow = screen.getByText('Get volume').closest('.row-item') as HTMLElement;
    expect(within(volRow).queryByText(/Needs:/)).toBeNull();
    const weatherRow = screen.getByText('Get weather').closest('.row-item') as HTMLElement;
    expect(within(weatherRow).getByText('by voice')).toBeTruthy();
    const shellRow = screen.getByText('Run shell').closest('.row-item') as HTMLElement;
    expect(within(shellRow).queryByText('by voice')).toBeNull();
    expect(within(shellRow).getByText('not allowed')).toBeTruthy();
  });

  it('search is case-insensitive, matches titles and categories, and empties honestly', async () => {
    render(<SkillsPage />);
    await screen.findByText('78 things AURA can do');
    const box = screen.getByPlaceholderText('Search what AURA can do…');
    fireEvent.change(box, { target: { value: 'WEATHER' } });
    expect(await screen.findByText('Get weather')).toBeTruthy();
    fireEvent.change(box, { target: { value: 'memory' } });
    expect(await screen.findByText('Remember memory')).toBeTruthy();
    expect(screen.queryByText('Get weather')).toBeNull();
    fireEvent.change(box, { target: { value: 'zzzz-nothing' } });
    expect(await screen.findByText('Nothing matches — try different words.')).toBeTruthy();
  });

  it('hides the Needs line for verbs that take no arguments', async () => {
    render(<SkillsPage />);
    await screen.findByText('78 things AURA can do');
    fireEvent.change(screen.getByPlaceholderText('Search what AURA can do…'), { target: { value: 'capture screen' } });
    const row = (await screen.findByText('Capture screen')).closest('.row-item') as HTMLElement;
    expect(within(row).queryByText(/Needs:/)).toBeNull();
  });
});
