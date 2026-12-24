"""Regenerate Figure 7 from the frozen C5C experimental scenario records.

Source archive: OriginRepair-MQTT-FREEZE_v100.zip,
member FREEZE_v100/evidence/c5c/scenario_results.csv.
Identical bytes are archived in c5c_scale_stress_v091.zip.
Run: python Figure_7_C5C_Candidate_Reduction_Source.py
Optionally use --data PATH --out-dir PATH --method-results PATH.
The optional method_results.csv check independently matches both methods.
"""
import argparse
import csv
import hashlib
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import PercentFormatter

SCENARIO_SHA256 = 'b995cc6346d15424c2292d60847844c859cc967722af07824120fb9aea665104'
METHOD_SHA256 = 'a6cb8d671cb63ff8bdcda03d7ff9557d9946c31d15ba02d23e3868870dd23cb8'
PROFILES = {
    's1_b16_p250_sparse_mixed_c0_uniform': ('S1',16,250,6,14,50.0),
    's2_b16_p250_dense_hash_c25_weighted': ('S2',16,250,29,32,45.0),
    's3_b16_p500_sparse_rewrite_c10_weighted': ('S3',16,500,6,16,48.2),
    's4_b32_p500_sparse_hash_c50_weighted': ('S4',32,500,13,16,42.9),
}

def require(condition,message):
    if not condition:
        raise ValueError(message)

def read_verified(path, expected_hash):
    path=Path(path)
    actual=hashlib.sha256(path.read_bytes()).hexdigest()
    require(actual==expected_hash, f'Unexpected SHA-256 for {path}: {actual}')
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def calculate(data, method_results=None):
    rows=read_verified(data,SCENARIO_SHA256)
    require(len(rows)==40,'Expected 40 scenario records')
    require(len({r['scenario_hash'] for r in rows})==40,'Duplicate scenario hash')
    method_index=None
    if method_results:
        methods=read_verified(method_results,METHOD_SHA256)
        method_index={(m['scenario_hash'],m['method']):m for m in methods}
        require(len(methods)==len(method_index)==80,'Expected 80 unique method records')
    groups=defaultdict(list)
    for r in rows:
        h=r['scenario_hash']
        require(r['profile'] in PROFILES,f'Unexpected profile: {r["profile"]}')
        b4=int(r['b4_candidates'])
        proposed=int(r['proposed_variables'])
        require(b4>0 and 0<=proposed<=b4,f'Invalid count for {h}')
        require(r['b4_status']==r['proposed_status']=='sat',f'Non-SAT pair for {h}')
        require(all(r[k]=='True' for k in ('case_pass','independent_verification','optimum_parity')),f'Unverified pair for {h}')
        require(r['b4_cost']==r['proposed_cost'] and r['b4_edits']==r['proposed_edits'],f'Objective mismatch for {h}')
        reduction=100.0*(1.0-proposed/b4)
        require(math.isclose(reduction,100.0*float(r['candidate_reduction_fraction']),abs_tol=1e-10),f'Reduction mismatch for {h}')
        if method_index is not None:
            a,b=method_index[h,'Proposed'],method_index[h,'B4']
            require(int(a['z3_variables'])==proposed and int(b['candidate_count'])==b4,f'Raw method count mismatch for {h}')
            require(a['status']==b['status']=='sat' and a['independent_verification']==b['independent_verification']=='True',f'Method verification mismatch for {h}')
            require(all(a[k]==b[k] for k in ('weighted_cost','edit_count','locality_score')),f'Method objective mismatch for {h}')
        groups[r['profile']].append((int(r['seed']),reduction,int(r['brokers']),int(r['publishers']),int(r['source_to_sink_path_count'])))
    summaries=[]
    for key,(label,brokers,pubs,pmin,pmax,reported) in PROFILES.items():
        g=sorted(groups[key])
        require(len(g)==10 and [r[0] for r in g]==list(range(42,52)),f'Unexpected seeds for {label}')
        require(all(r[2]==brokers and r[3]==pubs for r in g),f'Profile size mismatch for {label}')
        require(min(r[4] for r in g)==pmin and max(r[4] for r in g)==pmax,f'Path range mismatch for {label}')
        v=[r[1] for r in g]
        med=median(v)
        require(round(med,1)==reported,f'Manuscript median mismatch for {label}')
        summaries.append((label,brokers,pubs,pmin,pmax,v,med))
        print(f'{label}: n={len(v)}; minimum={min(v):.6f}%; median={med:.6f}%; maximum={max(v):.6f}%')
    all_values=[v for g in summaries for v in g[5]]
    require(round(median(all_values),1)==47.3,'Overall manuscript median mismatch')
    print(f'All 40: min={min(all_values):.6f}%; median={median(all_values):.6f}%; max={max(all_values):.6f}%')
    return summaries

