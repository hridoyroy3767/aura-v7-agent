/**
 * MCP Manager page smoke tests — the page must render the REAL manager
 * payload (servers, discovered tools, verdicts, history) and drive the
 * runtime ops (add / connect / disconnect / configure / remove) through
 * the same shim → backend → op path the shipped app uses.
 */
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App } from '../App';
import { McpPage } from '../pages/pages';
import { installGen1Bridge } from './shim';
import { store } from './store';
import { setTransport } from '../../bridge/backend';
import type { Transport } from '../../lib/ipc';

const calls: Array<{ op: string; payload: Record<string, unknown> }> = [];

const SERVERS = {
  servers: [
    {
      id: 's1', name: 'Fake Search', category: 'web_search', transport: 'http',
      url: 'https://m.example.test', command: '', args: [], cwd: '', headers: {}, env: {},
      enabled: true, read_only: false, auto_connect: false,
      state: 'connected', last_error: '', resources: 1, prompts: 0,
      resource_list: [{ uri: 'fake://feed', name: 'Feed', description: 'The demo feed', mimeType: 'text/plain' }],
      server_info: { name: 'fake-search', version: '9' },
      tools: [
        { name: 'search_web', verb: 'mcp__fake_search__search_web', description: 'Search the live web', read_only: true, destructive: false, risk_class: 'R0', verdict: 'ALLOW', input_schema: {} },
        { name: 'send_message', verb: 'mcp__fake_search__send_message', description: 'Post a public message', read_only: false, destructive: true, risk_class: 'R2', verdict: 'CONFIRM', input_schema: {} },
      ],
    },
    {
      id: 's2', name: 'Mailbox', category: 'email', transport: 'stdio',
      url: '', command: 'node', args: ['mail-server.js'], cwd: '', headers: {}, env: {},
      enabled: true, read_only: true, auto_connect: false,
      state: 'disconnected', last_error: '', resources: 0, prompts: 0,
      server_info: {}, tools: [],
    },
  ],
  recent_activity: [{ ts: 1, server: 'Fake Search', tool: 'search_web', ok: true, ms: 42 }],
  categories: ['web_search', 'email', 'files', 'database'],
};

const stub: Transport = {
  kind: 'tauri',
  async call(op: string, payload: Record<string, unknown>) {
    calls.push({ op, payload });
    if (op === 'McpServers') return { v: 7, id: 'm', op, ok: true, result: SERVERS } as never;
    if (op === 'McpAddServer') return { v: 7, id: 'm', op, ok: true, result: { id: 's3', state: 'disconnected' } } as never;
    if (op === 'McpServerAction') return { v: 7, id: 'm', op, ok: true, result: { ok: true } } as never;
    if (op === 'McpConfigure') return { v: 7, id: 'm', op, ok: true, result: { ok: true } } as never;
    if (op === 'McpRemoveServer') return { v: 7, id: 'm', op, ok: true, result: { ok: true } } as never;
    if (op === 'McpReadResource') return { v: 7, id: 'm', op, ok: true, result: { server: 'Fake Search', server_id: 's1', mode: 'read', uri: 'fake://feed', contents: [{ uri: 'fake://feed', mimeType: 'text/plain', text: 'feed-body-123' }], truncated: false } } as never;
    return { v: 7, id: 'x', op, ok: true, result: { ok: true } } as never;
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

describe('MCP Manager page', () => {
  it('renders categories, counts, servers and discovered tools', async () => {
    render(<McpPage />);
    expect(await screen.findByText('Fake Search')).toBeTruthy();
    expect(screen.getByText('1/2 servers connected')).toBeTruthy();
    expect(screen.getByText('2 tools available')).toBeTruthy();
    for (const label of ['Web & Search', 'Email', 'Files & computer', 'Database']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(screen.getByText('mcp__fake_search__search_web')).toBeTruthy();
    expect(screen.getByText('runs instantly')).toBeTruthy();
    expect(screen.getByText('asks first')).toBeTruthy();
    expect(screen.getByText(/server: fake-search v9/)).toBeTruthy();
    expect(calls.some((c) => c.op === 'McpServers')).toBe(true);
  });

  it('disconnect drives the McpServerAction op', async () => {
    render(<McpPage />);
    await screen.findByText('Fake Search');
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => {
      const hit = calls.find((c) => c.op === 'McpServerAction');
      expect(hit?.payload).toEqual({ server_id: 's1', action: 'disconnect' });
    });
  });

  it('add-server form posts a validated config with connect', async () => {
    render(<McpPage />);
    await screen.findByText('Fake Search');
    fireEvent.change(screen.getByPlaceholderText(/Server name/), { target: { value: 'My Search' } });
    fireEvent.change(screen.getByPlaceholderText(/Server URL/), { target: { value: 'https://m2.example.test' } });
    fireEvent.click(screen.getByRole('button', { name: /Add server/ }));
    await waitFor(() => {
      const hit = calls.find((c) => c.op === 'McpAddServer');
      expect(hit).toBeTruthy();
      expect(hit!.payload.connect).toBe(true);
      const cfg = hit!.payload.config as Record<string, unknown>;
      expect(cfg.name).toBe('My Search');
      expect(cfg.category).toBe('web_search');
      expect(cfg.transport).toBe('http');
      expect(cfg.url).toBe('https://m2.example.test');
    });
  });

  it('catalog prefills the add form (Filesystem first)', async () => {
    render(<McpPage />);
    await screen.findByText('Fake Search');
    expect(screen.getByText('Catalog — popular servers')).toBeTruthy();
    // v13.26.32: the paid-key Brave entry became the keyless DuckDuckGo one
    expect(screen.getByText(/DuckDuckGo Search/)).toBeTruthy();
    expect(screen.queryByText(/Brave Search/)).toBeNull();
    const useButtons = screen.getAllByRole('button', { name: /Use this/ });
    expect(useButtons.length).toBe(4);
    fireEvent.click(useButtons[0]!);
    const nameInput = screen.getByPlaceholderText(/Server name/) as HTMLInputElement;
    expect(nameInput.value).toBe('Filesystem');
    const argsInput = screen.getByPlaceholderText(/Arguments, space-separated/) as HTMLInputElement;
    expect(argsInput.value).toContain('@modelcontextprotocol/server-filesystem');
  });

  it('resource Read button drives McpReadResource and shows the body', async () => {
    render(<McpPage />);
    await screen.findByText('Fake Search');
    fireEvent.click(screen.getByRole('button', { name: 'Read' }));
    await waitFor(() => {
      const hit = calls.find((c) => c.op === 'McpReadResource');
      expect(hit?.payload).toEqual({ server_id: 's1', uri: 'fake://feed' });
    });
    expect(await screen.findByDisplayValue(/feed-body-123/)).toBeTruthy();
  });

  it('dashboard shows the MCP node', async () => {
    render(<App />);
    expect(screen.getByRole('button', { name: 'Open MCP' })).toBeTruthy();
  });
});
