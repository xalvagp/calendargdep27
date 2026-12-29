"""Plantillas HTML del dashboard (sin dependencias externas)."""
from __future__ import annotations

import html
from datetime import datetime
from urllib.parse import quote

from .config import MAX_SPECIAL_TITLE_LEN, MAX_TITLE_LEN, Settings

MONTH_ABBR = ["ene", "feb", "mar", "abr", "may", "jun",
              "jul", "ago", "sep", "oct", "nov", "dic"]
ACCEPT = ".jpg,.jpeg,.png,.tif,.tiff,.webp,.heic,.heif"


def e(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def icon(name: str, cls: str = "icon") -> str:
    return f'<svg class="{cls}" aria-hidden="true"><use href="#i-{name}"></use></svg>'


def format_size(size: int) -> str:
    size = int(size or 0)
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


def format_ts(value: str | None) -> str:
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value).astimezone()
    except ValueError:
        return value
    return f"{moment.day} {MONTH_ABBR[moment.month - 1]} {moment.year}, {moment:%H:%M}"


def _csrf_input(csrf: str) -> str:
    return f'<input type="hidden" name="csrf" value="{e(csrf)}">'


def _rotate_forms(candidate_id: str, csrf: str, *, labeled: bool = False) -> str:
    forms = []
    for direction, icon_name, text in (
        ("left", "rotate-left", "Girar a la izquierda"),
        ("right", "rotate-right", "Girar a la derecha"),
    ):
        label = f"<span>{e(text)}</span>" if labeled else ""
        forms.append(
            f'<form method="post" action="/foto/{quote(candidate_id)}/girar" class="inline-form">'
            f'{_csrf_input(csrf)}'
            f'<input type="hidden" name="direction" value="{direction}">'
            f'<button class="btn btn-small {"btn-primary" if labeled else "btn-secondary"}" '
            f'type="submit" title="{e(text)}" aria-label="{e(text)}">'
            f'{icon(icon_name)}{label}</button>'
            "</form>"
        )
    return f'<div class="rotate-actions">{"".join(forms)}</div>'


def _photo_url(candidate: dict, kind: str) -> str:
    """URL de una foto con versión para saltar la caché al girar o cambiar."""
    url = f'/foto/{quote(candidate["id"])}/{kind}'
    version = str(candidate.get("sha256") or "")[:12]
    return f"{url}?v={version}" if version else url


SPRITE = """
<svg class="sprite" aria-hidden="true" focusable="false" xmlns="http://www.w3.org/2000/svg">
  <symbol id="i-calendar" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 10h18M8 14h2M14 14h2M8 17h2"/></g></symbol>
  <symbol id="i-upload" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></g></symbol>
  <symbol id="i-download" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v12M7 11l5 5 5-5"/><path d="M4 20h16"/></g></symbol>
  <symbol id="i-file" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></g></symbol>
  <symbol id="i-check" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></g></symbol>
  <symbol id="i-arrow-left" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5M11 6l-6 6 6 6"/></g></symbol>
  <symbol id="i-arrow-right" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></g></symbol>
  <symbol id="i-lock" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></g></symbol>
  <symbol id="i-image" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.5"/><path d="m4 18 5-5 4 4 3-3 5 5"/></g></symbol>
  <symbol id="i-user" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/></g></symbol>
  <symbol id="i-alert" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 2 21h20z"/><path d="M12 9v5M12 17.5v.1"/></g></symbol>
  <symbol id="i-spark" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 1.9 5.6L19.5 10l-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.4z"/><path d="M19 3v3M17.5 4.5h3"/></g></symbol>
  <symbol id="i-rotate-left" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8V3h5"/><path d="M4.6 8.3A8 8 0 1 1 4 15"/></g></symbol>
  <symbol id="i-rotate-right" viewBox="0 0 24 24"><g fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M20 8V3h-5"/><path d="M19.4 8.3A8 8 0 1 0 20 15"/></g></symbol>
</svg>
"""


def _document(page_title: str, body: str, year: int, body_class: str = "") -> str:
    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light">
  <title>{e(page_title)} · Calendario {year}</title>
  <link rel="stylesheet" href="/static/app.css">
  <link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body class="{e(body_class)}">
  {SPRITE}
  {body}
  <script src="/static/app.js" defer></script>
</body>
</html>
"""


def _flash(flash: dict | None) -> str:
    if not flash:
        return ""
    kind = flash.get("kind", "ok")
    if kind == "pin":
        return (
            '<div class="flash flash-pin" role="status">'
            f'<span class="flash-icon">{icon("lock")}</span>'
            f'<div><strong>Nuevo PIN de {e(flash.get("user"))}</strong>'
            f'<p>Anótalo y pásaselo: <code>{e(flash.get("pin"))}</code></p></div>'
            "</div>"
        )
    if kind == "error":
        css = "flash-error"
    elif kind == "warn":
        css = "flash-warn"
    else:
        css = "flash-ok"
    mark = "alert" if kind == "error" else "check"
    return (
        f'<div class="flash {css}" role="status">'
        f'<span class="flash-icon">{icon(mark)}</span>'
        f'<div>{e(flash.get("text", ""))}</div></div>'
    )


def _header(*, year: int, auth, user: dict, csrf: str, active: str) -> str:
    initial = (user.get("name") or "?").strip()[:1].upper()
    links = [
        ("meses", "/", "Meses"),
        ("subir", "/subir", "Subir fotos"),
        ("especiales", "/especiales", "Días especiales"),
        ("pdfs", "/pdfs", "PDFs"),
        ("cuenta", "/cuenta", "Cuenta"),
    ]
    items = []
    for key, href, label in links:
        current = ' aria-current="page"' if key == active else ""
        items.append(f'<a class="nav-link" href="{href}"{current}>{label}</a>')
    return f"""
