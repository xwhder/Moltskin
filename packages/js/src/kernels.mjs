/**
 * Moltskin Chromium kernel discovery, verified HTTPS download (fail-closed SHA-256),
 * safe archive extraction, and native capability probing.
 */

import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import dns from "node:dns/promises";
import fs from "node:fs";
import https from "node:https";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CATALOG_PATH = path.resolve(__dirname, "..", "kernels_catalog.json");
const CAPABILITY_CORE = "moltskin-disable-local-font-access";
const SHA256_RE = /^[0-9a-f]{64}$/;
const MAX_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024;
const MAX_ARCHIVE_MEMBERS = 50_000;
const MAX_DOWNLOAD_BYTES = 1 * 1024 * 1024 * 1024;
const MAX_DOWNLOAD_REDIRECTS = 5;
const INSTALL_LOCK_POLL_MS = 100;
const INSTALL_LOCK_TIMEOUT_MS = 10 * 60 * 1000;

const OFFICIAL_KERNEL_EXACT_HOSTS = new Set([
  "github.com",
  "objects.githubusercontent.com",
  "release-assets.githubusercontent.com",
  "github-releases.githubusercontent.com",
]);
const OFFICIAL_KERNEL_HOST_SUFFIXES = [".githubusercontent.com"];
const BLOCKED_HOSTNAMES = new Set([
  "localhost",
  "localhost.localdomain",
  "ip6-localhost",
  "ip6-loopback",
  "metadata.google.internal",
]);
const BLOCKED_HOST_SUFFIXES = [".localhost", ".local", ".internal", ".home.arpa"];

export function platformKey() {
  if (process.platform === "darwin") {
    return process.arch === "arm64" ? "macos_arm64" : "macos_x64";
  }
  if (process.platform === "win32") {
    return "windows_x64";
  }
  return "linux_x86_64";
}

export function defaultDataDir() {
  const explicit = (process.env.MOLTSKIN_DATA_DIR || "").trim();
  if (explicit) return path.resolve(explicit.replace(/^~(?=$|[\\/])/, os.homedir()));
  if (process.platform === "darwin") {
    return path.join(os.homedir(), "Library", "Application Support", "Moltskin");
  }
  if (process.platform === "win32") {
    const base = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
    return path.join(base, "Moltskin");
  }
  const xdg = process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share");
  return path.join(xdg, "Moltskin");
}

export function kernelsDir() {
  return path.join(defaultDataDir(), "kernels");
}

export function loadCatalog() {
  const override = (process.env.MOLTSKIN_KERNELS_CATALOG_PATH || "").trim();
  const target = override || CATALOG_PATH;
  if (!fs.existsSync(target)) return [];
  const raw = JSON.parse(fs.readFileSync(target, "utf8"));
  return Array.isArray(raw.kernels) ? raw.kernels : [];
}

export function recommendedKernelVersion() {
  const catalog = loadCatalog();
  const pkey = platformKey();
  for (const item of catalog) {
    if (item.recommended && item.downloads?.[pkey]?.url) {
      return String(item.version);
    }
  }
  const rec = catalog.find((it) => it.recommended);
  if (rec) return String(rec.version);
  return catalog[0]?.version ? String(catalog[0].version) : "159.0.8154.59";
}

export function probeCapabilities(binaryPath) {
  const resolved = resolveExecutablePath(binaryPath);
  if (!fs.existsSync(resolved)) {
    throw new Error(`Chromium binary not found: ${resolved}`);
  }
  const stdout = execFileSync(resolved, ["--version", "--moltskin-capabilities"], {
    encoding: "utf8",
    timeout: 15000,
    stdio: ["ignore", "pipe", "pipe"],
  });
  const lines = stdout.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  const capabilities = new Set(lines.slice(1));
  if (!capabilities.has(CAPABILITY_CORE)) {
    throw new Error(`Binary does not report Moltskin patches (${CAPABILITY_CORE}): ${resolved}`);
  }
  const m = (lines[0] || "").match(/\b\d+(?:\.\d+){3}\b/);
  const version = m ? m[0] : (lines[0] || "").trim();
  return { binary: resolved, version, capabilities };
}

