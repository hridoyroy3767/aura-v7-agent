/** jsdom gaps the desktop shell touches: matchMedia, ResizeObserver, scrollIntoView. */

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

// jsdom has no canvas backend — give the orbs a permissive "magic" stub:
// every method call returns another magic value (so gradients chain), every
// property is settable, and numeric coercion yields 0.
function magicStub(): never {
  const fn = () => magicStub();
  return new Proxy(fn, {
    get: (_t, prop) => {
      if (prop === Symbol.toPrimitive) return () => 0;
      return magicStub();
    },
    set: () => true,
    apply: () => magicStub(),
  }) as never;
}
HTMLCanvasElement.prototype.getContext = function () { return magicStub(); } as never;

// jsdom elements have no scrollTo (used by the feed/chat autoscroll).
if (typeof Element.prototype.scrollTo !== 'function') {
  Element.prototype.scrollTo = () => {};
}
