"""Shared secondary-page introduction; Today keeps its approved hero."""
from html import escape


def render(kind, *, kicker, title, accent, description, continuation="", actions="", panel=""):
    """Escape copy; actions and panel are trusted, already-rendered markup."""
    text = escape(description)
    if continuation:
        text += f' <br class="page-hero-break">{escape(continuation)}'
    layout = ' page-hero-has-panel' if panel else ''
    return (f'<section class="hero page-hero {escape(kind)}-hero{layout}"><div class="hero-copy">'
            f'<div class="kicker">{escape(kicker)}</div>'
            f'<h1>{escape(title)}<br><span>{escape(accent)}</span></h1>'
            f'<p>{text}</p>{actions}</div>{panel}</section>')
