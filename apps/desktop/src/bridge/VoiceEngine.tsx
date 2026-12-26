/**
 * VoiceEngine — the real voice stack behind the voice UI.
 *
 * The reference shell drove voice through /voice/start|stop|mute|ptt. In their
 * Electron build the Web Speech API served that; inside our WebView2 it never
 * fires (no Google speech key). So this hidden component bridges those same
 * commands onto AURA's own Gemini Live engine (features/voice/use-live-voice):
 * a one-use keyring token from Rust (create_gemini_live_token — the key never
 * leaves the backend), a direct Live socket, and gapless playback. Every live
 * fact flows back into the bridge voice stream, which the shell's VoiceControl
 * and Orb already render.
 */
import { useEffect, useRef } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { useLiveVoice, type LiveEvent } from '../features/voice/use-live-voice';
import { emit, emitVoiceLevel, subscribe } from './events';
import { emotionPromptForVoice, reportVoiceState, soulPromptForVoice } from './backend';
import { readLiveVoiceSettings } from './voiceSettings';
import { registerVoiceApproval } from './voice-approvals';
import { feedVoiceTranscript, finalizeVoiceTranscripts, resetVoiceTranscripts } from './transcripts';

interface NativeVoiceToken {
  token: string;
  model: string;
  setup: Record<string, unknown>;
  websocketUrl: string;
}

/** v13.1 — what one Live event means for the UI. Pure and exported so the
 *  captions are unit-testable. The live transcript captions ("Heard: …" /
 *  "Speaking: …") follow the Web Speech API's interim-results idea (one of the
 *  sources the user asked AURA to study): while you speak — in Bangla or
 *  English — you SEE your own words being understood in real time. */
export function describeVoiceEvent(event: LiveEvent): {
  patch: Partial<Parameters<typeof reportVoiceState>[0]>;
  level?: [number, number];
} | null {
  const serverContent = event.serverContent;
  const caption = (prefix: string, text: string) => `${prefix}: “${text.trim().slice(0, 140)}”`;
  if (event.type === 'app.connected') {
    return { patch: { running: true, muted: false, detail: 'Listening.', state: 'listening' }, level: [0.15, 0] };
  } else if (event.type === 'app.stopping') {
    return { patch: { detail: 'Stopping…', state: 'connecting' } };
  } else if (event.type === 'app.closed') {
    return { patch: { running: false, muted: false, detail: 'Voice is off.', state: 'off' }, level: [0, 0] };
  } else if (event.type === 'app.error') {
    const message = event.error?.message ?? 'Voice request failed.';
    return { patch: { running: false, detail: `Voice: ${message}`, state: 'error' } };
  } else if (event.type === 'app.playback.blocked') {
    return { patch: { detail: 'Tap the microphone, then tap once to allow audio.', state: 'error' } };
  } else if (event.type === 'app.playback.finish') {
    return { patch: { detail: 'Listening.', state: 'listening' }, level: [0.15, 0] };
  } else if (serverContent?.outputTranscription?.text || serverContent?.modelTurn?.parts) {
    const spoken = serverContent?.outputTranscription?.text;
    return {
      patch: { detail: spoken ? caption('Speaking', spoken) : 'Speaking.', state: 'speaking' },
      level: [0, 0.5],
    };
  } else if (serverContent?.inputTranscription?.text) {
    return {
      patch: { detail: caption('Heard', serverContent.inputTranscription.text), state: 'listening' },
      level: [0.4, 0],
    };
  } else if (event.type === 'toolCall') {
    return { patch: { detail: 'Working on it…', state: 'thinking' } };
  }
  return null;
}

/** v13.11 — a spoken R2 (screen verb) comes back `pending_approval` from the
 *  runtime: show the SAME Allow/Deny banner as typed chat, wait for the human,
 *  and hand the REAL result back to the voice model so it narrates what
 *  actually happened. Non-pending replies pass straight through. Exported for
 *  unit tests. */
export async function awaitVoiceApproval(result: unknown): Promise<unknown> {
  const r = result as {
    pending_approval?: boolean;
    approvals?: Array<{ approval_id: string; verb: string; args: Record<string, unknown>; risk_class?: string }>;
  } | null;
  if (!r || r.pending_approval !== true || !Array.isArray(r.approvals) || !r.approvals[0]) {
    return result;
  }
  const ap = r.approvals[0];
  const argsText = JSON.stringify(ap.args ?? {});
  const question = `AURA wants to run ${ap.verb} with ${argsText} (risk ${ap.risk_class ?? 'R2'}). Allow or deny?`;
  // register BEFORE emitting: an impossibly fast click must never resolve
  // into the void and leave the model hanging for the full timeout.
  const waiting = registerVoiceApproval(ap.approval_id);
  emit('events', { type: 'task.confirmation', payload: { task_id: ap.approval_id, question } });
  const final = await waiting;
  const err = (final as { error?: { code?: string } })?.error;
  if (err?.code === 'E_TIMEOUT') {
    // Nobody answered: cancel the parked action so a late click can never
    // fire it after the model already said nothing happened.
    try {
      await invoke('ipc_call', { op: 'ConfirmResult', payload: { approval_id: ap.approval_id, decision: 'deny' } });
    } catch {
      /* the runtime may have expired it already — the honest timeout stands */
    }
  }
  return final;
}

