# Arcanum

**Navigateur web open-source moderne, modulaire, hackable et respectueux de la vie privée.**

Construit en Python avec **PySide6 / Qt 6 WebEngine (Chromium)**, Arcanum combine la compatibilité web complète de Chromium (HTML5, CSS3, ES2024+, WebGL, WebRTC, PDF, Chrome DevTools) avec une architecture propre et découplée conçue pour être **facile à lire, modifier et étendre**.

---

## Fonctionnalités principales

- **Arcanum Shield (Vie privée & Anti-Pub YouTube intégrés)**
  - Blocage réseau temps réel des publicités, pisteurs et scripts de télémétrie (y compris endpoints publicitaires YouTube `/pagead/`, `/api/stats/ads`, `/ad_break`).
  - **Bouclier YouTube pré-exécution** (`QWebEngineScript`) : nettoie `ytInitialPlayerResponse`, `ytInitialData` et les réponses API `fetch` (`adPlacements`, `playerAds`, `adSlots`), masque les encarts sponsorisés et saute automatiquement toute pub vidéo résiduelle.
  - Nettoyage automatique des paramètres de pistage d'URL (`utm_*`, `fbclid`, `gclid`, `mc_eid`, etc.).
  - En-têtes de confidentialité `DNT: 1` et `Sec-GPC: 1`.
  - Mise en pause par site (liste blanche) en un clic et compteur en temps réel.
  - **Clear Cookies / Reset sélectif (`Ctrl+Shift+Suppr`)** : ouvre un pop-up listant les sites avec cookies/traqueurs afin de **cocher ceux à conserver** (mémorisés automatiquement pour les nettoyages suivants) et efface tout le reste (cookies, cache HTTP et `localStorage`/`sessionStorage`).
  - **Navigation Privée** (`Ctrl+Shift+N`) avec profil Chromium 100 % en mémoire (aucun historique, cookie ni cache disque).
- **Espaces isolés (façon Opera) & Îlots d'onglets**
  - **Pages rapides (panneaux coulissants)** : le bouton globe de la barre gauche ajoute une page web avec le **nom, le logo (texte/emoji ou image) et la couleur de votre choix** ; un clic l'ouvre dans un panneau qui glisse par-dessus le navigateur à gauche (`Échap` pour fermer, clic droit pour modifier/supprimer). Les pages rapides gardent leur propre session.
  - **Onglets épinglés compacts** : icône seule, regroupés au début de la barre.
  - **Barre gauche d'espaces personnalisables** (*Personnel*, *Travail*, *Médias*, ou vos propres espaces avec nom, icône et couleur) : **chaque espace possède son propre `QWebEngineProfile` (cookies, sessions connectées, stockage local et cache 100 % séparés, comme des navigateurs indépendants)**.
  - **Îlots / Groupes d'onglets colorés et rétractables** : créez un îlot depuis le clic droit sur un onglet, regroupez vos onglets, réduisez/dépliez l'îlot en un clic et conservez-les entre deux sessions.
  - Bascule instantanée entre barre d'onglets horizontale et verticale (`Ctrl+Shift+V`), épinglage, coupure du son par onglet, duplication et réouverture d'onglet fermé (`Ctrl+Shift+T`).
- **Productivité & clavier d'abord**
  - **Omnibox intelligente** avec détection URL/recherche et raccourcis `!bang` (`!w`, `!gh`, `!mdn`, `!ddg`, `!g`, `!sp`, `!br`, `!eco`).
  - **Palette de commandes** (`Ctrl+K`) pour rechercher et exécuter n'importe quelle commande, changer de thème, sauter vers un onglet ouvert ou ouvrir un favori.
  - **Panneau latéral rétractable** (`Ctrl+B`) regroupant Favoris, Historique, Téléchargements et un **Bloc-notes persistant** lié aux pages consultées.
  - **Pages internes `arcanum://`** (`arcanum://newtab`, `arcanum://history`, `arcanum://bookmarks`, `arcanum://about`).
  - **Page Scraper intégré (`Ctrl+Shift+S`)** : extrait en direct depuis le DOM (même sur les sites JavaScript/SPA) le **code HTML complet**, les **CSS/JS**, les métadonnées, titres, paragraphes, liens, images, tableaux ou tout **sélecteur CSS personnalisé**, avec export **HTML, JSON, CSV ou Markdown**.
  - **Téléchargeur Vidéo intégré `yt-dlp` (`Ctrl+Shift+Y`)** : télécharge les vidéos de YouTube et 1000+ sites ainsi que **n'importe quel flux vidéo/audio détecté** sur la page (`.m3u8`, `.mpd`, `.mp4`, `.webm`, `<video>`, `<iframe>`) avec choix de qualité, barre de progression en direct et prise en charge des cookies de l'espace actif.
  - Recherche inline (`Ctrl+F`), zoom fluide (`Ctrl++`/`Ctrl+-`/`Ctrl+0`) et **Chrome DevTools intégrés** (`F12`).
