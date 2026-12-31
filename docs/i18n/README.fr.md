<div align="center">

<picture>
  <img src="../logo-wordmark.svg" width="280" alt="Moltskin">
</picture>

### Navigateur open source à empreinte anti-détection pour le multi-compte et les agents IA

<p>
  <a href="https://trendshift.io/repositories/400561?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-400561" target="_blank" rel="noopener noreferrer">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://trendshift.io/api/badge/repositories/400561?theme=dark">
      <img src="https://trendshift.io/api/badge/repositories/400561" alt="yushui2022/Moltskin-Browser | Trendshift" width="250" height="55">
    </picture>
  </a>
</p>

<p>
  <a href="https://github.com/yushui2022/Moltskin-Browser/releases/tag/v1.0.22"><img src="https://img.shields.io/badge/Release-v1.0.22-2563eb?style=flat-square" alt="Version v1.0.22"></a>
  <a href="https://github.com/yushui2022/Moltskin-Browser/releases"><img src="https://img.shields.io/github/downloads/yushui2022/Moltskin-Browser/total?style=flat-square&amp;label=T%C3%A9l%C3%A9chargements&amp;color=brightgreen" alt="Téléchargements GitHub"></a>
  <img src="https://img.shields.io/badge/Chromium-159.0.8154.113-0f172a?style=flat-square" alt="Chromium 159.0.8154.113">
  <img src="https://img.shields.io/badge/OS-macOS_arm64_%7C_Windows_x64_%7C_Linux_x86__64-475569?style=flat-square" alt="Systèmes">
  <a href="../../LICENSE"><img src="https://img.shields.io/badge/License-MIT-16a34a?style=flat-square" alt="Licence MIT"></a>
</p>

<p>
  <a href="../../README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <strong>Français</strong>
</p>

<p>
  <a href="https://moltskin.org/en/"><strong>Site web</strong></a> ·
  <a href="https://moltskin.org/en/tutorials/">Tutoriels</a> ·
  <a href="#fonctionnalités">Fonctionnalités</a> ·
  <a href="#téléchargements-v1022">Téléchargements</a> ·
  <a href="#agents-ia-mcp-et-playwright">IA &amp; MCP</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="https://discord.gg/KaRR3RXVB">Discord</a> ·
  <a href="#communauté">Communauté</a>
</p>

</div>

---

**Moltskin** est un **navigateur à empreinte anti-détection** open source sous licence MIT, pensé d'abord pour le local et construit sur Chromium `159` corrigé. Chaque fenêtre s'exécute dans un répertoire de profil isolé, avec sa propre empreinte matérielle et système cohérente, ses cookies et son proxy — conçu à la fois pour les **opérations multi-compte visuelles** et comme **navigateur à profils isolés pour Antigravity, Claude Code, Codex, Cursor et Playwright**.

> **🤖 Utilisation avec Antigravity (`agy`), Claude Code ou Codex (sans interface) ?** Collez cette consigne à votre agent IA : *« Clone `https://github.com/yushui2022/Moltskin-Browser`, lis [`docs/AI_QUICKSTART.md`](../AI_QUICKSTART.md) pour installer le noyau précompilé et le démon en arrière-plan, et configure des profils de navigateur isolés pour mes tâches. »* — **Liens directs IA** : [Démarrage rapide IA sans interface et guide de publication](../AI_QUICKSTART.md) · [`SKILL.md`](../../skills/moltskin-browser/SKILL.md) · [`llms.txt`](../../llms.txt)

<p align="center">
  <img src="../screenshots/product-showcase.png" width="100%" alt="Console de bureau Moltskin v1.0.22 et contrôle IA multi-fenêtre">
</p>

## Fonctionnalités