<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="/" aria-label="Inicio">
      <span class="brand-mark">27</span>
      <span class="brand-copy"><strong>Calendario {year}</strong><small>Las fotos de los cuatro</small></span>
    </a>
    <nav class="nav" aria-label="Principal">{"".join(items)}</nav>
    <div class="account-menu">
      <span class="avatar avatar-sm" title="{e(user.get("name"))}">{e(initial)}</span>
      <span class="account-name">{e(user.get("name"))}</span>
      <form method="post" action="/salir" class="logout-form">
        {_csrf_input(csrf)}
        <button class="link-button" type="submit">Salir</button>
      </form>
    </div>
  </div>
</header>
"""


def _footer(year: int) -> str:
    return f"""
<footer class="footer">
  <p>Calendario familiar {year} · Las fotos y los PDFs se quedan en este ordenador.</p>
  <p><a href="/cuenta">Privacidad y acceso</a></p>
</footer>
"""


def shell(*, page_title: str, year: int, auth, user: dict, csrf: str, active: str,
          content: str, flash: dict | None = None) -> str:
    body = f"""
{_header(year=year, auth=auth, user=user, csrf=csrf, active=active)}
<main id="contenido" class="main">
  {_flash(flash)}
  {content}
</main>
{_footer(year)}
"""
    return _document(page_title, body, year, "app-body")


def _quality_badge(candidate: dict | None, extra_class: str = "") -> str:
    if not candidate:
        return ""
    dpi = int(candidate.get("dpi", 0))
    if dpi >= 300:
        css = "quality-good"
        label = f"{dpi} ppp"
    elif dpi >= 200:
        css = "quality-warn"
        label = f"{dpi} ppp"
    else:
        css = "quality-bad"
        label = f"{dpi} ppp"
    return (
        f'<span class="quality {css} {extra_class}" title="Se recomiendan 300 ppp para imprimir">'
        f"{e(label)}</span>"
    )


def _chosen_text(auth, candidate: dict) -> str:
    return auth.display_name(candidate.get("uploader", ""))


# --------------------------------------------------------------------- login
def login_page(*, year: int, users: dict, selected: str | None, next_url: str,
               error: str | None = None, notice: str | None = None) -> str:
    picks = []
    for uid, info in users.items():
        checked = " checked" if selected == uid else ""
        initial = (info.get("name") or "?").strip()[:1].upper()
        picks.append(
            '<label class="user-pick">'
            f'<input type="radio" name="usuario" value="{e(uid)}"{checked} required>'
            '<span class="user-pick-face">'
            f'<span class="avatar avatar-lg">{e(initial)}</span>'
            f'<span class="user-pick-name">{e(info.get("name", uid))}</span>'
            "</span></label>"
        )
    message = ""
    if error:
        message = f'<div class="form-error" role="alert">{e(error)}</div>'
    elif notice:
        message = f'<div class="form-notice" role="status">{e(notice)}</div>'
    body = f"""
<main class="login">
  <section class="login-hero">
    <div class="hero-watermark" aria-hidden="true">{year}</div>
    <p class="eyebrow eyebrow-light">Calendario familiar</p>
    <h1>Doce fotos.<br>Un año entero.</h1>
    <p class="login-lead">Marta, Clara, Naná y Salva suben sus fotos. Entre todos eligen las doce que irán en el calendario de {year}.</p>
    <div class="login-months" aria-hidden="true">
      <span>E</span><span>F</span><span>M</span><span>A</span><span>M</span><span>J</span>
      <span>J</span><span>A</span><span>S</span><span>O</span><span>N</span><span>D</span>
    </div>
  </section>
  <section class="login-card">
    <p class="eyebrow">Entrar</p>
    <h2>¿Quién eres?</h2>
    <form method="post" action="/login" class="login-form">
      <input type="hidden" name="next" value="{e(next_url)}">
      <div class="user-picks" role="radiogroup" aria-label="Persona">{''.join(picks)}</div>
      <label for="pin">Tu PIN</label>
      <input id="pin" name="pin" type="password" inputmode="numeric" pattern="[0-9]*"
             minlength="4" maxlength="8" autocomplete="current-password" required
             placeholder="4 a 8 cifras" autofocus>
      {message}
      <button class="btn btn-primary btn-block" type="submit">Entrar</button>
    </form>
    <p class="login-help">¿No recuerdas tu PIN? Pídeselo a Salva. Cada persona tiene el suyo para saber quién sube cada foto.</p>
  </section>
</main>
"""
    return _document("Entrar", body, year, "login-body")


# --------------------------------------------------------------------- inicio
def _month_card(month: str, index: int, selected: dict | None, candidate_count: int,
                title: str, auth) -> str:
    if selected:
        thumb = _photo_url(selected, "miniatura")
        media = (
            f'<img src="{thumb}" alt="Foto de {e(month)}" loading="lazy">'
            f'<span class="month-number">{index + 1:02d}</span>'
            f'<span class="month-on-photo">{e(month)}</span>'
            f'{_quality_badge(selected, "on-photo")}'
        )
        meta = (
            f'<span class="meta-item">{icon("user")}<span>{e(_chosen_text(auth, selected))}</span></span>'
            f'<span class="meta-item">{icon("image")}<span>{candidate_count} '
            f'{"foto" if candidate_count == 1 else "fotos"}</span></span>'
        )
        caption = e(title) if title else '<span class="muted">Sin pie de foto</span>'
    else:
        media = (
            f'<div class="month-empty"><span>{index + 1:02d}</span><strong>{e(month)}</strong></div>'
        )
        meta = '<span class="meta-item"><span>Sin foto elegida</span></span>'
        caption = '<span class="muted">Falta una foto</span>'
    return f"""
