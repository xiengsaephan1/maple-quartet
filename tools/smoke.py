import json
from pathlib import Path
import subprocess
import sys

exe=Path("dist/MapleQuartet/MapleQuartet"+(".exe" if sys.platform=="win32" else ""))
version=subprocess.check_output([str(exe),"--version"],text=True,timeout=30).strip()
assert version=="0.1.0-alpha.1",version
report=json.loads(subprocess.check_output([str(exe),"--diagnostics"],text=True,timeout=30))
assert report["live_enabled"] is False
assert "identity" in report["missing_observations"]
print("Bundled version and diagnostic gates passed")
