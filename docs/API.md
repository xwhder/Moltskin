# Moltskin API

Base URL: `http://127.0.0.1:8765/api/v1`
Auth: `Authorization: Bearer <token>`, token stored in `data/api.token`.

Interactive OpenAPI docs: <http://127.0.0.1:8765/docs>

---

## Health and engine

```bash
curl http://127.0.0.1:8765/api/v1/health
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/api/v1/engine
```

`data.chromium` reports `available`, `version` and a diagnostic `message` when the local Moltskin build cannot run. Set `MOLTSKIN_CHROMIUM_BINARY` before starting the service to select a custom build path.

## Profiles

| Method | Path | Description |
|---|---|---|
| GET | `/profiles` | List; `status`, `q`, `field`, `op`, `tag`, `group_id`, `sort`, `order`, `page`, `page_size` |
| POST | `/profiles` | Create |
| GET | `/profiles/{id}` | Detail with `fingerprint_preview` |
| PATCH | `/profiles/{id}` | Update metadata or settings for the selected engine |
| POST | `/profiles/{id}/trash` | Move a stopped profile to the recycle bin |
| GET | `/trash/profiles` | List recycled profiles, newest first |
| POST | `/trash/profiles/{id}/restore` | Restore a recycled profile |
| DELETE | `/trash/profiles/{id}` | Permanently delete a recycled profile and its data |
| GET | `/trash/profile-cleanups` | Pending local directory removals from direct or batch deletion |
| POST | `/profiles/{id}/cleanup/{cleanup_id}` | Retry only the recorded directory removal |
| DELETE | `/profiles/{id}?delete_data=true` | Permanently delete an active-list entry (without the flag, keep the directory) |
| POST | `/profiles/{id}/duplicate` | Duplicate with a new fingerprint |
| POST | `/profiles/{id}/reset-fingerprint` | New fingerprint, keep cookies |
| POST | `/profiles/{id}/launch` | Launch |
| POST | `/profiles/{id}/stop` | Stop |
| GET | `/profiles/{id}/status` | Live status |
| POST | `/profiles/{id}/verify` | Consistency checks |
| POST | `/profiles/{id}/self-test` | CreepJS screenshot |
| POST | `/profiles/batch` | Batch action |

### List filters

| Param | Values | Notes |
|---|---|---|
| `q` | string | Keyword |
| `field` | `all` `name` `remark` `proxy` `group` | Which column the keyword applies to |
| `op` | `contains` `not_contains` `equals` | Comparison |
| `status` | `running` `ready` `crashed` `opened` `unopened` `stopped` | `stopped` = not running |
| `group_id` | id or `__none__` | Un-grouped environments |
| `tag` | string | Exact tag match |
| `sort` | `last_opened` `created_at` `name` `status` `open_count` | Default `last_opened` |
| `order` | `asc` `desc` | Default `desc` |
| `status_only` | `true` or `false` | Return only `id`, `status`, and `updated_at` per visible profile. Pagination, filters and profile permissions still apply. This read uses stored status and does not trigger process cleanup. |

```bash
# environments opened at least once, newest first, page 2
curl -G .../profiles -H "Authorization: Bearer $TOKEN" \
  -d status=opened -d sort=last_opened -d page=2 -d page_size=20

# names containing "shop", excluding test accounts elsewhere
curl -G .../profiles -H "Authorization: Bearer $TOKEN" \
  -d q=shop -d field=name -d op=contains
```

### Create

Omitting `engine` selects Camoufox, including for profiles saved before dual-engine support. To create a Chromium profile, send `{"name":"local-preview","engine":"chromium","local_fonts":"restricted"}`. Supported font policies are `standard` (default, follows site permissions) and `restricted` (empty local font list). Each profile keeps its engine for its lifetime. Close a Chromium profile before changing its font or media capture policy. The usual launch, stop and status endpoints apply.

Chromium profiles also accept `media_capture`. The default `standard` follows site permissions. Set `blocked` to deny camera and microphone capture, including requests from previously authorized sites. This preference is retained by profile duplication and configuration export/import. `GET /engine` reports `chromium.supports_media_capture_policy`. Launching a blocked profile on a build without this capability returns HTTP 503.

Chromium accepts four `geolocation` settings. `standard` follows site permissions. `blocked` denies site geolocation queries and watches, including previously authorized sites. `auto` uses coordinates resolved for the profile's proxy. When coordinates are unavailable, the browser denies geolocation for that session. If the build cannot enforce that denial, launch fails. `custom` requires both latitude and longitude. Close the profile before editing this setting. `GET /engine` reports the selected build's geolocation capabilities.

Chromium profiles accept `hardware_reporting` values `standard` (default) and `limited`. The latter caps reported logical processors at 4 and approximate device memory at 4 GiB, including opted-in memory Client Hints. Close the window before editing this policy. Check `supports_hardware_reporting_policy` on the selected build in `GET /engine`. A profile export containing this restriction uses format version 10.

Chromium profiles accept independent `canvas_readback` and `webgl_debug_info` settings. Both default to `standard`. Set `canvas_readback` to `blocked` to restrict 2D pixel reads and 2D canvas image export. Set `webgl_debug_info` to `blocked` to disable the WebGL debug renderer info extension while keeping WebGL drawing available. The matching capability fields in `GET /engine` are `supports_canvas_readback_policy` and `supports_webgl_debug_info_policy`, on both the default build and each installed version. A restricted profile requires a compatible build. Close the profile before changing either setting.

Each Chromium profile can set `browser_language` (preferred language for websites, the HTTP `Accept-Language` header, `navigator.language`, the renderer ICU default locale used by `Intl`, and the generated speech-synthesis voice list), `browser_timezone` (IANA time zone), and `browser_window_size` (initial outer width and height). For example, use `"ja-JP"`, `"Asia/Tokyo"`, and `"1280x800"`. The lists at `GET /engine` are `chromium.browser_languages`, `chromium.browser_timezones`, and `chromium.browser_window_sizes`. The Windows speech list is applied only for a cross-OS Windows platform preset; same-OS, macOS/Linux, or empty platform keeps the host voice list. Omitting a field on PATCH preserves its value. Sending an empty string restores the browser default. Close a running profile before changing these settings.

Each Chromium profile can set `chromium_screen` to a preset in `WIDTHxHEIGHTxDEPTH@DPR` form, for example `"1920x1080x24@1.25"`. The launcher appends a platform-appropriate work area (`|AVAILWIDTHxAVAILHEIGHT`): Windows/Linux taskbar, macOS menu bar and Dock; the kernel also accepts an explicit `|` suffix. It synchronizes `screen.width`, `screen.height`, `screen.availWidth`, `screen.availHeight`, `screen.colorDepth`, `devicePixelRatio`, and the `device-width`, `device-height` and `resolution` media queries. Read the accepted values from `chromium.chromium_screen_presets` at `GET /engine`. The window's outer size remains independent through `browser_window_size`. A profile export containing this setting uses format version 11.

