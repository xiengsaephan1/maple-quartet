import json
from pathlib import Path
import subprocess
import sys

exe=Path("dist/MapleQuartet/MapleQuartet"+(".exe" if sys.platform=="win32" else ""))
version=subprocess.check_output([str(exe),"--version"],text=True,timeout=30).strip()
assert version=="0.1.0-alpha.2",version
report=json.loads(subprocess.check_output([str(exe),"--diagnostics"],text=True,timeout=30))
assert report["live_enabled"] is False
assert "identity" in report["missing_observations"]
assert report['catalog']['maps']>0
assert report['catalog']['life_records']>0
assert report['catalog']['source_hashes']==4
assert report['catalog']['live_transit_verified'] is False
print("Bundled version and diagnostic gates passed")
