from pathlib import Path
import hashlib,json,shutil,subprocess,sys,os
root=Path.cwd(); here=Path(__file__).resolve().parent
expected={
 'originrepair/verify.py':'1bb87d3543aa1ce9d2d55b580eec671bcea3e0e8bf690c0ac27cccf9ae1db4ce',
 'originrepair/mqtt_semantics.py':'49ee7677708ef484f396269fc3420e62d5fce715be54b504298781f27d24e2cf',
 'originrepair/synthesize.py':'aa486944d3d47d13edc895dc7d8c4b6391a33a751ecf7836322c2fb2e1022591'
}
def hashes():
 return {n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in expected}
before=hashes()
if before!=expected:
 raise SystemExit(f'Source hash mismatch. Stop. Actual: {before}')
out=root/'results'/'R3C6';out.mkdir(parents=True,exist_ok=True)
(out/'source_hashes.json').write_text(json.dumps(before,indent=2),encoding='utf-8')
print('PASS: verifier, semantic kernel and exact solver hashes match.',flush=True)
dst=root/'tests'/'test_r3c6_verification.py'
if dst.exists() and dst.read_bytes()!=(here/dst.name).read_bytes():
 raise SystemExit('Conflicting regression test file; stop')
shutil.copy2(here/dst.name,dst)
def run(args,log):
 with (out/log).open('w',encoding='utf-8') as f:
  p=subprocess.Popen([sys.executable,'-m','pytest','-v','--tb=short',*args],cwd=root,
      stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',
      env={**os.environ,'PYTHONUTF8':'1'},bufsize=1)
  for line in p.stdout:
   print(line,end='',flush=True);f.write(line);f.flush()
  if p.wait()!=0:raise SystemExit(f'FAIL: {log}')
run([str(dst)],'targeted_checks.log')
run([],'full_regression.log')
assert hashes()==before,'Production source changed during testing'
print('PASS: R3C6 checks completed successfully without modifying production code.',flush=True)