function resolveExecutablePath(p) {
  const abs = path.resolve(String(p).replace(/^~(?=$|[\\/])/, os.homedir()));
  if (process.platform === "darwin" && abs.endsWith(".app")) {
    const branded = path.join(abs, "Contents", "MacOS", "Moltskin Browser");
    if (fs.existsSync(branded)) return branded;
    return path.join(abs, "Contents", "MacOS", "Chromium");
  }
  return abs;
}

function candidateSystemBinaries() {
  const out = [];
  const envBin = (process.env.MOLTSKIN_CHROMIUM_BINARY || "").trim();
  if (envBin) out.push(resolveExecutablePath(envBin));

  if (process.platform === "darwin") {
    out.push(
      "/Applications/Moltskin.app/Contents/Resources/Moltskin Browser.app/Contents/MacOS/Moltskin Browser",
      "/Applications/Moltskin.app/Contents/Resources/Moltskin Browser.app/Contents/MacOS/Chromium",
      path.join(os.homedir(), "chromium-baseline", "src", "out", "Moltskin", "Chromium.app", "Contents", "MacOS", "Chromium"),
    );
  } else if (process.platform === "win32") {
    const localApp = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
    out.push(
      path.join(localApp, "Programs", "Moltskin", "Browser", "chrome.exe"),
      path.join(localApp, "Moltskin", "Browser", "chrome.exe"),
      path.join(localApp, "Moltskin", "Chromium", "chrome.exe"),
    );
  } else {
    out.push(
      "/opt/moltskin/browser/chrome",
      path.join(os.homedir(), "chromium-baseline", "src", "out", "MoltskinLocation", "chrome"),
    );
  }
  return out;
}

function findBinaryInDir(dir) {
  if (!fs.existsSync(dir)) return null;
  const relCandidates =
    process.platform === "darwin"
      ? [
          path.join("Moltskin Browser.app", "Contents", "MacOS", "Moltskin Browser"),
          path.join("Moltskin Browser.app", "Contents", "MacOS", "Chromium"),
          path.join("Chromium.app", "Contents", "MacOS", "Chromium"),
        ]
      : process.platform === "win32"
        ? [path.join("Browser", "chrome.exe"), "chrome.exe"]
        : [path.join("chrome", "chrome"), "chrome"];

  for (const rel of relCandidates) {
    const direct = path.join(dir, rel);
    if (fs.existsSync(direct) && fs.statSync(direct).isFile()) return direct;
  }
  // Check one subdirectory level down
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    for (const rel of relCandidates) {
      const nested = path.join(dir, entry.name, rel);
      if (fs.existsSync(nested) && fs.statSync(nested).isFile()) return nested;
    }
  }
  return null;
}

export function discoverInstalledKernels() {
  const builds = new Map();
  for (const cand of candidateSystemBinaries()) {
    if (!fs.existsSync(cand)) continue;
    try {
      const b = probeCapabilities(cand);
      if (!builds.has(b.version)) builds.set(b.version, b);
    } catch {
      // skip invalid candidate
    }
  }
  const kdir = kernelsDir();
  if (fs.existsSync(kdir)) {
    for (const entry of fs.readdirSync(kdir, { withFileTypes: true })) {
      if (!entry.isDirectory() || entry.name.startsWith(".")) continue;
      const bin = findBinaryInDir(path.join(kdir, entry.name));
      if (!bin) continue;
      try {
        const b = probeCapabilities(bin);
        if (!builds.has(b.version)) builds.set(b.version, b);
      } catch {
        // skip broken dir
      }
    }
  }
  return builds;
}

export function resolveKernel(version = "") {
  const builds = discoverInstalledKernels();
  const req = String(version || "").trim();
  if (req) {
    const exact = builds.get(req);
    if (!exact) throw new Error(`Moltskin Chromium ${req} is not installed. Run \`npx moltskin install --version ${req}\`.`);
    return exact;
  }
  const rec = recommendedKernelVersion();
  if (builds.has(rec)) return builds.get(rec);
  const versions = [...builds.keys()].sort((a, b) => {
    const pa = a.split(".").map(Number);
    const pb = b.split(".").map(Number);
    for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
      const diff = (pb[i] || 0) - (pa[i] || 0);
      if (diff !== 0) return diff;
    }
    return 0;
  });
  if (versions.length > 0) return builds.get(versions[0]);
  throw new Error("No Moltskin Chromium kernel installed. Run `npx moltskin install` or set MOLTSKIN_CHROMIUM_BINARY.");
}

