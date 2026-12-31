/**
 * Standalone stealth Moltskin Chromium launcher for Node.js / TypeScript.
 * Works directly with Playwright (`connectOverCDP`), Puppeteer (`connect`), Stagehand, or raw CDP.
 */

import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { defaultDataDir, ensureKernel } from "./kernels.mjs";
import { hostOsFamily, loadOrCreateFingerprint } from "./presets.mjs";
import { resolveProxy } from "./proxy-bridge.mjs";

const SAFE_PROFILE_RE = /[^A-Za-z0-9._-]+/g;

function resolveProfileDir(profile) {
  if (!profile) {
    return {
      profileDir: fs.mkdtempSync(path.join(os.tmpdir(), "moltskin-profile-")),
      temporary: true,
      displayName: "",
    };
  }
  const raw = String(profile).trim();
  if (!raw) {
    return {
      profileDir: fs.mkdtempSync(path.join(os.tmpdir(), "moltskin-profile-")),
      temporary: true,
      displayName: "",
    };
  }
  if (raw.includes("/") || raw.includes("\\") || raw.startsWith(".") || raw.startsWith("~")) {
    const dir = path.resolve(raw.replace(/^~(?=$|[\\/])/, os.homedir()));
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    return { profileDir: dir, temporary: false, displayName: path.basename(dir) };
  }
  const safe = raw.replace(SAFE_PROFILE_RE, "_").replace(/^[._-]+|[._-]+$/g, "") || "default";
  const base = path.resolve(defaultDataDir(), "standalone-profiles");
  const dir = path.resolve(base, safe);
  if (!dir.startsWith(base + path.sep)) {
    throw new Error(`Invalid profile name: ${profile}`);
  }
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  return { profileDir: dir, temporary: false, displayName: raw };
}

