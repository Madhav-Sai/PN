from pathlib import Path
import hashlib,csv,json,re
r=Path(__file__).resolve().parent
manifest=dict((name,digest) for digest,name in (line.split('  ',1) for line in (r/'MANIFEST.sha256').read_text().splitlines()))
assert set(manifest)=={p.relative_to(r).as_posix() for p in r.rglob('*') if p.is_file() and p.name!='MANIFEST.sha256'}
for name,digest in manifest.items(): assert hashlib.sha256((r/name).read_bytes()).hexdigest()==digest,name
rows=list(csv.DictReader((r/'planning/BACKLOG.csv').open())); seen=set()
for x in rows:
 assert x['ID'] not in seen and (not x['Depends on'] or x['Depends on'] in seen),x
 seen.add(x['ID'])
assert len(seen)==187
assert re.findall(r'^- \[ \] \*\*([A-Z0-9-]+) —', (r/'planning/TODO.md').read_text(),re.M)==[x['ID'] for x in rows]
for f in (r/'contracts').glob('*.json'): json.loads(f.read_text())
assert next(x for x in rows if x['ID']=='P-15')['Depends on']=='Q-12'
print('PASS: complete manifest, 187 unique ordered tasks, checklist parity, pilot gate, JSON syntax')
