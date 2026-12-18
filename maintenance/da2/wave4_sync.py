"""Private service channel. Only the upstream fetch is supplied by the test harness."""

import json
import sys
from unittest.mock import patch
from wave4_probe import check


def serve():
    from wave4_business import score_data, ROOT
    from taiko_bot.runtime.player.center import account_sync, update_user
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata

    raw = sys.stdin.buffer.readline(16385)
    check(len(raw) <= 16384 and raw.endswith(b"\n"))
    request = json.loads(raw)
    check(request["userId"] == 44001 and request["binding"]["taiko_id"] == "94000044001")

    def provider(identity, *, publication_store):
        check(identity == "94000044001" and publication_store.identity == identity)
        data = score_data(True)
        data["_meta"]["source_account"] = identity
        data.update(profile={"userid": identity, "name": "Wave4"}, achievement={}, dojo={})
        save_userdata(identity, data, source="wahlap", publication_store=publication_store)
        return 0

    with patch.object(update_user, "getUserData", provider):
        result = account_sync.run_account_sync(request, userdata_root=ROOT)
    check(result["status"] == "success")
    print(json.dumps({"ok": True, "result": result}, separators=(",", ":")))
