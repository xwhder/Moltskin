import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  _atomicSwapDirectory,
  _safeExtractArchive,
  _validateDownloadUrl,
  _withInstallLock,
} from "../src/kernels.mjs";

test("validateDownloadUrl blocks file://, http://, credentials, non-public IPs, and unofficial hosts (#371)", async () => {
  const blocked = [
    ["file:///etc/passwd", {}],
    ["http://github.com/yushui2022/Moltskin-Browser/releases/k.tar.gz", {}],
    ["https://user:pass@releases.example.com/k.tar.gz", {}],
    ["https://localhost/k.tar.gz", {}],
    ["https://127.0.0.1/k.tar.gz", {}],
    ["https://10.0.0.5/k.tar.gz", {}],
    ["https://169.254.169.254/latest/meta-data/", {}],
    ["https://192.168.1.1/k.tar.gz", {}],
    ["https://[::1]/k.tar.gz", {}],
    ["https://[fc00::1]/k.tar.gz", {}],
    ["https://[::ffff:127.0.0.1]/k.tar.gz", {}],
    ["https://[::ffff:7f00:1]/k.tar.gz", {}],
    ["https://[::ffff:169.254.169.254]/k.tar.gz", {}],
    ["https://[0:0:0:0:0:ffff:7f00:1]/k.tar.gz", {}],
    ["https://evil.example.com/kernel.tar.gz", { officialOnly: true }],
  ];
  for (const [url, opts] of blocked) {
    await assert.rejects(() => _validateDownloadUrl(url, opts), `expected rejection for ${url}`);
  }
  assert.equal(
    await _validateDownloadUrl("https://github.com/yushui2022/Moltskin-Browser/releases/download/k/k.tar.gz", {
      officialOnly: true,
    }),
    "https://github.com/yushui2022/Moltskin-Browser/releases/download/k/k.tar.gz",
  );
  assert.equal(await _validateDownloadUrl("https://93.184.216.34/k.tar.gz"), "https://93.184.216.34/k.tar.gz");
});

test("safeExtractArchive extracts clean archives and blocks traversal and absolute symlinks (#371)", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "moltskin-kern-sec-"));
  try {
    const src = path.join(base, "src");
    fs.mkdirSync(src, { recursive: true });
    fs.writeFileSync(path.join(src, "ok.txt"), "hello world");
    const goodTar = path.join(base, "good.tar.gz");
    execFileSync("tar", ["-czf", goodTar, "-C", src, "ok.txt"]);

    const stageOk = path.join(base, "stage-ok");
    fs.mkdirSync(stageOk, { recursive: true });
    _safeExtractArchive(goodTar, stageOk);
    assert.equal(fs.readFileSync(path.join(stageOk, "ok.txt"), "utf8"), "hello world");

    // Build traversal & symlink archives via Python tarfile (portable across GNU tar & bsdtar)
    const pyBin = process.platform === "win32" ? "python" : "python3";
    const travTar = path.join(base, "trav.tar.gz");
    let madeTrav = false;
    try {
      execFileSync(
        pyBin,
        [
          "-c",
          `import io, tarfile, sys
with tarfile.open(sys.argv[1], "w:gz") as tf:
    data = b"bad"
    ti = tarfile.TarInfo("../outside.txt")
    ti.size = len(data)
    tf.addfile(ti, io.BytesIO(data))`,
          travTar,
        ],
        { stdio: "ignore" },
      );
      madeTrav = fs.existsSync(travTar);
    } catch {
      madeTrav = false;
    }
    if (madeTrav) {
      const stageTrav = path.join(base, "stage-trav");
      fs.mkdirSync(stageTrav, { recursive: true });
      assert.throws(() => _safeExtractArchive(travTar, stageTrav), /Unsafe archive entry/);
    }

    const symTar = path.join(base, "sym.tar.gz");
    let madeSym = false;
    try {
      execFileSync(
        pyBin,
        [
          "-c",
          `import tarfile, sys
with tarfile.open(sys.argv[1], "w:gz") as tf:
    ti = tarfile.TarInfo("evil_link")
    ti.type = tarfile.SYMTYPE
    ti.linkname = "/etc/passwd"
    tf.addfile(ti)`,
          symTar,
        ],
        { stdio: "ignore" },
      );
      madeSym = fs.existsSync(symTar);
    } catch {
      madeSym = false;
    }
    if (madeSym) {
      const stageSym = path.join(base, "stage-sym");
      fs.mkdirSync(stageSym, { recursive: true });
      assert.throws(() => _safeExtractArchive(symTar, stageSym), /symlink/i);
    }
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }
});

test("atomicSwapDirectory replaces cleanly and rolls back on rename failure (#371)", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "moltskin-swap-"));
  try {
    const dest = path.join(base, "159.0.0.1");
    const stage = path.join(base, ".staging-159.0.0.1");
    fs.mkdirSync(dest);
    fs.writeFileSync(path.join(dest, "ver.txt"), "old");
    fs.mkdirSync(stage);
    fs.writeFileSync(path.join(stage, "ver.txt"), "new");

    _atomicSwapDirectory(stage, dest);
    assert.equal(fs.readFileSync(path.join(dest, "ver.txt"), "utf8"), "new");
    assert.equal(fs.existsSync(stage), false);
    assert.deepEqual(
      fs.readdirSync(base).filter((n) => n.startsWith(".backup-")),
      [],
    );

    // Roll back when stage does not exist
    assert.throws(() => _atomicSwapDirectory(path.join(base, "missing-stage"), dest));
    assert.equal(fs.readFileSync(path.join(dest, "ver.txt"), "utf8"), "new");
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }
});

test("withInstallLock serializes calls and clears stale dead-PID lockfiles (#371)", async () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "moltskin-lock-"));
  try {
    const lockPath = path.join(base, ".install-test.lock");
    fs.writeFileSync(lockPath, "99999999\n");

    const order = [];
    const p1 = _withInstallLock(lockPath, async () => {
      order.push("start1");
      await new Promise((r) => setTimeout(r, 40));
      order.push("end1");
    });
    await new Promise((r) => setTimeout(r, 10));
    const p2 = _withInstallLock(lockPath, async () => {
      order.push("start2");
      order.push("end2");
    });
    await Promise.all([p1, p2]);
    assert.deepEqual(order, ["start1", "end1", "start2", "end2"]);
    assert.equal(fs.existsSync(lockPath), false);
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
  }
});
