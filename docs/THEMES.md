# Guide de création de Thèmes — Arcanum

Les thèmes d'Arcanum sont de simples fichiers **JSON**. Ils stylisent automatiquement l'interface Qt (barres, onglets horizontaux et verticaux, panneaux, menus, boîtes de dialogue), les icônes SVG et toutes les pages internes `arcanum://`.

---

## 1. Thèmes intégrés

- `midnight` — **Midnight Obsidian** (sombre, défaut)
- `parchment` — **Parchment Light** (clair)
- `nord` — **Nord Arctic** (sombre bleuté)
- `emerald_dark` — **Arcanum Emerald** (sombre émeraude)

---

## 2. Créer votre propre thème

Déposez un fichier `.json` dans `<data_dir>/themes/` (ou dans `src/arcanum/themes/presets/` si vous contribuez au projet).

Exemple `sunset.json` :

```json
{
  "id": "sunset",
  "name": "Sunset Warm",
  "author": "Votre Nom",
  "is_dark": true,
  "colors": {
    "bg_primary": "#161118",
    "bg_secondary": "#1F1722",
    "bg_elevated": "#2A1F2E",
    "bg_hover": "#36283B",
    "border": "#46344D",
    "text_primary": "#F8EEF9",
    "text_secondary": "#B9A2C0",
    "accent": "#F43F5E",
    "accent_hover": "#FB7185",
    "accent_text": "#FFFFFF",
    "success": "#10B981",
    "warning": "#F59E0B",
    "danger": "#EF4444",
    "private_accent": "#A855F7"
  }
}
```

Le thème apparaît immédiatement dans **Préférences → Apparence** et dans la **Palette de commandes (`Ctrl+K`)**.

---

## 3. Signification des 14 jetons de couleur

| Clé | Usage |
| --- | --- |
| `bg_primary` | Fond principal de la fenêtre et des listes |
| `bg_secondary` | Barre de navigation, panneau latéral, barre d'état, cartes `arcanum://` |
| `bg_elevated` | Omnibox, onglet actif, champs de saisie, menus déroulants |
| `bg_hover` | Survol des boutons, onglets et éléments de liste |
| `border` | Bordures subtiles et séparateurs |
| `text_primary` | Texte principal et icônes SVG |
| `text_secondary` | Texte secondaire, URLs, horodatages |
| `accent` | Couleur d'accentuation principale (focus, boutons primaires, onglet actif) |
| `accent_hover` | Survol des boutons primaires |
| `accent_text` | Texte affiché sur un fond `accent` |
| `success` | Indicateur HTTPS et Arcanum Shield actif |
| `warning` | Étoile favori et alerte HTTP non chiffré |
| `danger` | Actions destructrices (effacement des données) |
| `private_accent` | Couleur d'accentuation automatique en **Navigation Privée** |
