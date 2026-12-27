/**
 * v13.8 code-autopsy pins (desktop half):
 *  - a played song's reply names the song, confirms it and shows the numbered
 *    list (the old reply was a bare "play_youtube → done"),
 *  - mapErr rewrites ONLY exact codes/phrases — an honest runtime error
 *    containing "token"/"api key"/"provider"/"runtime" passes through unchanged
 *    (the old matchers turned "OpenRouter API key is not set" into "No GEMINI
 *    API key is set — add it in Settings → Voice").
 */
import { describe, expect, it } from 'vitest';
import { formatReply } from './backend';
import { mapErr } from '../gen1/lib/shim';
import type { CommandResult } from '../lib/ipc';

function songReply(data: Record<string, unknown>): CommandResult {
  return {
    task_id: 't1', state: 'completed',
    results: [{ verb: 'play_youtube', ok: true, data, ms: 3, verified: true, note: '' }],
  } as unknown as CommandResult;
}

describe('v13.8 — the song reply confirms and shows the list', () => {
  it('names the song, confirms playback and lists the candidates', () => {
    const text = formatReply(songReply({
      url: 'https://www.youtube.com/watch?v=abc', title: 'Rupasagar',
      query: 'রূপসাগর', found_video: true, played_index: 1,
      playing_confirmed: true, playing_tab_title: 'Rupasagar - YouTube',
      results: [
        { index: 1, title: 'Rupasagar', url: 'https://y/1' },
        { index: 2, title: 'Rupasagar live', url: 'https://y/2' },
      ],
    }));
    expect(text).toContain('▶ Playing: Rupasagar');
    expect(text).toContain("Confirmed in AURA's browser: Rupasagar - YouTube");
    expect(text).toContain('1. Rupasagar');
    expect(text).toContain('2. Rupasagar live');
    expect(text).toContain('first song');
    expect(text).not.toContain('play_youtube → done');
  });

  it('reports honestly when playback is unconfirmed or the search failed', () => {
    const text = formatReply(songReply({
      url: 'https://www.youtube.com/embed?listType=search&list=x', title: '',
      query: 'x', found_video: false,
      playing_confirmed: false,
      playback_note: 'the player was started; playback could not be confirmed yet',
      error_note: 'The song could not be searched: DNS lookup failed',
      results: [],
    }));
    expect(text).toContain('▶ Playing: https://www.youtube.com/embed');
    expect(text).toContain('playback could not be confirmed');
    expect(text).toContain('could not be searched: DNS lookup failed');
  });

  it('non-song evidence still renders as before', () => {
    const text = formatReply({
      task_id: 't2', state: 'completed',
      results: [{ verb: 'get_volume', ok: true, data: { level: 40, muted: false }, ms: 1, verified: true, note: '' }],
    } as unknown as CommandResult);
    expect(text).toContain('get_volume → done');
  });
});

describe('v13.8 — mapErr never rewrites honest messages', () => {
  it('an OpenRouter key error reaches the user unchanged', () => {
    const raw = 'OpenRouter API key is not set (Settings → Providers → OpenRouter)';
    expect(mapErr(raw).message).toBe(raw);
  });

  it('a session-token error is not turned into a Gemini voice problem', () => {
    const raw = 'E_IPC_AUTH: session token rejected';
    expect(mapErr(raw).message).toBe(raw);
  });

  it('a detailed no-provider message survives intact', () => {
    const raw = 'no provider could describe the image — groq-compat: cannot see images (HTTP 400). Screen reading needs ONE vision-capable model: in Settings → Providers pick a Gemini model.';
    expect(mapErr(raw).message).toBe(raw);
  });

  it('recognised exact codes still get the friendly message', () => {
    expect(mapErr('E_RUNTIME_DOWN: pipe closed').message).toContain('AURA engine is starting or stopping');
    expect(mapErr('E_LIVE_TOKEN_REQUEST: mint failed').message).toContain('could not mint a token');
    // v13.22.1: Google's verdict reaches the user instead of a bare code.
    expect(mapErr('E_LIVE_TOKEN_REQUEST: HTTP 401 API key not valid').message).toContain('Google rejected');
    expect(mapErr('E_LIVE_TOKEN_REQUEST: HTTP 403 PERMISSION_DENIED').message).toContain('Google rejected');
    expect(mapErr('E_LIVE_TOKEN_REQUEST: network timeout').message).toContain('Could not reach Google');
    expect(mapErr('E_BRIDGE: pipe closed').message).toContain('could not reach the AURA engine');
    expect(mapErr('allow cloud voice first').message).toContain('Enable voice');
  });
});

describe('v13.9 — the approval reply names the action being asked for', () => {
  it('no approval language reaches the chat (the card is gone — v13.16.1)', () => {
    const text = formatReply({
      state: 'AWAITING_APPROVAL',
      approvals: [{ approval_id: 'a1', verb: 'screen_type', args: { text: 'hello' }, risk_class: 'write' }],
    } as never);
    // Even a legacy-shaped AWAITING_APPROVAL result renders clean: the agent
    // must never tell the user to press Allow on anything, ever.
    expect(text).not.toContain('needs your approval');
    expect(text).not.toContain('Allow or Deny');
  });
  it('a plain content answer still renders the essay, no approval line', () => {
    const text = formatReply({ state: 'completed', plan: { question: 'OpenAI is an AI company.', steps: [] } } as never);
    expect(text).toContain('OpenAI is an AI company.');
    expect(text).not.toContain('approval');
  });
});