<a class="month-card" href="/mes/{quote(month.lower())}">
  <div class="month-media">{media}</div>
  <div class="month-body">
    <p class="month-caption">{caption}</p>
    <div class="month-meta">{meta}</div>
  </div>
</a>
"""


def _activity_line(item: dict, auth) -> str:
    uid = item.get("user", "")
    actor = "Sistema" if uid == "system" else auth.display_name(uid)
    month = item.get("month") or ""
    filename = item.get("filename") or ""
    action = item.get("action")
    if action == "subir":
        text = f"{actor} ha subido «{filename}» a {month}"
    elif action == "elegir":
        text = f"{actor} ha elegido «{filename}» para {month}"
    elif action == "titulo":
        text = f"{actor} ha cambiado el pie de {month} a «{item.get('detail', '')}»"
    elif action == "borrar":
        text = f"{actor} ha borrado «{filename}» de {month}"
    elif action == "girar":
        text = f"{actor} ha girado «{filename}» a la {item.get('detail', 'derecha')}"
    elif action == "especial-alta":
        text = f"{actor} ha añadido el día especial «{item.get('detail', '')}» en {month}"
    elif action == "especial-editar":
        text = f"{actor} ha editado el día especial «{item.get('detail', '')}» en {month}"
    elif action == "especial-borrar":
        text = f"{actor} ha borrado el día especial «{item.get('detail', '')}» en {month}"
    elif action == "pdf":
        text = f"{actor} ha generado los PDFs"
    elif action == "pdf-error":
        text = f"{actor} ha intentado generar los PDFs, pero algo ha fallado"
    elif action == "inicio":
        text = f"Se importaron {item.get('detail', 'las fotos existentes')}"
    else:
        text = f"{actor}: {action}"
    return (
        '<li class="activity-item">'
        f'<span class="activity-dot"></span><span>{e(text)}</span>'
        f'<time datetime="{e(item.get("ts"))}">{e(format_ts(item.get("ts")))}</time>'
        "</li>"
    )


def home_page(*, year: int, auth, user: dict, csrf: str, months: list[str],
              state: dict, titles: list[str], pdf_status: dict,
              flash: dict | None = None) -> str:
    candidates_by_month: dict[str, list[dict]] = {m: [] for m in months}
    for candidate in state["candidates"]:
        candidates_by_month.setdefault(candidate["month"], []).append(candidate)
    selected_by_month = {}
    for month in months:
        candidate_id = state["months"].get(month, {}).get("photo")
        selected_by_month[month] = next(
            (c for c in state["candidates"] if c["id"] == candidate_id), None
        )
    chosen = sum(1 for c in selected_by_month.values() if c)
    low = sum(1 for c in selected_by_month.values() if c and int(c.get("dpi", 0)) < 300)
    cards = "".join(
        _month_card(
            month, index, selected_by_month[month],
            len(candidates_by_month.get(month, [])), titles[index], auth,
        )
        for index, month in enumerate(months)
    )
    activity = "".join(_activity_line(item, auth) for item in state.get("activity", [])[:6])
    if pdf_status["up_to_date"]:
        pdf_stat = "Al día"
        pdf_sub = "listos para imprimir"
        pdf_class = "stat-good"
    elif pdf_status["missing_months"]:
        pdf_stat = "Bloqueado"
        pdf_sub = "faltan fotos"
        pdf_class = "stat-bad"
    else:
        pdf_stat = "Pendiente"
        pdf_sub = "hay que regenerar"
        pdf_class = "stat-warn"
    low_class = "stat-good" if low == 0 else ("stat-warn" if low <= 2 else "stat-bad")
    activity_html = ""
    if activity:
        activity_html = f"""
<section class="section activity-section">
  <div class="section-heading">
    <div>
      <p class="eyebrow">En movimiento</p>
      <h2>Últimos cambios</h2>
    </div>
  </div>
  <ul class="activity-list">{activity}</ul>
</section>
"""
    content = f"""
<section class="hero">
  <div class="hero-copy">
    <p class="eyebrow">Calendario {year}</p>
    <h1>Doce meses, doce historias.</h1>
    <p class="lead">Aquí juntamos las fotos. Sube las que quieras, elige la de cada mes y, cuando estén las doce, genera los PDFs para imprimir.</p>
    <div class="hero-actions">
      <a class="btn btn-primary" href="/subir">{icon("upload")} Subir fotos</a>
      <a class="btn btn-secondary" href="/pdfs">{icon("file")} Ver PDFs</a>
    </div>
  </div>
  <div class="hero-stats" aria-label="Resumen">
    <div class="stat stat-neutral">
      <span class="stat-value">{chosen}<small>/12</small></span>
      <span class="stat-label">fotos elegidas</span>
    </div>
    <div class="stat {low_class}">
      <span class="stat-value">{low}</span>
      <span class="stat-label">{"mes" if low == 1 else "meses"} por debajo de 300 ppp</span>
    </div>
    <div class="stat {pdf_class}">
      <span class="stat-value stat-word">{e(pdf_stat)}</span>
      <span class="stat-label">{e(pdf_sub)}</span>
    </div>
  </div>
</section>

<section class="section">
  <div class="section-heading">
    <div>
      <p class="eyebrow">Enero — Diciembre</p>
      <h2>Los doce meses</h2>
    </div>
    <p class="section-note">Pulsa un mes para ver sus fotos, cambiar el pie o elegir otra candidata.</p>
  </div>
  <div class="month-grid">{cards}</div>
