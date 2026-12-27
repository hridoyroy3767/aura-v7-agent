import { describe, it, expect, beforeEach } from "vitest";

// v13.9 regression — the user's screenshot (2026-12-24): the chat said
// "⏳ This action needs your approval — review the Allow / Deny banner at the
// top of the window." and NO banner was on screen. Root cause: the gen1 store
// cleared the pending confirm whenever the VOICE agent changed state, and with
// "Auto-connect on send" every chat send starts a Gemini Live session that can
// fail → ERROR → the banner was wiped the moment it appeared. These tests pin
// the banner's life cycle so it can never silently disappear again.

describe("v13.9 — the Allow/Deny banner survives voice-agent state changes", () => {
  let handlers: any = {};
  beforeEach(async () => {
    handlers = {};
    (globalThis as any).window = (globalThis as any).window || globalThis;
    (window as any).aura = {
      onEvent: (f: any) => (handlers.event = f),
      onService: (f: any) => (handlers.service = f),
      onShortcut: () => {},
      onEmergencyStop: () => {},
      info: () => Promise.resolve({ service: "starting" }),
      api: () => Promise.resolve({ status: 0, data: {} }),
    };
  });

  it("task.confirmation raises the banner", async () => {
    const { initBridge, store } = await import("./store");
    initBridge();
    store.set({ confirm: null });
    handlers.event({ type: "task.confirmation", payload: { task_id: "ap1", question: "AURA wants to run screen_type …" } });
    expect(store.get().confirm?.task_id).toBe("ap1");
    expect(store.get().confirm?.question).toContain("screen_type");
  });

  it("a voice-agent ERROR does NOT clear a pending chat approval", async () => {
    const { initBridge, store } = await import("./store");
    initBridge();
    handlers.event({ type: "task.confirmation", payload: { task_id: "ap2", question: "Allow or deny?" } });
    // the exact field sequence: auto-connect on send → /voice/start → Live session fails
    handlers.event({ type: "agent.state_changed", payload: { from: "STOPPED", to: "STARTING", reason: null, voice_active: false } });
    handlers.event({ type: "agent.state_changed", payload: { from: "STARTING", to: "ERROR", reason: "error", error: "Live session could not be opened", voice_active: false } });
    expect(store.get().agent.state).toBe("ERROR");        // the voice error still shows in the UI…
    expect(store.get().confirm?.task_id).toBe("ap2");     // …but the banner STAYS for the user to answer
  });

  it("a voice-agent STOPPED does NOT clear a pending chat approval either", async () => {
    const { initBridge, store } = await import("./store");
    initBridge();
    handlers.event({ type: "task.confirmation", payload: { task_id: "ap3", question: "Allow or deny?" } });
    handlers.event({ type: "agent.state_changed", payload: { from: "LISTENING", to: "STOPPED", reason: null, voice_active: false } });
    expect(store.get().confirm?.task_id).toBe("ap3");
  });

  it("the banner DOES clear when its own task completes, fails or is cancelled", async () => {
    const { initBridge, store } = await import("./store");
    initBridge();
    for (const terminal of ["task.completed", "task.failed", "task.cancelled"]) {
      handlers.event({ type: "task.confirmation", payload: { task_id: "ap-" + terminal, question: "Allow?" } });
      expect(store.get().confirm?.task_id).toBe("ap-" + terminal);
      handlers.event({ type: terminal, payload: { task_id: "ap-" + terminal } });
      expect(store.get().confirm).toBeNull();
    }
  });

  it("a terminal event for a DIFFERENT task leaves the banner alone", async () => {
    const { initBridge, store } = await import("./store");
    initBridge();
    handlers.event({ type: "task.confirmation", payload: { task_id: "mine", question: "Allow?" } });
    handlers.event({ type: "task.completed", payload: { task_id: "someone-else" } });
    expect(store.get().confirm?.task_id).toBe("mine");
  });
});
