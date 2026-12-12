"""刷新 04_测试与验收/evidence_manifest.json（含新增/更新文件）。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = [ROOT.parent / "04_测试与验收", ROOT.parent / "03_样例与演示"]
manifest = []
for folder in FOLDERS:
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix in {".json", ".jsonl", ".csv", ".md"}:
            manifest.append({
                "path": str(p.relative_to(ROOT.parent)).replace("\\", "/"),
                "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16],
            })
out = ROOT.parent / "04_测试与验收" / "evidence_manifest.json"
manifest = [m for m in manifest if m["path"] != "04_测试与验收/evidence_manifest.json"]
out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"{out} · {len(manifest)} files")