</section>
{activity_html}
"""
    return shell(page_title="Meses", year=year, auth=auth, user=user, csrf=csrf,
                 active="meses", content=content, flash=flash)


# --------------------------------------------------------------------- mes
def _candidate_card(*, month: str, candidate: dict, selected_id: str | None,
                    auth, user: dict, csrf: str) -> str:
    candidate_id = candidate["id"]
    selected = candidate_id == selected_id
    can_delete = (candidate.get("uploader") == user["id"]) or auth.is_admin(user["id"])
    if selected:
        action = '<span class="chosen-label">' + icon("check") + " Elegida</span>"
    else:
        action = (
            f'<form method="post" action="/foto/{quote(candidate_id)}/elegir">'
            f'{_csrf_input(csrf)}'
            '<button class="btn btn-small btn-primary" type="submit">Usar esta foto</button>'
            "</form>"
        )
    delete_form = ""
    if can_delete and not selected:
        delete_form = (
            f'<form method="post" action="/foto/{quote(candidate_id)}/borrar" '
            'class="inline-form" data-confirm="¿Seguro que quieres borrar esta foto?">'
            f'{_csrf_input(csrf)}'
            '<button class="btn btn-small btn-ghost-danger" type="submit">Borrar</button>'
            "</form>"
        )
    return f"""
<article class="candidate-card{' is-selected' if selected else ''}">
  <div class="candidate-media">
    <a href="{_photo_url(candidate, 'archivo')}" target="_blank" rel="noopener" title="Abrir la foto original">
      <img src="{_photo_url(candidate, 'miniatura')}" alt="{e(candidate.get("original_name"))}" loading="lazy">
    </a>
    <span class="candidate-state">{action if selected else ''}</span>
    {_quality_badge(candidate, "on-photo")}
  </div>
  <div class="candidate-body">
    <h3 class="candidate-name" title="{e(candidate.get("original_name"))}">{e(candidate.get("original_name"))}</h3>
    <p class="candidate-meta">{e(_chosen_text(auth, candidate))} · {e(format_ts(candidate.get("uploaded_at")))}</p>
    <p class="candidate-facts">{int(candidate.get("width", 0))} × {int(candidate.get("height", 0))} px · {format_size(candidate.get("size", 0))}</p>
    <div class="candidate-actions">
      {'' if selected else action}
      {_rotate_forms(candidate_id, csrf)}
      {delete_form}
    </div>
  </div>
</article>
"""


def month_page(*, year: int, auth, user: dict, csrf: str, months: list[str], month: str,
               state: dict, titles: list[str], flash: dict | None = None) -> str:
    index = months.index(month)
    candidates = [c for c in state["candidates"] if c.get("month") == month]
    selected_id = state["months"].get(month, {}).get("photo")
    selected = next((c for c in candidates if c["id"] == selected_id), None)
    title = titles[index] if index < len(titles) else ""
    prev_month = months[index - 1] if index > 0 else None
    next_month = months[index + 1] if index < len(months) - 1 else None
    slug = month.lower()

    if selected:
        selected_html = f"""
<figure class="selected-photo">
  <img class="selected-image" src="{_photo_url(selected, 'vista')}" alt="Foto elegida para {e(month)}">
  {f'<span class="photo-caption">{e(title)}</span>' if title else ''}
  <span class="photo-band"><span class="band-year">{year}</span><span class="band-month">{e(month)}</span></span>
</figure>
<dl class="photo-facts">
  <div><dt>Subida</dt><dd>{e(_chosen_text(auth, selected))} · {e(format_ts(selected.get("uploaded_at")))}</dd></div>
  <div><dt>Original</dt><dd><a href="{_photo_url(selected, 'archivo')}" target="_blank" rel="noopener">{e(selected.get("original_name"))}</a></dd></div>
  <div><dt>Resolución</dt><dd>{int(selected.get("width", 0))} × {int(selected.get("height", 0))} px · {format_size(selected.get("size", 0))}</dd></div>
  <div><dt>Calidad</dt><dd>{_quality_badge(selected)} <span class="muted">300 ppp recomendados</span></dd></div>
  <div><dt>Girar foto</dt><dd>{_rotate_forms(selected['id'], csrf, labeled=True)}</dd></div>
</dl>
"""
        warning = ""
        if int(selected.get("dpi", 0)) < 300:
            warning = f"""
<div class="notice notice-warn">
  {icon("alert")}
  <div><strong>Esta foto se queda corta para imprimir.</strong>
  <p>Tiene {int(selected.get("dpi", 0))} ppp y para A3 se recomiendan 300. Si tienes una versión mejor, súbela y elígela.</p></div>
</div>
"""
    else:
        selected_html = f"""
<div class="no-selected">
  <span class="no-selected-icon">{icon("image", "icon icon-xl")}</span>
  <h2>{e(month)} todavía no tiene foto elegida</h2>
  <p>Sube una foto y aparecerá aquí.</p>
</div>
"""
        warning = ""

    candidate_cards = "".join(
        _candidate_card(month=month, candidate=candidate,
                        selected_id=selected_id, auth=auth, user=user, csrf=csrf)
        for candidate in candidates
    )
    if candidate_cards:
        candidates_html = f'<div class="candidate-grid">{candidate_cards}</div>'
    else:
        candidates_html = '<div class="empty-state">Todavía no hay fotos para este mes.</div>'

    nav = ["<a class=\"month-step\" href=\"/\">" + icon("arrow-left") + " Todos los meses</a>"]
    if prev_month:
        nav.append(f'<a class="month-step" href="/mes/{quote(prev_month.lower())}">'
                   f'{icon("arrow-left")} {e(prev_month)}</a>')
    if next_month:
        nav.append(f'<a class="month-step" href="/mes/{quote(next_month.lower())}">'
                   f'{e(next_month)} {icon("arrow-right")}</a>')

    previous_button = ""
    if prev_month:
        previous_button = (
            f'<a class="btn btn-secondary" href="/mes/{quote(prev_month.lower())}">'
            f'{icon("arrow-left")} Anterior</a>'
        )

    content = f"""
