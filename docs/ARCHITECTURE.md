# Architecture d'Arcanum

Ce document présente l'organisation interne d'Arcanum afin que tout développeur puisse comprendre rapidement comment les composants interagissent et où intervenir.

---

## 1. Vue d'ensemble en couches

Arcanum suit une architecture en **5 couches faiblement couplées** :

```mermaid
flowchart TD
    Entry["app.py (ArcanumApplication)"] --> Core["core/ (Config, EventBus, Storage, URL, Shortcuts)"]
    Entry --> Privacy["privacy/ (TrackerBlocker, Interceptor, YouTube Shield)"]
    Entry --> Ext["extensions/ (WebExtensions manifest.json, Userscripts .user.js)"]
    Entry --> Themes["themes/ (ThemeManager, presets/*.json)"]
    Entry --> UI["ui/ (MainWindow, TabManager, NavigationBar, WebView, Sidebar, ExtensionsDialog)"]
    UI --> Plugins["plugins/ (PluginManager, PluginContext, builtin/*)"]
    UI --> Ext
    UI --> Core
    UI --> Themes
    UI --> Privacy
    Plugins --> Core
```

### Pourquoi cette séparation ?
- Les modules `core/`, `privacy/blocklist.py` et `themes/manager.py` sont en **Python pur** (zéro dépendance Qt). Ils sont rapides, réutilisables et testables isolément.
- Les composants graphiques dans `ui/` communiquent vers le haut via des **signaux Qt** (`Signal`) et ne modifient pas directement les autres panneaux : `MainWindow` joue le rôle d'orchestrateur léger.
- Les fonctionnalités transversales (plugins, statistiques, notifications) s'appuient sur le bus **`EventBus`**.

---

## 2. Profils Chromium (Standard vs Navigation Privée)

`ArcanumApplication._create_profile()` crée deux types de `QWebEngineProfile` :

| Aspect | Fenêtre Standard | Fenêtre Privée (`Ctrl+Shift+N`) |
| --- | --- | --- |
| Stockage Chromium | Disque (`<data_dir>/webengine/`) | Strictement en mémoire (`isOffTheRecord() == True`) |
| Cookies persistants | Autorisés | Désactivés (`NoPersistentCookies`) |
| Historique SQLite | Enregistré | Jamais enregistré |
| Restauration de session | Sauvegardée à la fermeture | Ignorée |
| Schéma `arcanum://` | Actif (`ArcanumSchemeHandler`) | Actif (avec bandeau Navigation Privée) |
| Arcanum Shield | Actif (`ArcanumRequestInterceptor`) | Actif |
| Thème visuel | Couleur d'accent standard | Couleur `private_accent` + badge **Privé** |

---

## 3. Flux réseau & Arcanum Shield

Chaque requête HTTP/HTTPS émise par Chromium traverse `ArcanumRequestInterceptor.interceptRequest()` (exécuté sur le thread IO de Chromium) :

1. **En-têtes de confidentialité** : ajoute `DNT: 1` et `Sec-GPC: 1` selon la configuration.
2. **Filtrage de sous-ressources** : si la requête n'est pas le document principal (`ResourceTypeMainFrame`) et correspond à `TrackerBlocker.should_block(url, first_party_url)`, la requête est immédiatement bloquée (`info.block(True)`).
3. **Nettoyage d'URL** : pour les navigations principales, les paramètres de pistage (`utm_*`, `fbclid`, `gclid`, etc.) sont retirés et la navigation est redirigée proprement (`info.redirect(...)`).
4. **Synchronisation UI thread-safe** : les callbacks de l'intercepteur émettent des signaux Qt (`_tracker_blocked_signal` / `_params_stripped_signal`) vers le thread principal pour incrémenter le compteur de l'onglet et la base SQLite sans condition de course.

---

## 4. Bus d'événements (`EventBus`)

Défini dans `src/arcanum/core/events.py`, le bus expose les événements standards suivants :

| Événement | Payload principal | Émetteur |
| --- | --- | --- |
| `tab.changed` | `url` | `MainWindow` |
| `page.url_changed` | `url` | `MainWindow` |
| `page.title_changed` | `title` | `MainWindow` |
| `page.loaded` | `url`, `ok` | `MainWindow` |
| `privacy.tracker_blocked` | `url`, `site` | `MainWindow` |
| `privacy.params_stripped` | `url`, `count` | `MainWindow` |
| `storage.bookmark_changed` | `url` | `MainWindow` |
| `storage.history_updated` | `url`, `title` | `MainWindow` |
| `download.started` | `filename`, `path` | `DownloadManager` |
| `download.updated` | `download_id`, `state` | `DownloadManager` |
| `config.changed` | `key`, `value`, `old_value` | `ConfigManager` |
| `theme.changed` | `theme_id` | `MainWindow` |
| `plugin.toggled` | `plugin_id`, `enabled` | `PluginManager` |

---

## 5. Persistance des données

Toutes les données locales résident dans `<data_dir>` (par défaut `%APPDATA%\Arcanum` sur Windows, `~/.config/arcanum` sur Linux, `~/Library/Application Support/Arcanum` sur macOS, ou surchargé via `--data-dir` / `ARCANUM_DATA_DIR`) :

```text
<data_dir>/
├── config.json             # Préférences utilisateur lisibles
├── arcanum.db              # Base SQLite (WAL) : history, bookmarks, downloads, session_tabs, notes, privacy_stats
├── custom_blocklist.txt    # (Optionnel) Domaines supplémentaires à bloquer
├── themes/                 # (Optionnel) Thèmes JSON personnalisés
├── extensions/             # WebExtensions (webext/) et Userscripts (userscripts/)
├── plugins/                # (Optionnel) Plugins Python utilisateur (*.py)
└── webengine/              # Cache et stockage Chromium (profil standard uniquement)
```
