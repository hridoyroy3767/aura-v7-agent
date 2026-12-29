import { Component, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { App as Gen1App } from './gen1/App';
import { installGen1Bridge } from './gen1/lib/shim';
import { VoiceEngine } from './bridge/VoiceEngine';
import { PcOverlay } from './bridge/PcOverlay';
import { installBridge } from './bridge/shims';
import './gen1/styles.css';

// AURA transport (Tauri IPC in the app, mock in the web preview), then the
// Gen-1 bridge that routes the UI onto the AURA runtime + voice engine.
installBridge();
// v13.26.15 — the PC-control overlay window (?overlay=pccontrol) renders only
// the transparent overlay layer; it never boots the app shell or the voice
// engine in its own webview.
const pcOverlayWindow = new URLSearchParams(window.location.search).get('overlay') === 'pccontrol';
if (pcOverlayWindow) {
  // v13.26.23 — the global stylesheet paints html/body with the app's dark
  // background; inside the fullscreen overlay window that turned the whole
  // monitor black. The overlay document must be genuinely transparent.
  document.documentElement.style.background = 'transparent';
  document.body.style.background = 'transparent';
  // v13.26.25 — #root carries the same opaque theme background and was
  // missed by the first pass; clear it inline as well (cascade-proof).
  const rootEl = document.getElementById('root');
  if (rootEl) rootEl.style.background = 'transparent';
}
if (!pcOverlayWindow) installGen1Bridge();

// Desktop behaviour: mouse wheel and shortcuts never zoom the workspace.
window.addEventListener('wheel', (event) => {
  if (event.ctrlKey || event.metaKey) event.preventDefault();
}, { passive: false });
window.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && ['=', '+', '-', '0'].includes(event.key)) event.preventDefault();
});

class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  render() {
    if (this.state.error) {
      return <div style={{ padding: 24, font: '500 13px system-ui', color: '#e2a2aa', background: '#08090d', minHeight: '100vh' }}>
        The interface hit an unexpected error: {this.state.error.message}
      </div>;
    }
    return this.props.children;
  }
}

createRoot(document.getElementById('root')!).render(pcOverlayWindow ? <PcOverlay /> : <ErrorBoundary><VoiceEngine /><Gen1App /></ErrorBoundary>);
