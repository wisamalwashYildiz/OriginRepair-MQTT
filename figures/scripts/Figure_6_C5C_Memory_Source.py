"""Regenerate Figure 6 (C5C peak RSS) from the frozen scenario results.
Source: OriginRepair-MQTT-FREEZE_v100.zip,
FREEZE_v100/evidence/c5c/scenario_results.csv, identical to C5C v091.
Run: python Figure_6_C5C_Memory_Source.py
Optional: --data PATH --method-results PATH --out-dir PATH.
The archive's *_mb columns contain MiB, not decimal MB.
"""
import argparse
import csv
import hashlib
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

SCENARIO_SHA256='b995cc6346d15424c2292d60847844c859cc967722af07824120fb9aea665104'
METHOD_SHA256='a6cb8d671cb63ff8bdcda03d7ff9557d9946c31d15ba02d23e3868870dd23cb8'
PROFILES={
 's1_b16_p250_sparse_mixed_c0_uniform':('S1',16,250,6,14,82.3,110.3),
 's2_b16_p250_dense_hash_c25_weighted':('S2',16,250,29,32,234.7,305.2),
 's3_b16_p500_sparse_rewrite_c10_weighted':('S3',16,500,6,16,525.4,686.4),
 's4_b32_p500_sparse_hash_c50_weighted':('S4',32,500,13,16,852.1,1245.0),
}
def require(condition,message):
    if not condition: raise ValueError(message)
def verified_rows(path,expected):
    p=Path(path)
    actual=hashlib.sha256(p.read_bytes()).hexdigest()
    require(actual==expected,f'Unexpected SHA-256 for {p}: {actual}')
    with p.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))
def calculate(data,method_results=None):
    rows=verified_rows(data,SCENARIO_SHA256)
    require(len(rows)==len({r['scenario_hash'] for r in rows})==40,'Expected 40 unique scenarios')
    lookup=None
    if method_results:
        m=verified_rows(method_results,METHOD_SHA256)
        lookup={(r['scenario_hash'],r['method']):r for r in m}
        require(len(lookup)==len(m)==80,'Expected 80 method rows')
    groups=defaultdict(list)
    for r in rows:
        key=r['profile']; h=r['scenario_hash']
        require(key in PROFILES,f'Unexpected profile {key}')
        a=float(r['proposed_peak_rss_mb']); b=float(r['b4_peak_rss_mb'])
        require(math.isfinite(a) and math.isfinite(b) and min(a,b)>0,f'Invalid RSS for {h}')
        require(r['proposed_status']==r['b4_status']=='sat' and r['case_pass']==r['independent_verification']=='True',f'Invalid pair {h}')
        if lookup:
            orig,base=lookup[h,'Proposed'],lookup[h,'B4']
            require(float(orig['peak_rss_mb'])==a and float(base['peak_rss_mb'])==b,f'Worker RSS mismatch {h}')
            require(orig['rss_measurement']==base['rss_measurement']=='self-process RSS sampled inside the solver worker',f'Measurement type mismatch {h}')
            require(orig['status']==base['status']=='sat' and orig['independent_verification']==base['independent_verification']=='True',f'Unverified worker pair {h}')
        groups[key].append((int(r['seed']),a,b,int(r['brokers']),int(r['publishers']),int(r['source_to_sink_path_count'])))
    results=[]
    all_a=[]; all_b=[]
    for key,(name,nb,np,lo,hi,ref_a,ref_b) in PROFILES.items():
        g=sorted(groups[key])
        require(len(g)==10 and [r[0] for r in g]==list(range(42,52)),f'Seed mismatch {name}')
        require(all(r[3]==nb and r[4]==np for r in g) and min(r[5] for r in g)==lo and max(r[5] for r in g)==hi,f'Profile mismatch {name}')
        a=[r[1] for r in g]; b=[r[2] for r in g]
        deltas=[y-x for x,y in zip(a,b)]
        med_a,med_b=median(a),median(b)
        require(round(med_a,1)==ref_a and round(med_b,1)==ref_b,f'Median mismatch {name}')
        results.append((name,nb,np,lo,hi,med_a,med_b,deltas,[r[0] for r in g]))
        all_a+=a; all_b+=b
        print(f'{name}: OriginRepair {med_a:.6f} MiB; B4 {med_b:.6f} MiB; positive differences {sum(d>0 for d in deltas)}/10')
    deltas=[b-a for a,b in zip(all_a,all_b)]
    require(round(median(all_a),1)==317.4 and round(median(all_b),1)==451.2 and round(median(deltas),1)==93.1 and sum(d>0 for d in deltas)==39 and sum(d<0 for d in deltas)==1,'Overall summary mismatch')
    print(f'Overall medians: {median(all_a):.6f}, {median(all_b):.6f} MiB; paired median: {median(deltas):.6f} MiB; positive: {sum(d>0 for d in deltas)}/40')
    return results
