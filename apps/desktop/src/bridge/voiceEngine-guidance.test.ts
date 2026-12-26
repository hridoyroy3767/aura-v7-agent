/**
 * v13.25.2 — per-turn emotion instruction plumbing (pure parts).
 * The session instruction carries ONE marker-wrapped guidance block;
 * contextUpdate replaces the whole instruction, so updates must rebuild
 * base+block idempotently — never accumulate stale hints across turns.
 * Model gating follows the verified docs: contextUpdate exists on Gemini
 * 3.8 Live / 4 Live / Live 1 (BidiGenerateContent), not on 2.5/3.1.
 */
import { describe, expect, it } from 'vitest';
import { modelSupportsContextUpdate, stripGuidanceBlock, withGuidanceBlock } from './VoiceEngine';

const BASE = 'You are AURA... tools...\n\nName: AURA\nSoul line';

describe('guidance block strip/replace', () => {
  it('text without markers is returned trimmed, unchanged', () => {
    expect(stripGuidanceBlock(`${BASE}\n\n`)).toBe(BASE); // trailing-only trim by design
  });

  it('strips a trailing block exactly', () => {
    const withBlock = `${BASE}\n\n<emotion-guidance>\nold hint\n</emotion-guidance>`;
    expect(stripGuidanceBlock(withBlock)).toBe(BASE);
  });

  it('strips a mid-text block and rejoins cleanly', () => {
    const mid = `${BASE}\n\n<emotion-guidance>\nx\n</emotion-guidance>\n\nTAIL`;
    expect(stripGuidanceBlock(mid)).toBe(`${BASE}\n\nTAIL`);
  });

  it('unterminated block (Rust 2000-char cap ate the close marker) truncates at the open', () => {
    expect(stripGuidanceBlock(`${BASE}\n\n<emotion-guidance>\ncut off`)).toBe(BASE);
  });

  it('withGuidanceBlock appends once and REPLACES on the next turn (no accumulation)', () => {
    const v1 = withGuidanceBlock(BASE, 'first guidance');
    expect(v1).toContain('<emotion-guidance>\nfirst guidance\n</emotion-guidance>');
    const v2 = withGuidanceBlock(v1, 'second guidance');
    expect(v2).toContain('second guidance');
    expect(v2).not.toContain('first guidance');
    expect(v2.match(/<emotion-guidance>/g)).toHaveLength(1);
    expect(stripGuidanceBlock(v2)).toBe(BASE);
  });

  it('empty guidance removes the block entirely (neutral turn clears steering)', () => {
    const v1 = withGuidanceBlock(BASE, 'some guidance');
    expect(withGuidanceBlock(v1, '')).toBe(BASE);
    expect(withGuidanceBlock(BASE, '   ')).toBe(BASE);
  });
});

describe('modelSupportsContextUpdate (docs-verified gating)', () => {
  it('supports 3.8 / 4-live / live-1 (incl. models/ prefix)', () => {
    expect(modelSupportsContextUpdate('gemini-3.8-live')).toBe(true);
    expect(modelSupportsContextUpdate('models/gemini-3.8-live')).toBe(true);
    expect(modelSupportsContextUpdate('gemini-4-live')).toBe(true);
    expect(modelSupportsContextUpdate('gemini-live-1')).toBe(true);
    expect(modelSupportsContextUpdate(undefined)).toBe(true); // the default model is 3.8-live
  });

  it('v13.25.3 registry: unknown models default to NO; known families match by prefix', () => {
    expect(modelSupportsContextUpdate('gemini-9-live')).toBe(false);        // unknown → startup hint only
    expect(modelSupportsContextUpdate('gemini-3.8-live-preview')).toBe(true); // dated variant of a known family
    expect(modelSupportsContextUpdate('GEMINI-3.8-LIVE')).toBe(true);          // case-insensitive
    expect(modelSupportsContextUpdate('models/gemini-4-live')).toBe(true);     // models/ prefix stripped
    expect(modelSupportsContextUpdate('gemini-2.5-flash-live')).toBe(false);
  });

  it('does not support 2.5 / 3.1 (startup hint only there)', () => {
    expect(modelSupportsContextUpdate('gemini-3.1-flash-live-preview')).toBe(false);
    expect(modelSupportsContextUpdate('gemini-2.5-flash-live-preview-12-2025')).toBe(false);
  });
});