`chromium_platform` selects a host platform preset in `platform:version:architecture` form, for example `"windows:10.0.0:x86_64"`. A Windows platform preset enables the CSS font-family allowlist only when it differs from the host OS, replacing macOS-only families with generic fallbacks. It synchronizes `navigator.platform`, the default User-Agent's OS token, `navigator.userAgentData.platform`, the high-entropy `architecture`, `bitness` and `platformVersion` values, and the corresponding HTTP `Sec-CH-UA-*` headers. Read the accepted values from `chromium.chromium_platform_presets` at `GET /engine`. A cross-OS Windows platform preset also applies a stable WebGL parameter and extension profile when `chromium_webgl` is set; same-OS profiles keep the host WebGL parameters. A custom `chromium_user_agent` still takes precedence for the UA string, while Client Hints follow the platform preset. A profile export containing this setting uses format version 12.

`chromium_webgl` selects a graphics preset from `chromium.chromium_webgl_presets` at `GET /engine`. Each preset is encoded as `label|vendor|renderer`; the label is for display, while the last two fields replace the values returned by `UNMASKED_VENDOR_WEBGL` and `UNMASKED_RENDERER_WEBGL`. Masked `VENDOR` and `RENDERER` values stay `WebKit` and `WebKit WebGL`, matching Chromium. If `webgl_debug_info` is `blocked`, the extension remains unavailable and no values are exposed. A profile export containing this setting uses format version 13.

`chromium_canvas_noise` is a boolean, default `false`. When true, the profile receives a stable seed derived from its profile id. Canvas 2D `getImageData`, `toDataURL` and `toBlob` results, plus WebGL `readPixels` and canvas exports, get deterministic +/-1 noise in the color channels; alpha is unchanged. Single-pixel 2D readbacks are left untouched to avoid common noise probes; larger readbacks remain noised. The same profile produces the same pattern across launches, while a duplicated or newly imported profile gets a different pattern. Check `supports_canvas_noise_policy` at `GET /engine`; a profile with noise enabled requires a compatible build. A profile export containing this setting uses format version 14.

`chromium_audio_noise` is a boolean, default `false`. When true, the profile gets a separate stable seed. `OfflineAudioContext` render results and buffers returned by `decodeAudioData` receive deterministic +/-0.0001 sample perturbation. `AnalyserNode` readbacks are also perturbed: float frequency data by +/-0.01 dB, byte frequency and byte time-domain data by +/-1, and float time-domain data by +/-0.0001. The changes are inaudible but alter float and quantized fingerprint hashes. The seed is stable per profile and differs from the Canvas seed. Check `supports_audio_noise_policy` at `GET /engine`. A profile export containing this setting uses format version 15.

`chromium_user_agent` sets the HTTP User-Agent and `navigator.userAgent` for one Chromium profile. Set it to an empty string to use the selected build's default. A custom value accepts up to 512 printable ASCII characters with no leading or trailing spaces. Close the window before editing this field and relaunch to apply it. Omitting it on PATCH preserves the saved value. The local `/runtime.html` report shows the request header received by the service alongside the string read by the page.

`chromium_version` pins a profile to an installed build. An empty string follows the host default. `GET /engine` reports the default in `chromium.version` and the installed choices in `chromium.installed_versions`, each with its full version and permission capabilities. The host OS and architecture are available as `chromium.host_os` and `chromium.host_arch`. An unavailable pinned version produces an error at launch. A profile already used by a newer major version requires that major or a later one.

Chromium profiles also accept `chromium_mute_audio` (default `false`), `chromium_renderer_limit` (soft limit on the number of renderer processes), and `chromium_js_heap_mb` (V8 old-generation heap limit in MiB). Zero restores Chromium's default for either limit. Read the supported nonzero values from `chromium.chromium_renderer_limits` and `chromium.chromium_js_heap_limits` at `GET /engine`. The local `/runtime.html` page shows measurements from the window that opens it.

Profiles accept `startup_page` and `block_images` on creation and update. Changes take effect at the next launch. `startup_page` accepts the following values.

| Value | First tab |
|-------|-----------|
| `default` | Camoufox follows the global manager setting. Headed Chromium opens the session's window workbench when both `MOLTSKIN_OPEN_MANAGER` and the global `open_manager_on_launch` setting allow it. Otherwise Chromium opens a blank tab. |
| `dashboard` | Open the local dashboard home on the configured service port. Hosts with `MOLTSKIN_OPEN_MANAGER=0` open a blank tab. |
| `blank` | Open a blank tab in either engine. |

`block_images` defaults to `false`. Set it to `true` to disable page image loading. Existing profiles keep `default` and continue loading images. Both preferences travel with configuration exports and duplicates.

The Chromium workbench URL is scoped to one active session. It displays the window's own environment metadata and reads platform hints and the User-Agent in the viewing browser. The browser asks IPinfo for its exit IP. If that fails, it asks ipify for its address and posts the resulting public IP to the session URL's `/location` endpoint for an optional lookup in the host's installed geolocation database. IP geolocation and the browser's configured time zone are displayed separately.

```bash
curl -X POST http://127.0.0.1:8765/api/v1/profiles \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "shop-ph-01",
    "os": "windows",
    "proxy_id": "px_...",
    "tags": ["ph", "shop"],
    "remark": ""
  }'
```

A fingerprint preset is generated immediately and reused on every launch.

### Local platform compatibility preview

Chromium profiles accept `preview_platform` (Windows, macOS, Linux), `preview_architecture` (arm64 or x86_64) and `preview_platform_version` (one to three dot-separated numeric components of up to five digits each). All three default to empty. The editor reads platform and architecture choices from `chromium.preview_platforms` and `chromium.preview_architectures` in the engine response.

An authenticated `POST /api/v1/chromium/platform-preview` accepts these three optional values and an optional installed `chromium_version`. It runs a fresh offline diagnostics document and returns its observed UA Client Hints as `data.platform`, `data.platform_version`, `data.architecture`, and `data.bitness`. An empty version follows the native value when the selected platform matches the host, and yields an empty reading when switching to another platform. Working windows use their ordinary browser launch settings independently of the preview.

### Launch / stop

Profiles return `browser_version`, the engine version recorded at their last successful launch.
Session records carry the version for that particular run. Both can be `null` for historical data.
Copies and imported configurations start with an empty launch history.
The launch response and the status of an active session also include its `browser_version`.
With no active session the status endpoint returns `null` for this field.

