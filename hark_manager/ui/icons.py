"""Small line icons drawn from inline SVG (no external files)."""
from PySide6.QtCore import QByteArray, Qt, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer

S = 'xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"'
SVG = {
    "grid": '<svg {s}><rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/></svg>',
    "list": '<svg {s}><path d="M4 6h16M4 12h16M4 18h16"/></svg>',
    "bell": '<svg {s}><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/></svg>',
    "gear": '<svg {s}><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>',
    "search": '<svg {s}><circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/></svg>',
    "refresh": '<svg {s}><path d="M20 11a8 8 0 0 0-14.6-4.5L4 8"/><path d="M4 3.5V8h4.5"/><path d="M4 13a8 8 0 0 0 14.6 4.5L20 16"/><path d="M20 20.5V16h-4.5"/></svg>',
    "plus": '<svg {s}><path d="M12 5v14M5 12h14"/></svg>',
    "recover": '<svg {s}><path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 3.8V8h-4.2"/><path d="M12 8.6v6.8M8.6 12h6.8"/></svg>',
    "window": '<svg {s}><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9h18"/></svg>',
    "back": '<svg {s}><path d="M19 12H5M11 6l-6 6 6 6"/></svg>',
    "expand": '<svg {s}><path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/></svg>',
    "collapse": '<svg {s}><path d="M20 4l-6 6M14 5v5h5M4 20l6-6M10 19v-5H5"/></svg>',
    "play": '<svg {s}><path d="M8 5.5v13l10-6.5z"/></svg>',
    "check": '<svg {s}><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    "checkcircle": '<svg {s}><circle cx="12" cy="12" r="9"/><path d="M8 12.3l2.8 2.8L16.3 9.5"/></svg>',
    "alertcircle": '<svg {s}><circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.3v.2"/></svg>',
    "chat": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="{c}" d="M12 3.5c5 0 9 3.4 9 7.6s-4 7.6-9 7.6c-1 0-2-.1-2.9-.4L4.5 20.5l1.3-3.6C4 15.5 3 13.4 3 11.1 3 6.9 7 3.5 12 3.5z"/><circle cx="8.3" cy="11.2" r="1.2" fill="#fff"/><circle cx="12" cy="11.2" r="1.2" fill="#fff"/><circle cx="15.7" cy="11.2" r="1.2" fill="#fff"/></svg>',
    "shield": '<svg {s}><path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.3-7.5 9.5-4.3-1.2-7.5-4.9-7.5-9.5V6z"/></svg>',
    "tile": '<svg {s}><rect x="3" y="4" width="5.5" height="16" rx="1.2"/><rect x="9.25" y="4" width="5.5" height="16" rx="1.2"/><rect x="15.5" y="4" width="5.5" height="16" rx="1.2"/></svg>',
    "logo": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect x="2" y="2" width="9" height="9" rx="2.2" fill="#9BEA2C"/><rect x="13" y="2" width="9" height="9" rx="2.2" fill="#7BD21A"/><rect x="2" y="13" width="9" height="9" rx="2.2" fill="#7BD21A"/><rect x="13" y="13" width="9" height="9" rx="2.2" fill="#9BEA2C"/></svg>',
    "eye": '<svg {s}><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
    "gauge": '<svg {s}><path d="M4.5 16.5a8 8 0 1 1 15 0"/><path d="M12 13.5l3.5-4"/><circle cx="12" cy="13.5" r="1.2" fill="{c}"/></svg>',
    "note": '<svg {s}><rect x="5" y="3.5" width="14" height="17" rx="2"/><path d="M8.5 8h7M8.5 12h7M8.5 16h4.5"/><path d="M9 2v3M15 2v3"/></svg>',
    "user": '<svg {s}><circle cx="12" cy="8" r="4"/><path d="M4 20c1.5-4 4.5-6 8-6s6.5 2 8 6"/></svg>',
    "radio": '<svg {s}><circle cx="12" cy="12" r="8"/></svg>',
    "radioon": '<svg {s}><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4" fill="{c}"/></svg>',
    "browser": '<svg {s}><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 8.5h18"/><circle cx="6" cy="6.3" r=".4"/><circle cx="8" cy="6.3" r=".4"/><circle cx="10" cy="6.3" r=".4"/></svg>',
    "checkbox": '<svg {s}><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 12.3l2.8 2.8L16.3 9.5"/></svg>',
    "box": '<svg {s}><rect x="4" y="4" width="16" height="16" rx="3"/></svg>',
    "shieldcheck": '<svg {s}><path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.3-7.5 9.5-4.3-1.2-7.5-4.9-7.5-9.5V6z"/><path d="M8.8 12.2l2.3 2.3 4.3-4.5"/></svg>',
    "puzzle": '<svg {s}><path d="M9.5 4.5a2 2 0 0 1 4 0V6H17a1 1 0 0 1 1 1v3.5h1.5a2 2 0 0 1 0 4H18V18a1 1 0 0 1-1 1h-3.5v-1.5a2 2 0 0 0-4 0V19H6a1 1 0 0 1-1-1v-3.5h1.5a2 2 0 0 0 0-4H5V7a1 1 0 0 1 1-1h3.5z"/></svg>',
    "trash": '<svg {s}><path d="M4.5 6.5h15M9.5 6.5V4.5h5v2M6.5 6.5l.9 12.6a1.5 1.5 0 0 0 1.5 1.4h6.2a1.5 1.5 0 0 0 1.5-1.4l.9-12.6M10 10.5v6M14 10.5v6"/></svg>',
    "sun": '<svg {s}><circle cx="12" cy="12" r="3.6"/><path d="M12 3.5v2M12 18.5v2M3.5 12h2M18.5 12h2M6 6l1.4 1.4M16.6 16.6L18 18M6 18l1.4-1.4M16.6 7.4L18 6"/></svg>',
    "calendar": '<svg {s}><rect x="4" y="5.5" width="16" height="14.5" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/></svg>',
    "playfill": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="{c}" d="M8 5.2v13.6c0 .8.9 1.3 1.6.8l10-6.8c.6-.4.6-1.2 0-1.6l-10-6.8C8.9 3.9 8 4.4 8 5.2z"/></svg>',
    "copy": '<svg {s}><rect x="8.5" y="8.5" width="11" height="12" rx="2"/><path d="M15.5 8.5V5.5a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h2"/></svg>',
    "filter": '<svg {s}><path d="M3.5 5h17l-6.5 7.8v5.7l-4 2v-7.7z"/></svg>',
    "folder": '<svg {s}><path d="M3.5 7a2 2 0 0 1 2-2h4l2 2.2h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/></svg>',
    "close": '<svg {s}><path d="M6 6l12 12M18 6L6 18"/></svg>',
    "stopfill": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2" fill="{c}"/></svg>',
}


def pixmap(name, size=20, color=None):
    if color is None:
        from .style import icon_color
        color = icon_color()            # line icons follow the theme (dark ink on Light, light ink on Dark)
    svg = SVG[name].replace("{s}", S.replace("{c}", color)).replace("{c}", color)
    r = QSvgRenderer(QByteArray(svg.encode()))
    pm = QPixmap(QSize(size * 2, size * 2))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    r.render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def icon(name, size=20, color=None):
    return QIcon(pixmap(name, size, color))