function isOfficialKernelHost(host) {
  const h = String(host || "").trim().toLowerCase().replace(/\.$/, "");
  if (OFFICIAL_KERNEL_EXACT_HOSTS.has(h)) return true;
  return OFFICIAL_KERNEL_HOST_SUFFIXES.some((suffix) => h.endsWith(suffix));
}

function ipv4ToInt(ip) {
  const parts = ip.split(".").map((n) => Number.parseInt(n, 10));
  if (parts.length !== 4 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) return null;
  return ((parts[0] << 24) | (parts[1] << 16) | (parts[2] << 8) | parts[3]) >>> 0;
}

function expandIpv6(raw) {
  let addr = raw.toLowerCase();
  const tailV4 = addr.match(/^(.*:)(\d{1,3}(?:\.\d{1,3}){3})$/);
  if (tailV4) {
    const v4 = ipv4ToInt(tailV4[2]);
    if (v4 === null) return null;
    const hi = ((v4 >>> 16) & 0xffff).toString(16);
    const lo = (v4 & 0xffff).toString(16);
    addr = `${tailV4[1]}${hi}:${lo}`;
  }
  const halves = addr.split("::");
  if (halves.length > 2) return null;
  const left = halves[0] ? halves[0].split(":") : [];
  const right = halves.length === 2 && halves[1] ? halves[1].split(":") : [];
  const missing = 8 - left.length - right.length;
  if ((halves.length === 1 && missing !== 0) || missing < 0) return null;
  const groups = halves.length === 2 ? [...left, ...Array(missing).fill("0"), ...right] : left;
  if (groups.length !== 8) return null;
  const nums = groups.map((g) => Number.parseInt(g, 16));
  if (nums.some((n) => !Number.isInteger(n) || n < 0 || n > 0xffff)) return null;
  return nums;
}

function isBlockedIp(rawIp) {
  const clean = String(rawIp || "").trim().toLowerCase().replace(/^\[|\]$/g, "");
  if (!clean) return true;
  const ipVer = net.isIP(clean);
  if (ipVer === 4) {
    const val = ipv4ToInt(clean);
    if (val === null) return true;
    const inCidr = (base, bits) => {
      const mask = bits === 0 ? 0 : (0xffffffff << (32 - bits)) >>> 0;
      return (val & mask) === (ipv4ToInt(base) & mask);
    };
    return (
      inCidr("0.0.0.0", 8) ||
      inCidr("10.0.0.0", 8) ||
      inCidr("100.64.0.0", 10) ||
      inCidr("127.0.0.0", 8) ||
      inCidr("169.254.0.0", 16) ||
      inCidr("172.16.0.0", 12) ||
      inCidr("192.0.0.0", 24) ||
      inCidr("192.0.2.0", 24) ||
      inCidr("192.168.0.0", 16) ||
      inCidr("198.18.0.0", 15) ||
      inCidr("198.51.100.0", 24) ||
      inCidr("203.0.113.0", 24) ||
      inCidr("224.0.0.0", 4) ||
      inCidr("240.0.0.0", 4)
    );
  }
  if (ipVer === 6) {
    const hextets = expandIpv6(clean);
    if (!hextets) return true;
    const allZero = hextets.every((h) => h === 0);
    const isLoopback = hextets.slice(0, 7).every((h) => h === 0) && hextets[7] === 1;
    if (allZero || isLoopback) return true;
    // IPv4-mapped IPv6 (::ffff:a.b.c.d or ::ffff:xxxx:yyyy)
    const isV4Mapped = hextets.slice(0, 5).every((h) => h === 0) && hextets[5] === 0xffff;
    if (isV4Mapped) {
      const a = (hextets[6] >>> 8) & 0xff;
      const b = hextets[6] & 0xff;
      const c = (hextets[7] >>> 8) & 0xff;
      const d = hextets[7] & 0xff;
      return isBlockedIp(`${a}.${b}.${c}.${d}`);
    }
    const first = hextets[0];
    // fc00::/7 (ULA), fe80::/10 (link-local), ff00::/8 (multicast), 2001:db8::/32 (doc)
    if ((first & 0xfe00) === 0xfc00) return true;
    if ((first & 0xffc0) === 0xfe80) return true;
    if ((first & 0xff00) === 0xff00) return true;
    if (first === 0x2001 && hextets[1] === 0x0db8) return true;
    return false;
  }
  return true;
}

