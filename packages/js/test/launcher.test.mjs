import assert from "node:assert/strict";
import childProcess from "node:child_process";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import { EventEmitter } from "node:events";

import { _buildChromiumArgs, launchBrowser, MoltskinBrowser } from "../src/launcher.mjs";

test("restarting a profile waits for the new browser's DevToolsActivePort", async () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "moltskin-restart-"));
  const portFile = path.join(profile, "DevToolsActivePort");
  const { execFileSync, spawn } = childProcess;
  const originalEnv = process.env;
  try {
    fs.writeFileSync(portFile, "43209\n/devtools/browser/previous\n");
    // Stub both the kernel probe and launch so no Chromium install is needed.
    process.env = { ...originalEnv, MOLTSKIN_DATA_DIR: profile, MOLTSKIN_CHROMIUM_BINARY: process.execPath };
    childProcess.execFileSync = () => "Chromium 159.0.8154.113\nmoltskin-disable-local-font-access\n";
    childProcess.spawn = () => {
      assert.equal(fs.existsSync(portFile), false, "stale port file still present at spawn");
      fs.writeFileSync(portFile, "43210\n/devtools/browser/current\n");
      return { exitCode: null, signalCode: null };
    };
    syncBuiltinESMExports();

    const browser = await launchBrowser({ profile, autoInstall: false });
    assert.equal(browser.cdpUrl, "http://127.0.0.1:43210");
    assert.equal(browser.wsUrl, "ws://127.0.0.1:43210/devtools/browser/current");
  } finally {
    Object.assign(childProcess, { execFileSync, spawn });
    syncBuiltinESMExports();
    process.env = originalEnv;
    fs.rmSync(profile, { recursive: true, force: true });
  }
});

test("buildChromiumArgs aligns cross-OS and stealth flags with Python launcher (#376)", () => {
  const fullCaps = new Set([
    "moltskin-hide-webdriver",
    "moltskin-webrtc-public-ip",
    "moltskin-screen-metrics",
    "moltskin-speech-voices",
    "moltskin-speech-factory-only",
    "moltskin-font-filter",
    "moltskin-font-filter-profiles",
    "moltskin-cross-os-fonts",
    "moltskin-media-devices",
    "moltskin-hardware-profile",
    "moltskin-webgl-info",
    "moltskin-webgl-params",
    "moltskin-webgl-gpu-families",
    "moltskin-webgpu",
  ]);
  const build = { binary: "/fake/chrome", version: "159.0.8154.113", capabilities: fullCaps };

  // Same-OS Windows with explicit language emits --moltskin-speech-voices and --moltskin-media-devices=native (no noise)
  const winArgs = _buildChromiumArgs(
    build,
    "/tmp/pf_test",
    { os_family: "windows", browser_language: "en-US", hardware_seed: 42, chromium_screen: "1920x1080x24@2" },
    { speechFactoryOnly: true, webrtcPublicIp: "203.0.113.5" },
    "",
  );
  assert.ok(winArgs.includes("--moltskin-speech-voices=en-US"));
  assert.ok(winArgs.includes("--moltskin-speech-factory-only"));
  assert.ok(winArgs.includes("--moltskin-webrtc-public-ip=203.0.113.5"));
  assert.ok(winArgs.includes("--force-device-scale-factor=2"));
  if (process.platform === "win32") {
    assert.ok(winArgs.includes("--moltskin-media-devices=native"));
  } else {
    assert.ok(winArgs.includes("--moltskin-media-devices=virtual:laptop"));
  }

  // Invalid IP is ignored
  const badIpArgs = _buildChromiumArgs(
    build,
    "/tmp/pf_test",
    { os_family: "windows", hardware_seed: 42 },
    { webrtcPublicIp: "not-an-ip" },
    "",
  );
  assert.ok(!badIpArgs.some((a) => a.startsWith("--moltskin-webrtc-public-ip=")));

  // Cross-OS macOS persona gets touch-events=disabled, fine pointer, default GPU fallback, virtual media devices
  if (process.platform !== "darwin") {
    const macArgs = _buildChromiumArgs(
      build,
      "/tmp/pf_test",
      { os_family: "macos", chromium_platform: "macos:15.3:arm64", hardware_seed: 99, chromium_screen: "1440x900x24@2" },
      {},
      "",
    );
    assert.ok(macArgs.includes("--touch-events=disabled"));
    assert.ok(macArgs.some((a) => a.startsWith("--blink-settings=") && a.includes("primaryPointerType=4")));
    assert.ok(macArgs.includes("--moltskin-media-devices=virtual:laptop"));
    assert.ok(macArgs.includes("--moltskin-webgl-profile=macos-apple"));
    assert.ok(macArgs.some((a) => a.startsWith("--moltskin-cross-os-fonts-dir=")));
  }

  // Android persona emits android font filter
  const andArgs = _buildChromiumArgs(
    build,
    "/tmp/pf_test",
    { os_family: "android", hardware_seed: 7 },
    {},
    "",
  );
  assert.ok(andArgs.includes("--moltskin-font-filter=android"));
  assert.ok(andArgs.includes("--moltskin-media-devices=virtual:mobile"));
  assert.ok(andArgs.includes("--moltskin-webgl-profile=android-mali"));
});

test("MoltskinBrowser.close() sends SIGINT on POSIX and SIGTERM on Windows (#373)", async () => {
  const origDesc = Object.getOwnPropertyDescriptor(process, "platform");
  try {
    for (const [plat, expectedSig] of [
      ["linux", "SIGINT"],
      ["darwin", "SIGINT"],
      ["win32", "SIGTERM"],
    ]) {
      Object.defineProperty(process, "platform", { value: plat, configurable: true });
      const signals = [];
      const child = new EventEmitter();
      child.exitCode = null;
      child.signalCode = null;
      child.killed = false;
      child.kill = (sig) => {
        signals.push(sig);
        child.exitCode = 0;
        queueMicrotask(() => child.emit("exit", 0, null));
      };
      const browser = new MoltskinBrowser({ process: child, profileDir: "", temporary: false });
      await browser.close();
      assert.deepEqual(signals, [expectedSig], `expected ${expectedSig} on ${plat}`);
    }
  } finally {
    if (origDesc) Object.defineProperty(process, "platform", origDesc);
  }
});