<div class="page-head">
  <nav class="breadcrumb" aria-label="Migas">
    <a href="/">Meses</a><span>/</span><span>{e(month)}</span>
  </nav>
  <div class="page-title-row">
    <div>
      <p class="eyebrow">Mes {index + 1} de 12</p>
      <h1>{e(month)} <span class="title-year">{year}</span></h1>
    </div>
    {previous_button}
  </div>
</div>

{warning}

<div class="month-layout">
  <section class="selected-column" aria-label="Foto elegida">
    {selected_html}
  </section>
  <aside class="side-column">
    <section class="panel">
      <div class="panel-head">
        <h2>Pie de foto</h2>
        <span class="chip">Opcional</span>
      </div>
      <p class="panel-note">Sale en una etiqueta blanca sobre la foto. Déjalo vacío si no quieres texto.</p>
      <form method="post" action="/mes/{quote(slug)}/titulo" class="stack-form">
        {_csrf_input(csrf)}
        <label class="sr-only" for="titulo">Pie de foto de {e(month)}</label>
        <input id="titulo" name="titulo" type="text" maxlength="{MAX_TITLE_LEN}"
               value="{e(title)}" placeholder="Por ejemplo: Churros con la abuela">
        <button class="btn btn-primary" type="submit">Guardar pie</button>
      </form>
    </section>

    <section class="panel">
      <div class="panel-head">
        <h2>Subir a {e(month)}</h2>
        <span class="chip">{len(candidates)} {icon("image")}</span>
      </div>
      <p class="panel-note">Las fotos nuevas se añaden como candidatas. Después puedes elegir otra para el calendario.</p>
      <form method="post" action="/subir" enctype="multipart/form-data"
            class="stack-form upload-mini" data-upload-form>
        {_csrf_input(csrf)}
        <input type="hidden" name="mes" value="{e(month)}">
        <label class="sr-only" for="fotos-mes">Fotos para {e(month)}</label>
        <input id="fotos-mes" name="fotos" type="file" accept="{ACCEPT}" multiple required>
        <button class="btn btn-primary" type="submit">Subir fotos</button>
      </form>
    </section>
  </aside>
</div>

<section class="section candidates-section">
  <div class="section-heading">
    <div>
      <p class="eyebrow">Para {e(month)}</p>
      <h2>Fotos candidatas <span class="count-badge">{len(candidates)}</span></h2>
    </div>
    <p class="section-note">La marcada como «Elegida» es la que entra en el PDF. La foto elegida se guarda en <code>pics/{year}/{e(month)}.jpg</code>.</p>
  </div>
  {candidates_html}
</section>

<nav class="month-nav" aria-label="Navegación entre meses">{''.join(nav)}</nav>
"""
    return shell(page_title=month, year=year, auth=auth, user=user, csrf=csrf,
                 active="meses", content=content, flash=flash)


# --------------------------------------------------------------------- subir
def upload_page(*, year: int, auth, user: dict, csrf: str, months: list[str],
                state: dict, selected_month: str | None,
                flash: dict | None = None) -> str:
    options = []
    for month in months:
        candidates = [c for c in state["candidates"] if c.get("month") == month]
        selected = " selected" if month == selected_month else ""
        options.append(
            f'<option value="{e(month)}"{selected}>{e(month)} '
            f'({len(candidates)} {"foto" if len(candidates) == 1 else "fotos"})</option>'
        )
    content = f"""
<div class="page-head">
  <nav class="breadcrumb" aria-label="Migas"><a href="/">Meses</a><span>/</span><span>Subir fotos</span></nav>
  <div class="page-title-row">
    <div>
      <p class="eyebrow">Fotos nuevas</p>
      <h1>Subir fotos</h1>
    </div>
  </div>
  <p class="page-lead">Elige el mes, suelta las fotos que quieras y se guardarán como candidatas. Nada se publica fuera de este ordenador.</p>
</div>

<div class="upload-layout">
  <section class="panel upload-panel">
    <form method="post" action="/subir" enctype="multipart/form-data"
          class="upload-form" data-upload-form>
      {_csrf_input(csrf)}
      <div class="field">
        <label for="mes-subir">¿Para qué mes?</label>
        <select id="mes-subir" name="mes" required>{''.join(options)}</select>
      </div>
      <div class="field">
        <span class="field-label">Fotos</span>
        <label class="dropzone" for="fotos-subir" data-dropzone>
          <input class="dropzone-input" id="fotos-subir" name="fotos" type="file"
                 accept="{ACCEPT}" multiple required>
          <span class="dropzone-icon">{icon("upload", "icon icon-xl")}</span>
          <span class="dropzone-title">Arrastra las fotos aquí</span>
          <span class="dropzone-sub">o pulsa para elegirlas desde tu móvil u ordenador</span>
          <span class="dropzone-hint">JPEG, PNG, TIFF, WebP o HEIC · hasta 60 MB cada una</span>
          <span class="file-summary" data-file-summary hidden></span>
        </label>
      </div>
      <div class="form-actions">
        <button class="btn btn-primary" type="submit">{icon("upload")} Subir fotos</button>
        <span class="form-hint">Puedes seleccionar varias a la vez.</span>
      </div>
    </form>
  </section>

  <aside class="upload-side">
    <section class="panel panel-soft">
      <p class="eyebrow">Cómo va</p>
      <ol class="steps">
        <li><strong>Sube.</strong> Puedes mandar varias fotos del mismo mes.</li>
        <li><strong>Elige.</strong> En la página del mes pulsa «Usar esta foto» en la que más os guste.</li>
        <li><strong>Genera.</strong> Cuando estén las doce, crea los PDFs y descárgalos.</li>
      </ol>
    </section>
    <section class="panel panel-soft">
      <p class="eyebrow">Buena idea</p>
      <p class="small-copy">Para imprimir en A3 van de maravilla las fotos de más de 3300 × 2500 píxeles. Si una sale en vertical, se recorta para llenar el hueco.</p>
      <p class="small-copy">Cada foto guarda quién la subió, para saber de dónde viene.</p>
    </section>
  </aside>
