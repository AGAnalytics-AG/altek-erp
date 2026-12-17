"""Product photography from altek.com.co.

Only images ALTEK's site serves to other domains are used here; its .jpg uploads are
hotlink-protected, so they're left out. To use more photos, upload them to
altek/static/img/ (or any public URL) and set them per product under Products → Edit.
"""

BASE = "https://altek.com.co/wp-content/uploads/"
HOUSE_PERGOLA = BASE + "2025/10/Altek-House-Pergolas.avif"
INDOOR = BASE + "2026/08/ALTEK-menu-indoor.webp"
INFINITY = BASE + "2025/07/Altek-Infinity-1.webp"
LOUNGE = BASE + "2025/10/Fiume_Side.avif"
DINING = BASE + "2026/03/Aria_01.webp"

LOGIN_HERO = HOUSE_PERGOLA

BY_CATEGORY = {
    "Salas": LOUNGE,
    "Asoleadoras": LOUNGE,
    "Complementos": LOUNGE,
    "Comedores": DINING,
    "Cocinas exteriores": HOUSE_PERGOLA,
    "Pérgolas": HOUSE_PERGOLA,
    "Housing": HOUSE_PERGOLA,
    "Mesas": INFINITY,
    "Mesones": INFINITY,
    "Láminas": INFINITY,
    "Revestimientos": INFINITY,
}

BY_LINE = {
    "Outdoor": LOUNGE,
    "Indoor": INDOOR,
    "House & Pergola": HOUSE_PERGOLA,
    "Infinity": INFINITY,
}


def photo_for(product):
    if product.image_url:
        return product.image_url
    if product.kind != "finished":
        return None
    return BY_CATEGORY.get(product.category) or BY_LINE.get(product.line)
