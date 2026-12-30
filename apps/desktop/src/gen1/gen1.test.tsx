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
    if (op === 'SkillList') {
      const mk = (o: any) => ({ tools: [], ...o });
      return { v: 7, id: 's', op, ok: true, result: { skills: [
        mk({ id: 'pdf-analyzer', name: 'PDF Processor', description: 'Extract and organize PDF content securely.', type: 'knowledge', source: 'builtin', status: 'enabled', trust_level: 'builtin', version: '1.0.0', usage_count: 24, success_count: 20, failure_count: 1, last_used: 1700000000, recent_history: [{ id: 9000, started_at: 1700000000, completed_at: 1700000003, execution_status: 'failed', tools_used: [], error_summary: 'boom', result_summary: '' }], manifest: { category: 'Documents' } }),
        mk({ id: 'web-research', name: 'Web Research Assistant', description: 'Search and gather latest information.', type: 'knowledge', source: 'builtin', status: 'enabled', trust_level: 'builtin', version: '1.0.0', usage_count: 18, success_count: 15, failure_count: 0, last_used: 1700000100, manifest: { category: 'Research' } }),
        mk({ id: 'file-organizer', name: 'File Organizer', description: 'Organize files automatically.', type: 'learned', source: 'learned', status: 'enabled', trust_level: 'approved', version: '1.0.0', usage_count: 32, success_count: 30, failure_count: 2, last_used: 1700000200, manifest: { category: 'Productivity' } }),
        mk({ id: 'power-plan', name: 'Power Plan Optimizer', description: 'Optimize power settings.', type: 'learned', source: 'learned', status: 'disabled', trust_level: 'approved', version: '1.0.0', usage_count: 8, success_count: 8, failure_count: 0, last_used: 1700000300, recent_history: [{ id: 9001, started_at: 1700000300, completed_at: 1700000305, execution_status: 'completed', tools_used: ['search_web'], error_summary: '', result_summary: 'ok' }], manifest: { category: 'System', initial_status: 'disabled' } }),
      ], stats: {} } } as never;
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
    expect(screen.getByText('Gemini — reasoning brain')).toBeTruthy();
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
  it('shows friendly counts: runs instantly + not allowed = 87, plus by voice (v13.15; v13.17: +set_window_state; v13.26.26: +2; v13.26.31: +2)', async () => {
    render(<SkillsPage />);
    expect(await screen.findByText('87 things AURA can do')).toBeTruthy();
    expect(screen.getByText('86 run instantly · 1 not allowed · 86 by voice')).toBeTruthy();
    // human titles first, technical verb id small beside them
    expect(screen.getByText('Run shell')).toBeTruthy();
    expect(screen.getByText('not allowed')).toBeTruthy();
    const explainRow = screen.getByText('Explain screenshot').closest('.tl-card') as HTMLElement;
    expect(within(explainRow).getByText('runs instantly')).toBeTruthy();
  });

  it('filters: By voice hides silent verbs; Runs instantly hides run_shell; search narrows', async () => {
    render(<SkillsPage />);
    await screen.findByText('87 things AURA can do');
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
    await screen.findByText('87 things AURA can do');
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
    await screen.findByText('87 things AURA can do');
    const newsRow = screen.getByText('Get latest news').closest('.tl-card') as HTMLElement;
    expect(within(newsRow).getByText(/Needs: topic/)).toBeTruthy();
    const volRow = screen.getByText('Get volume').closest('.tl-card') as HTMLElement;
    expect(within(volRow).queryByText(/Needs:/)).toBeNull();
    const weatherRow = screen.getByText('Get weather').closest('.tl-card') as HTMLElement;
    expect(within(weatherRow).getByText('by voice')).toBeTruthy();
    const shellRow = screen.getByText('Run shell').closest('.tl-card') as HTMLElement;
    expect(within(shellRow).queryByText('by voice')).toBeNull();
    expect(within(shellRow).getByText('not allowed')).toBeTruthy();
  });

  it('search is case-insensitive, matches titles and categories, and empties honestly', async () => {
    render(<SkillsPage />);
    await screen.findByText('87 things AURA can do');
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
    await screen.findByText('87 things AURA can do');
    fireEvent.change(screen.getByPlaceholderText('Search what AURA can do…'), { target: { value: 'capture screen' } });
    const row = (await screen.findByText('Capture screen')).closest('.tl-card') as HTMLElement;
    expect(within(row).queryByText(/Needs:/)).toBeNull();
  });
});