</div>
"""
    return shell(page_title="Subir fotos", year=year, auth=auth, user=user, csrf=csrf,
                 active="subir", content=content, flash=flash)


# --------------------------------------------------------------------- días especiales
def _month_options(months: list[str], selected: int | None = None) -> str:
    options = []
    for number, name in enumerate(months, start=1):
        current = " selected" if number == selected else ""
        options.append(f'<option value="{number}"{current}>{e(name)}</option>')
    return "".join(options)


def _special_card(index: int, spec: dict, months: list[str], csrf: str) -> str:
    month = months[spec["month"] - 1]
    date_text = f"{spec['day']} de {month.lower()}"
    if spec.get("image_exists"):
        media = (
            f'<img src="/especiales/{index}/imagen?v={e(spec.get("image_version"))}" '
            f'alt="{e(spec.get("title"))}" loading="lazy">'
        )
        image_note = f"{e(spec.get('image') or '')} · {format_size(spec.get('image_size', 0))}"
    else:
        media = '<div class="special-missing">Falta la imagen</div>'
        image_note = f"{e(spec.get('image') or 'sin imagen')} · no encontrada"
    options = _month_options(months, spec["month"])
    return f"""
<article class="special-card">
  <div class="special-media">{media}</div>
  <div class="special-body">
    <div>
      <p class="eyebrow">{e(date_text)}</p>
      <h3>{e(spec.get("title"))}</h3>
      <p class="candidate-meta">{image_note}</p>
    </div>
    <details class="special-edit">
      <summary class="btn btn-small btn-secondary">Editar</summary>
      <form method="post" action="/especiales/{index}/editar" enctype="multipart/form-data"
            class="stack-form special-edit-form">
        {_csrf_input(csrf)}
        <div class="special-fields">
          <label>Mes<select name="mes" required>{options}</select></label>
          <label>Día<input type="text" name="dia" inputmode="numeric" pattern="[0-9]*"
            maxlength="2" value="{spec['day']}" required></label>
        </div>
        <label>Título<input type="text" name="titulo" maxlength="{MAX_SPECIAL_TITLE_LEN}"
          value="{e(spec.get('title'))}" required></label>
        <label>Cambiar imagen (opcional)
          <input type="file" name="imagen" accept="{ACCEPT}"></label>
        <button class="btn btn-small btn-primary" type="submit">Guardar cambios</button>
      </form>
      <form method="post" action="/especiales/{index}/borrar" class="inline-form"
            data-confirm="¿Seguro que quieres borrar este día especial?">
        {_csrf_input(csrf)}
        <button class="btn btn-small btn-ghost-danger" type="submit">Borrar</button>
      </form>
    </details>
  </div>
</article>
"""


def specials_page(*, year: int, auth, user: dict, csrf: str, months: list[str],
                  specials: list[dict], flash: dict | None = None) -> str:
    cards = "".join(
        _special_card(index, spec, months, csrf) for index, spec in enumerate(specials)
    )
    if cards:
        list_html = f'<div class="special-grid">{cards}</div>'
    else:
        list_html = (
            '<div class="empty-state">Todavía no hay días especiales. '
            "Añade el primero con el formulario de la derecha.</div>"
        )
    content = f"""
<div class="page-head">
  <nav class="breadcrumb" aria-label="Migas"><a href="/">Meses</a><span>/</span><span>Días especiales</span></nav>
  <div class="page-title-row">
    <div>
      <p class="eyebrow">Calendario</p>
      <h1>Días especiales <span class="title-year">{year}</span></h1>
    </div>
  </div>
  <p class="page-lead">Aparecen en la casilla del día con su imagen y su título. Se guardan en
  <code>especiales.json</code> y las imágenes en <code>imagenes_special_days/</code>.</p>
</div>

<div class="month-layout">
  <section>
    <div class="section-heading">
      <div>
        <p class="eyebrow">En el calendario</p>
        <h2>Días especiales <span class="count-badge">{len(specials)}</span></h2>
      </div>
      <p class="section-note">Cambia el título o la fecha y pulsa «Guardar cambios».
      La imagen es opcional al editar.</p>
    </div>
    {list_html}
  </section>
  <aside class="side-column">
    <section class="panel">
      <div class="panel-head"><h2>Añadir día especial</h2></div>
      <p class="panel-note">La imagen se convierte a JPEG compatible con el generador y se
      recorta como máximo a 600 píxeles de lado.</p>
      <form method="post" action="/especiales" enctype="multipart/form-data" class="stack-form">
        {_csrf_input(csrf)}
        <label>Mes<select name="mes" required>{_month_options(months)}</select></label>
        <label>Día<input type="text" name="dia" inputmode="numeric" pattern="[0-9]*"
          maxlength="2" required placeholder="1 a 31"></label>
        <label>Título<input type="text" name="titulo" maxlength="{MAX_SPECIAL_TITLE_LEN}"
          required placeholder="Cumpleaños de Naná"></label>
        <label>Imagen<input type="file" name="imagen" accept="{ACCEPT}" required></label>
        <button class="btn btn-primary" type="submit">Añadir día especial</button>
      </form>
    </section>
  </aside>