async function validateDownloadUrl(url, { officialOnly = false } = {}) {
  const clean = String(url || "").trim();
  if (!clean) throw new Error("Kernel download URL cannot be empty");
  let parsed;
  try {
    parsed = new URL(clean);
  } catch {
    throw new Error(`Invalid kernel download URL: ${clean}`);
  }
  if (parsed.protocol !== "https:") {
    throw new Error(`Unsupported download protocol: ${parsed.protocol} (only https: is allowed)`);
  }
  if (parsed.username || parsed.password) {
    throw new Error("Kernel download URL must not embed credentials");
  }
  const host = parsed.hostname.trim().toLowerCase().replace(/^\[|\]$/g, "").replace(/\.$/, "");
  if (!host) throw new Error("Kernel download URL is missing a valid host");
  if (BLOCKED_HOSTNAMES.has(host) || BLOCKED_HOST_SUFFIXES.some((sfx) => host.endsWith(sfx))) {
    throw new Error(`Kernel download host is not allowed: ${host}`);
  }
  if (officialOnly) {
    if (!isOfficialKernelHost(host)) {
      throw new Error(`Official kernel download host is not allowed: ${host}`);
    }
    return clean;
  }
  if (net.isIP(host)) {
    if (isBlockedIp(host)) {
      throw new Error(`Kernel download target IP must be publicly routable: ${host}`);
    }
    return clean;
  }
  let addrs;
  try {
    addrs = await dns.lookup(host, { all: true });
  } catch {
    // Leave DNS lookup failures to HTTPS request (e.g. proxy environments).
    return clean;
  }
  for (const entry of addrs) {
    if (isBlockedIp(entry.address)) {
      throw new Error(`Kernel download host ${host} resolved to a blocked non-public IP (${entry.address})`);
    }
  }
  return clean;
}

async function downloadWithSha256(url, destFile, onProgress, { officialOnly = false, redirectsLeft = MAX_DOWNLOAD_REDIRECTS } = {}) {
  const validatedUrl = await validateDownloadUrl(url, { officialOnly });
  return new Promise((resolve, reject) => {
    const req = https.get(validatedUrl, { headers: { "User-Agent": "Moltskin-JS/1.0" } }, (res) => {
      const status = res.statusCode || 0;
      if ([301, 302, 303, 307, 308].includes(status) && res.headers.location) {
        res.resume();
        if (redirectsLeft <= 0) {
          reject(new Error("Too many HTTP redirects while downloading kernel"));
          return;
        }
        let nextUrl;
        try {
          nextUrl = new URL(res.headers.location, validatedUrl).toString();
        } catch {
          reject(new Error("Invalid redirect URL while downloading kernel"));
          return;
        }
        downloadWithSha256(nextUrl, destFile, onProgress, {
          officialOnly,
          redirectsLeft: redirectsLeft - 1,
        }).then(resolve, reject);
        return;
      }
      if (status !== 200) {
        res.resume();
        reject(new Error(`Kernel download failed with HTTP ${status} (${validatedUrl})`));
        return;
      }
      const total = Number(res.headers["content-length"] || 0);
      if (Number.isFinite(total) && total > MAX_DOWNLOAD_BYTES) {
        res.destroy();
        reject(new Error("Kernel archive exceeds maximum allowed download size"));
        return;
      }
      let downloaded = 0;
      let aborted = false;
      const hash = crypto.createHash("sha256");
      const ws = fs.createWriteStream(destFile);
      res.on("data", (chunk) => {
        if (aborted) return;
        downloaded += chunk.length;
        if (downloaded > MAX_DOWNLOAD_BYTES) {
          aborted = true;
          res.destroy();
          ws.destroy();
          reject(new Error("Kernel archive exceeds maximum allowed download size"));
          return;
        }
        hash.update(chunk);
        if (onProgress) onProgress("downloading", downloaded, total);
      });
      res.on("error", (err) => {
        ws.destroy();
        if (!aborted) reject(err);
      });
      ws.on("error", (err) => {
        res.destroy();
        if (!aborted) reject(err);
      });
      ws.on("finish", () => {
        if (!aborted) resolve(hash.digest("hex"));
      });
      res.pipe(ws);
    });
    req.on("error", reject);
    req.setTimeout(60000, () => {
      req.destroy(new Error("Kernel download timed out"));
    });
  });
}