def render(results,out_dir):
    plt.rcParams.update({'font.family':'DejaVu Sans','pdf.fonttype':42,'ps.fonttype':42})
    N='#20374A'; T='#007D76'; B='#B06D25'; LIGHT='#F1DDC5'; R='#B04342'; G='#526473'; GRID='#DCE4E7'
    fig,(a,b)=plt.subplots(1,2,figsize=(10.8,5.8),gridspec_kw={'width_ratios':[1.23,1]},sharey=True,facecolor='white')
    fig.subplots_adjust(left=.18,right=.975,bottom=.19,top=.79,wspace=.22)
    for ax in (a,b):
        ax.set_axisbelow(True)
        ax.grid(axis='x',color=GRID,lw=.8)
        ax.spines[['top','right','left']].set_visible(False)
        ax.spines['bottom'].set_color('#B6C5CA')
        ax.tick_params(axis='both',length=0,labelsize=10.5,labelcolor=N)
        ax.set_ylim(-.55,3.55)
    a.set_title('(a) Profile medians',loc='left',fontsize=14,color=N,fontweight='bold',pad=10)
    b.set_title('(b) Paired memory differences',loc='left',fontsize=14,color=N,fontweight='bold',pad=10)
    a.set_xlim(0,1510); a.set_xticks([0,400,800,1200])
    b.set_xlim(-120,728); b.set_xticks([-100,0,200,400,600])
    b.axvline(0,color=N,lw=1.2,linestyle='--',zorder=1)
    a.set_xlabel('Peak worker RSS (MiB)',color=N,fontsize=11.5,labelpad=10)
    b.set_xlabel('B4 − OriginRepair-MQTT (MiB)',color=N,fontsize=11.5,labelpad=10)
    labels=[]; offsets=[-.3375+.075*i for i in range(10)]
    for i,(name,nb,np,lo,hi,ma,mb,deltas,seeds) in enumerate(results):
        y=3-i; labels.append(f'{name}  |  {nb} brokers\n{np} publishers\n{lo}–{hi} paths')
        a.barh(y+.15,ma,height=.24,color=T,edgecolor=T,zorder=3)
        a.barh(y-.15,mb,height=.24,color=LIGHT,edgecolor=B,linewidth=1.2,zorder=3)
        a.text(ma+24,y+.15,f'{ma:,.1f}',va='center',ha='left',fontsize=11,color=T,fontweight='bold')
        a.text(mb+24,y-.15,f'{mb:,.1f}',va='center',ha='left',fontsize=11,color=B,fontweight='bold')
        for j,(d,seed) in enumerate(zip(deltas,seeds)):
            ypos=y+offsets[j]
            if d<0:
                b.scatter(d,ypos,s=55,marker='X',color=R,zorder=4,edgecolor='white',linewidth=.55)
                b.annotate(f'−{abs(d):.1f}',(d,ypos),xytext=(-8,10),textcoords='offset points',ha='right',va='bottom',fontsize=10,color=R,fontweight='bold')
            else:
                b.scatter(d,ypos,s=28,marker='o',color=T,zorder=3,edgecolor='white',linewidth=.55)
    a.set_yticks([3,2,1,0],labels)
    a.tick_params(axis='y',pad=9,labelsize=10.2)
    b.tick_params(axis='y',labelleft=False)
    handles=[Patch(facecolor=T,edgecolor=T,label='OriginRepair-MQTT'),
             Patch(facecolor=LIGHT,edgecolor=B,label='B4 (unpruned exact control)'),
             Line2D([],[],marker='o',color='none',markerfacecolor=T,markeredgecolor='white',markersize=7,label='OriginRepair lower RSS'),
             Line2D([],[],marker='X',color='none',markerfacecolor=R,markeredgecolor='white',markersize=8,label='OriginRepair higher RSS')]
    fig.legend(handles=handles,loc='upper center',bbox_to_anchor=(.54,.975),ncol=2,frameon=False,fontsize=10.8,labelcolor=N,columnspacing=2.2)
    fig.text(.975,.065,'Ten deterministic-seed scenarios per profile; positive differences favor OriginRepair-MQTT.',ha='right',fontsize=10,color=G)
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=True)
    stem=out/'Figure_6_C5C_Memory_Revised'
    fig.savefig(stem.with_suffix('.pdf'),facecolor='white')
    fig.savefig(stem.with_suffix('.png'),dpi=600,facecolor='white')
    plt.close(fig)
if __name__=='__main__':
    here=Path(__file__).resolve().parent
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,default=here/'C5C_scenario_results.csv')
    p.add_argument('--method-results',type=Path)
    p.add_argument('--out-dir',type=Path,default=here)
    args=p.parse_args()
    render(calculate(args.data,args.method_results),args.out_dir)