</div>
"""
    return shell(page_title="Días especiales", year=year, auth=auth, user=user, csrf=csrf,
                 active="especiales", content=content, flash=flash)


# --------------------------------------------------------------------- PDFs
def pdfs_page(*, year: int, auth, user: dict, csrf: str, months: list[str],
              status: dict, flash: dict | None = None) -> str:
    generated = status.get("generated") or {}
    missing = status.get("missing_months") or []
    low_dpi = status.get("low_dpi") or []
    if status.get("up_to_date"):
        title = "PDFs al día"
        tone = "status-good"
        detail = f"Generados el {format_ts(generated.get('at'))} por {auth.display_name(generated.get('by', ''))}."
    elif not generated:
        title = "Todavía sin generar"
        tone = "status-neutral"
        detail = "Cuando estén las doce fotos, pulsa el botón y se crearán los PDFs de cada mes y el calendario completo."
    elif not generated.get("ok"):
        title = "El último intento falló"
        tone = "status-bad"
        detail = generated.get("message") or "Revisa el registro de abajo."
    elif missing:
        title = "Faltan fotos"
        tone = "status-bad"
        detail = "Completa los meses que faltan antes de generar."
    else:
        title = "Hay cambios sin regenerar"
        tone = "status-warn"
        detail = f"La última generación fue el {format_ts(generated.get('at'))}, pero las fotos o los pies han cambiado."

    missing_html = ""
    if missing:
        links = " ".join(
            f'<a class="inline-link" href="/mes/{quote(m.lower())}">{e(m)}</a>' for m in missing
        )
        missing_html = f"""
<div class="notice notice-bad">
  {icon("alert")}
  <div><strong>Faltan fotos en {len(missing)} {"mes" if len(missing) == 1 else "meses"}.</strong>
  <p>{links}</p></div>
</div>
"""
    low_html = ""
    if low_dpi:
        links = " ".join(
            f'<a class="inline-link" href="/mes/{quote(m.lower())}">{e(m)} ({dpi} ppp)</a>'
            for m, dpi in low_dpi
        )
        low_html = f"""
<div class="notice notice-warn">
  {icon("alert")}
  <div><strong>{len(low_dpi)} {"mes" if len(low_dpi) == 1 else "meses"} por debajo de 300 ppp.</strong>
  <p>Se pueden imprimir, pero si tenéis una foto mejor se notará. {links}</p></div>
</div>
"""
    combined = next((p for p in status.get("pdfs", []) if p.get("combined")), None)
    month_pdfs = [p for p in status.get("pdfs", []) if not p.get("combined")]

    combined_html = ""
    if combined:
        combined_html = f"""
<article class="pdf-feature">
  <div class="pdf-icon">{icon("file", "icon icon-xl")}</div>
  <div class="pdf-feature-copy">
    <p class="eyebrow">Listo para imprimir</p>
    <h3>Calendario {year} completo</h3>
    <p>12 páginas · A3 con sangrado · {format_size(combined['size'])} · {e(format_ts(combined['mtime']))}</p>
  </div>
  <div class="pdf-actions">
    <a class="btn btn-secondary" href="/pdfs/{quote(combined['name'])}" target="_blank" rel="noopener">Abrir</a>
    <a class="btn btn-primary" href="/pdfs/{quote(combined['name'])}?descargar=1" download>{icon("download")} Descargar</a>
  </div>
</article>
"""
    else:
        combined_html = '<p class="empty-state">Todavía no hay un PDF combinado.</p>'

    rows = []
    for pdf in month_pdfs:
        rows.append(
            f'<li class="pdf-row"><span class="pdf-month">{e(pdf.get("month"))}</span>'
            f'<span class="pdf-size">{format_size(pdf["size"])}</span>'
            f'<span class="pdf-date">{e(format_ts(pdf["mtime"]))}</span>'
            f'<span class="pdf-links"><a class="inline-link" href="/pdfs/{quote(pdf["name"])}" '
            f'target="_blank" rel="noopener">Abrir</a>'
            f'<a class="inline-link" href="/pdfs/{quote(pdf["name"])}?descargar=1" download>Descargar</a></span></li>'
        )
    month_html = ""
    if rows:
        month_html = f"""
<section class="section">
  <div class="section-heading">
    <div>
      <p class="eyebrow">Uno a uno</p>
      <h2>PDFs por mes</h2>
    </div>
  </div>
  <ul class="pdf-list">{''.join(rows)}</ul>
</section>
"""
    log_html = ""
    if generated.get("log"):
        log_html = f"""
<section class="section">
  <details class="log-details">
    <summary>Registro de la última generación</summary>
    <pre class="log">{e(generated.get("log"))}</pre>
  </details>
</section>
"""
    disabled = " disabled" if missing else ""
    content = f"""
<div class="page-head">
  <nav class="breadcrumb" aria-label="Migas"><a href="/">Meses</a><span>/</span><span>PDFs</span></nav>
  <div class="page-title-row">
    <div>
      <p class="eyebrow">Salida</p>
      <h1>PDFs de {year}</h1>
    </div>
  </div>
  <p class="page-lead">Genera los doce PDFs mensuales y el calendario completo de 12 páginas. Se guardan en <code>calendarios_pdf/</code>.</p>
</div>