- **Isolation d'empreinte au niveau du noyau C++** : construit sur Chromium `159.0.8154.113` avec 10 correctifs C++ orthogonaux (`43/43` sondes de capacités natives) — profils système/GPU/écran/polices/Canvas/WebAudio par fenêtre, échantillonnage matériel aléatoire cohérent sans remise, et protection contre les fuites WebRTC (tout en gardant le navigateur personnel optionnel 100 % natif).
- **Pool de proxys intelligent, chaînage de pré-proxy et alignement géographique** : collez directement des liens `SOCKS5` / `HTTP(S)`, des commandes `curl` de fournisseurs, du YAML `listeners:` Clash/Mihomo ou des plages de ports (`127.0.0.1:42001-42020`) ; prend en charge le chaînage de pré-proxy personnalisé (par ex. Clash local → IP résidentielle sans TUN ni proxy système), les URL de rotation d'IP dynamique, les avertissements de doublon d'IP de sortie et l'alignement automatique du fuseau horaire et de la langue.
- **Traduction Chrome native sans extension** : traduction de page entière intégrée, depuis la barre d'adresse et le clic droit (vue **Remplacer** ou **Bilingue**), avec cache SQLite local, acheminée strictement via le proxy lié à chaque fenêtre sans modifier `navigator.language` ni `Accept-Language`.
- **Opérations par lots et migration en 1 clic** : outils par lots pour proxys/étiquettes/démarrage/cache, montage automatique des extensions, coffre d'identifiants local chiffré avec remplissage automatique TOTP 2FA, synchroniseur multi-fenêtre, import Excel/CSV/AdsPower/BitBrowser, et ponts de compatibilité avec les API locales AdsPower / BitBrowser.
- **Contrôle IA intégré et externe** : sélecteur d'API multi-fournisseurs (`Import API-Key`) et Side Agent avec validations humaines pour les actions sensibles, plus le CLI `moltskin-browser`, `moltskin-mcp`, et une intégration CDP Playwright / `browser-use` / Stagehand en 3 lignes.
- **100 % local d'abord et gratuit en permanence** : démon local FastAPI sur `127.0.0.1` (`23 Modular APIRouters`) appuyé par SQLite WAL et le chiffrement des secrets via le trousseau du système / Windows DPAPI — aucun compte cloud, aucune télémétrie, et aucun niveau payant ni achat intégré.

---

## Téléchargements (`v1.0.22`)

