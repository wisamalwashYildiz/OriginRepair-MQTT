"""Verify the immutable distributed file list; generated working files are outside scope."""
import hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
rows=[line.split('  ',1) for line in (root/'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines()]
bad=[]
for h,name in rows:
    p=root/name
    if not p.resolve().is_relative_to(root.resolve()) or not p.is_file():
        bad.append(name);continue
    with p.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=h:bad.append(name)
print(f'Verified {len(rows)-len(bad)}/{len(rows)} distributed files')
if bad:
    print('\n'.join(bad));raise SystemExit(1)