function assertSafeArchivePath(rawName) {
  if (!rawName || rawName.includes("\0")) {
    throw new Error(`Unsafe archive entry blocked: ${JSON.stringify(rawName)}`);
  }
  const norm = rawName.replace(/\\/g, "/");
  if (norm.startsWith("/") || /^[A-Za-z]:/.test(norm) || norm.split("/").includes("..")) {
    throw new Error(`Unsafe archive entry blocked: ${rawName}`);
  }
  return norm.replace(/\/+$/, "");
}

function parseVerboseTarSize(line) {
  const cols = line.trim().split(/\s+/);
  // GNU tar: perms uid/gid size date time name ...
  if (cols.length >= 6 && cols[1].includes("/") && /^\d+$/.test(cols[2])) {
    return Number.parseInt(cols[2], 10);
  }
  // bsdtar: perms nlink uid gid size month day time/year name ...
  if (cols.length >= 8 && /^\d+$/.test(cols[4])) {
    return Number.parseInt(cols[4], 10);
  }
  return 0;
}

function assertSafeLinkTarget(entryName, linkTarget, stageResolved) {
  if (!linkTarget || linkTarget.includes("\0")) {
    throw new Error(`Unsafe symlink/hardlink target blocked: ${entryName} -> ${linkTarget}`);
  }
  const normTarget = linkTarget.replace(/\\/g, "/");
  if (normTarget.startsWith("/") || /^[A-Za-z]:/.test(normTarget)) {
    throw new Error(`Absolute symlink/hardlink blocked in kernel archive: ${entryName} -> ${linkTarget}`);
  }
  const entryPath = path.resolve(stageResolved, entryName);
  const resolved = path.resolve(path.dirname(entryPath), normTarget);
  if (resolved !== stageResolved && !resolved.startsWith(stageResolved + path.sep)) {
    throw new Error(`Symlink/hardlink escape blocked in kernel archive: ${entryName} -> ${linkTarget}`);
  }
}

function assertSafeExtractedTree(stageDir) {
  const stageResolved = path.resolve(stageDir);
  let totalBytes = 0;
  let count = 0;
  const stack = [stageResolved];
  while (stack.length > 0) {
    const dir = stack.pop();
    for (const entry of fs.readdirSync(dir)) {
      count++;
      if (count > MAX_ARCHIVE_MEMBERS) {
        throw new Error("Kernel archive exceeds maximum allowed entry count");
      }
      const full = path.join(dir, entry);
      const st = fs.lstatSync(full);
      if (st.isSymbolicLink()) {
        const target = fs.readlinkSync(full);
        assertSafeLinkTarget(path.relative(stageResolved, full), target, stageResolved);
      } else if (st.isDirectory()) {
        stack.push(full);
      } else if (st.isFile()) {
        totalBytes += st.size;
        if (totalBytes > MAX_EXTRACTED_BYTES) {
          throw new Error("Kernel archive exceeds maximum allowed uncompressed size");
        }
      } else {
        throw new Error(`Unsupported special file in kernel archive: ${path.relative(stageResolved, full)}`);
      }
    }
  }
}

