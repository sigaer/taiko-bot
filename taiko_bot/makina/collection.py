"""All actions run under the existing native lease and single writer transaction."""
from .collection_catalog import BY_NUMBER, CATALOG_VERSION
from .ledger import balances


def available_sand(conn, player, *, earned=None):
    """Only the display can reuse the profile read in this snapshot. Trades always audit rewards."""
    spent = conn.execute('SELECT COALESCE(SUM(price),0) FROM purchase WHERE player=?', (player,)).fetchone()[0]
    return (balances(conn, player)['sand'] if earned is None else earned) - spent


def owned(conn, player, title):
    return conn.execute('SELECT 1 FROM inventory_entitlement WHERE player=? AND item_id=?',
                        (player, title.id)).fetchone() is not None


def trade(conn, player, title, verb, now):
    if title is None or title.price is None:
        return 'missing'
    if owned(conn, player, title):
        return 'owned'
    if available_sand(conn, player) < title.price:
        return 'insufficient'
    quote = (title.id, title.price, CATALOG_VERSION)
    previous = conn.execute('SELECT item_id,price,catalog_version FROM purchase_quote WHERE player=?',
                            (player,)).fetchone()
    if verb == 'quote':
        conn.execute('INSERT INTO purchase_quote VALUES(?,?,?,?) ON CONFLICT(player) DO UPDATE SET '
                     'item_id=excluded.item_id,price=excluded.price,catalog_version=excluded.catalog_version',
                     (player, *quote))
        return 'confirm'
    if not previous or tuple(previous) != quote:
        return 'review'
    purchase = conn.execute('INSERT INTO purchase(player,item_id,price,catalog_version,purchased_at,source_reference) '
                            'VALUES(?,?,?,?,?,?)', (player, *quote, now, f'catalog/{CATALOG_VERSION}/{title.id}'))
    conn.execute('INSERT INTO inventory_entitlement VALUES(?,?,?,?)',
                 (player, title.id, now, f'purchase/{purchase.lastrowid}'))
    conn.execute('DELETE FROM purchase_quote WHERE player=?', (player,))
    return 'purchased'


def act(conn, player, verb, number, now):
    title = BY_NUMBER.get(number)
    if verb in ('quote', 'purchase'):
        return trade(conn, player, title, verb, now)
    if verb == 'equip':
        if not title or not owned(conn, player, title):
            return 'unowned'
        conn.execute('INSERT INTO equipped_title VALUES(?,?) ON CONFLICT(player) DO UPDATE SET item_id=excluded.item_id',
                     (player, title.id))
        return 'equipped'
    if verb == 'unequip':
        conn.execute('DELETE FROM equipped_title WHERE player=?', (player,))
        return 'unequipped'
    return ''


def holdings(conn, player):
    inventory = dict(conn.execute('SELECT item_id,acquired_at FROM inventory_entitlement WHERE player=?', (player,)))
    equipped = conn.execute('SELECT item_id FROM equipped_title WHERE player=?', (player,)).fetchone()
    return inventory, equipped[0] if equipped else None