function buildChromiumArgs(build, profileDir, fp, options, proxyServer) {
  const caps = build.capabilities;
  const headless = Boolean(options.headless);
  const args = [
    `--user-data-dir=${profileDir}`,
    "--no-first-run",
    "--no-default-browser-check",
    "--remote-debugging-port=0",
    "--hide-crash-restore-bubble",
  ];

  if (!headless) {
    args.push("--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding");
    if (
      hostOsFamily() === "macos" &&
      options.quitOnLastWindowClose !== false &&
      caps.has("moltskin-quit-on-last-window-close")
    ) {
      args.push("--moltskin-quit-on-last-window-close");
    }
  }
  if (caps.has("moltskin-hide-webdriver")) {
    args.push("--moltskin-hide-webdriver");
  }
  if (caps.has("moltskin-port-scan-protection")) {
    args.push("--moltskin-port-scan-protection=1");
  }
  if (caps.has("moltskin-block-geolocation")) {
    args.push("--moltskin-block-geolocation");
  }
  if (caps.has("moltskin-brand")) {
    const major = build.version.split(".")[0] || "159";
    args.push("--moltskin-brand=chrome");
    args.push(`--moltskin-brand-version=${major}.0.0.0`);
    args.push(`--moltskin-brand-full-version=${build.version}`);
  }

  if (proxyServer) {
    args.push(`--proxy-server=${proxyServer}`);
    args.push("--force-webrtc-ip-handling-policy=disable_non_proxied_udp");
    args.push("--webrtc-ip-handling-policy=disable_non_proxied_udp");
  }

  if (fp.chromium_user_agent) {
    const major = build.version.split(".")[0] || "159";
    const syncedUa = String(fp.chromium_user_agent).replace(/\bChrome\/\d+\.0\.0\.0\b/g, `Chrome/${major}.0.0.0`);
    args.push(`--user-agent=${syncedUa}`);
  }
  if (fp.chromium_platform && caps.has("moltskin-platform")) {
    args.push(`--moltskin-platform=${fp.chromium_platform}`);
  }
  if (fp.chromium_screen && caps.has("moltskin-screen-metrics")) {
    args.push(`--moltskin-screen-metrics=${fp.chromium_screen}`);
  }
  if (fp.browser_window_size) {
    args.push(`--window-size=${String(fp.browser_window_size).replace("x", ",")}`);
  }
  if (fp.browser_language) {
    const lang = String(fp.browser_language);
    const base = lang.includes("-") ? lang.split("-", 1)[0] : "";
    args.push(`--accept-lang=${base && base !== lang ? `${lang},${base}` : lang}`);
    if (caps.has("moltskin-locale")) {
      args.push(`--moltskin-locale=${lang}`);
    }
  }

  const targetOs = String(fp.os_family || "");
  const crossOs = targetOs && targetOs !== hostOsFamily();
  if (crossOs && targetOs === "windows") {
    if (caps.has("moltskin-font-filter")) args.push("--moltskin-font-filter=windows");
    if (caps.has("moltskin-speech-voices")) args.push(`--moltskin-speech-voices=${fp.browser_language || "en-US"}`);
  } else if (
    caps.has("moltskin-font-filter") &&
    caps.has("moltskin-font-filter-profiles") &&
    (crossOs || options.restrictLocalFonts) &&
    ["windows", "macos", "linux"].includes(targetOs)
  ) {
    args.push(`--moltskin-font-filter=${targetOs}`);
  }
  if (options.restrictLocalFonts && caps.has("moltskin-disable-local-font-access")) {
    args.push("--moltskin-disable-local-font-access");
  }
  const blinkParts = [];
  if (targetOs === "android" || targetOs === "ios") {
    args.push("--touch-events=enabled", "--enable-viewport");
    blinkParts.push("primaryPointerType=2", "availablePointerTypes=2", "primaryHoverType=1", "availableHoverTypes=1");
  }
  if (options.blockImages) {
    blinkParts.push("imagesEnabled=false");
  }
  if (blinkParts.length > 0) {
    args.push(`--blink-settings=${blinkParts.join(",")}`);
  }

  if (fp.chromium_webgl && caps.has("moltskin-webgl-info")) {
    const parts = String(fp.chromium_webgl).split("|");
    if (parts.length >= 3) {
      args.push(`--moltskin-webgl-vendor=${parts[1]}`);
      args.push(`--moltskin-webgl-renderer=${parts.slice(2).join("|")}`);
    }
    if (Array.isArray(fp.webgpu) && fp.webgpu.length === 2 && caps.has("moltskin-webgpu")) {
      args.push(`--moltskin-webgpu-vendor=${fp.webgpu[0]}`);
      args.push(`--moltskin-webgpu-architecture=${fp.webgpu[1]}`);
    }
    if (caps.has("moltskin-webgl-params")) {
      const lower = String(fp.chromium_webgl).toLowerCase();
      let webglProfile = "";
      if (targetOs === "windows") {
        if (lower.includes("nvidia") || lower.includes("geforce") || lower.includes("rtx") || lower.includes("gtx")) {
          webglProfile = "windows-nvidia";
        } else if (lower.includes("amd") || lower.includes("radeon")) {
          webglProfile = "windows-amd";
        } else if (lower.includes("intel")) {
          webglProfile = "windows-intel";
        } else {
          webglProfile = "windows";
        }
      } else if (targetOs === "macos") {
        webglProfile = "macos-apple";
      } else if (targetOs === "linux") {
        webglProfile = "linux-mesa";
      }
      if (webglProfile) {
        if (caps.has("moltskin-webgl-gpu-families")) {
          args.push(`--moltskin-webgl-profile=${webglProfile}`);
        } else if (crossOs && targetOs === "windows") {
          args.push("--moltskin-webgl-profile=windows");
        }
      }
    }
  } else if (crossOs && targetOs === "linux") {
    if (caps.has("moltskin-webgl-info")) {
      args.push("--moltskin-webgl-vendor=Mesa");
      args.push("--moltskin-webgl-renderer=Mesa Intel(R) UHD Graphics 770 (ADL-S GT1)");
    }
    if (caps.has("moltskin-webgl-gpu-families")) {
      args.push("--moltskin-webgl-profile=linux-mesa");
    }
  }

  if (fp.chromium_hardware_concurrency && caps.has("moltskin-hardware-profile")) {
    args.push(`--moltskin-hardware-concurrency=${fp.chromium_hardware_concurrency}`);
  }
  if (fp.chromium_device_memory && caps.has("moltskin-hardware-profile")) {
    args.push(`--moltskin-device-memory=${fp.chromium_device_memory}`);
  }
  if (fp.hardware_seed && caps.has("moltskin-hardware-profile")) {
    args.push(`--moltskin-hardware-seed=${fp.hardware_seed}`);
  }
  if (fp.canvas_noise_seed && caps.has("moltskin-canvas-noise")) {
    args.push(`--moltskin-canvas-noise=${fp.canvas_noise_seed}`);
  }
  if (fp.client_rects_noise_seed && caps.has("moltskin-client-rects-noise")) {
    args.push(`--moltskin-client-rects-noise=${fp.client_rects_noise_seed}`);
  }
  if (fp.audio_noise_seed && caps.has("moltskin-audio-noise")) {
    args.push(`--moltskin-audio-noise=${fp.audio_noise_seed}`);
  }

  // Native zero-DOM toolbar & Dock/Taskbar profile badge
  const rawColor = String(options.badgeColor || "").trim().replace(/^#/, "").toLowerCase();
  if (!headless && rawColor !== "none") {
    const label = String(options.badgeText || options._displayName || "").replace(/[\r\n\t\x00]+/g, " ").trim().slice(0, 32);
    const dock = label.slice(0, 8).trim();
    if (label && caps.has("moltskin-profile-badge")) {
      args.push(`--moltskin-profile-label=${label}`);
      const effColor = rawColor === "plain" || rawColor === "text" || /^[0-9a-f]{6}$/.test(rawColor) ? rawColor : "1e6f63";
      args.push(`--moltskin-badge-color=${effColor}`);
    }
    if (dock && caps.has("moltskin-dock-badge")) {
      if (caps.has("moltskin-profile-badge") || /^[\x20-\x7e]+$/.test(dock)) {
        args.push(`--moltskin-dock-badge=${dock}`);
      }
    }
  }

  if (Array.isArray(options.extensions) && options.extensions.length > 0) {
    const resolvedExts = options.extensions.map((ext) => path.resolve(String(ext)));
    args.push(`--load-extension=${resolvedExts.join(",")}`);
  }
  if (Array.isArray(options.extraArgs) && options.extraArgs.length > 0) {
    args.push(...options.extraArgs.map(String));
  }
  if (headless) {
    args.push("--headless");
  }

  const urls = Array.isArray(options.startupUrls) ? options.startupUrls.filter(Boolean).map(String) : [];
  if (urls.length > 0) {
    args.push(...urls);
  } else {
    args.push("about:blank");
  }
  return args;
}

function hasExited(child) {
  return child.exitCode != null || child.signalCode != null;
}

async function waitForDevToolsActivePort(profileDir, child, timeoutMs = 20000) {
  const portFile = path.join(profileDir, "DevToolsActivePort");
  const deadline = Date.now() + Math.max(500, timeoutMs);
  while (Date.now() < deadline) {
    if (hasExited(child)) {
      throw new Error(`Moltskin Chromium exited unexpectedly during startup (code=${child.exitCode ?? child.signalCode})`);
    }
    if (fs.existsSync(portFile)) {
      try {
        const lines = fs.readFileSync(portFile, "utf8").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        if (lines.length >= 2 && /^\d+$/.test(lines[0]) && lines[1].startsWith("/")) {
          const port = Number.parseInt(lines[0], 10);
          if (port >= 1 && port <= 65535) {
            return { port, wsPath: lines[1] };
          }
        }
      } catch {
        // file may still be flushing
      }
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  throw new Error(`Timed out waiting for Chromium DevToolsActivePort in ${profileDir}`);
}

export class MoltskinBrowser {
  constructor({ process: child, profileDir, temporary, port, wsPath, chromiumVersion, capabilities, fingerprint, bridge }) {
    this.process = child;
    this.profileDir = profileDir;
    this._temporary = temporary;
    this.port = port;
    this.wsPath = wsPath;
    this.chromiumVersion = chromiumVersion;
    this.capabilities = capabilities;
    this.fingerprint = fingerprint;
    this._bridge = bridge;
    this._closed = false;
  }

  get pid() {
    return this.process.pid;
  }

  get cdpUrl() {
    return `http://127.0.0.1:${this.port}`;
  }

  get wsUrl() {
    return `ws://127.0.0.1:${this.port}${this.wsPath}`;
  }

  isRunning() {
    return !hasExited(this.process) && !this.process.killed;
  }

  async connectPlaywright(playwright, options = {}) {
    return playwright.chromium.connectOverCDP(this.cdpUrl, options);
  }

  async connectPuppeteer(puppeteer, options = {}) {
    return puppeteer.connect({ browserWSEndpoint: this.wsUrl, ...options });
  }

  async close(timeoutMs = 10000) {
    if (this._closed) return;
    this._closed = true;
    try {
      if (!hasExited(this.process)) {
        const exited = new Promise((resolve) => this.process.once("exit", resolve));
        const stopSignal = process.platform === "win32" ? "SIGTERM" : "SIGINT";
        try {
          this.process.kill(stopSignal);
        } catch {
          // ignore
        }
        let timer;
        try {
          await Promise.race([exited, new Promise((resolve) => { timer = setTimeout(resolve, timeoutMs); })]);
        } finally {
          clearTimeout(timer);
        }
        if (!hasExited(this.process)) {
          try {
            this.process.kill("SIGKILL");
          } catch {
            // ignore
          }
        }
      }
    } finally {
      if (this._bridge) {
        try {
          await this._bridge.close();
        } catch {
          // ignore
        }
        this._bridge = null;
      }
      if (this._temporary) {
        try {
          fs.rmSync(this.profileDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 120 });
        } catch {
          // ignore Windows EBUSY leftover lock on temp dir
        }
      }
    }
  }

  async [Symbol.asyncDispose]() {
    await this.close();
  }
}

export async function launchBrowser(options = {}) {
  const build = await ensureKernel(options.kernelVersion || "", {
    autoInstall: options.autoInstall !== false,
    showProgress: options.showProgress !== false,
  });
  const { profileDir, temporary, displayName } = resolveProfileDir(options.profile);
  let bridge = null;
  let child = null;

  try {
    const resolved = await resolveProxy(options.proxy || "");
    bridge = resolved.bridge;
    const fp = loadOrCreateFingerprint(profileDir, {
      osFamily: options.osFamily || "auto",
      chromiumVersion: build.version,
      seed: options.seed,
      language: options.language,
      timezone: options.timezone,
      windowSize: options.windowSize,
    });

    const args = buildChromiumArgs(
      build,
      profileDir,
      fp,
      { ...options, _displayName: displayName },
      resolved.proxyServer,
    );
    const env = fp.browser_timezone ? { ...process.env, TZ: fp.browser_timezone } : process.env;
    // A previous run's port file can satisfy the readiness check before Chromium rewrites it.
    fs.rmSync(path.join(profileDir, "DevToolsActivePort"), { force: true });
    child = spawn(build.binary, args, {
      stdio: "ignore",
      env,
      detached: false,
    });
    // A window may be closed by the user without calling the SDK's close().
    if (bridge) child.once("exit", () => { void bridge.close().catch(() => {}); });

    const { port, wsPath } = await waitForDevToolsActivePort(profileDir, child, options.cdpTimeoutMs || 20000);
    return new MoltskinBrowser({
      process: child,
      profileDir,
      temporary,
      port,
      wsPath,
      chromiumVersion: build.version,
      capabilities: build.capabilities,
      fingerprint: fp,
      bridge,
    });
  } catch (err) {
    if (child && !hasExited(child)) {
      try {
        child.kill("SIGKILL");
      } catch {
        // ignore
      }
    }
    if (bridge) {
      try {
        await bridge.close();
      } catch {
        // ignore
      }
    }
    if (temporary) {
      fs.rmSync(profileDir, { recursive: true, force: true });
    }
    throw err;
  }
}

export { buildChromiumArgs as _buildChromiumArgs, resolveProfileDir as _resolveProfileDir };