describe('Skills Library — premium table (v13.26.11)', () => {
  it('renders reference tabs, real stats and the data table', async () => {
    render(<SkillsPage />);
    expect(await screen.findByText('PDF Processor')).toBeTruthy();
    for (const label of ['All Skills', 'Library', 'Installed', 'My Skills', 'History']) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    expect(screen.getAllByText('Pending').length).toBeGreaterThanOrEqual(2); // tab + stat
    for (const head of ['Skill Name', 'Type', 'Category', 'Version', 'Status', 'Last Used', 'Usage Count', 'Actions']) {
      expect(screen.getByText(head)).toBeTruthy();
    }
    for (const stat of ['Total Skills', 'Active', 'Disabled', 'Learned', 'Recent Usage']) {
      expect(screen.getAllByText(stat).length).toBeGreaterThanOrEqual(1);
    }
    const row = screen.getByText('PDF Processor').closest('tr') as HTMLElement;
    expect(within(row).getByText('Documents')).toBeTruthy();
    expect(within(row).getByText('Knowledge')).toBeTruthy();
    expect(within(row).getByText('Active')).toBeTruthy();
    expect(within(row).getByText('24')).toBeTruthy();
    const switches = screen.getAllByRole('switch');
    expect(switches).toHaveLength(4);
    expect(switches.filter((sw) => sw.getAttribute('aria-checked') === 'true')).toHaveLength(3);
  });

  it('tabs filter by source/status, search narrows, History shows real execution records', async () => {
    render(<SkillsPage />);
    await screen.findByText('PDF Processor');
    fireEvent.click(screen.getByText('My Skills'));
    expect(screen.getByText('File Organizer')).toBeTruthy();
    expect(screen.queryByText('PDF Processor')).toBeNull();
    fireEvent.click(screen.getByText('All Skills'));
    fireEvent.change(screen.getByPlaceholderText('Search skills…'), { target: { value: 'zzzz-nothing' } });
    expect(await screen.findByText(/No skills match this filter/)).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText('Search skills…'), { target: { value: '' } });
    fireEvent.click(screen.getByText('History'));
    // v13.26.38: History renders execution records (newest first) — skill,
    // outcome, duration, tools, error — not a re-sorted skills table.
    expect(await screen.findByText('Execution history')).toBeTruthy();
    expect(screen.getByText('Power Plan Optimizer')).toBeTruthy();
    expect(screen.getByText(/completed/)).toBeTruthy();
    expect(screen.getByText(/5s/)).toBeTruthy();
    expect(screen.getByText(/tools: search_web/)).toBeTruthy();
    expect(screen.getByText(/boom/)).toBeTruthy();
    expect(screen.queryByRole('row')).toBeNull();
  });

  it('Pending API failure shows an error with Retry, not a fake empty state', async () => {
    let failing = true;
    setTransport({
      kind: 'tauri',
      async call(op: string, payload: Record<string, unknown>) {
        if (op === 'SkillDrafts' && failing) throw new Error('backend down');
        return stub.call(op as never, payload);
      },
    } as Transport);
    try {
      render(<SkillsPage />);
      expect(await screen.findByText(/Pending skill drafts could not be loaded/)).toBeTruthy();
      expect(screen.queryByText(/No pending skill drafts/)).toBeNull();
      failing = false;
      fireEvent.click(screen.getByText('Retry'));
      await waitFor(() => expect(screen.queryByText(/could not be loaded/)).toBeNull());
      fireEvent.click(screen.getAllByText('Pending')[0]!); // the tab
      expect(await screen.findByText(/No pending skill drafts/)).toBeTruthy();
    } finally {
      setTransport(stub);
    }
  });

  it('Pending tab is draft-driven with an honest empty state (no table filter)', async () => {
    render(<SkillsPage />);
    await screen.findByText('PDF Processor');
    fireEvent.click(screen.getAllByText('Pending')[0]!); // the tab (stat also says Pending)
    expect(await screen.findByText(/No pending skill drafts/)).toBeTruthy();
    expect(screen.queryByText(/No skills match this filter/)).toBeNull();
    expect(screen.queryByRole('row')).toBeNull();
  });
});

describe('Skills Library notice (v13.26.12)', () => {
  it('explains where the OFF library skills are and browses to them', async () => {
    render(<SkillsPage />);
    expect(await screen.findByText(/library skills are installed but OFF/)).toBeTruthy();
    fireEvent.click(screen.getByText('Browse library skills'));
    expect(screen.getByText('PDF Processor')).toBeTruthy(); // library tab = builtin/imported sources
    expect(screen.queryByText('File Organizer')).toBeNull(); // learned-source rows leave the view
  });
});
