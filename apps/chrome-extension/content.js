/**
 * AURA Browser Bridge — content script.
 *
 * Deliberately minimal: it marks the page as bridge-capable and never reads or
 * transmits page content on its own. Page text is fetched only when the desktop
 * policy gate approves a `read_page_text` action.
 */
document.documentElement.setAttribute('data-aura-bridge', '8.0.0')
