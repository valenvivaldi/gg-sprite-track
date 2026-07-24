# Fortnite.GG Sprite Tracker

Visor de escritorio (sin navegador) para el catálogo de sprites de
[fortnite.gg/sprites](https://fortnite.gg/sprites). Se auto-extrae el catálogo
por HTTP, descarga los iconos y te deja marcar cuáles **tienes** y cuáles tienes
**masterizados**. Opcionalmente sincroniza (bidireccional) con tu cuenta de
fortnite.gg mediante tu cookie de sesión.

## Uso rápido (con Python)

```bash
pip install -r requirements.txt
python sprite_tracker.py            # abre la app
python sprite_tracker.py --fetch    # solo actualiza catálogo + iconos por consola
```

## Ejecutable portable

Descárgalo desde la sección **Releases** (`.exe` para Windows, `.app` para macOS),
o compílalo tú:

```bash
pip install pyinstaller
pyinstaller --windowed --onefile --name "Sprite Tracker" --icon water.ico  sprite_tracker.py   # Windows
pyinstaller --windowed --onefile --name "Sprite Tracker" --icon water.icns sprite_tracker.py   # macOS
```

## Sincronizar con tu cuenta

1. Inicia sesión en fortnite.gg en tu navegador.
2. Copia tu cookie de sesión (`fngg_login`) desde DevTools → Application → Cookies,
   o pega la cabecera `Cookie:` entera.
3. En la app: **Conectar cuenta** → pega la cookie → *Conectar e importar*.

Modelo de niveles usado por la web: `-1` no lo tienes · `1` lo tienes · `5` masterizado.

## Datos

Se guardan localmente: catálogo (`catalog.json`), iconos (`icons/`), tu progreso
(`state.json`) y la cookie (`session.txt`). Nada se sube a ningún sitio salvo la
sincronización directa con fortnite.gg. En el ejecutable empaquetado se guardan en
`~/Library/Application Support/SpriteTracker/` (macOS).
