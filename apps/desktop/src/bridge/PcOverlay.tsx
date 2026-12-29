/**
 * v13.26.15 — the transparent PC-control overlay window (?overlay=pccontrol).
 *
 * A fullscreen, click-through, always-on-top Tauri window the Rust host
 * positions on the chosen monitor. It renders exactly the three layers the
 * Settings → PC control toggles promise:
 *   - Screen outline — a soft border framing the monitor AURA is working
 *     on, shown ONLY while an action is running (v13.26.26: the permanent
 *     border the user saw in every screenshot is gone — it fades in with
 *     each action and out again when AURA goes quiet).
 *   - Activity pill  — a small pill naming the verb AURA just executed.
 *   - Click marker   — a fading ring at the measured click point.
 * The shim feeds it `aura-pc-config` (layer switches) and `aura-pc-action`
 * (one executed verb, with x/y when the runtime measured a click). No host
 * (tests / web preview) → the component stays an inert transparent shell.
 */
import { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { listen } from '@tauri-apps/api/event';
import { getCurrentWindow } from '@tauri-apps/api/window';

interface PcAction { verb?: string; label?: string; x?: number | null; y?: number | null }
interface PcConfig { outline?: boolean; pill?: boolean; marker?: boolean }
interface Marker { id: number; x: number; y: number }

export function PcOverlay() {
  const [cfg, setCfg] = useState<PcConfig>({ outline: true, pill: true, marker: true });
  const [active, setActive] = useState(false);
  const activeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [pill, setPill] = useState<{ text: string; t: number } | null>(null);
  const [markers, setMarkers] = useState<Marker[]>([]);
  const cfgRef = useRef(cfg);
  const originRef = useRef({ x: 0, y: 0, scale: 1 });
  const idRef = useRef(0);

  useEffect(() => { cfgRef.current = cfg; }, [cfg]);

  useEffect(() => {
    let alive = true;
    const unsubs: Array<() => void> = [];
    (async () => {
      try {
        const win = getCurrentWindow();
        const pos = await win.outerPosition();
        const scale = await win.scaleFactor().catch(() => 1);
        if (alive) originRef.current = { x: pos.x, y: pos.y, scale: scale || 1 };
      } catch { /* no host — markers fall back to raw coordinates */ }
      // v13.26.23 — the window is created hidden; IT shows itself once
      // alive and listening (and again on every config receipt, which is
      // how a settings re-enable brings it back). No ack, no visibility:
      // a dead webview can never black out the monitor.
      const readyAck = () => { invoke('pc_overlay_ready').catch(() => undefined); };
      try {
        unsubs.push(await listen<PcConfig>('aura-pc-config', (e) => {
          if (!alive) return;
          setCfg((c) => ({ ...c, ...(e.payload ?? {}) }));
          readyAck();
        }));
        unsubs.push(await listen<PcAction>('aura-pc-action', (e) => {
          if (!alive) return;
          const a = e.payload ?? {};
          // v13.26.26 — the outline (and the whole visual presence) is
          // transient now: visible while work happens, gone when quiet.
          setActive(true);
          if (activeTimer.current) clearTimeout(activeTimer.current);
          activeTimer.current = setTimeout(() => { if (alive) setActive(false); }, 2500);
          if (cfgRef.current.pill) {
            setPill({ text: String(a.label || a.verb || 'Working…'), t: Date.now() });
          }
          const ax = a.x, ay = a.y;
          if (cfgRef.current.marker && typeof ax === 'number' && typeof ay === 'number') {
            const { x: ox, y: oy, scale } = originRef.current;
            const id = ++idRef.current;
            setMarkers((m) => [...m.slice(-5), { id, x: (ax - ox) / scale, y: (ay - oy) / scale }]);
            setTimeout(() => setMarkers((m) => m.filter((k) => k.id !== id)), 1600);
          }
        }));
      } catch { /* no host (tests/preview): overlay remains an idle shell */ }
      if (alive) readyAck();
    })();
    return () => {
      alive = false;
      if (activeTimer.current) clearTimeout(activeTimer.current);
      unsubs.forEach((u) => { try { u(); } catch { /* already gone */ } });
    };
  }, []);

  useEffect(() => {
    if (!pill) return;
    const id = setTimeout(() => setPill((p) => (p && Date.now() - p.t >= 3900 ? null : p)), 4000);
    return () => clearTimeout(id);
  }, [pill]);

  return (
    <div className="pcov-root" aria-hidden="true">
      {cfg.outline && <div className={`pcov-outline${active ? ' pcov-outline--on' : ''}`} />}
      {pill && cfg.pill && <div className="pcov-pill" role="status">{pill.text}</div>}
      {cfg.marker && markers.map((m) => (
        <div key={m.id} className="pcov-marker" style={{ left: m.x, top: m.y }}><span /></div>
      ))}
    </div>
  );
}
