# Dashboard de fotos del calendario 2027

Es una pequeña aplicación web local para que Marta, Clara, Naná y Salva suban
fotos, elijan la de cada mes, cambien el pie de foto y generen los PDFs sin
tocar la línea de comandos.

## Arranque

Las dependencias ya están instaladas en `.venv/`. Si hay que recrearlo:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dashboard.txt
```

Para arrancarlo a mano:

```bash
.venv/bin/python -m dashboard --host 0.0.0.0 --port 8000
```

La primera vez crea los cuatro usuarios y muestra sus PIN iniciales por
consola. Después, la URL local es `http://127.0.0.1:8000` y también escucha en
la IP de la red local (se muestra al arrancar). En este equipo, la URL de red
es `http://192.168.1.111:8000`.

El servicio de systemd de usuario se llama `calendario-dashboard` y está
activado, así que arranca con el equipo y no depende de que esta sesión siga
abierta. Se puede comprobar desde el servidor con:

```bash
systemctl --user status calendario-dashboard
journalctl --user -u calendario-dashboard -f
```

La unidad está versionada en `deploy/calendario-dashboard.service`. Si el
repositorio o el puerto cambian, hay que editar esa unidad y volver a instalarla.

## Usuarios

Los cuatro usuarios son `marta`, `clara`, `nana` y `salva`; Salva es el
administrador. Cada uno entra con su PIN de 4 a 8 cifras. Los PIN se guardan
con hash PBKDF2, nunca en claro.

- Cambiar el PIN propio: **Cuenta → Cambiar mi PIN**.
- Salva puede reiniciar el PIN de los demás desde **Cuenta → Usuarios**, y el
  nuevo PIN se muestra una sola vez.
- Si Salva pierde su PIN:

  ```bash
  .venv/bin/python -m dashboard --reset-pin salva
  ```

  El comando sirve para cualquier usuario (`marta`, `clara`, `nana` o `salva`).

Si es la primera vez y el nombre de «yo» no es Salva, hay que cambiar
`DEFAULT_USERS` en `dashboard/config.py` antes de crear los usuarios. Importante:
si se borra `.dashboard/usuarios.json` se pierden los PIN actuales (no las
fotos) y se generan usuarios nuevos con PIN aleatorios.

Los cuatro usuarios están fijados en el código; no hay pantalla de registro ni
de alta. Para añadir o quitar a alguien hay que editar `DEFAULT_USERS` y volver
a crear el fichero de usuarios, lo que cambia todos los PIN.

## Uso

### Subir fotos

En **Subir fotos** se elige el mes y se sueltan o seleccionan una o varias
fotos. Se aceptan JPEG, TIFF, PNG, WebP y HEIC/HEIF. Los HEIC de iPhone se
convierten a JPEG al recibirlos; los JPEG se guardan tal cual, sin recomprimir.
El límite por defecto es 60 MB por foto. Las fotos subidas son candidatas: no
sustituyen a la elegida hasta que alguien pulsa **Usar esta foto**.

Si un mes no tiene foto elegida, la primera foto que se sube se elige sola.
Las fotos iniciales que ya estaban en `pics/2027/` se importaron como
candidatas la primera vez que se arrancó el dashboard.

### Elegir y poner pie de foto

En la página de cada mes están todas sus candidatas, con quién la subió, la
fecha, la resolución y una pista de calidad. **Usar esta foto** copia la
candidata a `pics/2027/<Mes>.<ext>`, que es lo que lee el generador. La foto
que está elegida no se puede borrar hasta elegir otra.

Cada candidata (y la foto elegida) tiene botones para **girar 90° a la
izquierda o a la derecha**. El giro se aplica al fichero original, se hornea
la orientación EXIF en los píxeles y se regeneran las miniaturas; si la foto
está elegida, también se actualiza la copia de `pics/2027/`.

El pie de foto es opcional y se imprime en una etiqueta blanca sobre la foto.
Una línea vacía en `titles.txt` significa «sin pie de foto».

### Días especiales

En **Días especiales** se añaden, editan y borran las fechas que salen marcadas
en el calendario (cumpleaños, festivos…). Cada una tiene mes, día, título e
imagen; la lista se guarda en `especiales.json` y las imágenes en
`imagenes_special_days/`.

