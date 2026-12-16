"""Dependency probe, without printing personal paths or process arguments."""
import json
from quartet.vision import ocr_runtime

report={'native_capture_backend':True,'pillow_required':False}
try:
    executable,env=ocr_runtime()
    report['ocr']=True
except RuntimeError:
    report['ocr']=False
print(json.dumps(report))