```bash
curl -X POST .../profiles/pf_.../launch -H "Authorization: Bearer $TOKEN"
curl -X POST .../profiles/pf_.../stop   -H "Authorization: Bearer $TOKEN"
```

The stop response reports the saved session state. After a service restart, Moltskin checks process ownership before stopping a browser and uses the Camoufox runner's recorded outcome when available. If a Chromium process ended while its supervisor was offline, session history reports `stopped` with `EXIT_UNCONFIRMED` because its exit code was unavailable.

### Verify

```bash
curl -X POST .../profiles/pf_.../verify -H "Authorization: Bearer $TOKEN"
```

For a Camoufox profile, `data.measured_at` is the UTC time of the most recent launch sample that matches the current profile settings. A new profile or one with changed settings can have a null timestamp. Start the environment to collect a new sample. Rechecking the report reads the saved sample and reruns the existing proxy check if a proxy is bound.

Each item in `checks` identifies its source. A `runtime` row contains the saved preset value in `expected` and the value read on a blank page in `observed`. Its `status` is `match`, `mismatch` or `unverified`. A missing value gives `ok: null`. For example, a CPU row with `expected: 4` and `observed: 18` has `status: "mismatch"` and `ok: false`. The other sources are `configuration` for saved settings and `proxy` for the proxy check. The overall `data.ok` is true only when every row passes.

### Self-test

With automatic geolocation, a profile uses saved exit coordinates or the offline lookup for its proxy exit IP. If neither is available, normal sessions and self-tests deny geolocation, including for origins with an existing grant.

In WebRTC proxy mode, a known IPv6 exit restricts ICE to actual TURN allocations. Sites without a usable TURN service receive no relay candidate. An IPv4 candidate displaying the configured exit address does not verify the network route.

```bash
curl -X POST .../profiles/pf_.../self-test -H "Authorization: Bearer $TOKEN"
```

Returns `image_url` (`/selftest/<file>.png`), extracted CreepJS text and timestamp.
The profile must be stopped.

### Recycle bin

Moving a profile to the bin keeps its data directory, settings and session history.
The profile disappears from the active list, exports and scheduled targets until restored.
There is no automatic expiry. The list endpoint returns `id`, `name`, `engine`,
`trashed_at` and `purge_started` for each entry.

Restoring returns the standard profile detail with the same ID. If another environment
has taken the name, the restored one gets a numbered suffix such as ` (2)`. Group,
proxy and extension assignments are restored when their referenced records still
exist. Restoring respects the active profile limit. A database-only backup restored
on another machine can recover the settings and session records even when the
original browser files are absent.

Permanent deletion removes the environment directory. An interrupted deletion stays
in the bin with `purge_started: true`; retry the same DELETE to finish. Restore
is disabled once permanent deletion starts.

Direct deletion with `delete_data=true` and batch deletion commit the profile
removal and a cleanup record together before removing any directories. If file
removal fails, a single delete returns HTTP 409 with `PROFILE_CLEANUP_PENDING`,
`profile_deleted=true` and `cleanup_id`. A batch returns the error on that
item with `ok=false`. Use the profile ID and the cleanup ID shown in the
recycle bin to retry. A replacement directory, an active browser or a profile
that now uses the same ID blocks deletion. A database rollback leaves the
original directories intact.

### Batch

```json
{"action": "launch", "ids": ["pf_1", "pf_2"]}
{"action": "move", "ids": ["pf_1"], "group_id": "grp_1"}
{"action": "tag", "ids": ["pf_1"], "tags": ["ph"]}
{"action": "trash", "ids": ["pf_1", "pf_2"]}
{"action": "delete", "ids": ["pf_1"], "delete_data": true}
```

Response: `{ "ok": 2, "failed": 0, "results": [...] }`.

## Groups

`GET /groups`, `POST /groups`, `PATCH /groups/{id}`, `DELETE /groups/{id}`.

Each group carries `profile_count`. Deleting a group moves its environments to
未分组 instead of deleting them.

## Tags

`GET /tags` returns every tag with how many environments use it:

```json
{"data": [{"tag": "ph", "count": 12}, {"tag": "shop", "count": 4}]}
```

## Proxies

| Method | Path | Description |
|---|---|---|
| GET | `/proxies` | List |
| POST | `/proxies` | Add (`http`, `https`, `socks5`) |
| POST | `/proxies/bulk` | Import up to 500 proxy records |
| PATCH | `/proxies/{id}` | Update |
| DELETE | `/proxies/{id}` | Delete and unbind |
| POST | `/proxies/{id}/check` | Check exit IP / country / timezone / latency |
| POST | `/proxies/check-batch` | `{"ids": [...]}` |

Each proxy includes `used_by`, the number of environments bound to it.

### System proxy relay & optional `MOLTSKIN_SOCKS5_PREPROXY_PORT`

When an upstream proxy blocks direct connections from the host network, Moltskin
can chain through the OS system proxy (`proxy_relay_mode` in `GET`/`PUT /settings`):

- `auto` (default): tries direct first; on network connect failure (`Connection refused`
  or connect timeout), automatically tunnels to the target proxy via the active OS
  system proxy (`http://`, `https://`, or `socks5://`). Auth failures never fall back.
- `always`: always chains non-local proxies through the active OS system proxy.
- `off`: never uses the OS system proxy.

`GET /network/system-proxy` returns the detected system proxy (`?probe=true` probes
its live exit IP and latency). Loopback and non-global targets are never relayed, and
browser sessions fail closed (`502`) if the upstream proxy fails.

For scripted or process-wide SOCKS5 setups, `MOLTSKIN_SOCKS5_PREPROXY_PORT` can still
be set to a trusted local `127.0.0.1` HTTP `CONNECT` port (`1`–`65535`) before starting
the manager. When set, non-loopback SOCKS5 checks, browser sessions, and bound AI
account quota probes always tunnel through `127.0.0.1:<port>` without falling back to
direct connections.

`POST /proxies/bulk` accepts a JSON array under `proxies`. Each record requires
`host` and `port`. Optional fields are `protocol` (defaults to `http`), `name`,
`username`, `password`, and a positive `line` number from the source file. If
omitted, the line number is the record’s one-based position in the request.

```json
{"proxies":[{"line":3,"protocol":"socks5","host":"192.0.2.1","port":1080}]}
```

The response includes `data.created` (count), `data.items` (created records
with IDs, names and line numbers), and `data.skipped` (line, reason and
`duplicate` or `invalid` status). Valid records can be saved alongside rejected
rows. An existing protocol, normalized host and port counts as a duplicate
even if the incoming credentials differ. The stored credentials are preserved.
An empty list or a batch over 500 records returns HTTP 422 before any writes.

### SSH host keys