export function VoiceEngine() {
  const voice = useLiveVoice({
    invokeTool: async (verb, args) => {
      const result = await invoke('ipc_call', { op: 'ToolInvoke', payload: { verb, args } });
      return await awaitVoiceApproval(result);
    },
    onEvent(event: LiveEvent) {
      // v13.12 — dual-side live transcription: every Live event first feeds the
      // Transcript Manager (partials → chat draft / streaming bubble; the turn
      // boundary finalizes both sides exactly once). A fresh session resets it.
      if (event.type === 'app.device.fallback') {
        reportVoiceState({ detail: 'The selected microphone was not found — using the system default mic this session.' });
      }
      if (event.type === 'app.connected') resetVoiceTranscripts();
      feedVoiceTranscript(event);
      if (event.type === 'app.closed') finalizeVoiceTranscripts(true);
      const described = describeVoiceEvent(event);
      if (!described) return;
      reportVoiceState(described.patch);
      if (described.level) emitVoiceLevel(described.level[0], described.level[1]);
    },
  });

  // start/stop/setMuted are stable callbacks and audioRef is stable, so one
  // subscription serves every render without re-binding.
  const { start, stop, setMuted, interrupt, audioRef } = voice;
  const busyRef = useRef(false);

  useEffect(() => {
    return subscribe('voice:cmd', (frame) => {
      let cmd: { action?: string; muted?: boolean; held?: boolean } = {};
      try { cmd = JSON.parse(frame.data) as typeof cmd; } catch { return; }
      if (cmd.action === 'start') {
        if (busyRef.current) return;
        busyRef.current = true;
        void (async () => {
          try {
            // v10.0/v13.3/v13.25.1 — the live-session settings (voice name,
            // model, mic/speaker picks, VAD sensitivity, barge-in) come from
            // the one parser in voiceSettings.ts; before v13.25.1 only the
            // name + model were read and the rest of the Voice section was
            // display-only.
            const liveSettings = readLiveVoiceSettings(localStorage.getItem('aura.gen1.v1'));
            const voiceName = liveSettings.voiceName;
            const liveModel = liveSettings.modelId;
            // v13.21 — the Soul joins the Live instruction (rendered by
            // Python, sanitized + capped in Rust); '' keeps the built-in only.
            // v13.22.1 FIELD FIX (2026-12-25 voice-start loop): if the mint
            // rejects a session carrying the Soul, retry ONCE without it —
            // the Soul must never be able to take voice down with it. A
            // second failure surfaces the no-Soul error (the cleaner signal).
            const soulPrompt = await soulPromptForVoice();
            // v13.25 — the last voice turn's emotion steering (delivery +
            // tone hint) rides after the Soul. Best-effort '': a feelings
            // read must never delay or break the microphone. Rust caps
            // the merged text at 2000 chars, so a very long Soul simply
            // crowds the steering out — the Soul wins, voice still works.
            const emotionPrompt = await emotionPromptForVoice();
            const fullSoul = [soulPrompt, emotionPrompt]
              .filter((x) => typeof x === 'string' && x.trim().length > 0).join('\n\n');
            let session: NativeVoiceToken;
            let soulDropped = false;
            // v13.25.1 — vadSensitivity rides the mint so Rust stamps the
            // matching realtimeInputConfig into the locked setup (the same
            // setup object the token was minted with — no client-side drift).
            const mintArgs = {
              voice: voiceName ?? null, model: liveModel ?? null,
              vadSensitivity: liveSettings.vadSensitivity,
            };
            try {
              session = await invoke<NativeVoiceToken>('create_gemini_live_token',
                { ...mintArgs, soul: fullSoul || null });
            } catch (e) {
              if (!fullSoul) throw e;
              soulDropped = true;
              session = await invoke<NativeVoiceToken>('create_gemini_live_token',
                { ...mintArgs, soul: null });
            }
            const endpoint = new URL(session.websocketUrl);
            endpoint.searchParams.set('access_token', session.token);
            start({ url: endpoint.href, direct: true, setup: session.setup, muted: false,
              inputDeviceId: liveSettings.inputDeviceId,
              outputDeviceId: liveSettings.outputDeviceId,
              allowInterruption: liveSettings.allowInterruption });
            if (soulDropped) {
              reportVoiceState({
                detail: 'Voice connected without Soul — the token mint rejected it once (session started anyway).',
              });
            }
          } catch (e) {
            // v13.8 field autopsy: the real reason (key missing, network,
            // consent refused) used to be swallowed by a generic sentence.
            const reason = (e instanceof Error ? e.message : String(e ?? '')).trim().slice(0, 220);
            reportVoiceState({
              running: false,
              detail: reason
                ? `Gemini Live could not start — ${reason}`
                : 'Gemini Live could not start — check the Gemini key and cloud-voice consent.',
              state: 'error',
            });
          } finally {
            busyRef.current = false;
          }
        })();
      } else if (cmd.action === 'stop') {
        stop();
      } else if (cmd.action === 'mute') {
        setMuted(Boolean(cmd.muted));
      } else if (cmd.action === 'ptt') {
        setMuted(!cmd.held);
      } else if (cmd.action === 'interrupt') {
        // v13.25.1 — explicit barge-in: actually CUT playback now (before it
        // only unmuted) and keep the session listening. This is the user
        // pressing interrupt — it beats the allowInterruption toggle, which
        // only governs the SERVER-initiated interrupt.
        interrupt();
        setMuted(false);
      }
    });
  }, [start, stop, setMuted, interrupt]);

  return <audio ref={audioRef} hidden />;
}

export default VoiceEngine;
