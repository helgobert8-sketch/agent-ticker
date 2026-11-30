"""Small build-time page figures. Animation is ambient, never live telemetry."""
from html import escape


def _frame(kind, title, value, label, detail, art):
    return (f'<aside class="signal-console page-console" aria-label="{escape(title)}">'
            f'<div class="panel-top"><span>PAGE SNAPSHOT</span><b>{escape(title)}</b></div>'
            f'<p class="panel-count"><strong class="panel-value">{value:02d}</strong>'
            f'<span>{escape(label)}</span></p>{art}'
            f'<p class="panel-note">{escape(detail)}</p>'
            f'<div class="panel-bottom"><span>AGENT-TICKER</span><span>{escape(kind.upper())}</span></div></aside>')


def stack(counts, categories):
    """Counts use the selector's exact tier list, including labelled legacy plans."""
    largest = max((count for _, count in counts), default=1) or 1
    bars = ''.join(
        f'<li style="--order:{i}"><b>{count}</b><span class="panel-bar-track" aria-hidden="true">'
        f'<i style="height:{100 * count / largest:.2f}%"></i></span>'
        f'<span>{escape(name.split("/")[0].strip())}</span></li>'
        for i, (name, count) in enumerate(counts))
    return _frame('stack', 'Stack check', sum(n for _, n in counts), 'plans in the selector',
                  f'{len(counts)} products · {categories} evidence categories. Legacy and regional labels stay in the selector.',
                  f'<ul class="panel-bars" aria-label="Selectable plans by product">{bars}</ul>')


def map_panel(categories, products, cells):
    art = (f'<div class="panel-matrix" style="--columns:{max(products, 1)}" aria-hidden="true">'
           + ''.join(f'<i style="--order:{i}"></i>' for i in range(cells)) + '</div>')
    return _frame('map', 'Subscription map', cells, 'evidence cells',
                  f'{categories} categories × {products} products. Dated official sources, not a vendor ranking.', art)


def pricing(plans, labels):
    lines = ''.join(f'<li style="--order:{i}"><span>{escape(labels.get(key, key))}</span>'
                    f'<b>{len(info.get("plans", []))} plans</b></li>'
                    for i, (key, info) in enumerate(plans.items()))
    named = sum(len(info.get('plans', [])) for info in plans.values())
    return _frame('prices', 'Price watch', len(plans), 'product price summaries',
                  f'{named} named plan rows in the pricing tables. Compared with the previous snapshot.',
                  f'<ul class="panel-prices" aria-label="Plan rows by pricing page">{lines}</ul>')


def archive(days):
    dates = ''.join(f'<li style="--order:{i}"><time datetime="{escape(d)}">{escape(d)}</time></li>'
                    for i, d in enumerate(days[:3]))
    detail = f'Published history · oldest page {days[-1]}.' if days else 'No published archive pages yet.'
    return _frame('archive', 'Archive', len(days), 'published archive pages', detail,
                  f'<ol class="panel-timeline" aria-label="Newest archive dates">{dates}</ol>')


def autonomy(runs, steps, scheduled):
    nodes = ''.join(f'<li style="--order:{i}"><i aria-hidden="true"></i><span>{escape(title)}</span></li>'
                    for i, title in enumerate(steps))
    return _frame('system', 'How it runs', runs, 'recorded collection runs',
                  f'{len(steps)} pipeline steps · {scheduled} scheduled runs. Stored history, not a live activity indicator.',
                  f'<ol class="panel-pipeline" aria-label="Pipeline steps">{nodes}</ol>')


def sponsor(plans):
    formats = ''.join(
        f'<li style="--order:{i}"><i aria-hidden="true"></i><b>{escape(name)}</b>'
        f'<span>{escape(price)}</span><small>PLANNED</small></li>'
        for i, (name, price, _) in enumerate(plans))
    return _frame('sponsor', 'Sponsor', len(plans), 'planned sponsor formats',
                  'Planned prices only. No bookings, revenue or audience reach are implied.',
                  f'<ul class="panel-sponsors" aria-label="Planned sponsor formats and prices">{formats}</ul>')
