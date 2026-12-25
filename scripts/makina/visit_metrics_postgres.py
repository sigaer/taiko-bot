"""Read-only statistics from a closed synthetic PostgreSQL lab run. No production mode."""
import os

from .visit_metrics_qa import summarize_world


# Project only the same minimal envelope as the SQLite reader. All private
# observations and action payloads are checked in their own portfolio scope.
_SHEETS = """
SELECT d.at,d.batch,d.actions,b.snapshot,b.sequence,
       jsonb_build_array(d.growth->'version',d.growth->'player',d.growth->'batch',d.growth->'actions',
                         d.growth->'binding',d.growth->'source',d.growth->'publication',d.growth->'sequence',
                         d.growth->'request_key')::text,
       (jsonb_typeof(d.growth->'request_key') IS NULL OR jsonb_typeof(d.growth->'request_key')='string')
         AND jsonb_typeof(d.growth->'observations')='object' AND (
           SELECT bool_and(COALESCE(e.body->'playerId'=d.growth->'player'
             AND o.value->'chart'=e.body->'chartId' AND o.value->'player'=d.growth->'player'
             AND o.value->'binding'=d.growth->'binding' AND o.value->'authority'=d.growth->'source'
             AND o.value->'publication'=d.growth->'publication' AND o.value->'sequence'=d.growth->'sequence',
             FALSE))
           FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(d.growth->'actions')='array'
                                               THEN d.growth->'actions' ELSE '[]'::jsonb END) a
           LEFT JOIN events e ON e.batch=d.batch AND e.action=a.value
                AND e.type='RecommendationDelivered' AND e.source=b.snapshot
           CROSS JOIN LATERAL (SELECT d.growth->'observations'->(e.body->>'chartId') AS value) o)
FROM bot_sheet_delivery d LEFT JOIN batches b ON b.id=d.batch ORDER BY d.id
"""


def _scopes():
    from da2.growth import enrolled, portfolio

    for player in enrolled():
        with portfolio(player, readonly=True) as conn:
            yield player, conn.execute(_SHEETS)


def read_lab(window):
    """Use the existing lab database, socket, run and role verifiers. Never switch to a service pool."""
    if ('TAIKO_DA2_MODE' in os.environ or not os.getenv('TAIKO_DA2_RUN_ID')
            or not os.getenv('DA2_TEST_SOCKET') or not os.getenv('DA2_TEST_DB')):
        raise ValueError('Expected a private, inactive test database')
    from da2.growth import ledger

    with ledger(readonly=True) as conn:
        return summarize_world(conn, _scopes(), window)