The host key of an SSH proxy or SSH jump host is saved after the first successful login
and must match from then on, like OpenSSH `known_hosts`. With a different key the
connection is refused before any credential is sent, and `POST /proxies/{id}/check`,
`POST /proxies/test` and `POST /proxies/preproxy/probe` return the reason:

```json
{"status":"failed","ssh_host_key_change":{"endpoint":"203.0.113.10:22","saved_fingerprint":"SHA256:…","fingerprint":"SHA256:…"}}
```

After comparing the new fingerprint with the server (`ssh-keygen -lf`), accept it with
`POST /security/ssh-host-keys/trust` and `{"endpoint":"…","fingerprint":"SHA256:…"}`.
This needs the admin scope and is blocked for external AI callers. It returns `409` unless
the fingerprint belongs to the key that was refused last.

- The first connection to a server is trusted without a prompt.
- Each `host:port` has one key, whatever the route. A private address behind an SSH jump
  host is filed per jump host (`host:port via jump:port`). A name that leads to several
  machines with different host keys is not supported.
- Restoring a backup also restores the saved host keys of that backup.
- Without a panel database, the standalone launcher remembers a key only until it exits.

## Vault and table imports

Send `POST /vault/import-csv` as multipart form data with a `file` part.
Let the HTTP client set the multipart boundary. Set `profile_id` only for
a file intended for one window. Files containing an external ID column
require the all-windows view, even when every row happens to have the same
ID. Combining the column and a fixed profile returns HTTP 422.

For a multi-window file, set `dry_run=true` and inspect `by_profile`,
`unmatched_rows` and `ambiguous_rows`. Submit the same file and the returned
`match_revision` to confirm. A changed mapping rolls back the import and
returns HTTP 422. Resolve duplicate external IDs before importing affected rows.

Automatic, manual, Agent and individual vault fills check the active
site. A site-bound entry takes priority over a platform label. A platform
hint must match the current host. Use HTTPS except for local loopback
fixtures. If multiple accounts match the same site, select an individual
vault entry. Navigation to a different origin interrupts a pending fill.

`POST /import/table/commit` reports failed file writes in `cookie_failed_rows`.
Resubmit the original input and mapping with `retry_cookie_rows` containing
only the returned identifiers for the rows to repair. In multipart requests,
encode this list as JSON text.

```json
{"retry_cookie_rows":[{"batch_id":"original_batch","row_num":4,"profile_id":"pf_original"}]}
```

The retry path creates no profiles, groups, proxies or vault entries.
The old `backfill_missing_cookies=true` flag alone returns HTTP 422. A changed
source, a used or replaced target, unreadable storage, or different existing
cookies leaves the target untouched. Check `cookie_backfilled_rows` and
`cookie_failed_rows` separately. Completed receipts cannot be reused.

## Cookies

Import into a stopped Chromium profile. Supply one Hubstudio environment export per destination, as a JSON array or a Hubstudio response with a JSON-encoded `data` array. Netscape and Playwright files are also supported. Moltskin validates the entire file before replacing anything. Invalid or empty input returns HTTP 422 without changing stored cookies. Files declaring partitioned or first-party-only cookies are also rejected. Use the DELETE endpoint to clear a profile intentionally. Imported cookies are stored in encrypted local files for delivery to that profile on its next launch.

| Method | Path | Description |
|---|---|---|
| GET | `/profiles/{id}/cookies?domain=` | List cookies |
| PUT | `/profiles/{id}/cookies` | Import |
| GET | `/profiles/{id}/cookies/export?format=json\|netscape` | Download |
| POST | `/profiles/{id}/cookies/copy-from/{source_id}` | Merge from another profile |
| DELETE | `/profiles/{id}/cookies` | Clear |
| GET | `/profiles/{id}/cookies/pending` | Pending and quarantined summaries without values |
| POST | `/profiles/{id}/cookies/pending/retry` | Retry the pending set in the running window |
| POST | `/profiles/{id}/cookies/pending/quarantine` | Move selected pending entries into local quarantine |
| DELETE | `/profiles/{id}/cookies/pending` | Delete selected entries, or clear all with no selection |
| DELETE | `/profiles/{id}/cookies/quarantined` | Explicitly clear local quarantine |

An unreadable queue reports a null count and `pending_error` or
`quarantined_error`. Affected operations that require its contents return
HTTP 409 (`COOKIE_QUEUE_CONFLICT`). Explicit clear remains available.
Incomplete injection results or a changed queue preserve the pending file.

Cookie listings and JSON exports retain Chromium's `partitionKey` and `isPartitionedAttributeSet` when present. Netscape export returns HTTP 422 (`UNSUPPORTED_COOKIE_SCOPE`) if any row requires this metadata. Importing, copying, or syncing such a collection returns HTTP 422 (`INVALID_COOKIES`) and preserves the destination.

```bash
# Netscape cookies.txt
curl -X PUT .../profiles/pf_1/cookies -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"text": "# Netscape HTTP Cookie File\n.example.com\tTRUE\t/\tFALSE\t1893456000\tsid\tabc", "mode": "replace"}'

# JSON array or Playwright storage_state
curl -X PUT .../profiles/pf_1/cookies -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"cookies": [{"name": "sid", "value": "abc", "domain": ".example.com", "path": "/"}], "mode": "merge"}'
```

`mode` is `merge` (default) or `replace`.

## Extensions

| Method | Path | Description |
|---|---|---|
| GET | `/extensions` | List uploaded extensions |
| POST | `/extensions` | Upload `{filename, content(base64)}` |
| PATCH | `/extensions/{id}` | Toggle `enabled` |
| DELETE | `/extensions/{id}` | Delete |
| GET | `/profiles/{id}/extensions` | Assigned extension ids |
| PUT | `/profiles/{id}/extensions` | `{ids: [...]}`, profile must be stopped |

Uploads are unpacked to `data/extensions/<id>/` and passed to Camoufox as
temporary add-ons on launch. A `browser_specific_settings.gecko.id` is injected
when the manifest has none.

## Environment sync

Copy cookies + localStorage + IndexedDB from one profile to another. Both
profiles must be stopped.

| Method | Path | Description |
|---|---|---|
| GET | `/profiles/{id}/state-size` | Cookie and storage size |
| POST | `/profiles/{id}/sync-from/{source_id}?parts=cookies,storage` | Overwrite target state |

```bash
curl -X POST .../profiles/pf_b/sync-from/pf_a?parts=cookies,storage \
  -H "Authorization: Bearer $TOKEN"
# -> {"data": {"parts": ["cookies", "storage"], "cookies": 12, "storage": true, "bytes": 39090710}}
```

## Team synchronization and window leases

Use the same storage namespace, passphrase and upgraded client version on every
device. Enable automatic locking before launch on every participating client.
Older clients can still read the compatibility copy, but their unconditional
writes can override a lease. An offline browser can stay open after its lease
expires. Its next automatic upload is blocked when ownership has changed.

