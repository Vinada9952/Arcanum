# Guide des Extensions — Arcanum

Arcanum intègre un **Gestionnaire d'Extensions** accessible directement depuis :
- le bouton **Extensions** (icône puzzle) dans la barre de navigation ;
- le raccourci **`Ctrl+Shift+E`** ;
- la palette de commandes **`Ctrl+K`** → *Gérer les extensions*.

---

## 1. Formats d'extensions supportés

| Format | Extension / Structure | Cas d'usage |
| --- | --- | --- |
| **WebExtension (Chromium)** | Dossier contenant `manifest.json` ou archive `.zip` | Injecte automatiquement les `content_scripts` (JS & CSS) sur les sites correspondants (`matches`, `exclude_matches`, `run_at`, `all_frames`). |
| **Userscript** | Fichier `.user.js` (format Tampermonkey / Greasemonkey) | Compatible avec des milliers de scripts communautaires (`@match`, `@include`, `@exclude`, `@run-at`, `GM_addStyle`). |
| **Plugin Python Arcanum** | Fichier `.py` sous-classant `ArcanumPlugin` | Accès natif à l'interface, aux commandes `Ctrl+K`, à `EventBus` et au stockage local (voir [PLUGINS.md](PLUGINS.md)). |

---

## 2. Installer une extension en 2 clics

1. Ouvrez le Gestionnaire d'Extensions (**`Ctrl+Shift+E`**).
2. Choisissez :
   - **Installer (.zip / .user.js / .py)...** pour importer un fichier directement ;
   - **Charger dossier décompressé...** pour charger une extension Web locale (dossier contenant `manifest.json`) ;
   - **+ Nouveau Userscript** pour écrire et activer un script JavaScript personnalisé depuis l'éditeur intégré.
3. Les scripts sont injectés immédiatement dans le profil Chromium actif sans redémarrer Arcanum (actualisez simplement la page concernée).

---

## 3. Exemple d'extension Web (`manifest.json`)

Créez un dossier `mon_extension/` contenant deux fichiers :

**`manifest.json`**
```json
{
  "manifest_version": 3,
  "name": "Mon Style GitHub",
  "version": "1.0.0",
  "description": "Personnalise l'affichage de GitHub.",
  "content_scripts": [
    {
      "matches": ["https://github.com/*"],
      "css": ["style.css"],
      "js": ["content.js"],
      "run_at": "document_end"
    }
  ]
}
```

**`content.js`**
```javascript
console.log("Extension Mon Style GitHub active sur", location.href);
```

Chargez ensuite ce dossier via **Charger dossier décompressé...** dans Arcanum !

---

## 4. Emplacement des fichiers

Les extensions installées sont stockées dans votre profil utilisateur (`<data_dir>`) :
- `<data_dir>/extensions/webext/` : WebExtensions décompressées
- `<data_dir>/extensions/userscripts/` : Userscripts `.user.js`
- `<data_dir>/extensions/extensions_state.json` : état activé/désactivé
- `<data_dir>/plugins/` : plugins Python utilisateur
