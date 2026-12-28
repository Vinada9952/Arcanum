# Contribuer à Arcanum

Merci de votre intérêt pour **Arcanum** ! Le projet a été pensé dès le départ pour être clair, modulaire et agréable à faire évoluer.

---

## 1. Préparer l'environnement de développement

```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe PySide6 pytest ruff
```

Lancez ensuite les vérifications pour vous assurer que tout fonctionne :

```powershell
.venv\Scripts\pytest.exe
.venv\Scripts\ruff.exe check src tests
```

Pour lancer Arcanum sans polluer votre profil personnel :

```powershell
.venv\Scripts\python.exe run_arcanum.py --data-dir ./.arcanum-dev-profile --debug
```

---

## 2. Principes de code

1. **Séparation stricte entre logique et interface** :
   - Ne mettez pas d'imports `PySide6` dans `arcanum/core/` ou `arcanum/privacy/blocklist.py` ou `arcanum/themes/manager.py`. Cela permet de tester toute la logique métier sans même démarrer Qt !
2. **Communication découplée** :
   - Utilisez `EventBus` (`arcanum/core/events.py`) ou des signaux Qt (`Signal`) plutôt que des références croisées entre widgets.
3. **Typage & lisibilité** :
   - Ajoutez `from __future__ import annotations` et des annotations de types sur toutes les fonctions publiques.
   - Documentez chaque module et classe avec une docstring claire et concise.
4. **Règles de style** :
   - Longueur de ligne : 100 caractères (`pyproject.toml`).
   - Avant chaque commit, lancez `ruff check src tests` et `pytest`.

---

## 3. Ajouter une fonctionnalité courante

### Ajouter un paramètre dans les Préférences
1. Ajoutez le champ avec sa valeur par défaut dans `BrowserConfig` (`src/arcanum/core/config.py`).
2. Ajoutez le contrôle UI correspondant dans `SettingsDialog` (`src/arcanum/ui/settings_dialog.py`).
3. Appliquez le changement à chaud dans `MainWindow._apply_live_config()` (`src/arcanum/ui/main_window.py`).
4. Ajoutez un test unitaire dans `tests/test_config_themes.py`.

### Ajouter une commande dans la Palette (`Ctrl+K`)
- Pour une commande globale : ajoutez un `PaletteItem` dans `MainWindow.open_command_palette()`.
- Pour une commande de plugin : appelez `context.register_command(PluginCommand(...))` dans `on_load()`.

### Ajouter une page interne `arcanum://ma-page`
1. Ajoutez `"ma-page"` à `INTERNAL_PAGES` dans `src/arcanum/core/url_utils.py`.
2. Créez une fonction `render_ma_page_html(...)` dans `src/arcanum/ui/internal_pages.py`.
3. Routez `host == "ma-page"` dans `ArcanumSchemeHandler.requestStarted()`.

---

## 4. Liste de vérification avant Pull Request

- [ ] `pytest` passe à 100 % (nouveaux tests inclus pour toute nouvelle logique).
- [ ] `ruff check src tests` ne rapporte aucune erreur.
- [ ] La documentation (`README.md`, `docs/`, `CHANGELOG.md`) est mise à jour si nécessaire.
- [ ] Les modifications restent ciblées et faciles à relire.
