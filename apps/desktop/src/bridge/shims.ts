/**
 * The bridge shims — this is where the verbatim reference UI meets AURA.
 *
 * 1. `fetch('/api/…')`      → the AURA backend router (relative URLs only),
 * 2. `new EventSource(...)` → the bridge event bus (two channels: events, voice),
 * 3. `window.auraDesktop` → Tauri window controls, capture and notifications.
 * Everything else on `window` stays untouched; outside Tauri the window chrome
 * falls back to the WEB PREVIEW badge exactly as the reference App expects.
 */
import { handleApi, calendarBlob, rememberLog } from './backend';
import { subscribe } from './events';

type FetchInput = Parameters<typeof fetch>[0];
type FetchInit = Parameters<typeof fetch>[1];

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body ?? {}), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function toUrl(input: FetchInput): string {
  return typeof input === 'string' ? input : input instanceof URL ? input.href : (input as Request).url;
}

export function installFetchShim(): void {
  const original = globalThis.fetch.bind(globalThis);
  globalThis.fetch = async (input: FetchInput, init?: FetchInit): Promise<Response> => {
    const url = toUrl(input);
    if (url.startsWith('/api') || url.includes('://') === false && url.startsWith('api')) {
      const path = url.replace(/^\/?api/, '') || '/';
      const method = (init?.method ?? (typeof input === 'object' && 'method' in (input as Request) ? (input as Request).method : 'GET')).toUpperCase();
      const rawBody = typeof init?.body === 'string' ? init.body : undefined;
      const headers: Record<string, string> = {};
      if (init?.headers) {
        for (const [k, v] of Object.entries(init.headers as Record<string, string>)) headers[k] = v;
      }
      if (path === '/productivity/calendar' && method === 'GET') {
        return new Response(await calendarBlob().arrayBuffer(), { status: 200 });
      }
      try {
        const result = await handleApi(method, path, rawBody, headers);
        return jsonResponse(result.status, result.body);
      } catch (e) {
        return jsonResponse(500, { detail: (e as Error).message || 'The local service could not be reached.' });
      }
    }
    return original(input, init);
  };
}

type Listener = (event: { data: string }) => void;

export class BridgeEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  readonly CONNECTING = 0;
  readonly OPEN = 1;
  readonly CLOSED = 2;
  readyState = 0;
  url: string;
  onmessage: Listener | null = null;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners = new Map<string, Set<Listener>>();
  private unsubscribe: Array<() => void> = [];

  constructor(url: string) {
    this.url = url;
    const channel = url.includes('/voice') ? 'voice' : 'events';
    this.unsubscribe.push(subscribe(channel, (event) => {
      if (channel === 'voice') {
        this.dispatch('message', event);
      } else {
        // The events channel carries typed frames on 'events:<type>' plus plain
        // log frames on 'events'. Plain frames reach `onmessage` (logs).
        this.dispatch('message', event);
      }
    }));
    if (channel === 'events') {
      for (const type of ['conversation', 'panel', 'generation', 'notification']) {
        this.unsubscribe.push(subscribe(`events:${type}`, (event) => this.dispatch(type, event)));
      }
    }
    queueMicrotask(() => {
      this.readyState = 1;
      this.onopen?.();
    });
  }

  addEventListener(type: string, listener: Listener): void {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(type: string, listener: Listener): void {
    this.listeners.get(type)?.delete(listener);
  }

  close(): void {
    this.readyState = 2;
    this.unsubscribe.forEach((fn) => fn());
    this.unsubscribe = [];
    this.listeners.clear();
    this.onmessage = null;
    this.onopen = null;
    this.onerror = null;
  }

  private dispatch(type: string, event: { data: string }): void {
    if (type === 'message') this.onmessage?.(event);
    for (const listener of this.listeners.get(type) ?? []) listener(event);
  }
}

export function installEventSourceShim(): void {
  (globalThis as unknown as { EventSource: unknown }).EventSource = BridgeEventSource;
}

export function installDesktopBridge(): void {
  const tauri = (globalThis as unknown as { __TAURI__?: { core?: { invoke?: Function } } }).__TAURI__;
  const invoke = tauri?.core?.invoke;
  if (!invoke) return; // browser preview → App shows the WEB PREVIEW badge
  const w = globalThis as unknown as { auraDesktop?: unknown };
  w.auraDesktop = {
    windowAction(action: 'minimize' | 'maximize' | 'close') {
      void (async () => {
        try {
          const mod = await import('@tauri-apps/api/window');
          const win = mod.getCurrentWindow();
          if (action === 'minimize') await win.minimize();
          else if (action === 'maximize') await win.toggleMaximize();
          else await win.close();
        } catch {
          /* the window host refused; nothing else to do */
        }
      })();
    },
    async captureScreen(): Promise<string | null> {
      try {
        const result = await (invoke as Function)('ipc_call', {
          op: 'ToolInvoke', payload: { verb: 'take_screenshot', args: {} },
        }) as { path?: string };
        if (!result?.path) return null;
        const core = await import('@tauri-apps/api/core');
        return core.convertFileSrc(result.path);
      } catch {
        return null;
      }
    },
    notify(notice: { title: string; body: string; quiet?: boolean }) {
      if (notice.quiet) return;
      rememberLog({ id: crypto.randomUUID(), time: new Date().toISOString(), subsystem: 'notifications', level: 'info', message: `${notice.title}: ${notice.body}` });
    },
    onBackendStatus(callback: (data: { state: string; message: string }) => void): () => void {
      void callback;
      return () => undefined;
    },
  };
}

export function installBridge(): void {
  (globalThis as unknown as { __auraBridge?: boolean }).__auraBridge = true;
  installFetchShim();
  installEventSourceShim();
  installDesktopBridge();
}