| Method | Path | Behavior |
|---|---|---|
| POST | `/sync/test` | Test connectivity, read/write access and the storage locking protocol using temporary objects. |
| GET | `/sync/status` | Read active locks, local revision history, conflicts and any storage error. |
| POST | `/sync/now` | Reconcile independent windows, skipping busy ones and retaining both sides of a conflict. |
| GET | `/sync/profiles/{id}/revision` | Read the current remote revision and author. Revision 0 means no remote manifest exists. |
| POST | `/sync/profiles/{id}/push` | Publish a stopped window under a temporary lease. A running window returns HTTP 409 `PROFILE_RUNNING`, even with `force`. For a confirmed overwrite, send `{"force":true,"expected_revision":4}` with the revision shown to the operator. |
| POST | `/sync/profiles/{id}/pull` | Explicitly restore the remote version to a stopped window. Changes during download cancel the local update. |
| POST | `/sync/profiles/{id}/unlock` | To release a stale lease, send `{"force":true,"expected_token":"…"}` with the `lock_token` shown by `/sync/status`. First verify the other browser has stopped. |

Handle HTTP 409 by refreshing status and asking the operator to review the
current version or owner. A forced push still respects a live lease. The
optional confirmation fields preserve compatibility with earlier API clients.
The default lease lasts 120 seconds, adjustable from 30 to 600 seconds.
Heartbeats run every third of the lease duration or every 45 seconds, whichever
is shorter. HTTP storage uses its response date when available. Keep device
clocks synchronized for shared folders and servers that omit the date.

### Incomplete saves and supervisor restarts

Read `profiles[id].last_error` and `profiles[id].needs_review` from
`GET /sync/status`. A pending review blocks publication, including a forced
push and a bundle export with browser state. It also blocks full backup and
copying that window's state to another local window. A settings-only bundle
remains available. To keep local changes, open the original profile on the same device,
check its contents and close it from the panel. An explicit pull replaces
local state with the remote copy. Confirm that choice with the operator.

| Error | Effect |
|---|---|
| `SYNC_STATE_INCOMPLETE` | A required file is missing, unreadable or inconsistent. The previous remote revision stays in place. |
| `SYNC_REVIEW_REQUIRED` | The last exit or restore needs review. If the error identifies a recovery directory, preserve its contents and inspect the files before retrying. |
| `SYNC_EMPTY_UNCONFIRMED` | A legacy empty snapshot cannot clear existing local items. Republish from a verified source using an updated client. |
| `SYNC_STATE_MISMATCH` | Restored values failed verification. The local sync baseline did not advance. |
| `SYNC_ROLLBACK_FAILED` | The filesystem refused rollback. Inspect the retained `.sync-*/previous` directory before retrying. |

Closing Chromium directly can leave recent encrypted changes unavailable to
the sync service. Closing from the panel is the supported way to confirm the
latest persistent state. Automatic recovery of a still-running window checks
the original process, profile, session and unexpired lease. Authenticated
proxy connections may drop during a restart. The bridge can resume on its
original port when the configuration still matches and the port is available.
An expired lease cannot guarantee exclusive access during a long outage.

- Shared folders require a single filesystem that coordinates file locks and
  atomic replacements across all clients. The connection test checks locking
  on one device. Asynchronous replicas such as iCloud and OneDrive cannot
  coordinate simultaneous launches. Leave the hidden `.guard` files in place.
- S3 requires strong ETags, conditional creation (`If-None-Match: *`) and
  conditional replacement (`If-Match`). If the service cannot enforce
  conditional deletes, clients release a lease by conditionally replacing
  it with a small release marker. The next owner must match that marker's
  ETag. A remaining `.lock` object alone does not indicate a live session.
  Use `/sync/status` to check ownership.
- WebDAV tries the same protocol first. If conditional writes are unsupported,
  it tests exclusive `LOCK` and token-bound writes and deletes on a temporary
  resource. A locked path that still returns 404 must expose the same unique
  token in `DAV:lockdiscovery` before creation. Authentication and connection
  failures stop the probe.
- Provider presets fill in connection fields only. Run `/sync/test` before
  rollout and after a gateway change. Clients block automatic launches and
  uploads when the storage cannot enforce either protocol.
- The encrypted `manifest.enc` points to a hashed, encrypted state file for
  that revision. Clients check the digest before restoring. Legacy manifests
  use `state.enc`. A changed browser state also updates this compatibility
  copy after publication, which can require a second transfer. Settings-only
  changes reuse the existing state except on an explicit forced republish.

## Backup / restore

| Method | Path | Description |
|---|---|---|
| GET | `/backup?include_profiles=true` | ZIP containing `moltskin.db`, extensions and selected Chromium profile files. |
| POST | `/backup/restore` | Multipart `file=@backup.zip` |

A database-only backup uses SQLite's online snapshot, so profiles may keep
running. `include_profiles=true` requires all windows to be closed. It includes
selected Chromium state for active and recycled profiles. The manifest lists
recycled entries in `trashed_profiles` and interrupted permanent deletions in
`profile_data_excluded`. The `cookie_profiles` list identifies profiles with
a complete SQLite cookie database, including committed WAL changes. Only
those entries authorize removal of stale companion files on the destination.

Restore validates incoming portable snapshots on a private copy before
replacing the database. The previous database is saved as `moltskin.db.bak`.
Profiles use the current installation's data directory. Sessions that were
active when the backup was taken are archived as stopped. Live process,
bridge and lease recovery records stay on the original machine.

## Schedules

| Method | Path | Description |
|---|---|---|
| GET | `/schedules` | List with `next_run_at` |
| POST | `/schedules` | Create; `mode: "once"` requires a future `task_config.run_at` (`YYYY-MM-DDTHH:MM`) |
| PATCH | `/schedules/{id}` | Update / enable / disable; `task_config` is merged, so send only the keys to change |
| DELETE | `/schedules/{id}` | Delete |
| POST | `/schedules/{id}/run` | Run now |

```json
{
  "name": "早班自动开机",
  "action": "launch",
  "mode": "daily",
  "interval_minutes": 60,
  "time_of_day": "09:00",
  "weekdays": [1, 2, 3, 4, 5],
  "target_type": "all",
  "target_ids": []
}
```

Schedules support `daily`, `multi_time`, `once`, and `interval` (1–1440 minutes).
The first interval starts at creation. Each run claims the current version
and locks each target window for the duration of its action. If every window
is busy the run reports `reason=profile_busy` and keeps its original due time.
Partial runs report skipped windows and do not automatically repeat successful actions.