def plot(summaries,out_dir):
    plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'ps.fonttype':42})
    navy='#20374A'; teal='#007D76'; gray='#526473'; grid='#DCE4E7'
    fig,ax=plt.subplots(figsize=(9.4,5.25),facecolor='white')
    fig.subplots_adjust(left=.12,right=.98,top=.85,bottom=.29)
    ax.set_axisbelow(True)
    ax.grid(axis='y',color=grid,linewidth=.8)
    ax.spines[['top','right']].set_visible(False)
    ax.spines[['left','bottom']].set_color('#B6C5CA')
    ax.tick_params(axis='both',length=0,labelcolor=navy,labelsize=11)
    ax.set_xlim(-.55,3.55)
    ax.set_ylim(39,54)
    ax.set_yticks([40,42,44,46,48,50,52,54])
    ax.yaxis.set_major_formatter(PercentFormatter(xmax=100,decimals=0))
    ax.set_ylabel('Candidate-space reduction vs. B4',fontsize=12,color=navy,labelpad=10)
    offsets=[-.225+.05*i for i in range(10)]
    labels=[]
    for i,(label,b,p,lo,hi,values,med) in enumerate(summaries):
        labels.append(f'{label}\n{b} brokers\n{p} publishers\n{lo}–{hi} paths')
        ax.hlines(med,i-.30,i+.30,linewidth=2.3,color=navy,zorder=2)
        ax.scatter([i+o for o in offsets],values,s=45,c=teal,edgecolors='white',linewidths=.65,zorder=3)
        ax.text(i,max(values)+.85,f'{med:.1f}%',ha='center',va='bottom',color=navy,fontsize=14,fontweight='bold')
    ax.set_xticks(range(4),labels)
    ax.tick_params(axis='x',pad=8,labelsize=10.5)
    ax.set_xlabel('C5C scale profile (10 scenarios per profile)',fontsize=12,color=navy,labelpad=9)
    handles=[Line2D([],[],marker='o',color='none',markerfacecolor=teal,markeredgecolor='white',markersize=8,label='Individual scenario'),
             Line2D([],[],color=navy,linewidth=2.3,label='Profile median')]
    ax.legend(handles=handles,loc='lower center',bbox_to_anchor=(.5,1.025),ncol=2,frameon=False,fontsize=11.5,columnspacing=2.5,labelcolor=navy)
    out_dir=Path(out_dir);out_dir.mkdir(parents=True,exist_ok=True)
    stem=out_dir/'Figure_7_C5C_Candidate_Reduction_Revised'
    fig.savefig(stem.with_suffix('.pdf'),facecolor='white')
    fig.savefig(stem.with_suffix('.png'),dpi=600,facecolor='white')
    plt.close(fig)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    here=Path(__file__).resolve().parent
    parser.add_argument('--data',type=Path,default=here/'C5C_scenario_results.csv')
    parser.add_argument('--method-results',type=Path,default=None)
    parser.add_argument('--out-dir',type=Path,default=here)
    args=parser.parse_args()
    plot(calculate(args.data,args.method_results),args.out_dir)
