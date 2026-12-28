# Guide de création de Plugins — Arcanum

Arcanum intègre un système de plugins en Python pur permettant d'ajouter des commandes dans la palette (`Ctrl+K`), d'injecter du CSS/JavaScript dans les pages, ou de réagir aux événements de navigation.

---

## 1. Où placer un plugin ?

- **Plugin personnel** : déposez un fichier `.py` dans le dossier `<data_dir>/plugins/` (le chemin exact est affiché dans **Préférences → Plugins**).
- **Plugin intégré au dépôt** : ajoutez-le dans `src/arcanum/plugins/builtin/` et enregistrez-le dans `get_builtin_plugins()`.

Au démarrage, `PluginManager` découvre automatiquement chaque fichier `.py` (ignorant ceux qui commencent par `_`).

---

## 2. Exemple complet en 25 lignes

Créez `<data_dir>/plugins/highlight_links.py` :

```python
from arcanum.plugins.base import (
    ArcanumPlugin,
    PluginCommand,
    PluginContext,
    PluginMetadata,
)


class HighlightLinksPlugin(ArcanumPlugin):
    metadata = PluginMetadata(
        id="highlight_links",
        name="Surligner les liens",
        version="1.0.0",
        description="Met en évidence tous les liens cliquables de la page active.",
        author="Votre Nom",
    )

    def __init__(self) -> None:
        super().__init__()
        self._active = False

    def on_load(self, context: PluginContext) -> None:
        super().on_load(context)
        context.register_command(
            PluginCommand(
                id="highlight_links.toggle",
                title="Surligner / masquer les liens de la page",
                callback=self.on_trigger,
                category="Plugins",
            )
        )

    def on_trigger(self) -> None:
        if self.context is None:
            return
        self._active = not self._active
        if self._active:
            self.context.inject_css(
                "arcanum-highlight-links",
                "a { outline: 2px solid #F59E0B !important; border-radius: 3px; }",
            )
            self.context.show_status("Liens surlignés !", 2500)
        else:
            self.context.remove_css("arcanum-highlight-links")
            self.context.show_status("Surlignage retiré.", 2500)
```

Redémarrez Arcanum, activez **Surligner les liens** dans **Préférences → Plugins**, puis lancez-le depuis la palette de commandes (`Ctrl+K`) !

---

## 3. Référence de l'API `PluginContext`

Chaque plugin activé reçoit un objet `self.context` (`PluginContext`) exposant :

| Méthode / Attribut | Description |
| --- | --- |
| `open_tab(url: str)` | Ouvre un nouvel onglet sur l'URL indiquée. |
| `current_url() -> str` | Retourne l'URL de l'onglet actif. |
| `run_js(script: str, callback=None)` | Exécute du JavaScript dans la page active. |
| `inject_css(style_id: str, css: str)` | Injecte ou met à jour une balise `<style id="...">`. |
| `remove_css(style_id: str)` | Supprime la balise `<style>` correspondante. |
| `show_status(message: str, timeout_ms=4000)` | Affiche un message dans la barre d'état. |
| `register_command(cmd: PluginCommand)` | Enregistre une commande dans la palette (`Ctrl+K`). |
| `event_bus` | Accès au bus d'événements (`subscribe` / `emit`). |
| `config_manager` | Accès à la configuration globale. |
| `storage_manager` | Accès au stockage SQLite. |

---

## 4. Hooks de cycle de vie (`ArcanumPlugin`)

- `on_load(context)` : appelé lors de l'activation du plugin.
- `on_unload()` : appelé lors de la désactivation ou à la fermeture de la fenêtre (pensez à nettoyer vos styles ou timers).
- `on_page_loaded(url, ok)` : appelé lorsqu'une page termine son chargement.
- `on_url_changed(url)` : appelé lorsque l'URL de l'onglet actif change.
- `on_trigger()` : action principale lorsqu'on déclenche le plugin.

> **Isolation des erreurs** : toute exception levée dans un plugin est capturée et journalisée par `PluginManager` afin de ne jamais planter le navigateur.
