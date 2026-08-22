#!/usr/bin/env python3
"""Fortnite.GG Sprite Tracker.

Visor de escritorio (sin navegador) para el catalogo de sprites de
https://fortnite.gg/sprites . El programa se auto-extrae el catalogo por HTTP,
descarga los iconos y te deja marcar cuales tienes y cuales tienes masterizados.

Modelo de datos (tal cual lo usa la web):
  - level va de -1 (no lo tienes) a 5.
  - owned    = level > -1
  - mastered = level == 5

Estado propio guardado en state.json. El catalogo en catalog.json y los
iconos en icons/. Nada se sube a ningun sitio: todo es local.
"""

import json
import os
import re
import sys
import threading
import urllib.request

BASE = "https://fortnite.gg"
SPRITES_URL = BASE + "/sprites"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36")

if getattr(sys, "frozen", False):
    # empaquetado (PyInstaller): datos en carpeta de usuario siempre escribible
    HERE = os.path.expanduser("~/Library/Application Support/SpriteTracker")
    os.makedirs(HERE, exist_ok=True)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CATALOG_PATH = os.path.join(HERE, "catalog.json")
SEASONS_PATH = os.path.join(HERE, "seasons.json")
STATE_PATH = os.path.join(HERE, "state.json")
ICON_DIR = os.path.join(HERE, "icons")

RARITY_COLORS = {
    "rare": "#33b1ff",
    "epic": "#b06bff",
    "legendary": "#f0a030",
    "mythic": "#f5d000",
    "special": "#ff5aa0",
}


# --------------------------------------------------------------------------
# Extraccion del catalogo (via HTTP, sin navegador)
# --------------------------------------------------------------------------

_CARD_RE = re.compile(
    r"<div class='sprite-card'([^>]*)>(.*?)</div>\s*</div>\s*</div>",
    re.DOTALL,
)
_ATTR_RE = re.compile(r"data-(\w+)='([^']*)'")


def _http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=timeout).read()


def _is_challenge(html):
    """True si la respuesta es la pagina de verificacion de Cloudflare."""
    low = html.lower()
    return ("sprite-card" not in html) and (
        "security check" in low or "just a moment" in low
        or "un momento" in low or "cf-challenge" in low or "cf_chl" in low
    )


_SEASON_FILTER_RE = re.compile(
    r"data-sprite-season='(\d+)'[^>]*>([^<]+)<")


def parse_season_labels(html):
    """{41: 'C7 S3', ...} leido del bloque #sprites-season-filters de la web."""
    return {int(n): lbl.strip() for n, lbl in _SEASON_FILTER_RE.findall(html)}


def fetch_catalog(cookie=""):
    """Descarga y parsea el catalogo de sprites desde la web.

    Si se pasa cookie (la de tu navegador) la peticion va autenticada; hace
    falta cuando Cloudflare exige el 'security check' para visitas anonimas.
    """
    if cookie:
        req = _auth_request(SPRITES_URL, cookie)
        html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
    else:
        html = _http_get(SPRITES_URL).decode("utf-8", "replace")
    cards = []
    # Cada tarjeta empieza con <div class='sprite-card ...' ...> (logueado anade owned/mastered)
    for m in re.finditer(r"<div class='sprite-card[^']*'([^>]*)>", html):
        attrs = dict(_ATTR_RE.findall(m.group(1)))
        # trozo de HTML de la tarjeta para sacar nombre / icono / drop
        chunk = html[m.end():m.end() + 900]
        icon_m = re.search(r"src='(/img/x/sprites/icons/[^']+)'", chunk)
        name_m = re.search(r"class='sprite-name'[^>]*>([^<]+)<", chunk)
        pills = re.findall(r"class='sprite-pill[^']*'>([^<]+)<", chunk)
        drop = ""
        for p in pills:
            if "%" in p:
                drop = p.strip()
                break
        cards.append({
            "id": int(attrs.get("sprite", "0")),
            "name": (name_m.group(1).strip() if name_m else ""),
            "parent": attrs.get("parent", ""),
            "rarity": attrs.get("rarity", ""),
            "variant": attrs.get("variant", ""),
            "season": int(attrs["season"]) if attrs.get("season", "").isdigit() else None,
            "unreleased": attrs.get("unreleased", "0") == "1",
            "drop": drop,
            "icon": icon_m.group(1) if icon_m else "",
        })
    if not cards:
        if _is_challenge(html):
            raise RuntimeError(
                "fortnite.gg pide un 'security check' de Cloudflare.\n"
                "Abri https://fortnite.gg/sprites en Chrome, completa el check y\n"
                "pulsa 'Conectar cuenta' para leer la cookie del navegador."
            )
        raise RuntimeError("No se encontro ningun sprite en la pagina.")
    labels = parse_season_labels(html)
    if labels:
        with open(SEASONS_PATH, "w", encoding="utf-8") as f:
            json.dump(labels, f, ensure_ascii=False, indent=1)
    cards.sort(key=lambda c: c["id"])
    with open(CATALOG_PATH, "w", encoding="utf-8") as f:
        json.dump(cards, f, ensure_ascii=False, indent=1)
    return cards


