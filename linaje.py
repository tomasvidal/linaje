#!/usr/bin/env python3
"""linaje: grafo de commits en texto, con caminos de colores por rama (estilo serie/GitKraken).

Uso: python linaje.py [-C RUTA] [-n MAX] [--rama NOMBRE] [--solo-main] [--sin-remotas]
                      [--ancho N] [--versiones] [--sin-pager]
No usa imagenes: funciona en cualquier terminal y dentro de panes de herdr.
Colores de ramas tomados de la paleta Okabe-Ito, pensada para daltonismo.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import textwrap
import time
import zlib

# Okabe-Ito adaptada a fondo oscuro (rgb). Las dos primeras son fijas: main y dev.
AZUL_CIELO = (86, 180, 233)
NARANJA = (230, 159, 0)
PALETA = [AZUL_CIELO, NARANJA, (0, 204, 150), (204, 121, 167), (240, 100, 40), (110, 150, 245), (215, 215, 215)]
AMARILLO = (240, 228, 66)  # reservado para tags
BLANCO = (255, 255, 255)
GRIS_REMOTA = (150, 150, 150)
GRIS_BORRADA = (120, 120, 120)
GRIS = 244
RST = "\x1b[0m"
BG_SEL = "\x1b[48;5;237m"

PREFIJOS = (("feature/", "ft/"), ("feature-", "ft-"), ("bugfix/", "bf/"), ("hotfix/", "hf/"),
            ("release/", "rel/"), ("feat/", "ft/"), ("origin/", "o/"))


def c(n, txt, bold=False):
    col = f"2;{n[0]};{n[1]};{n[2]}" if isinstance(n, tuple) else f"5;{n}"
    return f"\x1b[{'1;' if bold else ''}38;{col}m{txt}{RST}"


def atenuar(col, f=0.6):
    """Mismo color de la linea pero mas oscuro, para ramas ya mergeadas y borradas."""
    return tuple(int(x * f) for x in col) if isinstance(col, tuple) else GRIS_BORRADA


_PREFIJO_COMMIT =re.compile(r"^(\w+(?:\([^)]*\))?!?:)")


def negrita_prefijo(txt):
    """Pone en negrita el tipo del commit (feat:, fix(scope):, ...) sin tocar color ni fondo."""
    m = _PREFIJO_COMMIT.match(txt)
    return f"\x1b[1m{m.group(1)}\x1b[22m{txt[m.end():]}" if m else txt


def largo_visible(s):
    return len(re.sub(r"\x1b\[[0-9;]*m", "", s))


def cortar_ansi(s, ancho):
    """Recorta s a `ancho` columnas visibles sin cortar secuencias de color."""
    out, vis = [], 0
    for tok in re.split(r"(\x1b\[[0-9;]*m)", s):
        if tok.startswith("\x1b["):
            out.append(tok)
        elif vis + len(tok) <= ancho:
            out.append(tok)
            vis += len(tok)
        else:
            out.append(tok[: max(0, ancho - vis)])
            break
    return "".join(out) + RST


def fecha_dmy(f):
    return "-".join(reversed(f.split("-")))


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout


def es_repo(repo):
    r = subprocess.run(["git", "-C", repo, "rev-parse", "--git-dir"], capture_output=True, text=True)
    return r.returncode == 0


# ---------------------------------------------------------------- datos

def args_filtro(filtro):
    modo, ramas = filtro
    if modo == "ramas" and ramas:
        return list(ramas)
    if modo == "locales":
        return ["--branches", "--tags"]
    if modo == "actual":
        return ["HEAD"]
    return ["--all"]


def leer_commits(repo, maximo, filtro=("todas", [])):
    fmt = "%H%x1f%P%x1f%D%x1f%an%x1f%ad%x1f%s"
    cmd = ["git", "-C", repo, "log", *args_filtro(filtro), "--topo-order", "--date=short", f"--format={fmt}"]
    if maximo:
        cmd.append(f"-n{maximo}")
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        sys.exit(out.stderr.strip() or "no es un repo git")
    commits = []
    for ln in out.stdout.splitlines():
        h, padres, refs, autor, fecha, asunto = ln.split("\x1f", 5)
        commits.append((h, padres.split(), refs, autor, fecha, asunto))
    return commits


def nombres_de_refs(refs):
    """Nombres de rama (sin origin/) de un campo %D, ignorando tags y HEAD."""
    out = []
    for r in [x.strip() for x in refs.split(",") if x.strip()]:
        if r.endswith("/HEAD") or r.startswith("tag: ") or r == "HEAD":
            continue
        n = r[8:] if r.startswith("HEAD -> ") else r
        out.append(n.split("/", 1)[1] if n.startswith("origin/") else n)
    return out


def colores_de_puntas(commits):
    """hash de la punta de una rama -> color fijo segun el nombre (main siempre igual)."""
    fijos = {"main": AZUL_CIELO, "master": AZUL_CIELO, "dev": NARANJA, "develop": NARANJA}
    out = {}
    for h, _p, refs, *_ in commits:
        for nombre in nombres_de_refs(refs):
            out[h] = fijos.get(nombre) or PALETA[2 + zlib.crc32(nombre.encode()) % (len(PALETA) - 2)]
            if nombre in fijos:
                break
    return out


# ---------------------------------------------------------------- grafo

class Carriles:
    """Cada carril guarda (hash esperado, color). None = libre."""

    def __init__(self):
        self.lista = []
        self.sig = 0

    def activos(self, menos=None):
        return {v[1] for i, v in enumerate(self.lista) if v and i != menos}

    def elegir(self, preferido=None, menos=None):
        """Color preferido si no choca con un carril vivo; si no, el primero libre de la paleta."""
        ocupados = self.activos(menos)
        if preferido and preferido not in ocupados:
            return preferido
        for k in range(len(PALETA)):
            col = PALETA[(self.sig + k) % len(PALETA)]
            if col not in ocupados:
                self.sig += k + 1
                return col
        col = PALETA[self.sig % len(PALETA)]
        self.sig += 1
        return col

    def libre(self, preferida=None, desde=0):
        """Carril libre. `preferida` es una columna fija (main/dev); el resto busca desde `desde`."""
        if preferida is not None:
            while len(self.lista) <= preferida:
                self.lista.append(None)
            if self.lista[preferida] is None:
                return preferida
        for i in range(desde, len(self.lista)):
            if self.lista[i] is None:
                return i
        while len(self.lista) < desde:
            self.lista.append(None)
        self.lista.append(None)
        return len(self.lista) - 1


def columnas_fijas(commits):
    """(hash de la punta -> columna fija, cantidad de columnas reservadas).
    main va siempre en la primera columna y dev en la siguiente; las demas ramas, despues."""
    grupos = (("main", "master"), ("dev", "develop"))
    tips = {}
    for h, _p, refs, *_ in commits:
        for n in nombres_de_refs(refs):
            tips.setdefault(n, h)
    fijas = {}
    for grupo in grupos:
        h = next((tips[n] for n in grupo if n in tips), None)
        if h is not None:
            fijas.setdefault(h, len(set(fijas.values())))
    return fijas, len(set(fijas.values()))


def dibujar(commits):
    car = Carriles()
    puntas = colores_de_puntas(commits)
    fijas, reservadas = columnas_fijas(commits)
    filas = []
    for h, padres, refs, autor, fecha, asunto in commits:
        esperando = [i for i, v in enumerate(car.lista) if v and v[0] == h]
        if esperando:
            col = esperando[0]
            color = car.lista[col][1]
            if h in puntas:
                color = car.elegir(puntas[h], menos=col)
        else:
            col = car.libre(fijas.get(h), reservadas)
            color = car.elegir(puntas.get(h))
        convergen = [i for i in esperando if i != col]
        colores_conv = {i: car.lista[i][1] for i in convergen}
        antes = list(car.lista)

        for i in convergen:
            car.lista[i] = None
        car.lista[col] = None
        nuevos = []  # (carril, color) de padres que salen hacia abajo con curva
        if padres:
            car.lista[col] = (padres[0], color)
            for p in padres[1:]:
                ya = next((i for i, v in enumerate(car.lista) if v and v[0] == p), None)
                if ya is not None:
                    nuevos.append((ya, car.lista[ya][1]))
                else:
                    i = car.libre(fijas.get(p), reservadas)
                    col_p = car.elegir(puntas.get(p))
                    car.lista[i] = (p, col_p)
                    nuevos.append((i, col_p))

        ancho = max(len(antes), len(car.lista), col + 1)
        celdas = [[" ", None] for _ in range(ancho * 2)]

        def poner(pos, ch, colr):
            if pos < len(celdas):
                celdas[pos] = [ch, colr]

        for i, v in enumerate(antes):
            if v and i != col and i not in convergen:
                poner(i * 2, "│", v[1])
        for i in convergen:
            a, b = sorted((col, i))
            for x in range(a * 2 + 1, b * 2):
                poner(x, "┼" if celdas[x][0] == "│" else "─", colores_conv[i])
            poner(i * 2, "╯" if i > col else "╰", colores_conv[i])
        for i, colr in nuevos:
            a, b = sorted((col, i))
            for x in range(a * 2 + 1, b * 2):
                poner(x, "┼" if celdas[x][0] == "│" else "─", colr)
            poner(i * 2, "╮" if i > col else "╭", colr)
        poner(col * 2, "●", color)
        graf = "".join(c(col_, ch) if col_ is not None else ch for ch, col_ in celdas).rstrip()
        visibles = len("".join(ch for ch, _ in celdas).rstrip())
        filas.append((graf, visibles, color, h, refs, autor, fecha, asunto, padres))
        while car.lista and car.lista[-1] is None:
            car.lista.pop()
    return filas


# ---------------------------------------------------------------- formato

def abreviar(nombre):
    for largo, corto in PREFIJOS:
        if nombre.startswith(largo):
            return corto + nombre[len(largo):]
    return nombre


def partir_refs(refs, color):
    """(ramas, tags) de un commit. ramas: lista de (nombre completo, color, negrita)."""
    ramas, tags = [], []
    items = [x.strip() for x in refs.split(",") if x.strip()]
    locales = {(r[8:] if r.startswith("HEAD -> ") else r) for r in items
               if "/" not in r and not r.startswith("tag: ") and r != "HEAD"}
    for r in items:
        if r.endswith("/HEAD"):
            continue
        if r.startswith("tag: "):
            tags.append(r[5:])
        elif r.startswith("HEAD -> "):
            ramas.append(("* " + r[8:], color, True))
        elif r == "HEAD":
            ramas.append(("HEAD", BLANCO, True))
        elif "/" in r:
            if r.split("/", 1)[1] in locales:
                continue  # la remota coincide con la local: no repetir
            ramas.append((r, GRIS_REMOTA, False))
        else:
            ramas.append((r, color, True))
    return ramas, tags


def etiquetas_borradas(filas, existentes):
    """hash de la punta de una rama ya mergeada y borrada -> nombre sacado del mensaje del merge."""
    out = {}
    for _g, _v, _c, _h, _r, _a, _f, asunto, padres in filas:
        if len(padres) < 2:
            continue
        m = (re.match(r"Merge (?:remote-tracking )?branch '(?:origin/)?([^']+)'", asunto)
             or re.match(r"Merge pull request #\d+ from [^/\s]+/(\S+)", asunto))
        if m and m.group(1) not in existentes:
            out.setdefault(padres[1], m.group(1))
    return out


def texto_ramas(ramas, ancho):
    """Nombres de rama coloreados (abreviados y recortados) en exactamente `ancho` columnas."""
    out, usado = [], 0
    for t, col, neg in ramas:
        t = abreviar(t)
        sep = 1 if out else 0
        if usado + sep + len(t) > ancho:
            libre = ancho - usado - sep
            if libre >= 5:
                out.append(c(col, t[: libre - 1] + "…", neg))
            elif out:
                out.append(c(GRIS, "+"))
            break
        out.append(c(col, t, neg))
        usado += sep + len(t)
    txt = " ".join(out)
    return txt + " " * max(0, ancho - largo_visible(txt))


def construir(repo, maximo, ancho_term, filtro=("todas", [])):
    """Devuelve (lineas, hashes, textos). Una linea por commit."""
    filas = dibujar(leer_commits(repo, maximo, filtro))
    existentes = {n for f in filas for n in nombres_de_refs(f[4])}
    borradas = etiquetas_borradas(filas, existentes)
    graf_max = max((f[1] for f in filas), default=2) + 2
    partidos = []
    for f in filas:
        ramas, tags = partir_refs(f[4], f[2])
        if not ramas and f[3] in borradas:
            ramas = [(f"({borradas[f[3]]})", atenuar(f[2]), False)]
        partidos.append((ramas, tags))

    # modo angosto: se va sacando informacion secundaria a medida que falta ancho
    ver_fecha = ancho_term >= 100
    ver_hash = ancho_term >= 70
    tope_nom = 0 if ancho_term < 56 else min(18, max(8, ancho_term // 5))
    ancho_nom = max((len(" ".join(abreviar(t) for t, *_ in r)) for r, _ in partidos if r), default=0)
    ancho_nom = min(ancho_nom, tope_nom)

    lineas, hashes, textos = [], [], []
    for f, (ramas, tags) in zip(filas, partidos):
        graf, vis, color, h, refs, autor, fecha, asunto, _p = f
        meta = ""
        if ver_hash:
            meta += " " + c(GRIS, h[:7])
        if ver_fecha:
            meta += " " + c(245, fecha_dmy(fecha))
        izq = (texto_ramas(ramas, ancho_nom) + "  ") if ancho_nom else ""
        izq += graf + " " * (graf_max - vis) + c(color, "│") + " "
        izq += "".join(c(AMARILLO, f"[{t}] ", bold=True) for t in tags)
        espacio = ancho_term - largo_visible(izq) - largo_visible(meta) - 1
        txt = asunto if len(asunto) <= max(espacio, 8) else asunto[: max(espacio, 8) - 1] + "…"
        lineas.append(izq + negrita_prefijo(txt) + " " * max(0, espacio - len(txt)) + meta)
        hashes.append(h)
        textos.append(" ".join([asunto, autor, h, refs]).lower())
    return lineas, hashes, textos


def construir_versiones(repo, maximo, ancho_term):
    """Vista de versiones: cada tag con fecha y cuantos commits trajo desde el tag anterior."""
    tags = []
    for h, _p, refs, _a, fecha, asunto in leer_commits(repo, maximo):
        for r in [x.strip() for x in refs.split(",")]:
            if r.startswith("tag: "):
                tags.append((r[5:], h, fecha, asunto))
    lineas, hashes, textos = [], [], []
    if tags:
        pend = git(repo, "rev-list", "--count", f"{tags[0][1]}..HEAD").strip()
        if pend and pend != "0":
            lineas.append(c(GRIS, "sin versionar".ljust(26)) + c((240, 100, 40), f"+{pend} commits sobre {tags[0][0]}", True))
            hashes.append(git(repo, "rev-parse", "HEAD").strip())
            textos.append("sin versionar")
    for i, (nombre, h, fecha, asunto) in enumerate(tags):
        base_rev = f"{tags[i + 1][1]}..{h}" if i + 1 < len(tags) else h
        n = git(repo, "rev-list", "--count", base_rev).strip()
        base = c(AMARILLO, nombre.ljust(14), True) + c(245, fecha_dmy(fecha).ljust(12)) + c((0, 204, 150), f"+{n}".ljust(7))
        resto = ancho_term - 14 - 12 - 7 - 1
        txt = asunto if len(asunto) <= resto else asunto[: max(resto, 4) - 1] + "…"
        lineas.append(base + negrita_prefijo(txt))
        hashes.append(h)
        textos.append(f"{nombre} {asunto}".lower())
    if not tags:
        lineas.append(c(GRIS, "No hay tags de version en este repo."))
        hashes.append("")
        textos.append("")
    return lineas, hashes, textos


_cache_detalle = {}


def detalle(repo, h, ancho, filas):
    """Lineas del panel de detalle para el commit h (cacheado por hash)."""
    if not h:
        return []
    if h not in _cache_detalle:
        cab = git(repo, "show", "-s", "--date=format:%d-%m-%Y %H:%M", "--format=%an%x1f%ad%x1f%P%x1f%D%x1f%B", h)
        autor, fecha, padres, refs, cuerpo = (cab.split("\x1f", 4) + ["", "", "", "", ""])[:5]
        arch = [ln for ln in git(repo, "show", "--name-status", "--format=", h).splitlines() if ln.strip()]
        _cache_detalle[h] = (autor, fecha, padres.split(), refs, cuerpo.strip(), arch)
    autor, fecha, padres, refs, cuerpo, arch = _cache_detalle[h]
    out = [c(245, "─" * ancho),
           c(GRIS, h[:7]) + "  " + c((86, 180, 233), autor) + "  " + c(245, fecha)
           + (c(GRIS, "  merge de " + " + ".join(p[:7] for p in padres)) if len(padres) > 1 else "")]
    ramas = [r.strip() for r in refs.split(",") if r.strip() and not r.strip().endswith("/HEAD")]
    if ramas:
        out.append(c(245, "refs: ") + ", ".join(ramas)[: ancho - 6])
    msg = []
    for ln in cuerpo.splitlines():
        msg += textwrap.wrap(ln, max(10, ancho - 2)) or [""]
    usable = max(0, filas - len(out))
    n_arch = min(len(arch), usable // 2)
    n_msg = min(len(msg), usable - n_arch - (1 if len(arch) > n_arch else 0))
    n_arch = min(len(arch), usable - n_msg - (1 if len(arch) > usable - n_msg else 0))
    out += msg[:n_msg]
    colores = {"A": (0, 204, 150), "M": NARANJA, "D": (240, 100, 40), "R": (86, 180, 233)}
    for ln in arch[:n_arch]:
        est, _, ruta = ln.partition("\t")
        out.append(c(colores.get(est[:1], 245), est[:1]) + " " + ruta.replace("\t", " -> ")[: ancho - 3])
    if len(arch) > n_arch:
        out.append(c(GRIS, f"+{len(arch) - n_arch} archivos mas"))
    return out[:filas]


def estado(repo):
    """Linea de estado: rama actual, adelante/atras respecto de origin y cambios sin commitear."""
    head, ab, upstream, cambios, nuevos = "?", None, None, 0, 0
    for ln in git(repo, "status", "--porcelain=v2", "--branch").splitlines():
        if ln.startswith("# branch.head "):
            head = ln.split(" ", 2)[2]
        elif ln.startswith("# branch.upstream "):
            upstream = ln.split(" ", 2)[2]
        elif ln.startswith("# branch.ab "):
            ab = ln.split()[2:4]
        elif ln.startswith("?"):
            nuevos += 1
        elif ln[:1] in "12u":
            cambios += 1
    partes = [c(BLANCO, "(HEAD suelto)" if head == "(detached)" else head, True)]
    if ab:
        a, b = int(ab[0]), -int(ab[1])
        if a or b:
            partes.append(c(NARANJA, f"{a} adelante, {b} atras de {upstream}"))
        else:
            partes.append(c((0, 204, 150), f"al dia con {upstream}"))
    elif head != "(detached)":
        partes.append(c(GRIS, "sin remota"))
    if cambios or nuevos:
        txt = f"{cambios + nuevos} sin commitear"
        if nuevos:
            txt += f" ({nuevos} nuevos)"
        partes.append(c((240, 100, 40), txt))
    else:
        partes.append(c((0, 204, 150), "limpio"))
    return "   ".join(partes)


def firma_repo(repo):
    """Cambia cuando se mueve una rama, tag o HEAD, o cuando cambia el estado de trabajo."""
    return (git(repo, "for-each-ref", "--format=%(objectname) %(refname)") + git(repo, "rev-parse", "HEAD")
            + git(repo, "status", "--porcelain=v2", "--branch"))


# ---------------------------------------------------------------- teclado

def leer_tecla(espera):
    """Tecla como caracter, o nombre en mayusculas para las especiales (ARRIBA, ABAJO...). None = timeout."""
    if os.name == "nt":
        import msvcrt
        fin = time.time() + espera
        while time.time() < fin:
            if msvcrt.kbhit():
                k = msvcrt.getwch()
                if k in ("\x00", "\xe0"):
                    return {"H": "ARRIBA", "P": "ABAJO", "I": "PGUP", "Q": "PGDN", "G": "INICIO", "O": "FIN"}.get(msvcrt.getwch(), "")
                return k
            time.sleep(0.05)
        return None
    import select
    if not select.select([sys.stdin], [], [], espera)[0]:
        return None
    k = os.read(sys.stdin.fileno(), 8).decode(errors="ignore")
    return {"\x1b[A": "ARRIBA", "\x1b[B": "ABAJO", "\x1b[5~": "PGUP", "\x1b[6~": "PGDN",
            "\x1b[H": "INICIO", "\x1b[F": "FIN", "\x1b[1~": "INICIO", "\x1b[4~": "FIN"}.get(k, k[:1])


MODOS_FILTRO = {"todas": "todas las ramas", "locales": "solo ramas locales", "actual": "solo la rama actual",
                "ramas": "ramas elegidas"}


def visor_vivo(repo, maximo, filtro_inicial):
    """Visor interactivo. Ver README para las teclas."""
    out = sys.stdout
    out.reconfigure(encoding="utf-8")
    viejo = None
    if os.name != "nt":
        import termios
        import tty
        viejo = termios.tcgetattr(sys.stdin.fileno())
        tty.setcbreak(sys.stdin.fileno())
    out.write("\x1b[?1049h\x1b[?25l")  # pantalla alternativa, sin cursor
    ciclo = [filtro_inicial[0]] + [m for m in ("todas", "locales", "actual") if m != filtro_inicial[0]]
    filtro = filtro_inicial
    modo = "grafo"
    sel = {"grafo": 0, "versiones": 0}
    top = {"grafo": 0, "versiones": 0}
    ver_detalle = True
    datos, cabecera = {}, ""
    firma, tam = None, None
    busq, entrada, aviso = "", None, ""
    seguir = True
    try:
        while seguir:
            ancho, alto = shutil.get_terminal_size((100, 30))
            nueva = firma_repo(repo)
            if nueva != firma or (ancho, alto) != tam or not datos:
                firma, tam = nueva, (ancho, alto)
                _cache_detalle.clear()
                actual = datos.get("grafo", ([], [], []))[1]
                sel_hash = actual[sel["grafo"]] if actual and sel["grafo"] < len(actual) else None
                datos = {"grafo": construir(repo, maximo, ancho, filtro),
                         "versiones": construir_versiones(repo, maximo, ancho)}
                if sel_hash in datos["grafo"][1]:
                    sel["grafo"] = datos["grafo"][1].index(sel_hash)
                cabecera = estado(repo)
            lineas, hashes, textos = datos[modo]
            n = len(lineas)
            det_h = min(9, alto // 3) if (ver_detalle and modo == "grafo" and alto >= 18) else 0
            lista_h = max(1, alto - 2 - det_h)
            sel[modo] = max(0, min(sel[modo], n - 1))
            t = top[modo]
            if sel[modo] < t:
                t = sel[modo]
            if sel[modo] >= t + lista_h:
                t = sel[modo] - lista_h + 1
            top[modo] = t = max(0, min(t, max(0, n - lista_h)))

            buf = ["\x1b[H", cortar_ansi(" " + cabecera, ancho) + "\x1b[K\n"]
            for i in range(lista_h):
                j = t + i
                ln = lineas[j] if j < n else ""
                if j == sel[modo] and j < n:
                    ln = BG_SEL + ln.replace(RST, RST + BG_SEL) + " " * max(0, ancho - largo_visible(ln))
                buf.append(ln + "\x1b[0m\x1b[K\n")
            if det_h:
                dl = detalle(repo, hashes[sel[modo]] if n else "", ancho, det_h)
                dl += [""] * (det_h - len(dl))
                buf += [ln + "\x1b[0m\x1b[K\n" for ln in dl]
            if entrada is not None:
                pie = c(BLANCO, f" /{entrada}", True) + c(GRIS, "   Enter buscar   Esc cancelar")
            else:
                if ancho < 60:
                    ayuda = "v ver  b filtro  / buscar  q salir"
                elif modo == "versiones":
                    ayuda = "v grafo   Enter ir al commit   / buscar   q salir"
                else:
                    ayuda = f"v versiones   b {MODOS_FILTRO[filtro[0]]}   / buscar   d detalle   q salir"
                if busq and ancho >= 60:
                    ayuda += f"   n/N siguiente ({busq})"
                pie = c(GRIS, " " + ayuda) + (("   " + c(NARANJA, aviso)) if aviso else "")
            buf.append(cortar_ansi(pie, ancho) + "\x1b[K")
            out.write("".join(buf))
            out.flush()

            k = leer_tecla(1.5)
            if k is None:
                continue
            aviso = ""
            if entrada is not None:  # escribiendo una busqueda
                if k in ("\r", "\n"):
                    busq, entrada = entrada.lower(), None
                    k = "n0"
                elif k == "\x1b":
                    entrada = None
                    continue
                elif k in ("\x08", "\x7f"):
                    entrada = entrada[:-1]
                    continue
                elif len(k) == 1 and k.isprintable():
                    entrada += k
                    continue
                else:
                    continue
            if k in ("q", "Q", "\x03"):
                seguir = False
            elif k in ("j", "ABAJO"):
                sel[modo] += 1
            elif k in ("k", "ARRIBA"):
                sel[modo] -= 1
            elif k in ("PGDN", " ", "f"):
                sel[modo] += lista_h - 1
            elif k in ("PGUP", "B"):
                sel[modo] -= lista_h - 1
            elif k in ("g", "INICIO"):
                sel[modo] = 0
            elif k in ("G", "FIN"):
                sel[modo] = n - 1
            elif k == "d" and modo == "grafo":
                ver_detalle = not ver_detalle
            elif k in ("v", "V"):
                modo = "grafo" if modo == "versiones" else "versiones"
            elif k == "b" and modo == "grafo":
                ciclo = ciclo[1:] + ciclo[:1]
                filtro = (ciclo[0], filtro[1])
                firma = None
                sel["grafo"] = top["grafo"] = 0
            elif k == "/":
                entrada = ""
            elif k in ("n", "N", "n0") and busq:
                pos = [i for i, tx in enumerate(textos) if busq in tx]
                if not pos:
                    aviso = f"sin resultados para '{busq}'"
                else:
                    if k == "N":
                        prev = [i for i in pos if i < sel[modo]]
                        sel[modo] = prev[-1] if prev else pos[-1]
                    else:
                        sig = [i for i in pos if i > sel[modo] - (1 if k == "n0" else 0)]
                        sel[modo] = sig[0] if sig else pos[0]
                    aviso = f"{pos.index(sel[modo]) + 1} de {len(pos)}"
            elif k in ("\r", "\n") and modo == "versiones" and n and hashes[sel[modo]]:
                gh = datos["grafo"][1]
                if hashes[sel[modo]] in gh:
                    sel["grafo"] = gh.index(hashes[sel[modo]])
                modo = "grafo"
            elif k in ("\r", "\n") and modo == "grafo":
                ver_detalle = not ver_detalle
    finally:
        out.write("\x1b[?25h\x1b[?1049l")
        out.flush()
        if viejo is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, viejo)


def main():
    ap = argparse.ArgumentParser(description="linaje: grafo de commits en texto")
    ap.add_argument("-C", dest="repo", default=".", help="carpeta del repo (por defecto, la actual)")
    ap.add_argument("-n", dest="maximo", type=int, default=0, help="maximo de commits")
    ap.add_argument("--rama", action="append", default=[], help="mostrar solo esta rama (se puede repetir)")
    ap.add_argument("--solo-main", action="store_true", help="mostrar solo main (o master)")
    ap.add_argument("--sin-remotas", action="store_true", help="ocultar ramas remotas")
    ap.add_argument("--ancho", type=int, default=0)
    ap.add_argument("--versiones", action="store_true", help="imprimir la vista de versiones y salir")
    ap.add_argument("--sin-pager", action="store_true", help="imprimir y salir")
    a = ap.parse_args()

    interactivo = sys.stdout.isatty() and sys.stdin.isatty()
    if not es_repo(a.repo):
        ruta = os.path.abspath(a.repo)
        sys.stdout.reconfigure(encoding="utf-8")
        print(c((240, 100, 40), "linaje: esta carpeta no es un repositorio git", True))
        print(c(GRIS, ruta))
        print(c(GRIS, "Hacé cd a la carpeta de un repo y volvé a abrirlo."))
        sys.exit(1)

    ramas = list(a.rama)
    if a.solo_main:
        ramas = [r for r in ("main", "master") if git(a.repo, "rev-parse", "--verify", "-q", r).strip()][:1]
    filtro = ("ramas", ramas) if ramas else (("locales" if a.sin_remotas else "todas"), [])

    if interactivo and not a.sin_pager and not a.versiones:
        visor_vivo(a.repo, a.maximo, filtro)
        return
    ancho_term = a.ancho or shutil.get_terminal_size((100, 30)).columns
    sys.stdout.reconfigure(encoding="utf-8")
    if a.versiones:
        res = construir_versiones(a.repo, a.maximo, ancho_term)
    else:
        res = construir(a.repo, a.maximo, ancho_term, filtro)
    sys.stdout.write("\n".join(res[0]) + "\n")


if __name__ == "__main__":
    main()
