"""Run the original R2.2 frozen verifier and retain only a digest of its 17 HTTP bodies."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import patch


def main():
    if not os.environ.get('QA_RUN_ID'):
        raise SystemExit('Use the memory QA wrapper')
    # The original script puts its own worktree first on sys.path.
    from fastapi.testclient import TestClient
    verifier = Path(sys.argv.pop(1)).resolve()/'scripts/recommendation_pilot/verify_viewer_bridge_frozen.py'
    get = TestClient.get
    bodies = []

    def capture(client, *args, **kwargs):
        response = get(client, *args, **kwargs)
        bodies.append(response.json())
        return response

    with patch.object(TestClient, 'get', capture):
        runpy.run_path(str(verifier),run_name='__main__')
    if len(bodies) != 17 or any(body['schemaVersion'] != 1 for body in bodies):
        raise ValueError('expected one original snapshot and sixteen original detail responses')
    canonical = json.dumps(bodies, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    receipt = hashlib.sha256(canonical).hexdigest()
    (Path(os.environ['QA_EVIDENCE_DIR'])/'r22-http.sha256').write_text(receipt+'\n')


if __name__ == '__main__':
    main()
