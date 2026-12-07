"""Run the canary example against controlled curl responses."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


GUIDE = Path(__file__).resolve().parents[1] / "hldeploy/SKILL.md"


class DeployHealth(unittest.TestCase):
    def test_only_expected_responses_reach_browser_smoke(self):
        examples = re.findall(r"```sh\n(.*?)\n```", GUIDE.read_text(), re.S)
        example, = [code for code in examples if "HEALTH_DETAIL_URL" in code]
        healthy = '{"dependencies":{"database":"ready","cache":"ready"}}'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "browse.py").write_text('print("browser-sampled")\n')
            curl = root / "curl"
            curl.write_text('''#!/bin/sh
while [ "$1" != -- ]; do
  case "$1" in --output) shift; out=$1 ;; esac
  shift
done
if [ "$2" = live ]; then printf '%s' "$LIVE_CODE"; exit "$LIVE_EXIT"; fi
printf '%s' "$BODY" > "$out"
printf '%s' "$DETAIL_CODE"
''')
            curl.chmod(0o755)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                       HEALTH_URL="live", HEALTH_DETAIL_URL="detail", CANARY_URL="page", BROWSER_TOOLS_DIR=tmp,
                       RELEASE_SHA="a" * 40)
            for live, detail, body, transport, ready in [
                ("200", "200", healthy, 0, True),
                ("302", "200", healthy, 0, False),
                ("200", "302", healthy, 0, False),
                ("200", "200", healthy.replace('"cache":"ready"', '"cache":"down"'), 0, False),
                ("200", "200", '{"dependencies":{"database":"ready"}}', 0, False),
                ("200", "200", "invalid json", 0, False),
                ("200", "200", healthy, 28, False),
            ]:
                with self.subTest(live=live, detail=detail, body=body, transport=transport):
                    result = subprocess.run(["sh", "-c", example], cwd=tmp, capture_output=True, text=True,
                                            env=dict(env, LIVE_CODE=live, DETAIL_CODE=detail,
                                                     BODY=body, LIVE_EXIT=str(transport)))
                    self.assertEqual(result.returncode == 0, ready, result.stderr)
                    self.assertEqual("browser-sampled" in result.stdout, ready)
