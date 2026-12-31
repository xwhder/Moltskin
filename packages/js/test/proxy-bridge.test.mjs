import assert from "node:assert/strict";
import { once } from "node:events";
import http from "node:http";
import net from "node:net";
import { test } from "node:test";

import { ProxyBridge, resolveProxy } from "../src/proxy-bridge.mjs";
import { MoltskinBrowser } from "../src/launcher.mjs";

test("an already signalled child needs no second kill or wait to release the bridge", async () => {
  let closed = 0;
  const browser = new MoltskinBrowser({
    process: { exitCode: null, signalCode: "SIGTERM", killed: false },
    bridge: { async close() { closed++; } },
  });
  assert.equal(browser.isRunning(), false);
  await browser.close();
  await browser.close();
  assert.equal(closed, 1);
});

async function start(t, server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  return server.address().port;
}

async function get(port, path, headers) {
  return new Promise((resolve, reject) => {
    const request = http.get({ host: "127.0.0.1", port, path, headers, agent: false }, (res) => {
      let text = "";
      res.on("data", (part) => { text += part; });
      res.on("end", () => resolve([res.statusCode, text]));
    });
    request.on("error", reject);
    request.setTimeout(3000, () => request.destroy(new Error("test timed out")));
  });
}

test("bridge rejects origin-form requests and strips client proxy credentials", async (t) => {
  let count = 0;
  const port = await start(t, http.createServer((req, res) => {
    count++;
    assert.equal(req.headers["proxy-authorization"], undefined);
    assert.equal(req.headers.host, "sample.test");
    res.end("OK");
  }));
  const bridge = await new ProxyBridge({ protocol: "http", host: "127.0.0.1", port }).start();
  t.after(() => bridge.close());
  assert.equal((await get(bridge.port, "/"))[0], 403);
  assert.deepEqual(await get(bridge.port, "http://sample.test/", { "proxy-authorization": "invalid" }), [200, "OK"]);
  assert.equal(count, 1);
  assert.equal((await resolveProxy("http://[::1]:8888")).proxyServer, "http://[::1]:8888");
});

test("HTTP via SOCKS uses the established tunnel for the absolute target", async (t) => {
  let host;
  const port = await start(t, net.createServer((socket) => {
    socket.once("data", () => {
      socket.write(Buffer.from([5, 0]));
      socket.once("data", (req) => {
        host = req.subarray(5, 5 + req[4]).toString();
        socket.write(Buffer.from([5, 0, 0, 1, 127, 0, 0, 1, 0, 80]));
        socket.once("data", (data) => {
          assert.match(data.toString(), /^GET \/asset HTTP\/1.1/);
          socket.end("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK");
        });
      });
    });
  }));
  const bridge = await new ProxyBridge({ protocol: "socks5", host: "127.0.0.1", port }).start();
  t.after(() => bridge.close());
  assert.deepEqual(await get(bridge.port, "http://sample.test/asset"), [200, "OK"]);
  assert.equal(host, "sample.test");
});

test("idle sockets count against the cap and closing the bridge cancels pending handshakes", async (t) => {
  let pending;
  const upstream = net.createServer((socket) => {
    pending = socket;
    socket.resume();
  });
  const port = await start(t, upstream);
  const bridge = await new ProxyBridge({ protocol: "http", host: "127.0.0.1", port }).start();
  t.after(() => bridge.close());
  const connect = () => net.createConnection(bridge.port, "127.0.0.1");
  assert.equal(bridge.server.maxConnections, 128);
  bridge.server.maxConnections = 2;
  const idle = connect();
  const client = connect();
  t.after(() => { idle.destroy(); client.destroy(); pending?.destroy(); });
  await Promise.all([once(idle, "connect"), once(client, "connect")]);
  const accepted = once(upstream, "connection");
  client.write("CONNECT sample.test:443 HTTP/1.1\r\nHost: sample.test:443\r\n\r\n");
  await accepted;
  const drop = once(bridge.server, "drop");
  const overflow = connect();
  overflow.on("error", () => {});
  await drop;
  overflow.destroy();
  assert.equal(bridge._sockets.size, 2);
  const closed = once(pending, "close");
  await bridge.close();
  await closed;
  assert.equal(bridge._sockets.size, 0);
});

test("resolveProxy normalizes socks5-tls aliases and always enables ProxyBridge", async () => {
  for (const url of [
    "socks5-tls://proxy.example.com:443",
    "socks5s://u:p@proxy.example.com:443",
    "socks5+tls://proxy.example.com",
    "socks5_tls://u:p@proxy.example.com:443#us",
  ]) {
    const { proxyServer, bridge } = await resolveProxy(url);
    try {
      assert.ok(bridge, `expected ProxyBridge for ${url}`);
      assert.equal(proxyServer, bridge.url);
      assert.equal(bridge.upstream.protocol, "socks5-tls");
      assert.equal(bridge.upstream.port, 443);
    } finally {
      if (bridge) await bridge.close();
    }
  }
});

test("resolveProxy handles raw percent signs and valid UTF-8 percent-encoding in credentials (#370)", async () => {
  const cases = [
    ["http://user:100%sure@127.0.0.1:8080", "user", "100%sure"],
    ["socks5://u%20name:p%C3%A9ss%ZZ@127.0.0.1:1080", "u name", "péss%ZZ"],
    ["http://user:100%25sure%40pw@127.0.0.1:8080", "user", "100%sure@pw"],
    ["http://user:%C3%28@127.0.0.1:8080", "user", "%C3%28"],
  ];
  for (const [url, expectedUser, expectedPass] of cases) {
    const { proxyServer, bridge } = await resolveProxy(url);
    try {
      assert.ok(bridge, `expected ProxyBridge for ${url}`);
      assert.equal(proxyServer, bridge.url);
      assert.equal(bridge.upstream.username, expectedUser, `username mismatch for ${url}`);
      assert.equal(bridge.upstream.password, expectedPass, `password mismatch for ${url}`);
    } finally {
      if (bridge) await bridge.close();
    }
  }
});
