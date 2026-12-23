/**
 * VoiceEngine — the real voice stack behind the STONIC voice UI.
 *
 * STONIC's shell drives voice through /voice/start|stop|mute|ptt. In their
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

export function VoiceEngine() {
  const voice = useLiveVoice({
    invokeTool: async (verb, args) =>
      await invoke('ipc_call', { op: 'ToolInvoke', payload: { verb, args } }),
    onEvent(event: LiveEvent) {
      const serverContent = event.serverContent;
      if (event.type === 'app.connected') {
        reportVoiceState({ running: true, muted: false, detail: 'Listening.', state: 'listening' });
        emitVoiceLevel(0.15, 0);
      } else if (event.type === 'app.stopping') {
        reportVoiceState({ detail: 'Stopping…', state: 'connecting' });
      } else if (event.type === 'app.closed') {
        reportVoiceState({ running: false, muted: false, detail: 'Voice is off.', state: 'off' });
        emitVoiceLevel(0, 0);
      } else if (event.type === 'app.error') {
        const message = event.error?.message ?? 'Voice request failed.';
        reportVoiceState({ running: false, detail: `Voice: ${message}`, state: 'error' });
      } else if (event.type === 'app.playback.blocked') {
        reportVoiceState({ detail: 'Tap the microphone, then tap once to allow audio.', state: 'error' });
      } else if (event.type === 'app.playback.finish') {
        reportVoiceState({ detail: 'Listening.', state: 'listening' });
        emitVoiceLevel(0.15, 0);
      } else if (serverContent?.outputTranscription?.text || serverContent?.modelTurn?.parts) {
        reportVoiceState({ detail: 'Speaking.', state: 'speaking' });
        emitVoiceLevel(0, 0.5);
      } else if (serverContent?.inputTranscription?.text) {
        reportVoiceState({ detail: 'Listening.', state: 'listening' });
        emitVoiceLevel(0.4, 0);
      } else if (event.type === 'toolCall') {
        reportVoiceState({ detail: 'Working on it…', state: 'thinking' });
      }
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
            try {
              const raw = JSON.parse(localStorage.getItem('aura.gen1.v1') ?? '{}');
              const v = raw?.settings?.providers?.geminiLive?.voice;
              if (typeof v === 'string' && v.trim()) voiceName = v.trim();
            } catch { /* default voice */ }
            const session = voiceName
              ? await invoke<NativeVoiceToken>('create_gemini_live_token', { voice: voiceName })
              : await invoke<NativeVoiceToken>('create_gemini_live_token');
            const endpoint = new URL(session.websocketUrl);
            endpoint.searchParams.set('access_token', session.token);
            start({ url: endpoint.href, direct: true, setup: session.setup, muted: false });
          } catch {
            reportVoiceState({
              running: false,
              detail: 'Gemini Live could not start — check the Gemini key and cloud-voice consent.',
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
