"""Regenerate figures into a separate directory; never overwrite reference images."""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent
SPECS = [
    ('Figure_1_Origin_Loss_Source.py', 'Figure_1_Origin_Loss_Revised', 'Figure_1_Origin_Loss_Redesigned', None, None),
    ('Figure_2_Architecture_Source.py', 'Figure_2_Architecture_Revised', 'Figure_2_Architecture_Redesigned', '--out-dir', None),
    ('Figure_3_ORF_Slack_Source.py', 'figure_orf_repairability_slack', 'figure_orf_repairability_slack', '--out', 'Figure_3_ORF_Slack_Pairs.csv'),
    ('Figure_4_Repair_Quality_Source.py', 'figure_repair_feasibility_collateral_cost', 'figure_repair_feasibility_collateral_cost', '--out', 'Figure_4_Repair_Quality_Data.csv'),
    ('Figure_5_C5C_Runtime_Source.py', 'Figure_5_C5C_Runtime_Revised', 'figure_c5c_runtime', '--out-dir', 'C5C_scenario_results.csv'),
    ('Figure_6_C5C_Memory_Source.py', 'Figure_6_C5C_Memory_Revised', 'figure_c5c_memory', '--out-dir', 'C5C_scenario_results.csv'),
    ('Figure_7_C5C_Candidate_Reduction_Source.py', 'Figure_7_C5C_Candidate_Reduction_Revised', 'figure_c5c_candidate_reduction', '--out-dir', 'C5C_scenario_results.csv'),
]
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True,help='New output directory (must not exist)')
    args=p.parse_args()
    out=args.out.resolve()
    if out.exists(): p.error('Output directory already exists: '+str(out))
    out.mkdir(parents=True)
    report=[]
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        env=dict(os.environ,MPLBACKEND='Agg')
        for script,original,target,flag,data in SPECS:
            if flag:
                entry=ROOT/'scripts'/script
                cmd=[sys.executable,str(entry),flag,str(work)]
            else:
                entry=work/script
                shutil.copy2(ROOT/'scripts'/script,entry)
                cmd=[sys.executable,str(entry)]
            if data:cmd+=['--data',str(ROOT/'data'/data)]
            subprocess.run(cmd,check=True,env=env,cwd=work)
            for ext in ['png','pdf']:
                shutil.copy2(work/(original+'.'+ext),out/(target+'.'+ext))
            generated=out/(target+'.png')
            ref=ROOT/'png'/(target+'.png')
            with Image.open(generated) as a,Image.open(ref) as b:
                same=a.size==b.size and ImageChops.difference(a.convert('RGBA'),b.convert('RGBA')).getbbox(alpha_only=False) is None
                dimensions=list(a.size)
            report.append({'figure':target,'dimensions':dimensions,'png_bytes_equal':sha(generated)==sha(ref),'pixels_equal':same,'reference_sha256':sha(ref),'generated_sha256':sha(generated)})
    (out/'verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))
    if not all(x['pixels_equal'] for x in report):
        print('Pixel discrepancy: check environment/font/renderer versions. Reference files unchanged.',file=sys.stderr)
        return 1
    return 0

if __name__=='__main__': raise SystemExit(main())
