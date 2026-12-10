# linaje

Grafo de commits en texto para la terminal. Muestra las ramas como caminos de colores, los merges, los tags de version y el detalle de cada commit, sin usar imagenes: funciona en cualquier terminal y dentro de panes de herdr.

Los colores de las ramas salen de la paleta Okabe-Ito, pensada para que se distingan con daltonismo. `main` y `dev` tienen color fijo, y las ramas que se tocan nunca comparten color.

## Uso

```
python linaje.py [-C RUTA] [-n MAX] [--rama NOMBRE] [--solo-main] [--sin-remotas] [--ancho N] [--versiones] [--sin-pager]
```

Requiere Python 3 y git. Probado en Windows; el soporte de teclado para Linux y macOS esta implementado pero sin probar. Si la carpeta no es un repo git, muestra el error y vuelve al prompt para que ajustes la ruta con `cd`.

## Teclas

| Tecla | Accion |
|---|---|
| `j` / `k` o flechas | mover la seleccion |
| `PgUp` / `PgDn`, `g` / `G` | pagina, inicio, final |
| `d` o `Enter` | mostrar u ocultar el detalle del commit (hace falta un pane de 18 filas o mas) |
| `v` | vista de versiones (tags con fecha y commits por version); `Enter` salta al commit |
| `b` | cambiar el filtro: todas las ramas, solo locales, solo la rama actual |
| `/` | buscar en asunto, autor, hash y ramas; `n` / `N` siguiente y anterior |
| `q` | salir |

Arriba se ve la rama actual, cuantos commits va adelante o atras de su remota y cuantos cambios hay sin commitear. Se refresca solo cuando cambia algo.

Las ramas ya mergeadas y borradas aparecen entre parentesis, con el nombre sacado del mensaje del merge. Los nombres largos se abrevian (`feature/` pasa a `ft/`) y se recortan; el nombre completo esta en el detalle.

En panes angostos se va sacando informacion: menos de 100 columnas oculta la fecha, menos de 70 el hash y menos de 56 la columna de ramas.

## Atajo en herdr

El repo es tambien un plugin de herdr. Para activarlo:

```
herdr plugin link <ruta a esta carpeta>
```

y en `config.toml` de herdr:

```toml
[[keys.command]]
key = "prefix+l"
type = "plugin_action"
command = "linaje.abrir"
```

Posicionate con `cd` en la carpeta del repo y apretá `prefix+l`: `linaje` se abre en ese mismo pane. Con `q` volvés al prompt. Si la carpeta no es un repo, muestra el error y listo: hacé `cd` a un repo y repetí.
