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
import { emitVoiceLevel, subscribe } from './events';
import { reportVoiceState } from './backend';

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

export function VoiceEngine() {
  const voice = useLiveVoice({
    invokeTool: async (verb, args) =>
      await invoke('ipc_call', { op: 'ToolInvoke', payload: { verb, args } }),
    onEvent(event: LiveEvent) {
      const described = describeVoiceEvent(event);
      if (!described) return;
      reportVoiceState(described.patch);
      if (described.level) emitVoiceLevel(described.level[0], described.level[1]);
    },
  });

  // start/stop/setMuted are stable callbacks and audioRef is stable, so one
  // subscription serves every render without re-binding.
  const { start, stop, setMuted, audioRef } = voice;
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
            // v10.0 — the voice picked in Settings → Providers drives the
            // live session (read from the Gen-1 settings store).
            let voiceName: string | undefined;
            let liveModel: string | undefined;
            try {
              const raw = JSON.parse(localStorage.getItem('aura.gen1.v1') ?? '{}');
              const v = raw?.settings?.providers?.geminiLive?.voice;
              if (typeof v === 'string' && v.trim()) voiceName = v.trim();
              // v13.3 — the Live model chosen in Settings drives the real voice
              // session now (the token used to be pinned to the default model).
              const m = raw?.settings?.providers?.geminiLive?.modelId;
              if (typeof m === 'string' && m.trim()) liveModel = m.trim();
            } catch { /* default voice + model */ }
            const session = await invoke<NativeVoiceToken>('create_gemini_live_token',
              { voice: voiceName ?? null, model: liveModel ?? null });
            const endpoint = new URL(session.websocketUrl);
            endpoint.searchParams.set('access_token', session.token);
            start({ url: endpoint.href, direct: true, setup: session.setup, muted: false });
          } catch (e) {
            // v13.8 field autopsy: the real reason (key missing, network,
            // consent refused) used to be swallowed by a generic sentence.
            const reason = (e instanceof Error ? e.message : String(e ?? '')).trim().slice(0, 140);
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
        // Barge-in: stop current audio and keep the session listening.
        setMuted(false);
      }
    });
  }, [start, stop, setMuted]);

  return <audio ref={audioRef} hidden />;
}

export default VoiceEngine;