def download_icons(catalog, progress=None, workers=12):
    """Descarga (en paralelo) los iconos que falten en icons/."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    os.makedirs(ICON_DIR, exist_ok=True)

    pending = []
    for c in catalog:
        if not c["icon"]:
            continue
        fname = c["icon"].split("/")[-1]
        dest = os.path.join(ICON_DIR, fname)
        if not os.path.exists(dest):
            pending.append((c, dest))

    total = len(pending)
    if total == 0:
        if progress:
            progress(len(catalog), len(catalog), "")
        return

    def grab(item):
        c, dest = item
        try:
            data = _http_get(BASE + c["icon"], timeout=20)
            with open(dest, "wb") as f:
                f.write(data)
        except Exception:
            pass
        return c["name"]

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = [ex.submit(grab, it) for it in pending]
        for fut in as_completed(futures):
            done += 1
            if progress:
                progress(done, total, fut.result())


def load_catalog():
    if os.path.exists(CATALOG_PATH):
        with open(CATALOG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return None


def load_seasons():
    """{41: 'C7 S3', ...} guardado por fetch_catalog (o {} si no hay)."""
    if os.path.exists(SEASONS_PATH):
        with open(SEASONS_PATH, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    return {}


def season_label(n, labels):
    """Etiqueta visible de una temporada ('C7 S4', o 'S41' si no la conocemos)."""
    if n is None:
        return "Sin temporada"
    return labels.get(n, f"S{n}")


ALL_SEASONS = "Todas"


# Etiqueta visible -> valor de "variant" en el catalogo
VARIANT_LABELS = {
    "base": "Base",
    "candy": "Gummy",
    "galaxy": "Galaxy",
    "gold": "Gold",
    "holofoil": "Holofoil",
    "gem": "Gem",
    "cube": "Cube",
    "quack": "Quack",
}


# --------------------------------------------------------------------------
# Estado propio (que tengo / que tengo masterizado)
# --------------------------------------------------------------------------

def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------------
# Sincronizacion con tu cuenta de fortnite.gg (via API + cookie de sesion)
# --------------------------------------------------------------------------

SESSION_PATH = os.path.join(HERE, "session.txt")


def load_cookie():
    if os.path.exists(SESSION_PATH):
        with open(SESSION_PATH, encoding="utf-8") as f:
            return f.read().strip()
    return ""


def save_cookie(cookie):
    with open(SESSION_PATH, "w", encoding="utf-8") as f:
        f.write(cookie.strip())


def _clean_cookie(raw):
    """Acepta tanto 'Cookie: a=b; c=d' como 'a=b; c=d' o una sola cookie."""
    raw = raw.strip()
    if raw.lower().startswith("cookie:"):
        raw = raw.split(":", 1)[1].strip()
    return raw


def _auth_request(url, cookie, data=None):
    headers = {
        "User-Agent": UA,
        "Cookie": _clean_cookie(cookie),
        "Referer": SPRITES_URL,
    }
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        headers["Origin"] = BASE
        return urllib.request.Request(url, data=data.encode(), headers=headers, method="POST")
    return urllib.request.Request(url, headers=headers)


def check_login(cookie):
    """Devuelve (logged_in, levels) leyendo /sprites con tu cookie.

    Logueado -> las tarjetas traen checkboxes (.sprite-owned-checkbox);
    anonimo  -> traen .sprite-readonly-level. Ademas parseamos data-level.
    """
    req = _auth_request(SPRITES_URL, cookie)
    html = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
    logged = ("sprite-owned-checkbox" in html) or ("Sign Out" in html) or ("Sign out" in html)
    levels = {}
    for m in re.finditer(r"<div class='sprite-card[^']*'([^>]*)>", html):
        attrs = dict(_ATTR_RE.findall(m.group(1)))
        if "sprite" in attrs:
            levels[int(attrs["sprite"])] = int(attrs.get("level", "-1"))
    return logged, levels


def push_level(cookie, sprite_id, level):
    """POST /sprites  ->  sprite=<id>&level=<n>  (mismo API que la web)."""
    from urllib.parse import urlencode
    body = urlencode({"sprite": sprite_id, "level": level})
    req = _auth_request(SPRITES_URL, cookie, data=body)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status


def level_from_state(s):
    """owned/mastered -> level usado por la web (-1 / 1 / 5)."""
    if s.get("mastered"):
        return 5
    if s.get("owned"):
        return 1
    return -1


# --- lectura automatica de la cookie desde Chrome (macOS, best-effort) -----

def read_cookie_from_chrome():
    """Intenta leer y descifrar las cookies de fortnite.gg del Chrome del usuario.

    Requiere el modulo 'cryptography' y acceso al Llavero. Devuelve la cabecera
    'name=value; ...' o '' si no se pudo.
    """
    import glob
    import shutil
    import sqlite3
    import subprocess
    import tempfile
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
        from cryptography.hazmat.primitives.hashes import SHA1
        from cryptography.hazmat.backends import default_backend
    except Exception:
        return ""

    # clave del Llavero
    try:
        pw = subprocess.check_output(
            ["security", "find-generic-password", "-w",
             "-s", "Chrome Safe Storage", "-a", "Chrome"],
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return ""

    kdf = PBKDF2HMAC(algorithm=SHA1(), length=16, salt=b"saltysalt",
                     iterations=1003, backend=default_backend())
    key = kdf.derive(pw)

    def decrypt(enc):
        if not enc or enc[:3] not in (b"v10", b"v11"):
            return ""
        enc = enc[3:]
        iv = b" " * 16
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
        dec = cipher.decryptor()
        out = dec.update(enc) + dec.finalize()
        if out and out[-1] < 16:
            out = out[:-out[-1]]  # quitar padding PKCS7
        # Segun version, Chrome prefija 32 bytes (SHA256 del dominio). Probamos ambos.
        for candidate in (out, out[32:]):
            try:
                s = candidate.decode("utf-8")
            except Exception:
                continue
            if s and all(c == "\t" or c >= " " for c in s):
                return s
        return ""

    base = os.path.expanduser("~/Library/Application Support/Google/Chrome")
    pairs = {}
    for ck in glob.glob(os.path.join(base, "*", "Cookies")):
        tmp = tempfile.mktemp(suffix=".sqlite")
        try:
            shutil.copy(ck, tmp)
            con = sqlite3.connect(tmp)
            rows = con.execute(
                "SELECT name, encrypted_value FROM cookies WHERE host_key LIKE '%fortnite.gg'"
            ).fetchall()
            con.close()
            for name, enc in rows:
                val = decrypt(enc)
                if val:
                    pairs[name] = val
        except Exception:
            pass
        finally:
            try:
                os.remove(tmp)
            except Exception:
                pass
    return "; ".join(f"{k}={v}" for k, v in pairs.items())


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------

def run_gui():
    import tkinter as tk
    from tkinter import ttk, messagebox
    try:
        from PIL import Image, ImageTk
    except ImportError:
        print("Falta Pillow. Instala con: pip3 install pillow")
        sys.exit(1)

    THUMB = 72

    root = tk.Tk()
    root.title("Fortnite.GG Sprite Tracker")
    root.geometry("1180x820")
    root.configure(bg="#12131a")

    # icono de la app: el sprite de agua (id=1)
    try:
        _icon_path = os.path.join(ICON_DIR, "T_Icon_BR_Creature_Sprite_Water_Unvault_Ch7S3_ui_L.webp")
        _icon_im = Image.open(_icon_path).convert("RGBA")
        root._app_icon = ImageTk.PhotoImage(_icon_im)  # guardar ref para que no se libere
        root.iconphoto(True, root._app_icon)
    except Exception:
        pass

    state = load_state()
    catalog = load_catalog()
    seasons = load_seasons()
    images = {}          # id -> PhotoImage (cache)
    card_widgets = {}    # id -> dict de widgets
    session = {"cookie": load_cookie(), "logged": False}

    # ---- estilos ----
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except Exception:
        pass

    # ---------------- barra superior ----------------
    top = tk.Frame(root, bg="#1b1d29")
    top.pack(fill="x", side="top")

    tk.Label(top, text="Buscar:", bg="#1b1d29", fg="#cfd2e0").pack(side="left", padx=(10, 4), pady=8)
    search_var = tk.StringVar()
    search_entry = tk.Entry(top, textvariable=search_var, width=22)
    search_entry.pack(side="left", pady=8)

    tk.Label(top, text="Temporada:", bg="#1b1d29", fg="#cfd2e0").pack(side="left", padx=(12, 4))
    season_var = tk.StringVar()
    season_combo = ttk.Combobox(top, textvariable=season_var, width=12, state="readonly")
    season_combo.pack(side="left", pady=8)

    tk.Label(top, text="Grupo:", bg="#1b1d29", fg="#cfd2e0").pack(side="left", padx=(12, 4))
    group_var = tk.StringVar(value="Todos")
    group_combo = ttk.Combobox(top, textvariable=group_var, width=16, state="readonly")
    group_combo.pack(side="left", pady=8)

    tk.Label(top, text="Estilo:", bg="#1b1d29", fg="#cfd2e0").pack(side="left", padx=(12, 4))
    variant_var = tk.StringVar(value="Todos")
    variant_combo = ttk.Combobox(top, textvariable=variant_var, width=14, state="readonly")
    variant_combo.pack(side="left", pady=8)

    tk.Label(top, text="Estado:", bg="#1b1d29", fg="#cfd2e0").pack(side="left", padx=(12, 4))
    status_var = tk.StringVar(value="Todos")
    status_combo = ttk.Combobox(
        top, textvariable=status_var, width=14, state="readonly",
        values=["Todos", "Tengo", "No tengo", "Masterizados", "Sin masterizar"],
    )
    status_combo.pack(side="left", pady=8)

    counts_var = tk.StringVar(value="")
    tk.Label(top, textvariable=counts_var, bg="#1b1d29", fg="#7CFC98",
             font=("Helvetica", 12, "bold")).pack(side="right", padx=14)

    refresh_btn = tk.Button(top, text="Actualizar catalogo", bg="#2a2d3f", fg="#101018",
                            highlightbackground="#1b1d29", relief="raised", padx=10)
    refresh_btn.pack(side="right", padx=6, pady=6)

    account_btn = tk.Button(top, text="Conectar cuenta", bg="#3a2d5f", fg="#101018",
                            highlightbackground="#1b1d29", relief="raised", padx=10)
    account_btn.pack(side="right", padx=6, pady=6)

    conn_var = tk.StringVar(value="● Sin conectar")
    conn_lbl = tk.Label(top, textvariable=conn_var, bg="#1b1d29", fg="#e06a6a")
    conn_lbl.pack(side="right", padx=8)

    # ---------------- area scrollable ----------------
    mid = tk.Frame(root, bg="#12131a")
    mid.pack(fill="both", expand=True)

    canvas = tk.Canvas(mid, bg="#12131a", highlightthickness=0)
    vsb = tk.Scrollbar(mid, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=vsb.set)
    vsb.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)

    grid_frame = tk.Frame(canvas, bg="#12131a")
    canvas_window = canvas.create_window((0, 0), window=grid_frame, anchor="nw")

    def on_grid_config(_e=None):
        canvas.configure(scrollregion=canvas.bbox("all"))
    grid_frame.bind("<Configure>", on_grid_config)

    def on_canvas_config(e):
        canvas.itemconfig(canvas_window, width=e.width)
    canvas.bind("<Configure>", on_canvas_config)

    def _wheel(e):
        if sys.platform == "darwin":
            # en macOS el delta ya viene en "clicks" pequenos
            canvas.yview_scroll(-1 * int(e.delta) if e.delta else 0, "units")
        else:
            canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
    canvas.bind_all("<MouseWheel>", _wheel)
    # Linux (por si acaso)
    canvas.bind_all("<Button-4>", lambda e: canvas.yview_scroll(-3, "units"))
    canvas.bind_all("<Button-5>", lambda e: canvas.yview_scroll(3, "units"))

    bottom = tk.Frame(root, bg="#1b1d29")
    bottom.pack(fill="x", side="bottom")

    status_bar = tk.Label(bottom, text="", bg="#1b1d29", fg="#9aa0b5", anchor="w")
    status_bar.pack(side="left", fill="x", expand=True, padx=(6, 0))

    tk.Label(bottom, text="Columnas:", bg="#1b1d29", fg="#cfd2e0").pack(side="left", padx=(12, 4))
    cols_var = tk.IntVar(value=6)
    cols_spin = tk.Spinbox(bottom, from_=1, to=16, width=3, textvariable=cols_var,
                           state="readonly", justify="center",
                           bg="#2a2d3f", fg="#e8eaf5", buttonbackground="#2a2d3f",
                           readonlybackground="#2a2d3f", highlightthickness=0, relief="flat")
    cols_spin.pack(side="left", padx=(0, 10), pady=4)

    # ---------------- logica de estado ----------------
    def st(sid):
        return state.setdefault(str(sid), {"owned": False, "mastered": False})

    def update_counts():
        # los contadores siguen la temporada seleccionada (como hace la web)
        sea = season_var.get()
        released = [c for c in catalog if not c["unreleased"]] if catalog else []
        if sea and sea != ALL_SEASONS:
            released = [c for c in released
                        if season_label(c.get("season"), seasons) == sea]
        total = len(released)
        owned = sum(1 for c in released if st(c["id"])["owned"])
        mastered = sum(1 for c in released if st(c["id"])["mastered"])
        counts_var.set(f"Tengo {owned}/{total}    Master {mastered}/{total}")

    def get_image(c):
        if c["id"] in images:
            return images[c["id"]]
        fname = c["icon"].split("/")[-1] if c["icon"] else ""
        path = os.path.join(ICON_DIR, fname)
        try:
            im = Image.open(path).convert("RGBA")
            im.thumbnail((THUMB, THUMB), Image.LANCZOS)
            photo = ImageTk.PhotoImage(im)
        except Exception:
            photo = None
        images[c["id"]] = photo
        return photo

    def push_async(sid):
        """Empuja el nivel a fortnite.gg si hay sesion (no bloquea la UI)."""
        if not session["logged"] or not session["cookie"]:
            return
        lvl = level_from_state(st(sid))
        def worker():
            try:
                push_level(session["cookie"], sid, lvl)
                root.after(0, lambda: status_bar.configure(text=f"Sincronizado sprite {sid} (nivel {lvl})"))
            except Exception as e:
                root.after(0, lambda: status_bar.configure(text=f"No se pudo sincronizar {sid}: {e}"))
        threading.Thread(target=worker, daemon=True).start()

    def toggle_owned(sid):
        s = st(sid)
        s["owned"] = not s["owned"]
        if not s["owned"]:
            s["mastered"] = False
        save_state(state)
        sync_card(sid)
        update_counts()
        push_async(sid)

    def toggle_mastered(sid):
        s = st(sid)
        s["mastered"] = not s["mastered"]
        if s["mastered"]:
            s["owned"] = True
        save_state(state)
        sync_card(sid)
        update_counts()
        push_async(sid)

    def sync_card(sid):
        w = card_widgets.get(sid)
        if not w:
            return
        s = st(sid)
        w["owned"].set(s["owned"])
        w["mastered"].set(s["mastered"])
        if s["mastered"]:
            w["frame"].configure(bg="#3a2f0a", highlightbackground="#f5d000")
            w["badge"].configure(text="MASTER", fg="#f5d000")
        elif s["owned"]:
            w["frame"].configure(bg="#0f2a17", highlightbackground="#2f8f4f")
            w["badge"].configure(text="Tengo", fg="#7CFC98")
        else:
            w["frame"].configure(bg="#1b1d29", highlightbackground="#2a2d3f")
            w["badge"].configure(text="", fg="#9aa0b5")
        w["badge"].configure(bg=w["frame"].cget("bg"))
        w["inner"].configure(bg=w["frame"].cget("bg"))
        w["name"].configure(bg=w["frame"].cget("bg"))
        w["meta"].configure(bg=w["frame"].cget("bg"))

    def build_grid():
        cols = max(1, cols_var.get())
        for child in grid_frame.winfo_children():
            child.destroy()
        card_widgets.clear()

        q = search_var.get().strip().lower()
        grp = group_var.get()
        sea = season_var.get()
        var = variant_var.get()
        stt = status_var.get()

        items = []
        for c in catalog:
            if c["unreleased"]:
                continue
            if sea and sea != ALL_SEASONS and season_label(c.get("season"), seasons) != sea:
                continue
            if grp != "Todos" and c["parent"] != grp:
                continue
            if var != "Todos" and VARIANT_LABELS.get(c["variant"], c["variant"].title()) != var:
                continue
            if q and q not in c["name"].lower():
                continue
            s = st(c["id"])
            if stt == "Tengo" and not s["owned"]:
                continue
            if stt == "No tengo" and s["owned"]:
                continue
            # Los filtros de master solo aplican sobre los que tengo
            if stt == "Masterizados" and not (s["owned"] and s["mastered"]):
                continue
            if stt == "Sin masterizar" and not (s["owned"] and not s["mastered"]):
                continue
            items.append(c)

        prev_cols, _ = grid_frame.grid_size()
        for i in range(max(prev_cols, cols)):
            if i < cols:
                grid_frame.columnconfigure(i, weight=1, uniform="col")
            else:
                grid_frame.columnconfigure(i, weight=0, uniform="")

        for idx, c in enumerate(items):
            r, col = divmod(idx, cols)
            make_card(c, r, col)

        status_bar.configure(text=f"Mostrando {len(items)} sprites")
        on_grid_config()
        # al cambiar los filtros volvemos arriba (tras recalcular el scrollregion)
        canvas.yview_moveto(0)
        canvas.after_idle(lambda: canvas.yview_moveto(0))

    def make_card(c, r, col):
        sid = c["id"]
        frame = tk.Frame(grid_frame, bg="#1b1d29", highlightthickness=2,
                         highlightbackground="#2a2d3f", bd=0)
        frame.grid(row=r, column=col, padx=6, pady=6, sticky="nsew")

        inner = tk.Frame(frame, bg="#1b1d29")
        inner.pack(fill="both", expand=True, padx=6, pady=6)

        photo = get_image(c)
        img_lbl = tk.Label(inner, image=photo, bg=inner.cget("bg"))
        if photo is None:
            img_lbl.configure(text="(sin icono)", fg="#666", height=4)
        img_lbl.pack()

        name = tk.Label(inner, text=c["name"], bg=inner.cget("bg"), fg="#eef0f8",
                        font=("Helvetica", 11, "bold"), wraplength=150)
        name.pack(pady=(4, 0))

        rc = RARITY_COLORS.get(c["rarity"], "#9aa0b5")
        meta = tk.Label(inner, text=f"{c['rarity']}  ·  {c['drop']}",
                        bg=inner.cget("bg"), fg=rc, font=("Helvetica", 9))
        meta.pack()

        badge = tk.Label(inner, text="", bg=inner.cget("bg"), fg="#9aa0b5",
                         font=("Helvetica", 9, "bold"))
        badge.pack()

        owned_var = tk.BooleanVar()
        mastered_var = tk.BooleanVar()
        checks = tk.Frame(inner, bg=inner.cget("bg"))
        checks.pack(pady=(4, 0))
        cb1 = tk.Checkbutton(checks, text="Tengo", variable=owned_var,
                             command=lambda: toggle_owned(sid),
                             bg=inner.cget("bg"), fg="#cfd2e0",
                             selectcolor="#2a2d3f", activebackground=inner.cget("bg"),
                             activeforeground="#fff")
        cb1.pack(side="left")
        cb2 = tk.Checkbutton(checks, text="Master", variable=mastered_var,
                             command=lambda: toggle_mastered(sid),
                             bg=inner.cget("bg"), fg="#cfd2e0",
                             selectcolor="#4a3a00", activebackground=inner.cget("bg"),
                             activeforeground="#fff")
        cb2.pack(side="left")

        card_widgets[sid] = {
            "frame": frame, "inner": inner, "name": name, "meta": meta,
            "badge": badge, "owned": owned_var, "mastered": mastered_var,
        }
        sync_card(sid)

    # ---------------- refresco / descarga ----------------
    def do_refresh():
        refresh_btn.configure(state="disabled")

        def worker():
            try:
                status_bar.configure(text="Descargando catalogo...")
                cat = fetch_catalog(session["cookie"])
                def prog(i, total, name):
                    status_bar.configure(text=f"Iconos {i}/{total}: {name}")
                download_icons(cat, prog)
                root.after(0, lambda: finish(cat))
            except Exception as e:
                root.after(0, lambda: fail(e))

        def finish(cat):
            nonlocal catalog, seasons
            catalog = cat
            seasons = load_seasons()   # fetch_catalog reescribe seasons.json
            images.clear()
            populate_groups()
            build_grid()
            update_counts()
            refresh_btn.configure(state="normal")
            status_bar.configure(text="Catalogo actualizado.")

        def fail(e):
            refresh_btn.configure(state="normal")
            status_bar.configure(text="Error: " + str(e))
            messagebox.showerror("Error", "No se pudo actualizar:\n" + str(e))

        threading.Thread(target=worker, daemon=True).start()

    refresh_btn.configure(command=do_refresh)

    def populate_seasons():
        nums = sorted({c.get("season") for c in catalog if c.get("season") is not None},
                      reverse=True) if catalog else []
        if not nums:
            season_combo.configure(values=[ALL_SEASONS])
            season_var.set(ALL_SEASONS)
            return
        labels = [season_label(n, seasons) for n in nums]
        # ultima temporada, luego "Todas", luego las anteriores (mas nueva primero)
        values = [labels[0], ALL_SEASONS] + labels[1:]
        season_combo.configure(values=values)
        if season_var.get() not in values:
            season_var.set(labels[0])

    def populate_groups():
        populate_seasons()
        groups = sorted({c["parent"] for c in catalog if not c["unreleased"]}) if catalog else []
        group_combo.configure(values=["Todos"] + groups)
        variants = sorted({c["variant"] for c in catalog if not c["unreleased"]}) if catalog else []
        labels = [VARIANT_LABELS.get(v, v.title()) for v in variants]
        variant_combo.configure(values=["Todos"] + labels)

    # ---------------- cuenta / sincronizacion ----------------
    def set_conn(logged, msg=None):
        session["logged"] = logged
        if logged:
            conn_var.set("● Conectado")
            conn_lbl.configure(fg="#7CFC98")
            account_btn.configure(text="Cuenta / Importar")
        else:
            conn_var.set("● Sin conectar")
            conn_lbl.configure(fg="#e06a6a")
            account_btn.configure(text="Conectar cuenta")
        if msg:
            status_bar.configure(text=msg)

    def import_levels(levels):
        """Vuelca los niveles de fortnite.gg en el estado local."""
        n = 0
        for c in catalog:
            lvl = levels.get(c["id"], -1)
            s = st(c["id"])
            new = {"owned": lvl > -1, "mastered": lvl == 5}
            if new != {"owned": s["owned"], "mastered": s["mastered"]}:
                n += 1
            s["owned"] = new["owned"]
            s["mastered"] = new["mastered"]
        save_state(state)
        build_grid()
        update_counts()
        return n

    def verify_and_import(cookie, on_done=None):
        def worker():
            try:
                logged, levels = check_login(cookie)
                def apply():
                    session["cookie"] = cookie
                    save_cookie(cookie)
                    set_conn(logged)
                    if logged:
                        n = import_levels(levels)
                        owned = sum(1 for v in levels.values() if v > -1)
                        status_bar.configure(
                            text=f"Conectado. Importados {owned} sprites de tu cuenta ({n} cambios).")
                    else:
                        status_bar.configure(
                            text="La cookie no parece de una sesion iniciada. Revisa el login.")
                    if on_done:
                        on_done(logged)
                root.after(0, apply)
            except Exception as e:
                root.after(0, lambda: (set_conn(False), status_bar.configure(text="Error: " + str(e)),
                                       messagebox.showerror("Error", str(e))))
        threading.Thread(target=worker, daemon=True).start()

    def open_account_dialog():
        dlg = tk.Toplevel(root)
        dlg.title("Conectar cuenta de fortnite.gg")
        dlg.configure(bg="#1b1d29")
        dlg.geometry("560x420")
        dlg.transient(root)

        tk.Label(dlg, text="Pega aqui tu cookie de sesion de fortnite.gg",
                 bg="#1b1d29", fg="#eef0f8", font=("Helvetica", 13, "bold")).pack(pady=(14, 4))
        tk.Label(dlg, bg="#1b1d29", fg="#9aa0b5", justify="left", wraplength=520,
                 text=("En tu navegador: entra a fortnite.gg logueado -> DevTools (F12) -> pestana "
                       "Network -> recarga -> clic en la peticion 'sprites' -> Headers -> "
                       "Request Headers -> copia el valor de 'Cookie:' y pegalo aqui.\n"
                       "Acepta la cabecera entera ('a=b; c=d') o 'Cookie: ...'.")
                 ).pack(padx=16, anchor="w")

        txt = tk.Text(dlg, height=8, wrap="word", bg="#0f1017", fg="#cfd2e0",
                      insertbackground="#fff")
        txt.pack(fill="both", expand=True, padx=16, pady=10)
        txt.insert("1.0", session["cookie"])

        btns = tk.Frame(dlg, bg="#1b1d29")
        btns.pack(fill="x", padx=16, pady=(0, 14))

        def do_connect():
            cookie = txt.get("1.0", "end").strip()
            if not cookie:
                messagebox.showwarning("Vacio", "Pega la cookie primero.")
                return
            status_bar.configure(text="Verificando sesion...")
            verify_and_import(cookie, on_done=lambda logged: dlg.destroy() if logged else None)

        def do_chrome():
            status_bar.configure(text="Leyendo cookies de Chrome...")
            def worker():
                cookie = read_cookie_from_chrome()
                def apply():
                    if cookie:
                        txt.delete("1.0", "end")
                        txt.insert("1.0", cookie)
                        status_bar.configure(text="Cookie leida de Chrome. Pulsa 'Conectar e importar'.")
                    else:
                        status_bar.configure(text="No se pudo leer de Chrome (falta 'cryptography', "
                                                  "sin login, o Chrome v20). Pega la cookie a mano.")
                root.after(0, apply)
            threading.Thread(target=worker, daemon=True).start()

        tk.Button(btns, text="Leer de Chrome (auto)", command=do_chrome,
                  fg="#101018", highlightbackground="#1b1d29", padx=10).pack(side="left")
        tk.Button(btns, text="Conectar e importar", command=do_connect,
                  fg="#101018", highlightbackground="#1b1d29", padx=12).pack(side="right")
        if session["logged"]:
            tk.Button(btns, text="Reimportar de fortnite.gg",
                      command=lambda: verify_and_import(session["cookie"]),
                      fg="#101018", highlightbackground="#1b1d29", padx=10).pack(side="right", padx=6)

    account_btn.configure(command=open_account_dialog)

    # eventos de filtros
    search_var.trace_add("write", lambda *_: build_grid())
    season_combo.bind("<<ComboboxSelected>>", lambda *_: (build_grid(), update_counts()))
    group_combo.bind("<<ComboboxSelected>>", lambda *_: build_grid())
    variant_combo.bind("<<ComboboxSelected>>", lambda *_: build_grid())
    status_combo.bind("<<ComboboxSelected>>", lambda *_: build_grid())
    cols_spin.configure(command=lambda: build_grid())

    # ---------------- arranque ----------------
    def startup():
        nonlocal catalog
        if catalog is None:
            status_bar.configure(text="Primera vez: descargando catalogo e iconos...")
            do_refresh()
        else:
            # comprueba si faltan iconos
            missing = any(
                c["icon"] and not os.path.exists(os.path.join(ICON_DIR, c["icon"].split("/")[-1]))
                for c in catalog
            )
            # catalogo de una version anterior: sin temporadas -> hay que rebajarlo
            stale = not any("season" in c for c in catalog)
            populate_groups()
            build_grid()
            update_counts()
            if missing or stale:
                do_refresh()
            else:
                status_bar.configure(text="Listo.")
        # si ya hay cookie guardada, verifica sesion e importa en segundo plano
        if session["cookie"]:
            status_bar.configure(text="Verificando sesion guardada...")
            verify_and_import(session["cookie"])

    root.after(100, startup)
    root.mainloop()


# --------------------------------------------------------------------------

def main():
    if "--fetch" in sys.argv:
        # modo consola: solo actualiza catalogo + iconos
        cat = fetch_catalog(load_cookie())
        print(f"Catalogo: {len(cat)} sprites -> {CATALOG_PATH}")
        download_icons(cat, lambda i, t, n: print(f"\rIconos {i}/{t}", end=""))
        print("\nHecho.")
        return
    run_gui()


if __name__ == "__main__":
    main()