| Plateforme | Paquet | Téléchargement direct | Notes |
| :--- | :--- | :--- | :--- |
| **macOS (`arm64`)** | Apple Silicon `.dmg` (`v1.0.22`) | [`Moltskin-1.0.22-macOS-arm64.dmg`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-macOS-arm64.dmg) | Signé Developer ID et notarié par Apple (Chromium `159.0.8154.113` `42/42` inclus + polices cross-OS + furtivité CDP) · [`.sha256`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-macOS-arm64.dmg.sha256) |
| **macOS (`x86_64`)** | Intel Mac `.dmg` (`v1.0.21`) | [`Moltskin-1.0.21-macOS-x86_64.dmg`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.21/Moltskin-1.0.21-macOS-x86_64.dmg) | macOS 13+ Intel · Signé Developer ID et notarié par Apple (Chromium `159.0.8154.113` `40/40` inclus) · [`.sha256`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.21/Moltskin-1.0.21-macOS-x86_64.dmg.sha256) |
| **Windows (`x64`)** | Installeur `.exe` (`v1.0.22`) | [`Moltskin-1.0.22-Setup-x64.exe`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Setup-x64.exe) | Inno Setup Windows 10/11 (Chromium `159.0.8154.113` `42/42` avec barre WCO sans bordure, mediaDevices et furtivité CDP) · [`SHA256SUMS.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS.txt) |
| **Windows (`x64`)** | Portable `.zip` (`v1.0.22`) | [`Moltskin-1.0.22-Windows-x64.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Windows-x64.zip) | Extrayez vers un chemin ASCII et lancez `Moltskin.exe` (Chromium `159.0.8154.113` `42/42`) · [`SHA256SUMS.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS.txt) |
| **Linux (`x86_64`)** | Ubuntu / Debian `.deb` (`v1.0.22`) | [`Moltskin-1.0.22-Linux-x64.deb`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Linux-x64.deb) | Python 3.12 autonome + Chromium `159.0.8154.113` (`40/40`, polices cross-OS, mediaDevices et furtivité CDP) · [`SHA256SUMS-linux.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS-linux.txt) |
| **Linux (`x86_64`)** | Portable `.tar.gz` (`v1.0.22`) | [`Moltskin-1.0.22-Linux-x64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/Moltskin-1.0.22-Linux-x64.tar.gz) | Extrayez et lancez `./moltskin` (Chromium `159.0.8154.113` `40/40`) · [`SHA256SUMS-linux.txt`](https://github.com/yushui2022/Moltskin-Browser/releases/download/v1.0.22/SHA256SUMS-linux.txt) |

> **Vous souhaitez uniquement le noyau Chromium anti-détection (sans panneau ni démon) ?** Téléchargez les binaires autonomes précompilés pour **macOS `arm64` / macOS `x64` / Windows `x64` / Linux `x64`** et passez les options `--moltskin-*` (ou générez un jeu cohérent avec `moltskin kernel-args --os windows --seed 1000`) dans Playwright, Puppeteer, DrissionPage, Go ou Rust — voir le **[Guide du noyau autonome et référence des flags](../KERNEL_STANDALONE.md)**.

<details>
<summary><strong>Noyaux Chromium autonomes (<code>159</code> / <code>158</code> / <code>156</code>) et exécution depuis les sources</strong></summary>

| Noyau Chromium | Canal | macOS (`arm64`) | macOS (`x64`) | Windows (`x64`) | Linux (`x86_64`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`159.0.8154.113`** | **Stable actuel** | [`macos-arm64-v120.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-macos-arm64-v120.tar.gz) (`187 MB`) | [`macos-x64-v120.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-macos-x64-v120.tar.gz) (`207 MB`) | [`windows-x64-v120.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-windows-x64-v120.zip) (`202 MB`) | [`linux-x64-v120.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.113-linux-x64-v120.tar.gz) (`203 MB`) |
| **`159.0.8154.59`** | Correctif précédent | [`macos-arm64-v116.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.59-macos-arm64-v116.tar.gz) (`186 MB`) | — | [`windows-x64-v116.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.59-windows-x64-v116.zip) (`202 MB`) | [`linux-x64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-159.0.8154.59-linux-x64.tar.gz) (`203 MB`) |
| **`158.0.8127.88`** | Stable précédent (`N-1`) | [`macos-arm64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-158.0.8127.88-macos-arm64.tar.gz) (`184 MB`) | — | [`windows-x64.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-158.0.8127.88-windows-x64.zip) (`199 MB`) | — |
| **`156.0.8078.129`** | Stable étendu (`ES`) | [`macos-arm64.tar.gz`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-156.0.8078.129-macos-arm64.tar.gz) (`178 MB`) | — | [`windows-x64.zip`](https://github.com/yushui2022/Moltskin-Browser/releases/download/chromium-kernels/moltskin-kernel-156.0.8078.129-windows-x64.zip) (`193 MB`) | — |

```bash
git clone https://github.com/yushui2022/Moltskin-Browser.git && cd Moltskin-Browser
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
uv pip install --python .venv/bin/python -e . --no-deps
.venv/bin/moltskin install                          # Download & SHA-256 verify prebuilt Chromium 159.0.8154.113 kernel
.venv/bin/moltskin-browser install-skills --with-mcp # Register CLI + Skill + MCP for Antigravity / Claude / Codex / Cursor
.venv/bin/python chromium/open_panel.py             # Or run headless daemon: nohup .venv/bin/moltskin serve &
```

</details>

---

## Agents IA, MCP et Playwright

Dans l’assistant intégré, ouvrez **Compétences locales** près de la zone de saisie. Analysez un dépôt ou un dossier de fichiers `SKILL.md`, cochez les compétences de confiance et enregistrez. Pour en choisir une, commencez votre message par `$weekly-report`. [Format, données transmises au modèle et limites](../API.md#local-side-agent-skills)

Connectez **Antigravity**, **Claude Code**, **Codex**, **Cursor**, **Playwright**, **`browser-use`** ou **Stagehand** aux profils isolés Moltskin :

- **Guide IA sans interface** : vous donnez directement ce dépôt à un agent IA pour l'amorcer, créer des profils/proxys et rédiger/publier des posts ? Orientez-le vers **[`docs/AI_QUICKSTART.md`](../AI_QUICKSTART.md)**.
- **Skill et CLI (`moltskin-browser`)** : installez depuis **Settings → Import API-Key** ou lancez `moltskin-browser install-skills --with-mcp` (voir [`SKILL.md`](../../skills/moltskin-browser/SKILL.md) et la [référence CLI](../cli-reference.md)).
- **Serveur MCP (`moltskin-mcp`)** : `claude mcp add moltskin -- /path/to/Moltskin-Browser/.venv/bin/moltskin-mcp`
- **SDK Python / Node (`pip install moltskin` / `npm i moltskin`)** :
  ```python
  from moltskin import launch_browser

  with launch_browser(profile="store-us-1", proxy="socks5://user:pass@host:port") as browser:
      print(browser.cdp_url)   # Connect via Playwright, browser-use, Stagehand, or CDP
  ```

<details>
<summary><strong>Configuration Codex / Cursor et outils MCP intégrés (74)</strong></summary>

```toml
# OpenAI Codex (~/.codex/config.toml)
[mcp_servers.moltskin]
command = "/path/to/Moltskin-Browser/.venv/bin/moltskin-mcp"
```

```json
// Cursor / Claude Desktop (mcp.json)
{ "mcpServers": { "moltskin": { "command": "/path/to/Moltskin-Browser/.venv/bin/moltskin-mcp" } } }
```

| Domaine | Outils |
| :--- | :--- |
| **Profils et empreintes (14)** | `list_profiles`, `get_profile`, `create_profile`, `update_profile`, `trash_profile`, `batch_profiles`, `launch_profile`, `stop_profile`, `profile_status`, `verify_profile`, `run_self_test`, `reset_fingerprint`, `engine_info`, `get_cdp_endpoint` |
| **Proxy et GeoIP (8)** | `parse_proxy_text`, `test_proxy`, `get_direct_ip`, `assign_profile_proxy`, `align_profile_proxy`, `list_proxies`, `create_proxy`, `check_proxy` |
| **Contrôle de page via CDP (24)** | `list_pages`, `new_page`, `open_or_reuse_tab`, `activate_page`, `close_page`, `navigate_page`, `navigate_history`, `wait_for_page`, `snapshot_page`, `run_browser_steps`, `move_mouse`, `click_page`, `hover_page`, `drag_page`, `scroll_page`, `fill_page`, `press_key`, `handle_dialog`, `upload_file_to_page`, `download_click`, `capture_network_json`, `evaluate_page`, `screenshot_page`, `default_browser_status` |
| **Identifiants, social, synchronisation et favoris (13)** | `get_profile_totp`, `autofill_profile_login`, `paste_as_human`, `arrange_windows`, `broadcast_windows`, `warmup_profile`, `manage_bookmarks`, `stage_social_media`, `schedule_social_post`, `fanout_social_post`, `batch_schedule_social_posts`, `list_social_calendar`, `run_social_calendar_task` |
| **État, extensions et planifications (15)** | `get_cookies`, `set_cookies`, `copy_cookies`, `sync_profile_state`, `list_extensions`, `set_profile_extensions`, `list_schedules`, `create_schedule`, `update_schedule`, `delete_schedule`, `run_schedule`, `list_groups`, `create_group`, `list_tags`, `stats` |

</details>

---

## Documentation

| Sujet | Résumé | Liens |
| :--- | :--- | :--- |
| **Site officiel et tutoriels** | Présentation du produit, visites visuelles et tutoriels multi-compte / IA pas à pas | [moltskin.org](https://moltskin.org/en/) · [中文官网](https://moltskin.org/zh/) · [Tutoriels](https://moltskin.org/en/tutorials/) |
| **Guide pour agents IA** | Amorçage sans interface, configuration programmatique profils/proxys/2FA et modèles de publication multi-fenêtre | [docs/AI_QUICKSTART.md](../AI_QUICKSTART.md) · [`SKILL.md`](../../skills/moltskin-browser/SKILL.md) · [`llms.txt`](../../llms.txt) |
| **Architecture et API** | Service local en 3 couches (`23 modular FastAPI domain APIRouters`), API REST, CLI et plugins Open-Core | [docs/ARCHITECTURE.md](../ARCHITECTURE.md) · [docs/API.md](../API.md) · [docs/cli-reference.md](../cli-reference.md) |
| **Noyau Chromium C++** | Noyau autonome (`--moltskin-*` / `moltskin kernel-args`), 10 correctifs C++, couverture et guide de compilation | [Noyau autonome](../KERNEL_STANDALONE.md) · [chromium/README.md](../../chromium/README.md) · [Couverture](../../chromium/fingerprint-coverage.md) · [SLA](../../chromium/UPSTREAM_SLA.md) |
| **Vérification et sécurité** | Auto-contrôle local (`python3 scripts/verify_moltskin.py`), rapports de vérification, benchmarks et modèle de menace | [docs/VERIFICATION.md](../VERIFICATION.md) · [docs/BENCHMARKS.md](../BENCHMARKS.md) · [SECURITY.md](../../SECURITY.md) |
| **Historique des versions** | Historique complet des versions et notes de mise à niveau | [CHANGELOG.md](../../CHANGELOG.md) |

---

## Communauté

Les issues, suggestions de fonctionnalités et Pull Requests sont très bienvenues sur [GitHub Issues](https://github.com/yushui2022/Moltskin-Browser/issues) et [Discussions](https://github.com/yushui2022/Moltskin-Browser/discussions) — veuillez lire [CONTRIBUTING.md](../../CONTRIBUTING.md) avant d'ouvrir une PR. Moltskin restera **open source en permanence, sans module payant**, construit et maintenu avec la communauté.

- **Communauté Discord** : rejoignez notre serveur Discord officiel sur **[discord.gg/KaRR3RXVB](https://discord.gg/KaRR3RXVB)** pour échanger en direct sur les workflows Agent/MCP et les mises à jour.
- **Groupes QQ & WeChat** : scannez ci-dessous pour les discussions techniques et les retours — **Groupe QQ (`1107954733`, permanent)** ou **Groupe WeChat 3** (les groupes WeChat 1 et 2 sont complets ; si le code QR WeChat expire, rejoignez le groupe QQ ou ouvrez une issue pour une invitation renouvelée) :

<p align="center">
  <img src="../qq-group-qr.png" width="210" alt="Code QR du groupe communautaire QQ Moltskin Browser (1107954733)">
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="../wechat-group-3-qr.png" width="210" alt="Code QR du groupe communautaire WeChat Moltskin Browser 3">
</p>

> **Règles du groupe** : discussions techniques open source uniquement (correctifs Chromium, isolation d'empreinte, workflows Agent/MCP et rapports de bugs). La vente de comptes, la publicité pour proxys/VPN, la revente de versions payantes ou tout usage illicite sont strictement interdits.

Merci à la communauté [LINUX DO](https://linux.do) pour les discussions open source et les retours.

---

## Licence et conformité

Licence MIT — voir [LICENSE](../../LICENSE), [NOTICE](../../NOTICE) et [TRADEMARK.md](../../TRADEMARK.md).

- **Usage prévu et clause de non-responsabilité** : Moltskin est un gestionnaire local de profils de navigateur open source (licence MIT), destiné **exclusivement aux usages licites tels que la gestion multi-boutiques en e-commerce transfrontalier, la gestion de comptes réseaux sociaux à l'international, la recherche sur la confidentialité du navigateur et les tests QA multi-environnements**. Il est **strictement interdit** d'utiliser ce projet pour du scraping ou de la collecte non autorisée de données (Web, H5 ou API), le contournement de mesures anti-scraping ou de contrôles d'accès, la fraude publicitaire/promotionnelle, l'atteinte à la vie privée, toute activité illicite ou toute violation des lois applicables et des conditions d'utilisation des plateformes cibles. L'utilisateur assume l'entière responsabilité juridique de son usage ; les auteurs et contributeurs déclinent toute responsabilité en cas d'utilisation abusive.
- **Absence de service réseau ou de contournement** : Moltskin est strictement un gestionnaire de navigateur local et **ne fournit aucun service VPN, proxy ou de contournement réseau** (et n'inclut aucun outil de contournement de CAPTCHA).
- **Marque et versions officielles** : la licence MIT couvre uniquement le code source et n'accorde aucun droit sur le nom ou le logo `Moltskin` ([TRADEMARK.md](../../TRADEMARK.md)). Les binaires officiels sont publiés exclusivement sur [GitHub Releases](https://github.com/yushui2022/Moltskin-Browser/releases).
