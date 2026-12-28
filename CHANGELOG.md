# Changelog — Arcanum

Toutes les modifications notables du projet **Arcanum** sont documentées dans ce fichier.
Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le versionnage sémantique.

## [0.1.0] — 2026-12-27

### Ajouté
- **Moteur web moderne** basé sur Qt 6 WebEngine (Chromium) via PySide6.
- **Arcanum Shield** :
  - Blocage réseau intégré de plus de 90 domaines publicitaires et pisteurs (extensible via `custom_blocklist.txt`).
  - Nettoyage automatique des paramètres de suivi d'URL (`utm_*`, `fbclid`, `gclid`, `msclkid`, etc.).
  - En-têtes de confidentialité `DNT: 1` et `Sec-GPC: 1`.
  - Liste blanche par site en un clic + compteur en direct par onglet et statistiques globales.
- **Navigation Privée** (`Ctrl+Shift+N` ou `--private`) avec profil Chromium strictement en mémoire et thème visuel distinctif.
- **Gestion avancée des onglets** : bascule instantanée horizontal / vertical (`Ctrl+Shift+V`), épinglage, coupure du son, duplication, réouverture d'onglet fermé (`Ctrl+Shift+T`) et restauration de session.
- **Omnibox intelligente** : détection automatique URL / localhost / IPv4 / recherche et raccourcis `!bang` (`!w`, `!gh`, `!mdn`, `!ddg`, `!g`, etc.).
- **Palette de commandes** (`Ctrl+K`) unifiant commandes, thèmes, plugins, onglets ouverts et favoris.
- **Panneau latéral rétractable** (`Ctrl+B`) : Favoris, Historique, Téléchargements et Bloc-notes persistant lié aux pages visitées.
- **Pages internes natives `arcanum://`** : `newtab`, `history`, `bookmarks`, `about`.
- **Système de thèmes JSON** livré avec 4 thèmes (`midnight`, `parchment`, `nord`, `emerald_dark`) + chargement automatique des thèmes utilisateur.
- **Système de plugins Python** avec 3 plugins intégrés : Mode Lecture (`Alt+R`), Mode Sombre Forcé (`Alt+D`) et Minuteur Focus (Pomodoro).
- **Outils intégrés** : recherche dans la page (`Ctrl+F`), gestionnaire de téléchargements, Chrome DevTools (`F12`), fenêtre de préférences en 5 onglets.
- **Suite de tests automatisés** (`pytest` + smoke tests UI headless) et documentation complète.
