"""Shared secondary-page introduction; Today keeps its approved hero."""
from html import escape


def render(kind, *, kicker, title, accent, description, continuation="", actions=""):
    """Escape copy; actions is trusted, already-rendered button markup."""
    text = escape(description)
    if continuation:
        text += f' <br class="page-hero-break">{escape(continuation)}'
    return (f'<section class="hero page-hero {escape(kind)}-hero"><div class="hero-copy">'
            f'<div class="kicker">{escape(kicker)}</div>'
            f'<h1>{escape(title)}<br><span>{escape(accent)}</span></h1>'
            f'<p>{text}</p>{actions}</div></section>')