- **Añadir:** elige mes y día, escribe el título y sube una imagen.
- **Editar:** cambia la fecha o el título; la imagen es opcional (si no eliges
  otra, se conserva).
- **Borrar:** elimina la fecha y su imagen si ninguna otra la usa.
- La imagen se convierte a JPEG (600 px de lado máximo) para que el generador
  pueda incrustarla.
- No puede haber dos días especiales en la misma fecha, y el día tiene que
  existir en el año del calendario.

Al cambiarlos, los PDFs quedan marcados como desactualizados.

### Generar los PDFs

En **PDFs → Generar PDFs** se crean los trece ficheros de golpe:

- `calendarios_pdf/<Mes>.pdf`, uno por mes.
- `calendarios_pdf/calendario-2027.pdf`, el de 12 páginas.

No se puede generar si falta algún mes. Los meses por debajo de 300 ppp salen
avisados, pero no se bloquean. El registro de la última generación queda
disponible en la propia página. Si se cambian fotos o pies después, la página
avisa de que hay que regenerar.

La calidad recomendada para imprimir en A3 es de unos 3340 × 2530 píxeles.
Los TIFF valen si son RGB sin comprimir; si no, se convierten a JPEG.

## Dónde está todo

| Ruta | Contenido |
|---|---|
| `subidas/2027/` | Fotos candidatas originales (ignoradas por git) |
| `pics/2027/` | La foto elegida de cada mes y `titles.txt` |
| `.dashboard/` | Estado, usuarios, secreto de sesión y miniaturas |
| `calendarios_pdf/` | PDFs generados |
| `.venv/` | Entorno virtual del dashboard |

Para una copia de seguridad completa hacen falta `.dashboard/` y `subidas/`
además de `pics/` y `calendarios_pdf/`. `.dashboard/` y `subidas/` nunca se
versionan: contienen usuarios, PIN hasheados, secreto de sesión y fotos
personales.

## Acceso desde otros sitios

En la misma red WiFi basta con abrir `http://192.168.1.111:8000` (o la IP que
muestre el arranque). Para entrar desde fuera de casa:

- **Tailscale** (recomendado si es un grupo pequeño): instalar Tailscale en el
  servidor y en los móviles, y abrir `http://<ip-de-Tailscale>:8000`. El tráfico
  va cifrado por la VPN y no hay que abrir puertos.
- **Cloudflare Tunnel** u otro túnel HTTPS: `cloudflared tunnel --url
  http://127.0.0.1:8000` sirve para probar. Para uso continuado conviene un
  túnel con nombre y dominio propio; el túnel rápido cambia de URL.
- **VPN o proxy inverso con HTTPS** si ya tenéis algo montado.

No conviene abrir el puerto 8000 directamente a Internet: el dashboard habla
HTTP sin cifrar. Si se accede siempre por HTTPS, se puede añadir
`--secure-cookie` al arranque (o `DASHBOARD_SECURE_COOKIE=1`) para que la cookie
de sesión solo viaje por HTTPS.

## Variables y opciones

| Opción / variable | Uso |
|---|---|
| `--host` / `DASHBOARD_HOST` | Interfaz donde escuchar (por defecto `0.0.0.0`) |
| `--port` / `DASHBOARD_PORT` | Puerto (por defecto `8000`) |
| `--year` / `CALENDAR_YEAR` | Año del calendario (por defecto `2027`) |
| `DASHBOARD_MAX_MB` | Tamaño máximo del envío, en MB (por defecto 80) |
| `--secure-cookie` / `DASHBOARD_SECURE_COOKIE=1` | Cookie `Secure` |
| `--reset-pin USUARIO` | Genera un PIN nuevo y sale |
| `--list-users` | Lista usuarios sin mostrar PIN |

## Seguridad

- Sesiones firmadas con HMAC y cookie `HttpOnly` + `SameSite=Lax`.
- CSRF en todos los formularios que modifican datos.
- PIN con hash PBKDF2 y límite de intentos fallidos por IP y usuario.
- Las fotos y los PDFs solo se sirven con sesión iniciada.
- El servidor escucha en toda la red local por defecto. Úsalo en una red de
  confianza o detrás de Tailscale/HTTPS.

## Pruebas

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Las pruebas usan un proyecto temporal: crean fotos de mentira, arrancan el
servidor en un puerto libre y recorren login, subida, elección, títulos,
generación de PDFs y permisos.