function safeExtractArchive(archivePath, stageDir) {
  const lower = archivePath.toLowerCase();
  const isTarGz = lower.endsWith(".tar.gz") || lower.endsWith(".tgz");
  const isZip = lower.endsWith(".zip");
  if (!isTarGz && !isZip) {
    throw new Error(`Unsupported kernel archive format: ${path.basename(archivePath)}`);
  }
  const tarEnv = { ...process.env, LC_ALL: "C", LANG: "C" };
  const listArgs = isTarGz ? ["-tzf", archivePath] : ["-tf", archivePath];
  const verboseArgs = isTarGz ? ["-tvzf", archivePath] : ["-tvf", archivePath];
  const stageResolved = path.resolve(stageDir);

  const plainLines = execFileSync("tar", listArgs, {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
    env: tarEnv,
  })
    .split(/\r?\n/)
    .filter((ln) => ln.trim().length > 0);

  if (plainLines.length > MAX_ARCHIVE_MEMBERS) {
    throw new Error("Kernel archive exceeds maximum allowed entry count");
  }
  const entryNames = plainLines.map((raw) => assertSafeArchivePath(raw.trim()));

  const verboseLines = execFileSync("tar", verboseArgs, {
    encoding: "latin1",
    maxBuffer: 64 * 1024 * 1024,
    env: tarEnv,
  })
    .split(/\r?\n/)
    .filter((ln) => ln.trim().length > 0);

  let declaredBytes = 0;
  const linkPrefixes = [];
  for (let i = 0; i < verboseLines.length; i++) {
    const line = verboseLines[i];
    const kind = line[0];
    const name = entryNames[i] || "";
    if (["c", "b", "p", "s"].includes(kind)) {
      throw new Error(`Special archive entry blocked: ${name || line}`);
    }
    if (kind === "l" || kind === "h") {
      const marker = kind === "l" ? " -> " : " link to ";
      const idx = line.indexOf(marker);
      if (idx === -1) {
        throw new Error(`Unparseable symlink/hardlink entry blocked: ${name || line}`);
      }
      const target = line.slice(idx + marker.length).trim();
      assertSafeLinkTarget(name, target, stageResolved);
      if (kind === "l" && name) linkPrefixes.push(name + "/");
    } else if (kind === "-") {
      declaredBytes += parseVerboseTarSize(line);
      if (declaredBytes > MAX_EXTRACTED_BYTES) {
        throw new Error("Kernel archive exceeds maximum allowed uncompressed size");
      }
    }
  }
  for (const name of entryNames) {
    if (linkPrefixes.some((pfx) => name.startsWith(pfx))) {
      throw new Error(`Archive member traverses symlink blocked: ${name}`);
    }
  }

  const extractArgs = isTarGz ? ["-xzf", archivePath, "-C", stageDir] : ["-xf", archivePath, "-C", stageDir];
  execFileSync("tar", extractArgs, { stdio: "ignore", env: tarEnv });
  assertSafeExtractedTree(stageDir);
}

function isPidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err?.code === "EPERM";
  }
}

async function withInstallLock(lockPath, fn) {
  fs.mkdirSync(path.dirname(lockPath), { recursive: true });
  const deadline = Date.now() + INSTALL_LOCK_TIMEOUT_MS;
  let fd = null;
  while (fd === null) {
    try {
      fd = fs.openSync(lockPath, "wx", 0o600);
      fs.writeFileSync(fd, `${process.pid}\n`, "utf8");
    } catch (err) {
      if (err?.code !== "EEXIST") throw err;
      try {
        const rawPid = fs.readFileSync(lockPath, "utf8").trim();
        const ownerPid = Number.parseInt(rawPid, 10);
        const st = fs.statSync(lockPath);
        const ageMs = Date.now() - st.mtimeMs;
        if ((Number.isInteger(ownerPid) && !isPidAlive(ownerPid)) || (!rawPid && ageMs > 5000)) {
          fs.rmSync(lockPath, { force: true });
          continue;
        }
      } catch {
        continue;
      }
      if (Date.now() >= deadline) {
        throw new Error(`Timed out waiting for kernel install lock: ${lockPath}`);
      }
      await new Promise((r) => setTimeout(r, INSTALL_LOCK_POLL_MS));
    }
  }
  try {
    return await fn();
  } finally {
    try {
      fs.closeSync(fd);
    } catch {
      // ignore
    }
    try {
      fs.rmSync(lockPath, { force: true });
    } catch {
      // ignore
    }
  }
}

function atomicSwapDirectory(stageDir, destDir) {
  const parent = path.dirname(destDir);
  const tag = `${process.pid}-${crypto.randomBytes(6).toString("hex")}`;
  const backupDir = path.join(parent, `.backup-${path.basename(destDir)}-${tag}`);
  const hadExisting = fs.existsSync(destDir);
  if (hadExisting) {
    fs.renameSync(destDir, backupDir);
  }
  try {
    fs.renameSync(stageDir, destDir);
  } catch (err) {
    if (hadExisting && fs.existsSync(backupDir) && !fs.existsSync(destDir)) {
      try {
        fs.renameSync(backupDir, destDir);
      } catch {
        // preserve original swap error
      }
    }
    throw err;
  }
  if (hadExisting) {
    try {
      fs.rmSync(backupDir, { recursive: true, force: true });
    } catch {
      // best effort cleanup of replaced directory
    }
  }
}