For schedules and calendar entries, send the displayed `version` in the PATCH
body or as a query parameter on DELETE and POST `/run`. An out-of-date request
or a conflicting edit or deletion during execution returns HTTP 409.

### Reviewing an interrupted post

`GET /social-ops/calendar` and `GET /social-ops/notifications` identify uncertain
posts by `status=pending_approval` and `review_required=true`. Check the platform
before making a decision. While review is pending the task cannot be edited,
deleted or run. POST `/social-ops/calendar/{id}/review` requires the displayed
integer `version` and a boolean `published`. True marks the post completed.
False moves it to draft. Neither decision sends anything. Completed posts
require a new posting task for another publication.

## In-browser console button

Camoufox profiles can load the built-in `moltskin/builtin/manager-button` extension with the `manager_button` setting. It adds a sidebar entry, a toolbar button and `Alt+Shift+M`. In Moltskin Chromium the native chameleon button beside the address bar opens the local dashboard home.

## Batch progress

`POST /profiles/batch` stays synchronous. For long batches use:

```bash
curl -X POST .../profiles/batch-async -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action": "launch", "ids": ["pf_1", "pf_2"]}'
# -> {"data": {"id": "job_...", "total": 2, "state": "running", ...}}

curl .../jobs/job_... -H "Authorization: Bearer $TOKEN"
# -> per-environment state: pending / running / done / failed + error
```

## Import / export

```bash
curl -H "Authorization: Bearer $TOKEN" .../export/profiles -o profiles.json
curl -X POST .../export/profiles -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"ids":["pf_example"]}' -o selected-profiles.json
curl -X POST .../import/profiles -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  --data-binary @profiles.json
```

GET exports every environment. POST exports only the requested profile IDs in the same file format. A rename preserves the selection. If an ID no longer exists, the server returns HTTP 409 with `PROFILE_SELECTION_CHANGED` and `missing_ids` so the caller can refresh the selection.

Pass the entire export to the importer to preserve its format version. A Chromium profile with either graphics restriction requires format `9`. A fixed Chromium proxy requires format `8`. Saved platform compatibility preview settings require format `7`. A custom Chromium User-Agent requires format `6`. A pinned Chromium version, audio muting, renderer limit, or JS heap limit requires format `5`. A custom website language, time zone, or initial window size requires format `4`. Geolocation blocking requires `3` and media capture blocking requires `2`. The exporter selects the highest format needed by the selected profiles, starting at `1`. This release reads formats `1` through `9`.

For Chromium, set `proxy_id` on profile creation or patch a stopped profile. An explicit `null` restores the system network. Entries from `GET /api/v1/proxies` with `chromium_compatible: true` have a supported protocol, a valid endpoint and no stored credentials. While a Chromium profile has the proxy assigned, deleting that proxy returns HTTP 409. This also covers profiles in the recycle bin.
Legacy unversioned files remain compatible. An unsupported version returns HTTP 422 before any profiles are created.

The file contains configuration such as the browser engine, group, tags, headless setting, Camoufox preset, Chromium font, media and location policies, and proxy metadata. Proxy passwords and site login data are excluded. Import returns `created`, `renamed` and `skipped`. Each skipped entry identifies its original input row (starting at 1) and the reason.

## Settings and logs

`GET /settings`, `PUT /settings`.

| Key | Default | Meaning |
|---|---|---|
| `max_concurrent` | 10 | Maximum simultaneously running environments |
| `profile_limit` | 200 | Environment quota shown in the UI |
| `daily_open_limit` | 20000 | Daily launch quota shown in the UI |
| `headless` | false | Default headless mode for new environments |
| `open_manager_on_launch` | true | Open the manager as the first tab for Camoufox profiles using the default startup page |
| `proxy_check_url` | `https://ipinfo.io/json` | Proxy check endpoint |
| `proxy_health_check_minutes` | 30 | Background proxy re-check interval, `0` = off |
| `require_proxy_ok` | false | Refuse to launch when the proxy is not healthy |
| `api_allow_lan` | false | Let LAN clients reach the service by private-IP Host/Origin (panel HTML still never receives the injected master token; bind address stays explicit via `MOLTSKIN_HOST` / `--host`) |
| `agent_mcp_servers` | [] | Operator-configured MCP servers (`stdio` / `http` (`streamable-http`) / `sse`, encrypted at rest and excluded from `GET /settings`); exposed as Side Agent tools (`mcp__<server>__<tool>`) and gated by human approval outside `auto` mode |

`GET /logs?page=1&page_size=50&action=profile` — the total row count is returned
in the `X-Total-Count` header so the body stays a plain array.

## Stats

```bash
curl -H "Authorization: Bearer $TOKEN" .../stats
```

```json
{
  "data": {
    "profiles_total": 4, "profiles_running": 1, "profiles_opened": 4,
    "profiles_crashed": 0, "today_opened": 12,
    "max_concurrent": 10, "profile_limit": 200, "daily_open_limit": 20000,
    "groups_total": 2, "tags_total": 3,
    "proxies_total": 5, "proxies_ok": 4, "proxies_failed": 1
  }
}
```

## Smart Proxy & Direct IP Endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/proxies/parse` | Parse raw `curl -U ... -x ...`, `socks5h://`, `host:port:user:pass`, or KV proxy snippets |
| POST | `/proxies/test` | Test raw `text` or explicit proxy fields via `channel` (`ipinfo` \| `decodo` \| `ipapi` \| `ipify`) |
| GET | `/network/direct-ip` | Probe host direct public exit IP, country, and timezone (`refresh`, `channel`) |
| PUT | `/profiles/{id}/proxy` | Switch profile proxy mode (`direct` \| `pool` \| `custom` with inline `text` or fields) |
| POST | `/profiles/{id}/align-proxy` | Align profile `browser_timezone` and `browser_language` with bound proxy exit IP |

## Stealth Page-Level Control (Running Moltskin Chromium Windows)

All page endpoints reject `Runtime.enable`, `Debugger.enable`, and `Console.enable`. DOM snapshots and wait conditions execute in `Page.createIsolatedWorld`, while mouse/wheel/key actions dispatch trusted `Input.*` events.

