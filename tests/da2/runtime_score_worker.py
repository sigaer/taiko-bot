"""Synthetic upstream only, for the isolated Viewer-to-Bot CLI integration test."""

import os

from taiko_bot.cli.account_sync_cli import main
from taiko_bot.services import sync_dispatch_server as dispatcher


def synthetic_acquisition(userid, *, publication_store):
    dispatcher.write_local_snapshot(
        userid,
        {
            "profile": {},
            "achievement": {},
            "songs": [{"song_no": 1001, "level": 3, "high_score": 345678}],
        },
        publication_store=publication_store,
    )
    return userid


if __name__ == "__main__":
    if not os.environ.get("TAIKO_DA2_RUN_ID"):
        raise SystemExit("An isolated application run is required")
    dispatcher.refresh_userdata_from_wahlap = synthetic_acquisition
    main()