export async function installKernel(version = "", options = {}) {
  const targetVer = String(version || "").trim() || recommendedKernelVersion();
  const force = Boolean(options.force);
  const showProgress = options.showProgress !== false;

  if (!force) {
    try {
      return resolveKernel(targetVer);
    } catch {
      // proceed with download
    }
  }

  const pkey = platformKey();
  const entry = loadCatalog().find((it) => String(it.version) === targetVer);
  if (!entry) {
    throw new Error(`Chromium ${targetVer} is not in Moltskin's kernel catalog.`);
  }
  const meta = entry.downloads?.[pkey] || {};
  const url = String(options.downloadUrl || meta.url || "").trim();
  const expectedSha = String(options.sha256 || meta.sha256 || "").trim().toLowerCase();
  const officialOnly = !options.downloadUrl && !String(process.env.MOLTSKIN_KERNELS_CATALOG_PATH || "").trim();

  if (!url) {
    throw new Error(`No prebuilt Chromium ${targetVer} archive is published yet for ${pkey}.`);
  }
  if (!SHA256_RE.test(expectedSha)) {
    throw new Error("A valid 64-character SHA-256 digest is required (fail-closed verification).");
  }
  await validateDownloadUrl(url, { officialOnly });

  const kdir = kernelsDir();
  fs.mkdirSync(kdir, { recursive: true });
  const lockPath = path.join(kdir, `.install-${targetVer}.lock`);

  return withInstallLock(lockPath, async () => {
    if (!force) {
      try {
        return resolveKernel(targetVer);
      } catch {
        // another process did not complete install
      }
    }

    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), `moltskin-kernel-${targetVer}-`));
    // Stage on the same filesystem as kernelsDir() so the final swap is atomic.
    const stageDir = path.join(kdir, `.staging-${targetVer}-${process.pid}-${crypto.randomBytes(6).toString("hex")}`);
    fs.mkdirSync(stageDir, { recursive: true });
    try {
      const fileName = path.basename(new URL(url).pathname) || `moltskin-kernel-${targetVer}.tar.gz`;
      const archivePath = path.join(tmpDir, fileName);

      if (showProgress) {
        process.stderr.write(`[moltskin] Installing Chromium ${targetVer} for ${pkey}...\n`);
      }
      const actualSha = await downloadWithSha256(
        url,
        archivePath,
        (_stage, done, total) => {
          if (!showProgress) return;
          const doneMb = (done / (1024 * 1024)).toFixed(1);
          if (total > 0) {
            const totMb = (total / (1024 * 1024)).toFixed(1);
            const pct = ((done / total) * 100).toFixed(1).padStart(5, " ");
            process.stderr.write(`\r[moltskin] Downloading: ${pct}% (${doneMb} / ${totMb} MB)`);
          } else {
            process.stderr.write(`\r[moltskin] Downloading: ${doneMb} MB`);
          }
        },
        { officialOnly },
      );

      if (showProgress) process.stderr.write("\n[moltskin] Verifying SHA-256 digest...\n");
      if (actualSha.toLowerCase() !== expectedSha) {
        throw new Error(`SHA-256 mismatch for ${targetVer}: expected ${expectedSha.slice(0, 12)}..., got ${actualSha.slice(0, 12)}...`);
      }

      if (showProgress) process.stderr.write("[moltskin] Extracting & probing native capabilities...\n");
      safeExtractArchive(archivePath, stageDir);

      const bin = findBinaryInDir(stageDir);
      if (!bin) {
        throw new Error("Extracted kernel archive did not contain a Chromium binary.");
      }
      const probed = probeCapabilities(bin);
      if (probed.version !== targetVer) {
        throw new Error(`Kernel version mismatch: expected ${targetVer}, probed ${probed.version}`);
      }

      const destDir = path.join(kdir, targetVer);
      atomicSwapDirectory(stageDir, destDir);

      if (showProgress) {
        process.stderr.write(`[moltskin] Chromium ${probed.version} ready (${probed.capabilities.size} capabilities).\n`);
      }
      return resolveKernel(targetVer);
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
      fs.rmSync(stageDir, { recursive: true, force: true });
    }
  });
}

export async function ensureKernel(version = "", options = {}) {
  const autoInstall = options.autoInstall !== false;
  try {
    return resolveKernel(version);
  } catch (err) {
    if (!autoInstall) throw err;
  }
  return installKernel(version, options);
}

export {
  atomicSwapDirectory as _atomicSwapDirectory,
  safeExtractArchive as _safeExtractArchive,
  validateDownloadUrl as _validateDownloadUrl,
  withInstallLock as _withInstallLock,
};