- **Gestionnaire de mots de passe**
  - Coffre local chiffré avec un mot de passe principal, accessible depuis le menu principal.
  - Confirmation avant chaque nouvel enregistrement; identifiants gérables (ajout, consultation, modification et suppression).
  - Sur une origine HTTPS enregistrée, une suggestion apparaît au focus du champ mot de passe; Windows Hello doit confirmer avant le remplissage. Désactivé dans les fenêtres privées.
  - Sous Windows, après le premier déverrouillage, la clé est protégée par DPAPI pour le compte Windows courant; le coffre s'ouvre ensuite sans ressaisir le mot de passe principal. Sur les autres plateformes, le déverrouillage reste manuel.
  - Le coffre est conservé dans `passwords.vault` dans le dossier de données Arcanum.
- **Fonds d'écran animés** (Préférences → Fond d'écran) pour la page Nouvel onglet et les pages `arcanum://` : **aurores boréales réalistes**, **galaxie spirale en rotation**, **couleurs dynamiques** (3 couleurs au choix), **image** personnalisée ou **vidéo en boucle** (servie par un mini serveur local `127.0.0.1` avec support `Range`), avec réglage de l'assombrissement.
- **Thèmes déclaratifs, Extensions & Plugins Python**
  - **Gestionnaire d'Extensions (`Ctrl+Shift+E` / bouton puzzle)** : installez des **WebExtensions Chromium** (dossier `manifest.json` ou `.zip`), des **Userscripts** (`.user.js` compatibles Tampermonkey), créez vos propres scripts dans l'éditeur intégré ou importez des **plugins Python** (`.py`).
  - 4 thèmes intégrés (`Midnight Obsidian`, `Parchment Light`, `Nord Arctic`, `Arcanum Emerald`) + création de nouveaux thèmes en déposant un simple fichier JSON.
  - 3 plugins natifs inclus : **Mode Lecture** (`Alt+R`), **Mode Sombre Forcé** (`Alt+D`) et **Minuteur Focus** (Pomodoro).

---

## Démarrage rapide

### Prérequis
- **Python 3.11+** (testé avec Python 3.12)
- `uv` (recommandé) ou `pip`

### Installation

Avec `uv` :
```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
```

Ou avec `pip` :
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

### Lancer Arcanum

```powershell
# Via le lanceur direct (fonctionne même sans pip install -e .)
.venv\Scripts\python.exe run_arcanum.py

# Ou via la commande installée
arcanum

# Ou en module Python
python -m arcanum
```

### Options CLI utiles

```powershell
# Ouvrir directement une ou plusieurs URL / recherches
python run_arcanum.py https://python.org "pyside6 documentation"

# Lancer directement une fenêtre en Navigation Privée
python run_arcanum.py --private

# Utiliser un dossier de profil isolé (idéal pour tester ou en mode portable)
python run_arcanum.py --data-dir ./.arcanum-dev-profile

# Afficher les journaux de débogage
python run_arcanum.py --debug

# Désactiver WebGL globalement tout en gardant les autres fonctions GPU
python run_arcanum.py --disable-webgl https://github.com

# Lancer sans le superviseur de relance automatique anti-crash
python run_arcanum.py --no-supervisor
```

---

## Structure du code (pensée pour être facile à modifier)

