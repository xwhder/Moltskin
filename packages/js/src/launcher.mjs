/**
 * Standalone stealth Moltskin Chromium launcher for Node.js / TypeScript.
 * Works directly with Playwright (`connectOverCDP`), Puppeteer (`connect`), Stagehand, or raw CDP.
 */

import { spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { defaultDataDir, ensureKernel } from "./kernels.mjs";
import { hostOsFamily, loadOrCreateFingerprint } from "./presets.mjs";
import { resolveProxy } from "./proxy-bridge.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const SAFE_PROFILE_RE = /[^A-Za-z0-9._-]+/g;

const MACOS_DESKTOP_SCREEN_DIMS = new Set([
  "1920x1080", "2304x1296", "2560x1440", "3008x1692", "3840x2160",
]);
const MACOS_LAPTOP_SCREEN_DIMS = new Set([
  "1280x800", "1280x832", "1352x878", "1440x900", "1470x956", "1496x967",
  "1512x982", "1680x1050", "1710x1112", "1728x1117", "1800x1169", "2048x1280",
]);
const DESKTOP_ONLY_SCREEN_DIMS = new Set(["2560x1440", "3008x1692", "3840x2160"]);

function screenDimsToken(chromiumScreen) {
  if (!chromiumScreen) return "";
  const base = String(chromiumScreen).split("|", 1)[0].split("@", 1)[0];
  const parts = base.split("x");
  if (parts.length >= 2 && /^\d+$/.test(parts[0]) && /^\d+$/.test(parts[1])) {
    return `${parts[0]}x${parts[1]}`;
  }
  return "";
}

function resolveMediaDevicesArg(targetOs, crossOs, chromiumScreen, fp) {
  const hasNoise = Boolean(fp.canvas_noise_seed || fp.audio_noise_seed || fp.client_rects_noise_seed);
  if (!crossOs && !hasNoise) return "native";
  if (targetOs === "android" || targetOs === "ios") return "virtual:mobile";
  const dims = screenDimsToken(chromiumScreen);
  if (targetOs === "macos") {
    if (MACOS_LAPTOP_SCREEN_DIMS.has(dims)) return "virtual:laptop";
    if (MACOS_DESKTOP_SCREEN_DIMS.has(dims)) return "virtual:desktop";
    return "virtual:laptop";
  }
  return DESKTOP_ONLY_SCREEN_DIMS.has(dims) ? "virtual:desktop" : "virtual:laptop";
}

function resolveCrossOsFontsDir(binary) {
  const candidates = [];
  if (binary) {
    const resolved = path.resolve(String(binary));
    if (resolved.endsWith(".app")) {
      candidates.push(path.join(resolved, "Contents", "Resources", "cross_os_fonts"));
    } else if (
      path.basename(path.dirname(resolved)) === "MacOS" &&
      path.basename(path.dirname(path.dirname(resolved))) === "Contents" &&
      path.basename(path.dirname(path.dirname(path.dirname(resolved)))).endsWith(".app")
    ) {
      candidates.push(path.join(path.dirname(path.dirname(resolved)), "Resources", "cross_os_fonts"));
    } else {
      candidates.push(path.join(path.dirname(resolved), "cross_os_fonts"));
    }
  }
  if (hostOsFamily() !== "macos") {
    candidates.push(path.join(REPO_ROOT, "chromium", "cross_os_fonts"));
  }
  for (const cand of candidates) {
    if (fs.existsSync(path.join(cand, "windows", "selawik-regular.ttf"))) {
      return cand;
    }
  }
  return "";
}

function defaultCrossOsGpu(targetOs, targetArch = "") {
  if (targetOs === "linux") {
    return ["Google Inc. (Intel)", "ANGLE (Intel, Mesa Intel(R) UHD Graphics 630 (CFL GT2), OpenGL 4.6)", "intel", "gen-9", "linux-mesa"];
  }
  if (targetOs === "windows") {
    return ["Google Inc. (Intel)", "ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E9B) Direct3D11 vs_5_0 ps_5_0, D3D11)", "intel", "gen-9", "windows-intel"];
  }
  if (targetOs === "macos") {
    if (targetArch === "x86_64") {
      return ["Google Inc. (Intel)", "ANGLE (Intel Inc., Intel(R) Iris(TM) Plus Graphics OpenGL Engine, OpenGL 4.1)", "intel", "gen-9", "macos-apple"];
    }
    return ["Google Inc. (Apple)", "ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)", "apple", "metal-3", "macos-apple"];
  }
  if (targetOs === "android") return ["ARM", "Mali-G715", "arm", "valhall", "android-mali"];
  if (targetOs === "ios") return ["Apple Inc.", "Apple GPU", "apple", "metal-3", "ios-apple"];
  return null;
}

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
  const webrtcIp = String(options.webrtcPublicIp || "").trim();
  if (webrtcIp && net.isIP(webrtcIp) && caps.has("moltskin-webrtc-public-ip")) {
    args.push(`--moltskin-webrtc-public-ip=${webrtcIp}`);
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
    if (caps.has("moltskin-speech-factory-only") && String(fp.chromium_screen).includes("@")) {
      const dprToken = String(fp.chromium_screen).split("@", 2)[1].split("|", 1)[0].trim();
      const dprNum = Number.parseFloat(dprToken);
      if (Number.isFinite(dprNum) && dprNum >= 0.5 && dprNum <= 4.0) {
        args.push(`--force-device-scale-factor=${dprToken}`);
      }
    }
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
  const crossOs = Boolean(targetOs && targetOs !== hostOsFamily());
  if (
    targetOs === "windows" &&
    (crossOs || fp.browser_language) &&
    caps.has("moltskin-speech-voices")
  ) {
    args.push(`--moltskin-speech-voices=${fp.browser_language || "en-US"}`);
  }
  if (options.speechFactoryOnly && caps.has("moltskin-speech-factory-only")) {
    args.push("--moltskin-speech-factory-only");
  }
  if (crossOs && targetOs === "windows") {
    if (caps.has("moltskin-font-filter")) args.push("--moltskin-font-filter=windows");
  } else if (
    caps.has("moltskin-font-filter") &&
    caps.has("moltskin-font-filter-profiles") &&
    (crossOs || options.restrictLocalFonts) &&
    ["windows", "macos", "linux", "android", "ios"].includes(targetOs)
  ) {
    args.push(`--moltskin-font-filter=${targetOs}`);
  }
  if (crossOs && caps.has("moltskin-cross-os-fonts")) {
    const crossFontsDir = resolveCrossOsFontsDir(build.binary);
    if (crossFontsDir) {
      args.push(`--moltskin-cross-os-fonts-dir=${crossFontsDir}`);
    }
  }
  if (options.restrictLocalFonts && caps.has("moltskin-disable-local-font-access")) {
    args.push("--moltskin-disable-local-font-access");
  }
  const blinkParts = [];
  if (targetOs === "android" || targetOs === "ios") {
    args.push("--touch-events=enabled", "--enable-viewport");
    blinkParts.push("primaryPointerType=2", "availablePointerTypes=2", "primaryHoverType=1", "availableHoverTypes=1");
  } else if (crossOs && targetOs === "macos") {
    args.push("--touch-events=disabled");
    blinkParts.push("primaryPointerType=4", "availablePointerTypes=4", "primaryHoverType=2", "availableHoverTypes=2");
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
  } else if (crossOs) {
    const platParts = String(fp.chromium_platform || "").split(":");
    const platArch = platParts.length >= 3 ? platParts[2] : "";
    const defGpu = defaultCrossOsGpu(targetOs, platArch);
    if (defGpu) {
      const [vendor, renderer, gpuVendor, gpuArch, glProfile] = defGpu;
      if (caps.has("moltskin-webgl-info")) {
        args.push(`--moltskin-webgl-vendor=${vendor}`);
        args.push(`--moltskin-webgl-renderer=${renderer}`);
      }
      if (caps.has("moltskin-webgpu")) {
        args.push(`--moltskin-webgpu-vendor=${gpuVendor}`);
        args.push(`--moltskin-webgpu-architecture=${gpuArch}`);
      }
      if (glProfile) {
        if (caps.has("moltskin-webgl-gpu-families")) {
          args.push(`--moltskin-webgl-profile=${glProfile}`);
        } else if (caps.has("moltskin-webgl-params") && targetOs === "windows") {
          args.push("--moltskin-webgl-profile=windows");
        }
      }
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
  if (fp.hardware_seed && caps.has("moltskin-media-devices")) {
    args.push(`--moltskin-media-devices=${resolveMediaDevicesArg(targetOs, crossOs, fp.chromium_screen, fp)}`);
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
