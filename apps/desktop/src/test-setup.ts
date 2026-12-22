/** jsdom gaps the STONIC shell touches: matchMedia, ResizeObserver, scrollIntoView. */

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

if (typeof globalThis.ResizeObserver === 'undefined') {
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;
}

if (typeof window.matchMedia !== 'function') {
  window.matchMedia = (query: string) => ({
    matches: false, media: query, onchange: null,
    addListener: () => {}, removeListener: () => {},
    addEventListener: () => {}, removeEventListener: () => {},
    dispatchEvent: () => false,
  }) as MediaQueryList;
}

if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => {};
}

// Silence the jsdom "not implemented" navigation noise from the dev-transport probe.
if (typeof globalThis.navigator !== 'undefined' && !(globalThis.navigator as unknown as { platform?: string }).platform) {
  Object.defineProperty(globalThis.navigator, 'platform', { value: 'Win32', configurable: true });
}
