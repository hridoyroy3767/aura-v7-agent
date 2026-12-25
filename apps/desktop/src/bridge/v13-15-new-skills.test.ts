/**
 * v13.15 — the "add all 14" replies speak human sentences, not "verb → done":
 * calculate shows expression = result, set_reminder says WHEN, list_windows
 * and search_files show the lines, lock_pc confirms, and due reminders from
 * set_reminder ride the top of the NEXT reply (⏰ prefix, delivered once).
 */
import { describe, expect, it } from 'vitest';
import { formatReply } from './backend';
import type { CommandResult } from '../lib/ipc';

function reply(verb: string, data: Record<string, unknown>, extra: Record<string, unknown> = {}): CommandResult {
  return {
    task_id: 't15', state: 'completed',
    results: [{ verb, ok: true, data, ms: 3, verified: true, note: '' }],
    ...extra,
  } as unknown as CommandResult;
}

describe('v13.15 — new-verb replies', () => {
  it('calculate shows the expression and the exact result', () => {
    const text = formatReply(reply('calculate', { expression: '45*12', result: 540 }));
    expect(text).toContain('🧮 45*12 = 540');
    expect(text).not.toContain('calculate → done');
  });

  it('set_reminder says when, and lock_pc confirms the lock', () => {
    expect(formatReply(reply('set_reminder', { text: 'ওষুধ খেতে', due_at: '2026-12-25 14:30' })))
      .toContain('⏰ Reminder set for 2026-12-25 14:30: ওষুধ খেতে');
    expect(formatReply(reply('lock_pc', { locked: true }))).toContain('🔒 PC locked.');
    expect(formatReply(reply('lock_pc', { locked: false }))).toContain('did not confirm');
  });

  it('list_windows and search_files render their lines', () => {
    const wins = formatReply(reply('list_windows', {
      count: 2,
      windows: [{ title: 'YouTube - Chrome' }, { title: 'report.pdf - Word' }],
    }));
    expect(wins).toContain('2 open window(s)');
    expect(wins).toContain('• YouTube - Chrome');
    expect(wins).toContain('• report.pdf - Word');

    const found = formatReply(reply('search_files', {
      count: 1, matches: [{ path: 'C:\\Users\\r\\Documents\\report.pdf' }],
    }));
    expect(found).toContain('C:\\Users\\r\\Documents\\report.pdf');
    expect(formatReply(reply('search_files', { count: 0, matches: [] })))
      .toContain('Nothing matched');
  });

  it('clipboard / browser / media / document replies are sentences', () => {
    expect(formatReply(reply('set_clipboard', { characters: 12 })))
      .toContain('Copied 12 character(s)');
    expect(formatReply(reply('search_browser', { url: 'https://www.google.com/search?q=x' })))
      .toContain('🔎 Searching: https://www.google.com/search?q=x');
    expect(formatReply(reply('browser_key', { action: 'reload', window: 'GitHub - Chrome' })))
      .toContain('🌐 reload sent to GitHub - Chrome.');
    expect(formatReply(reply('play_media', { path: 'C:\\Music\\song.mp3' })))
      .toContain('▶ Playing: C:\\Music\\song.mp3');
    const doc = formatReply(reply('read_document', {
      format: 'PDF', text: 'invoice total 550', truncated: true,
    }));
    expect(doc).toContain('📄 PDF (first part):');
    expect(doc).toContain('invoice total 550');
  });

  it('due reminders prefix the next reply', () => {
    const text = formatReply(reply('get_system_status', { cpu: 1 },
      { due_reminders: ['ওষুধ খেতে'] }));
    expect(text).toContain('⏰ ওষুধ খেতে');
  });
});