| Method | Path | Description |
|---|---|---|
| GET | `/profiles/{id}/pages` | List open page tabs (`target_id`, `title`, `url`) |
| POST | `/profiles/{id}/pages` | Open a new tab (`{"url": "..."}`) |
| DELETE | `/profiles/{id}/pages/{target_id}` | Close a tab |
| POST | `/profiles/{id}/pages/navigate` | Navigate (`url`, `target_id`, `wait_until`: `none` \| `domcontentloaded` \| `load`) |
| POST | `/profiles/{id}/pages/history` | Browser history / reload (`action`: `back` \| `forward` \| `reload`) |
| POST | `/profiles/{id}/pages/wait` | Wait in isolated world (`selector`, `text`, `url_contains`, `state`: `visible` \| `attached` \| `hidden`, `timeout`) |
| POST | `/profiles/{id}/pages/snapshot` | Read visible text and interactive selectors. Password input values are redacted as `***`. Continue with the returned `target_id` and `next_text_offset` as `text_offset` until the cursor is null. Use `requested_fields` with up to 12 literal labels to retrieve matching excerpts from the entire page, including beyond the current text chunk. |
| POST | `/profiles/{id}/pages/move` | Humanized Fitts/Bézier cursor trajectory to `(x, y)` (`humanize`, `speed`) |
| POST | `/profiles/{id}/pages/click` | Humanized mouse click with 2D Gaussian hitbox & press-hold dwell (`humanize`, `speed`) |
| POST | `/profiles/{id}/pages/hover` | Humanized cursor glide by `selector` (`CSS` or `text=...`) or `(x, y)` (`humanize`, `speed`) |
| POST | `/profiles/{id}/pages/drag` | Humanized drag-and-drop from `source_selector`/`(source_x, source_y)` to `target_selector`/`(target_x, target_y)` |
| POST | `/profiles/{id}/pages/scroll` | Inertial multi-frame momentum `mouseWheel` scroll (`delta_x`, `delta_y`, `humanize`, `speed`) |
| POST | `/profiles/{id}/pages/fill` | Trusted `selectAll`+`Backspace` clear + biometric digraph keystroke cadence (`humanize`, `speed`) |
| POST | `/profiles/{id}/pages/press` | Trusted keyboard press with realistic hold dwell (`Enter`, `Tab`, `Escape`, `Backspace`, etc.) |
| POST | `/profiles/{id}/pages/evaluate` | Evaluate JS without `Runtime.enable` (`expression`, `isolated`, `await_promise`) |
| POST | `/profiles/{id}/pages/screenshot` | Capture viewport or `full_page` PNG/JPEG screenshot |

## Built-In Multi-Window Side Agent (SSE Streaming, Per-Window Memory & Interactive Cards)

The Side Agent sends function definitions with chat requests. Functions perform actions such as listing windows or reading a skill with `load_skill`. A skill supplies instructions and does not grant permission to perform actions.

In **Settings → Import API-Key**, the built-in OpenAI provider and custom providers let you choose Chat Completions (`protocol: "openai"`) or Responses (`protocol: "responses"`). Use a base URL such as `https://api.openai.com/v1`. Selecting Responses routes connection tests and chats, including turns without tools, to `/v1/responses`. You can also set `{"provider":"openai","protocol":"responses"}` through `PUT /agent/config`.

Existing OpenAI configurations default to Chat Completions. The agent still uses Responses for GPT-6 tool calls on `api.openai.com` or when a compatible gateway reports a tool and reasoning conflict. It sends `store: false` and replays encrypted reasoning in memory across Responses tool calls. A successful connectivity test alone does not establish support for tool calls.

For multi-step calls, the agent returns provider-specific fields such as Gemini thought signatures, Claude signed content blocks and DeepSeek reasoning to the same provider, base URL and model. This replay state stays in memory. If a restarted session cannot continue a tool call, start a new conversation. Support depends on the selected model and on the gateway preserving these fields.

| Method | Path | Description |
|---|---|---|
| GET / PUT | `/agent/config` | Read provider settings or update the model, encrypted API key and default mode (`confirm_account` \| `confirm_publish` \| `auto`) |
| POST | `/agent/test` | Test connectivity and latency with a text request to the selected provider |
| POST | `/agent/chat` | Stream SSE (`text/event-stream`) events (`session`, `reasoning`, `text`, `step_start`, `step_done` with `window_frames` & structured `card`, `confirm_required` with `editable_drafts`, `done`); accepts `pinned_profile_ids` for `@Window` scoping |
| POST | `/agent/confirm` | Approve/cancel a paused `confirm_id` (passing optional `selected_profile_ids` from picker cards or `draft_overrides` from inline draft editors) and resume SSE streaming |
| POST | `/agent/stop` · `/agent/reset` | Abort an active agent run or start a fresh conversation session |
| GET | `/agent/memories` | List isolated per-window memory entries (`persona`, `facts`, `recent`, `last_url`) across all profiles |
| GET / PUT / DELETE | `/agent/memories/{profile_id}` | Read, upsert (`persona`, `facts`, `key`/`value`), or clear an individual window's persistent memory |
| GET | `/agent/threads` | List persisted multi-session Side Agent conversation threads |
| GET / DELETE | `/agent/threads/{thread_id}` | Load full timeline events (`ui_events`, `scope_profiles`) for a thread or delete it |
| POST | `/agent/preview/{profile_id}` | Capture an on-demand live JPEG frame of a running browser window for the Multi-Window Live Monitor |

### Local Side Agent skills

Open **Local skills** beside the Side Agent input or in **Settings → Import API-Key**. Scan a repository, a collection of skill folders, or one folder containing `SKILL.md`. Select the skills you trust and save. All model providers share the selection. This feature is separate from `/agent-skills`, which installs Moltskin integration files for external agents.

For example, save this UTF-8 file as `.agents/skills/weekly-report/SKILL.md` in a repository.

```markdown
---
name: weekly-report
description: Summarize this week's order volumes and flag missing data.
---
Use only the windows the user selected. Follow the [report format](references/format.md).
```

The assistant can match a request to the skill description. To load it explicitly, start a message with `$weekly-report` followed by a space and the task. Set `disable-model-invocation: true` in the YAML header for a skill that should only be available when explicitly requested. While a source is configured, a request for an unavailable skill stops before contacting the model.

| Admin endpoint | Request and result |
|---|---|
| `POST /agent/skills/scan` | Send `{"path":"/work/reports"}`. Returns a normalized directory, names, descriptions, manual flags and skipped entries without saving or returning playbooks. |
| `PUT /agent/skills` | Replace the selection with `{"sources":[{"path":"/work/reports/.agents/skills","enabled":["weekly-report"]}]}`. Empty `sources` removes all local sources. Removing a source leaves its files intact. |
| `GET /agent/skills` | Refresh the saved sources and show available and enabled skills, skipped entries and unavailable directories. |

