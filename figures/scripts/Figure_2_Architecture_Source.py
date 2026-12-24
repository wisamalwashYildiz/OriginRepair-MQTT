"""Reproduce Figure 2 of OriginRepair-MQTT from the manuscript's architecture.
No empirical values or external artwork are used.
Run: python Figure_2_Architecture_Source.py [--out-dir PATH]
"""
from pathlib import Path
import argparse
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle

def render(out_dir):
    plt.rcParams.update({'font.family':'DejaVu Sans','mathtext.fontset':'dejavusans',
                         'pdf.fonttype':42,'ps.fonttype':42})
    fig=plt.figure(figsize=(12.4,8.55),facecolor='white')
    ax=fig.add_axes([0,0,1,1]); ax.set_xlim(0,1240); ax.set_ylim(855,0); ax.axis('off')
    N='#20374A'; T='#007D76'; R='#B04342'; G='#526473'; O='#996514'
    LT='#E5F3F0'; LR='#FBEDEC'; LG='#F2F6F8'; LY='#FCF4E5'; EDGE='#CAD6DA'
    def text(x,y,s,sz=13,c=N,b=False,ha='center',**kw):
        ax.text(x,y,s,fontsize=sz,color=c,fontweight='bold' if b else 'normal',
                ha=ha,va='center',**kw)
    def node(x,y,w,h,fc=LG,ec=EDGE):
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle='round,pad=0,rounding_size=8',
                                    facecolor=fc,edgecolor=ec,linewidth=1.2))
    def line(x1,y1,x2,y2,c=EDGE,lw=1,ls='solid'):
        ax.plot([x1,x2],[y1,y2],color=c,lw=lw,ls=ls,solid_capstyle='round')
    def arrow(x1,y1,x2,y2,c=G,dash=False,lw=1.7):
        ax.add_patch(FancyArrowPatch((x1,y1),(x2,y2),arrowstyle='-|>',mutation_scale=12,
                     linewidth=lw,color=c,linestyle=(0,(4,3)) if dash else 'solid',
                     shrinkA=0,shrinkB=0))
    def path(points,c=G,dash=False):
        ls=(0,(4,3)) if dash else 'solid'
        for (a,b),(d,e) in zip(points[:-2],points[1:-1]):
            line(a,b,d,e,c,1.7,ls)
        arrow(*points[-2],*points[-1],c,dash)
    def head(x,num,s):
        ax.add_patch(Circle((x+12,35),12.5,color=N))
        text(x+12,35,str(num),13,'white',True)
        text(x+32,35,s,17,N,True,'left')
    def block(x,y,w,h,title,rows,fc=LG,ec=EDGE,tc=N,ts=15,fs=12.7):
        node(x,y,w,h,fc,ec)
        text(x+w/2,y+24,title,ts,tc,True)
        for i,row in enumerate(rows):
            if isinstance(row,tuple): s,c,b=row
            else: s,c,b=row,G,False
            text(x+w/2,y+53+i*21,s,fs,c,b)
    # Four functional stages
    head(25,1,'Specify'); head(278,2,'Model & diagnose')
    head(585,3,'Synthesize'); head(914,4,'Verify & export')
    # 1. Input specification
    node(25,93,223,441)
    text(136.5,119,'MQTT deployment',13.8,N,True)
    for i,s in enumerate(['Brokers and bridges','ACLs and subscriptions','Topic transformations']):
        text(136.5,151+i*23,s,12.5,G)
    line(44,220,229,220)
    text(136.5,244, 'Security requirements',11.8,N,True)
    text(136.5,276,r'Preserve required $R$',13,T,True)
    text(136.5,302,r'Block forbidden $F$',13,R,True)
    line(44,327,229,327)
    text(136.5,352,'Repair policy',15,N,True)
    for i,s in enumerate(['Permitted sites','Nonnegative costs','Declared locality ranks']):
        text(136.5,382+i*23,s,12.5,G)
    text(136.5,489,'Exact-topic denies only',11.3,N,True)
    # 2. Core model
    node(278,93,270,185,'white',N)
    text(413,117,'Origin-aware model',15,N,True)
    text(413,152,r'$q=(o,b,v,t)$',23,N)
    text(413,183,r'Origin $o$ remains fixed',12.5,G)
    text(413,207,r'$b$, $v$, and $t$ may vary',11.5,G)
    text(413,244,'Complete baseline simple',11.8,N,True)
    text(413,262,'authorization-state paths',11.8,N,True)
    # Diagnostic branch
    block(278,326,270,154,'ORF & repairability slack',[
        'Aligned canonical witness pairs',
        'Local origin distinguishability',
        ('Local diagnostic only',O,True),
        ('Not a global feasibility test',O,False)
    ],LY,'none',O,12.7,10.5)
    # Structural analysis is separate, uses full candidate universe
    node(278,550,270,240,LY,'none')
    text(413,573,'Structural analysis',15,O,True)
    text(413,602,'Complete path incidence',12.5,G)
    text(413,623,'Full declared candidate universe',10.1,G,True)
    line(294,641,532,641,'#DCCFAA')
    text(413,661,'Protected-witness feasibility',12.3,N)
    text(413,682,'Incidence reduction checks',12.3,N)
    text(413,703,'Minimum conflict explanation',12.3,N)
    text(413,724,'Fixed/adaptive permission loss',11.5,N)
    text(413,745,'Minimum permission restoration',11.5,N)
    text(413,773,'Bound exceeded: no verdict',10.5,O,True)
    # 3. Candidate generation and pruning
    node(585,93,285,185,'white',N)
    text(727.5,117,'Generate & reduce',15,N,True)
    text(727.5,148,'Legal forbidden-path denies',12.2,G)
    text(727.5,174,'Candidate–path incidence',12.5,N,True)
    line(602,193,853,193)
    text(727.5,216,'Remove any deny that cuts all',12.1,G)
    text(727.5,235,'paths of a required flow',12.1,G)
    text(727.5,260,'Preserves feasibility & optimum',10.3,T,True)
    # Optimization main box
    node(585,326,285,208,'#EAF1F6',N)
    text(727.5,350,'Z3 exact optimization',15,N,True)
    text(727.5,380,'Cut every forbidden path',12.6,N)
    text(727.5,401,'Keep ≥1 path per required flow',11.8,N)
    line(602,421,853,421)
    text(727.5,444,'LEXICOGRAPHIC MINIMUM',11.5,G,True)
    text(727.5,467,'Weighted cost → edits → locality',10.5,N,True)
    line(602,486,853,486)
    text(727.5,509,'Inconclusive / error: no verdict',10.4,G,True)
    # UNSAT output
    node(585,600,285,190,LR,'none')
    text(727.5,624,'No feasible repair',15,R,True)
    text(727.5,650,'Within declared repair space',11.8,G)
    line(602,668,853,668,'#E3CBCB')
    text(727.5,691,'Constrained-UNSAT explanation',10.8,R,True)
    text(727.5,715,'Solver status, scenario binding,',12,G)
    text(727.5,735,'permitted sites and local context',12,G)
    text(727.5,762,'Checks recorded local condition;',10.7,G)
    text(727.5,778,'not a general UNSAT proof',11.1,G)
    # 4. Verified repair evidence, separate semantic and adapter checks
    node(914,93,301,185,LG,'none')
    text(1064.5,117,'Checked SAT certificate',15,N,True)
    text(1064.5,150,'Original/repaired scenario hashes',11.5,G)
    text(1064.5,173,'Edit legality and objective totals',12.3,G)
    text(1064.5,196,'Recomputed security specification',11.5,G)
    line(931,216,1198,216)
    text(1064.5,238,'Verifies the returned repair,',11.9,G)
    text(1064.5,256,'not optimization optimality',11.9,G)
    node(914,326,301,208,LT,T)
    text(1064.5,350,'Independent verifier',15,T,True)
    text(1064.5,380,'Materialize selected ACL denies',11.8,G)
    text(1064.5,401,'Recompute all delivery outcomes',11.8,G)
    text(1064.5,429,r'Accept iff $V_R=\varnothing$ and $V_F=\varnothing$',13,T,True)
    line(931,454,1198,454,'#B7D7D1')
    text(1064.5,478,'Any violation or evaluation error:',10.7,R,True)
    text(1064.5,502,'Do not accept the repair',12.2,R,True)
    node(914,600,301,190,LT,'none')
    text(1064.5,624,'Mosquitto translation gate',13.4,T,True)
    text(1064.5,650,'Supported configuration subset',11.8,G)
    text(1064.5,670,'Cross-operation safety checks',11.8,G)
    line(931,687,1198,687,'#B7D7D1')
    text(1064.5,709,'Pass: ACL patch + manifest',11.8,T,True)
    text(1064.5,732,'Fail: reject translation',12,R,True)
    text(1064.5,760,'Bundle integrity checks; supported',11.4,G)
    text(1064.5,777,'real-broker replay',11.4,G)
    # Primary flow and branch arrows
    arrow(248,181,278,181)
    arrow(548,181,585,181)
    arrow(413,278,413,326,O)
    path([(293,278),(293,300),(260,300),(260,662),(278,662)],O)
    arrow(727.5,278,727.5,326)
    arrow(870,407,914,407,T)
    text(892,388,'SAT',10.8,T,True)
    arrow(727.5,534,727.5,600,R)
    text(741,565,'UNSAT',11.8,R,True,'left')
    arrow(1064.5,326,1064.5,278,T)
    text(1078,302,'Accept',10.7,T,True,'left')
    arrow(1064.5,534,1064.5,600,T)
    text(1078,565,'Accept',10.7,T,True,'left')
    path([(548,450),(565,450),(565,705),(585,705)],O,True)
    # Independent diagnostic context; guard against conflating it with the solver.
    text(25,575,'OriginRepair-MQTT',13.5,N,True,'left')
    text(25,603,'Conceptual architecture',12,G,False,'left')
    arrow(27,636,64,636,G)
    text(74,636,'Processing flow',11.5,G,False,'left')
    arrow(27,664,64,664,O,True)
    text(74,664,'Diagnostic context',11.5,G,False,'left')
    text(25,706,'ORF: Origin-Repairability',10.8,G,False,'left')
    text(25,723,'Frontier',10.8,G,False,'left')
    text(25,750,'ACL: Access Control List',10.8,G,False,'left')
    text(25,777,'SAT / UNSAT: satisfiable /',10.8,G,False,'left')
    text(25,794,'unsatisfiable',10.8,G,False,'left')
    line(25,810,1215,810)
    text(25,829,'Semantic acceptance concerns declared fresh-flow requirements; errors and incomplete searches do not establish infeasibility.',11.5,G,False,'left')
    out_dir=Path(out_dir)
    out_dir.mkdir(parents=True,exist_ok=True)
    stem=out_dir/'Figure_2_Architecture_Revised'
    fig.savefig(stem.with_suffix('.pdf'),facecolor='white')
    fig.savefig(stem.with_suffix('.png'),dpi=600,facecolor='white')
    plt.close(fig)

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out-dir',type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    render(args.out_dir)