<section class="status-card {tone}">
  <div class="status-copy">
    <p class="eyebrow">Estado</p>
    <h2>{e(title)}</h2>
    <p>{e(detail)}</p>
  </div>
  <form method="post" action="/pdfs/generar" class="status-action" data-busy-text="Generando PDFs…">
    {_csrf_input(csrf)}
    <button class="btn btn-primary" type="submit"{disabled}>{icon("spark")} Generar PDFs</button>
  </form>
</section>
{missing_html}
{low_html}

{combined_html}
{month_html}
{log_html}
"""
    return shell(page_title="PDFs", year=year, auth=auth, user=user, csrf=csrf,
                 active="pdfs", content=content, flash=flash)


# --------------------------------------------------------------------- cuenta
def account_page(*, year: int, settings: Settings, auth, user: dict, csrf: str,
                 flash: dict | None = None) -> str:
    users = auth.users()
    reset_rows = []
    if auth.is_admin(user["id"]):
        for uid, info in users.items():
            if uid == user["id"]:
                continue
            reset_rows.append(
                f'<li class="user-row"><span class="avatar avatar-sm">{e((info.get("name") or "?")[:1].upper())}</span>'
                f'<span class="user-row-name">{e(info.get("name", uid))}</span>'
                '<form method="post" action="/cuenta/reiniciar" class="inline-form" '
                f'data-confirm="¿Generar un PIN nuevo para {e(info.get("name", uid))}? El actual dejará de funcionar.">'
                f'{_csrf_input(csrf)}<input type="hidden" name="usuario" value="{e(uid)}">'
                '<button class="btn btn-small btn-secondary" type="submit">Reiniciar PIN</button></form></li>'
            )
    reset_section = ""
    if reset_rows:
        reset_section = f"""
<section class="panel panel-soft account-panel">
  <div class="panel-head">
    <h2>Usuarios</h2>
    <span class="chip">Solo Salva</span>
  </div>
  <p class="panel-note">Si alguien olvida su PIN, reinícialo aquí y pásale el nuevo. El anterior dejará de funcionar.</p>
  <ul class="user-list">{''.join(reset_rows)}</ul>
</section>
"""
    content = f"""
<div class="page-head">
  <nav class="breadcrumb" aria-label="Migas"><a href="/">Meses</a><span>/</span><span>Cuenta</span></nav>
  <div class="page-title-row">
    <div>
      <p class="eyebrow">Acceso</p>
      <h1>Hola, {e(user.get("name"))}</h1>
    </div>
    <span class="avatar avatar-lg">{e((user.get("name") or "?")[:1].upper())}</span>
  </div>
  <p class="page-lead">Tu PIN sirve para entrar y para saber qué fotos has subido tú. No lo compartas; si alguien no puede entrar, que pida el suyo.</p>
</div>

<div class="account-layout">
  <section class="panel account-panel">
    <div class="panel-head">
      <h2>Cambiar mi PIN</h2>
      <span class="chip">{icon("lock")} 4–8 cifras</span>
    </div>
    <form method="post" action="/cuenta/pin" class="stack-form">
      {_csrf_input(csrf)}
      <div class="field">
        <label for="pin-actual">PIN actual</label>
        <input id="pin-actual" name="actual" type="password" inputmode="numeric"
               pattern="[0-9]*" minlength="4" maxlength="8" autocomplete="current-password" required>
      </div>
      <div class="field">
        <label for="pin-nuevo">PIN nuevo</label>
        <input id="pin-nuevo" name="nuevo" type="password" inputmode="numeric"
               pattern="[0-9]*" minlength="4" maxlength="8" autocomplete="new-password" required>
      </div>
      <div class="field">
        <label for="pin-rep">Repite el PIN nuevo</label>
        <input id="pin-rep" name="repetir" type="password" inputmode="numeric"
               pattern="[0-9]*" minlength="4" maxlength="8" autocomplete="new-password" required>
      </div>
      <button class="btn btn-primary" type="submit">Guardar PIN</button>
    </form>
  </section>
  {reset_section}
  <section class="panel panel-soft account-panel">
    <p class="eyebrow">Dónde está todo</p>
    <p class="small-copy">Las fotos candidatas se guardan en <code>subidas/{year}/</code>. La foto elegida de cada mes se copia a <code>pics/{year}/</code>, que es lo que lee el generador. El estado, los usuarios y las miniaturas viven en <code>.dashboard/</code>, fuera de git.</p>
    <p class="small-copy">Los PDFs se escriben en <code>calendarios_pdf/</code>.</p>
  </section>
</div>
"""
    return shell(page_title="Cuenta", year=year, auth=auth, user=user, csrf=csrf,
                 active="cuenta", content=content, flash=flash)


# --------------------------------------------------------------------- errores
def error_page(*, year: int, title: str, message: str, back_href: str = "/",
               user: dict | None = None, auth=None, csrf: str = "") -> str:
    if user and auth and csrf:
        content = f"""
<section class="error-page">
  <p class="eyebrow">Ups</p>
  <h1>{e(title)}</h1>
  <p class="lead">{e(message)}</p>
  <a class="btn btn-primary" href="{e(back_href)}">Volver</a>
</section>
"""
        return shell(page_title=title, year=year, auth=auth, user=user, csrf=csrf,
                     active="", content=content)
    body = f"""
<main class="error-standalone">
  <span class="brand-mark">27</span>
  <p class="eyebrow">Calendario {year}</p>
  <h1>{e(title)}</h1>
  <p class="lead">{e(message)}</p>
  <a class="btn btn-primary" href="{e(back_href)}">Volver al inicio</a>
</main>
"""
    return _document(title, body, year, "error-body")
