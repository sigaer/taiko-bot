"""All actions run under the existing native lease and single writer transaction."""
from . import wardrobe_catalog as wardrobe
from .collection_catalog import BY_NUMBER, CATALOG_VERSION
from .ledger import balances


def available_sand(conn, player, *, earned=None):
    """Only the display can reuse the profile read in this snapshot. Trades always audit rewards."""
    spent = conn.execute('SELECT COALESCE(SUM(price),0) FROM purchase WHERE player=?', (player,)).fetchone()[0]
    return (balances(conn, player)['sand'] if earned is None else earned) - spent


def find(number):
    return BY_NUMBER.get(number) or wardrobe.BY_NUMBER.get(number)


def owned(conn, player, title):
    return conn.execute('SELECT 1 FROM inventory_entitlement WHERE player=? AND item_id=?',
                        (player, title.id)).fetchone() is not None


def missing(product, inventory):
    """The pieces still to buy. A theme set never charges for a piece the player already has."""
    return tuple(part for part in wardrobe.parts(product) if part.id not in inventory)


def trade(conn, player, product, verb, now):
    if product is None:
        return 'missing'
    if product.price is None:
        return 'gift' if product.number >= wardrobe.FIRST_NUMBER else 'missing'
    if not wardrobe.started(product, now):
        return 'upcoming'
    parts = [part for part in wardrobe.parts(product) if not owned(conn, player, part)]
    if not parts:
        return 'owned'
    price = sum(part.price for part in parts)
    if available_sand(conn, player) < price:
        return 'insufficient'
    version = CATALOG_VERSION if product.number < wardrobe.FIRST_NUMBER else wardrobe.VERSION
    # Ownership only grows and prices are positive, so a set's remaining price
    # also identifies which pieces the player was shown.
    quote = (product.id, price, version)
    previous = conn.execute('SELECT item_id,price,catalog_version FROM purchase_quote WHERE player=?',
                            (player,)).fetchone()
    if verb == 'quote':
        conn.execute('INSERT INTO purchase_quote VALUES(?,?,?,?) ON CONFLICT(player) DO UPDATE SET '
                     'item_id=excluded.item_id,price=excluded.price,catalog_version=excluded.catalog_version',
                     (player, *quote))
        return 'confirm'
    if not previous or tuple(previous) != quote:
        return 'review'
    # One row per piece at its own price: the balance audit and UNIQUE(player,item_id) cover a set as well.
    for part in parts:
        source = f'catalog/{version}/{product.id}' + ('' if part is product else f'/{part.id}')
        purchase = conn.execute('INSERT INTO purchase(player,item_id,price,catalog_version,purchased_at,source_reference) '
                                'VALUES(?,?,?,?,?,?)', (player, part.id, part.price, version, now, source))
        conn.execute('INSERT INTO inventory_entitlement VALUES(?,?,?,?)',
                     (player, part.id, now, f'purchase/{purchase.lastrowid}'))
    conn.execute('DELETE FROM purchase_quote WHERE player=?', (player,))
    return 'purchased'


def _wear(conn, player, item):
    if item.kind == 'title':
        conn.execute('INSERT INTO equipped_title VALUES(?,?) ON CONFLICT(player) DO UPDATE SET item_id=excluded.item_id',
                     (player, item.id))
    else:
        conn.execute('INSERT INTO equipped_item VALUES(?,?,?) ON CONFLICT(player,slot) DO UPDATE SET '
                     'item_id=excluded.item_id', (player, item.kind, item.id))


def act(conn, player, verb, number, now, *, receipt=None):
    product = find(number)
    if verb in ('quote', 'purchase'):
        return trade(conn, player, product, verb, now)
    if verb == 'equip':
        if product and product.number >= wardrobe.FIRST_NUMBER:
            held = [part for part in wardrobe.wearable(product) if owned(conn, player, part)]
            for part in held:
                _wear(conn, player, part)
            if not held:
                return 'unowned'
            if product.kind == 'bundle' and receipt is not None:
                # Inventory or slots may change before the page snapshot or delivery ACK.
                receipt['worn_parts'] = tuple(part.id for part in held)
            return 'equipped' if product.kind == 'title' else 'worn'
        if not product or not owned(conn, player, product):
            return 'unowned'
        conn.execute('INSERT INTO equipped_title VALUES(?,?) ON CONFLICT(player) DO UPDATE SET item_id=excluded.item_id',
                     (player, product.id))
        return 'equipped'
    if verb == 'unequip':
        conn.execute('DELETE FROM equipped_title WHERE player=?', (player,))
        return 'unequipped'
    return ''


def holdings(conn, player):
    inventory = dict(conn.execute('SELECT item_id,acquired_at FROM inventory_entitlement WHERE player=?', (player,)))
    equipped = conn.execute('SELECT item_id FROM equipped_title WHERE player=?', (player,)).fetchone()
    return inventory, equipped[0] if equipped else None