```text
Projet Arcanum/
├── run_arcanum.py              # Lanceur direct
├── pyproject.toml              # Dépendances, métadonnées, pytest & ruff
├── docs/                       # Documentation complète
│   ├── ARCHITECTURE.md         # Architecture détaillée & flux d'événements
│   ├── PLUGINS.md              # Créer un plugin Python en quelques minutes
│   ├── THEMES.md               # Créer un thème personnalisé en JSON
│   └── SHORTCUTS.md            # Raccourcis clavier & raccourcis !bang
├── src/arcanum/
│   ├── app.py                  # Bootstrap QApplication, profils standard & privé
│   ├── core/                   # Logique métier sans dépendance UI
│   │   ├── config.py           # Préférences JSON typées (BrowserConfig)
│   │   ├── events.py           # Bus d'événements pub/sub (EventBus)
│   │   ├── storage.py          # Persistance SQLite (historique, favoris, notes, sessions)
│   │   ├── url_utils.py        # Omnibox, moteurs de recherche & !bangs
│   │   └── shortcuts.py        # Registre unique des raccourcis clavier
│   ├── privacy/                # Arcanum Shield
│   │   ├── blocklist.py        # Filtrage de domaines & nettoyage d'URL
│   │   ├── interceptor.py      # Intercepteur réseau Qt WebEngine
│   │   └── default_blocklist.txt
│   ├── themes/                 # Moteur de thèmes JSON -> QSS
│   │   ├── manager.py
│   │   └── presets/            # midnight, parchment, nord, emerald_dark
│   ├── plugins/                # Système de plugins extensible
│   │   ├── base.py             # ArcanumPlugin & PluginContext
│   │   ├── manager.py          # Découverte, cycle de vie & hooks
│   │   └── builtin/            # reader_mode, dark_web, focus_timer
│   └── ui/                     # Widgets PySide6 découplés
│       ├── main_window.py      # Assemblage principal
│       ├── tab_manager.py      # Onglets horizontaux & verticaux
│       ├── navigation_bar.py   # Barre d'adresse, Shield, menus
│       ├── web_view.py         # Vue Chromium personnalisée
│       ├── sidebar.py          # Favoris, Historique, Fichiers, Notes
│       ├── command_palette.py  # Palette rapide (Ctrl+K)
│       ├── find_bar.py         # Recherche dans la page (Ctrl+F)
│       ├── download_manager.py # Suivi des téléchargements
│       ├── settings_dialog.py  # Préférences en 5 onglets
│       ├── internal_pages.py   # Pages arcanum:// en HTML5/CSS3
│       └── icons.py            # Icônes vectorielles SVG dynamiques
└── tests/                      # Tests unitaires & smoke tests UI headless
```

### Guide « Où modifier quoi ? »

| Vous voulez modifier… | Fichier à éditer |
| --- | --- |
| Un raccourci clavier | `src/arcanum/core/shortcuts.py` |
| Un moteur de recherche ou un `!bang` | `src/arcanum/core/url_utils.py` |
| Une préférence par défaut | `src/arcanum/core/config.py` |
| Les règles de blocage de pisteurs | `src/arcanum/privacy/default_blocklist.txt` (ou `<profil>/custom_blocklist.txt`) |
| Un thème existant ou en créer un | `src/arcanum/themes/presets/*.json` (ou `<profil>/themes/*.json`) |
| La page Nouvel Onglet (`arcanum://newtab`) | `src/arcanum/ui/internal_pages.py` |
| Ajouter un plugin | `src/arcanum/plugins/builtin/` (ou `<profil>/plugins/*.py`) |
| La barre de navigation ou l'Omnibox | `src/arcanum/ui/navigation_bar.py` |
| Le comportement des onglets | `src/arcanum/ui/tab_manager.py` |

---

## Compiler en exécutable Windows (`.exe`) avec Nuitka

Arcanum se compile nativement en exécutable Windows grâce à **Nuitka** ([packaging/build_nuitka.py](packaging/build_nuitka.py)). Un script alternatif PyInstaller ([packaging/build_exe.py](packaging/build_exe.py)) est également fourni.

### 1. Installer Nuitka
```powershell
uv pip install --python .venv\Scripts\python.exe nuitka ordered-set zstandard
```

### 2. Lancer la compilation Nuitka
```powershell
# Mode standalone (recommandé — démarrage rapide avec QtWebEngine)
.\build_nuitka.bat
# ou .\build_exe.bat
# ou directement :
.venv\Scripts\python.exe packaging\build_nuitka.py --clean

# Générer un exécutable unique (dist\Arcanum.exe)
.venv\Scripts\python.exe packaging\build_nuitka.py --onefile

# Générer le dossier portable + une archive ZIP distribuable
.venv\Scripts\python.exe packaging\build_nuitka.py --clean --zip
```

L'exécutable est généré dans `dist\Arcanum\Arcanum.exe` (ou `dist\Arcanum.exe` avec `--onefile`) avec son icône Windows (`assets\arcanum.ico`), la liste Arcanum Shield, le bouclier YouTube et tous les thèmes intégrés.

---

## Tests & qualité de code

```powershell
# Lancer tous les tests (unitaires + tests UI headless)
.venv\Scripts\pytest.exe

# Vérifier le style et les imports avec Ruff
.venv\Scripts\ruff.exe check src tests
```

---

## Documentation détaillée

- [Architecture & Conception](docs/ARCHITECTURE.md)
- [Guide des Extensions (WebExtensions & Userscripts)](docs/EXTENSIONS.md)
- [Guide des Plugins Python](docs/PLUGINS.md)
- [Guide des Thèmes](docs/THEMES.md)
- [Raccourcis Clavier & Bangs](docs/SHORTCUTS.md)
- [Guide de Contribution](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

---

## Licence

Distribué sous licence **GNU General Public License v3.0 (GPL-3.0-or-later)**. Voir [LICENSE](LICENSE) pour le texte complet.