- Use an absolute path or `~/…` on the daemon host. Repository detection checks `.agents/skills`, `.claude/skills`, `.codex/skills`, then `skills`. Scan separate folders explicitly to use multiple collections. Only immediate child skill directories are discovered. New skills start disabled. Changes to enabled files take effect without restarting.
- Up to eight sources and 64 enabled skills. Names must be unique across the selection and cannot override bundled skills. Files are limited to 256 KiB each. The agent reads instructions with `load_skill(name="weekly-report")` and linked Markdown with `load_skill(name="weekly-report", reference="references/format.md")`. For long documents, pass the returned `next_offset` as `offset` until it is null.
- A link such as `../orders/references/status.md` or `../orders/SKILL.md` works only if `orders` is an independently enabled sibling skill with the same folder name. Manual-only skills still require a direct request from the user.
- The active model receives the names and short descriptions of enabled automatic skills and the requested content. The original playbooks and references stay out of stored tool results and future turns. A model may quote content in its replies. Review files before enabling them, especially when using a remote provider. Restoring a backup clears local skill grants.
- Skills supply guidance. They cannot register tools, run local scripts, grant access to unrelated files or change approval settings. Workflows requiring a separate CLI, external agent session or local handoff file still need those capabilities.

## Open-Core Extensions

Optional commercial or community extensions registered via `moltskin/services/core/extensions_loader.py` mount their own `/api/v1/...` routers and serve static assets under `/ext/{ext_id}/styles/{name}.css` and `/ext/{ext_id}/js/{name}.js`.

## Social Media Operations, Multi-Window Synchronizer, Bookmarks & Warm-Up

| Method | Path | Description |
|---|---|---|
| GET | `/social/platforms` | List supported social media platforms and Cookie Robot warm-up presets |
| POST | `/totp/generate` | Preview RFC 6238 6/8-digit 2FA code from Base32 secret or `otpauth://totp/...` URI |
| GET | `/profiles/{id}/totp` | Generate live 2FA code + remaining validity seconds for a profile |
| GET | `/profiles/{id}/credentials` | Reveal stored `account_username` and decrypted `account_password` |
| POST | `/profiles/{id}/autofill` | Detect login/password/OTP inputs in isolated world and human-type saved credentials (`submit`, `speed`) |
| POST | `/profiles/{id}/paste-human` | Biometric character-by-character typing with zero DOM `paste` events (`text`, `selector`, `clear`, `submit`) |
| POST | `/windows/arrange` | Tile or cascade open browser windows (`layout`: `grid` \| `horizontal` \| `cascade`) via CDP `Browser.setWindowBounds` |
| GET / POST | `/synchronizer/status` · `/start` · `/stop` | Manage real-time isolated-world Master -> Followers window event synchronization |
| POST | `/synchronizer/broadcast` | Multi-window broadcast (`navigate`, `paste_same`, `paste_unique` per-window distinct copy, `scroll`) |
| GET / POST / DELETE | `/bookmarks` · `/bookmarks/bulk` · `/bookmarks/{id}` | Manage global/group shared bookmarks non-destructively injected into Chromium's `Default/Bookmarks` |
| POST | `/profiles/{id}/warmup` · `/warmup/batch` | Run Cookie Robot warm-up (`social_global` \| `ecommerce_us` \| `tech_creator` or custom `urls`) |

## MCP Server (Claude Code / Codex / Claude Desktop / Cursor)

Start `Moltskin.app` or `python run.py`, then point your MCP client at `moltskin/services/core/mcp_server.py` (auto-discovers `./data` and `~/Library/Application Support/Moltskin` on macOS):

```bash
# Claude Code
claude mcp add moltskin -- /path/to/Moltskin/.venv/bin/python /path/to/Moltskin/moltskin/services/core/mcp_server.py
```

```json
{
  "mcpServers": {
    "moltskin": {
      "command": "/path/to/Moltskin/.venv/bin/python",
      "args": ["/path/to/Moltskin/moltskin/services/core/mcp_server.py"]
    }
  }
}
```

Supports `--toolset safe|core|full` (`safe`: 29 least-privilege page-control tools; `core`: 32 tools; `full`: all built-in tools + enabled plugin MCP tools), `--transport stdio|streamable-http|sse`, and `--auto-start`.

75 tools exposed:
- **Profiles & Fingerprints**: `list_profiles`, `get_profile`, `create_profile`, `update_profile`, `trash_profile`, `batch_profiles`, `launch_profile`, `stop_profile`, `profile_status`, `verify_profile`, `run_self_test`, `reset_fingerprint`, `engine_info`, `get_cdp_endpoint`, `default_browser_status`, `launch_default_browser`, `focus_default_browser`
- **Smart Proxy & Network**: `parse_proxy_text`, `test_proxy`, `get_direct_ip`, `assign_profile_proxy`, `align_profile_proxy`, `list_proxies`, `create_proxy`, `check_proxy`
- **Stealth & Humanized Page Control**: `list_pages`, `new_page`, `open_or_reuse_tab`, `activate_page`, `close_page`, `navigate_page`, `navigate_history`, `wait_for_page`, `snapshot_page` (compact `@N` digest default), `run_browser_steps`, `move_mouse`, `click_page`, `hover_page`, `drag_page`, `scroll_page`, `fill_page`, `press_key`, `handle_dialog`, `upload_file_to_page`, `download_click` (supports `stage_to_media_vault=True`), `capture_network_json`, `evaluate_page`, `screenshot_page` (returns native MCP `Image` content)
- **Social Media, Calendar, Synchronizer & Warm-Up**: `get_profile_totp`, `autofill_profile_login`, `paste_as_human`, `arrange_windows`, `broadcast_windows`, `warmup_profile`, `manage_bookmarks`, `stage_social_media`, `schedule_social_post`, `fanout_social_post`, `batch_schedule_social_posts`, `list_social_calendar`, `run_social_calendar_task`
- **Cookies, Sync, Extensions & Schedules**: `get_cookies`, `set_cookies`, `copy_cookies`, `sync_profile_state`, `list_extensions`, `set_profile_extensions`, `list_schedules`, `create_schedule`, `update_schedule`, `delete_schedule`, `run_schedule`, `list_activity_logs`, `list_groups`, `create_group`, `list_tags`, `stats`
- **Dynamic Plugin MCP Tools (`--toolset full`)**: `ai_accounts` (`ai_accounts_list`, `ai_accounts_refresh_quotas`, `ai_accounts_smart_switch`, `ai_accounts_cooldown`), `social` (`social_analytics_summary`, `social_list_warmup_plans`), `ai_web` (`ai_web_dashboard`, `ai_web_check_window`), `ecommerce` (`ecommerce_dashboard`, `ecommerce_preflight_store`), `scraper` (`scraper_dashboard`, `scraper_site_cli_directory`, `scraper_run_site_cli`).

## Python SDK

```python
from moltskin.client import MoltskinClient

with MoltskinClient() as c:
    profile = c.create_profile("shop-us-01", os_family="windows", proxy_id="px_...")
    c.launch(profile["id"])
    c.navigate_page(profile["id"], "https://example.com")
    c.wait_for_page(profile["id"], text="Example Domain")
    print(c.snapshot_page(profile["id"])["text"])
    c.stop(profile["id"])
```
