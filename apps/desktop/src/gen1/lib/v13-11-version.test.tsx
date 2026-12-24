import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

// v13.10.0 — the user must be able to SEE which version is running: the About
// page shows "AURA · v13.10.0" AND names the exact install file that carries
// that version. Both pins read the real sources, so drift fails here first.

const conf = JSON.parse(readFileSync(join(__dirname, "../../../src-tauri/tauri.conf.json"), "utf8"));

describe("v13.10.0 — the running version is visible and honest", () => {
  it("bridge.info() reports the Tauri bundle version (so About shows v13.10.0)", () => {
    const shim = readFileSync(join(__dirname, "shim.ts"), "utf8");
    expect(shim).toContain(`version: '${conf.version}', platform:`);
    expect(shim).toContain(`app: { version: '${conf.version}'`);
  });

  it("the About page shows the version and the matching installer filename", () => {
    const src = readFileSync(join(__dirname, "../pages/settings.tsx"), "utf8");
    expect(src).toContain("AURA · v{i.version}");
    expect(src).toContain("Installer file for this version: AURA_{i.version}_x64-setup.exe");
  });
});
