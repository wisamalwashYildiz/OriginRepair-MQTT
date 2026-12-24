"""Reproduce Figure 4 using frozen C5A/C5B method records.
Python 3.10+; matplotlib (tested 3.10.8).
  python Figure_4_Repair_Quality_Source.py --archive OriginRepair-MQTT-FREEZE_v100.zip
  python Figure_4_Repair_Quality_Source.py --data Figure_4_Repair_Quality_Data.csv
No solver or benchmark reruns. Medians are over scenarios, not pooled flows.
"""
import argparse
import csv
import hashlib
import io
import statistics
import zipfile
from collections import Counter
from pathlib import Path

ARCHIVE_SHA = "9f4f28bd9448009f17baa966e4d7fc51c8dc85e1b3442e912a9210f41eefdc88"
STEM = "figure_repair_feasibility_collateral_cost"
TIERS = ("C5A", "C5B")
METHODS = ("B1", "Proposed")
FIELDS = ("tier", "population", "scenario_hash", "index", "profile", "seed", "method",
          "status", "independent_verification", "collateral_background_total",
          "collateral_denied", "collateral_denial_rate", "weighted_cost", "edit_count",
          "required_preservation", "security_success")
def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def derive(archive):
    if sha(archive.read_bytes()) != ARCHIVE_SHA:
        raise ValueError("Frozen archive hash mismatch")
    rows = []
    with zipfile.ZipFile(archive) as z:
        prefix = "FREEZE_v100/"
        manifest = {name: digest for digest, name in
                    (line.split(maxsplit=1) for line in z.read(prefix+"checksums_sha256.txt").decode().splitlines() if line.strip())}
        def read(path):
            data = z.read(prefix+path)
            if sha(data) != manifest[path]:
                raise ValueError("Member checksum mismatch: "+path)
            return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
        for t in TIERS:
            base = f"evidence/{t.lower()}/"
            scenarios = read(base+"scenario_results.csv")
            methods = read(base+"method_results.csv")
            scen = {r["scenario_hash"]:r for r in scenarios}
            if len(scen) != len(scenarios):
                raise ValueError("Duplicate scenario hashes")
            for r in methods:
                if r["method"] not in METHODS:
                    continue
                s = scen[r["scenario_hash"]]
                if any(r[k] != s[k] for k in ("index","profile","seed")):
                    raise ValueError("Method/scenario metadata discrepancy")
                collision = s["case_class"] == "collision" if t=="C5A" else int(s["collision_count"])>0
                if t=="C5A":
                    if r["case_class"] != s["case_class"]: raise ValueError("Case class mismatch")
                elif r["collision_count"] != s["collision_count"]:
                    raise ValueError("Collision count mismatch")
                row = {"tier":t,"population":"collision" if collision else "control"}
                row.update({f:r[f] for f in FIELDS[2:]})
                rows.append(row)
            if {r["scenario_hash"] for r in rows if r["tier"]==t} != set(scen):
                raise ValueError("Incomplete scenario coverage")
    return sorted(rows,key=lambda r:(r["tier"],int(r["index"]),r["method"]))

def aggregate(rows):
    by_key = {(r["tier"],r["scenario_hash"],r["method"]):r for r in rows}
    if len(by_key)!=len(rows): raise ValueError("Duplicate method/scenario records")
    result = {}
    for t, ncontrol in (("C5A",50),("C5B",30)):
        for pop, n in (("collision",50),("control",ncontrol)):
            pairs = [{r["scenario_hash"]:r for r in rows if r["tier"]==t and r["population"]==pop and r["method"]==m} for m in METHODS]
            if set(pairs[0])!=set(pairs[1]) or len(pairs[0])!=n:
                raise ValueError("Incomplete paired population")
            for m,pair in zip(METHODS,pairs):
                rs=list(pair.values())
                expected_status = "unsat" if pop=="collision" and m=="B1" else "sat"
                if any(r["status"]!=expected_status for r in rs):
                    raise ValueError("Unexpected solver status")
                sat=[r for r in rs if r["status"]=="sat"]
                if any(r["independent_verification"]!="True" or float(r["required_preservation"])!=1 or float(r["security_success"])!=1 for r in sat):
                    raise ValueError("Unverified SAT repair or unsatisfied specification")
                entry = {"n":n,"sat":len(sat),"rate":100*len(sat)/n}
                if pop=="control":
                    rates=[];costs=[]
                    for r in rs:
                        total, denied=int(r["collateral_background_total"]),int(r["collateral_denied"])
                        if total<=0 or not 0<=denied<=total: raise ValueError("Invalid collateral counts")
                        rate=denied/total
                        if abs(rate-float(r["collateral_denial_rate"]))>1e-10:
                            raise ValueError("Collateral rate/count discrepancy")
                        rates.append(100*rate)
                        costs.append(float(r["weighted_cost"]))
                    entry.update(collateral=statistics.median(rates),cost=statistics.median(costs))
                result[t,pop,m]=entry
            if pop=="control":
                for key in pairs[0]:
                    if pairs[0][key]["collateral_background_total"]!=pairs[1][key]["collateral_background_total"]:
                        raise ValueError("Unmatched background-flow denominators")
                # Additional audit of collateral and cost comparisons.
                favor=Counter("higher" if float(pairs[0][k]["weighted_cost"])>float(pairs[1][k]["weighted_cost"]) else
                              "equal" if float(pairs[0][k]["weighted_cost"])==float(pairs[1][k]["weighted_cost"]) else "lower" for k in pairs[0])
                print(t,"B1 cost comparison:",dict(favor))
                print(t,"B1 higher collateral in",sum(float(pairs[0][k]["collateral_denial_rate"])>float(pairs[1][k]["collateral_denial_rate"]) for k in pairs[0]),"of",n)
                if t=="C5B":
                    eq=[k for k in pairs[0] if float(pairs[0][k]["weighted_cost"])==float(pairs[1][k]["weighted_cost"])]
                    print("Equal-cost controls: n=",len(eq),"B1 denied=",sum(int(pairs[0][k]["collateral_denied"]) for k in eq),"Proposed denied=",sum(int(pairs[1][k]["collateral_denied"]) for k in eq),"background occurrences=",sum(int(pairs[0][k]["collateral_background_total"]) for k in eq),"equal edits=",all(pairs[0][k]["edit_count"]==pairs[1][k]["edit_count"] for k in eq))
    if sum(v["n"] for v in result.values())!=len(rows):
        raise ValueError("Unexpected records outside analyzed groups")
    for k,v in result.items(): print(k,v)
    return result

def plot(rows,out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    from matplotlib.ticker import PercentFormatter
    values=aggregate(rows)
    navy,teal,amber,pale,gray,grid="#20374A","#007D76","#B06D25","#EBD5B8","#526473","#E2E8EB"
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":10.5,
                         "text.color":navy,"axes.labelcolor":navy,
                         "xtick.color":navy,"ytick.color":gray,"pdf.fonttype":42,
                         "ps.fonttype":42,"svg.fonttype":"none"})
    fig, axes=plt.subplots(1,3,figsize=(11.1,4.55))
    fig.subplots_adjust(left=.071,right=.983,top=.71,bottom=.19,wspace=.36)
    fig.legend(handles=[Patch(facecolor=pale,edgecolor=amber,hatch="//",label="B1 downstream-only"),
                        Patch(facecolor=teal,label="OriginRepair-MQTT")],
               loc="upper center",bbox_to_anchor=(.5,.965),ncol=2,frameon=False,fontsize=11)
    for ax,title,pop,metric,label,limit,ticks in zip(
        axes,("(a) Collision-case\n     repair feasibility","(b) Median collateral\n     denial in controls","(c) Median weighted\n     repair cost in controls"),
        ("collision","control","control"),("rate","collateral","cost"),
        ("SAT success rate","Collateral-denial rate","Weighted repair cost"),(125,125,150),
        ([0,25,50,75,100],[0,25,50,75,100],[0,25,50,75,100,125,150])):
        ax.set_title(title,loc="left",fontweight="bold",fontsize=12.3,pad=13,linespacing=1.2)
        ax.set_axisbelow(True);ax.grid(axis="y",color=grid,linewidth=.8)
        for i,t in enumerate(TIERS):
            for j,m in enumerate(METHODS):
                d=values[t,pop,m];v=d[metric];x=i+(-.19 if j==0 else .19)
                color=amber if j==0 else teal
                if v:
                    ax.bar(x,v,width=.34,color=pale if j==0 else teal,edgecolor=color,linewidth=1,
                           hatch="//" if j==0 else None,zorder=3)
                else:
                    # No fabricated bar height: mark zero with a short line at y=0.
                    ax.hlines(0,x-.17,x+.17,color=color,linewidth=2.0,zorder=5,clip_on=False)
                txt=f"{d['sat']}/{d['n']}\n({v:.0f}%)" if metric=="rate" else f"{v:.0f}%" if metric=="collateral" else f"{v:g}"
                ax.text(x,v+3,txt,ha="center",va="bottom",color=color,fontweight="bold",fontsize=9.8,linespacing=1.1)
        ax.set_xticks([0,1],[f"{t}\n(n={values[t,pop,'B1']['n']})" for t in TIERS])
        ax.set_ylim(0,limit);ax.set_yticks(ticks);ax.set_xlim(-.53,1.53)
        if metric!="cost": ax.yaxis.set_major_formatter(PercentFormatter(100,decimals=0))
        ax.set_ylabel(label,fontsize=10.5)
        for side in ("left","right","top"):ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#AAB7BE");ax.tick_params(axis="both",length=0,pad=6)
    fig.text(.5,.047,"(a) Collision cases; (b, c) separable C5A and zero-collision C5B controls with verified SAT repairs under both methods.",
             ha="center",fontsize=9.1,color=gray)
    for ext in ("pdf","png","svg"):
        fig.savefig(out/f"{STEM}.{ext}",dpi=600,facecolor="white",metadata={"Creator":"OriginRepair-MQTT Figure 4 source"} if ext=="pdf" else None)
    plt.close(fig)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--archive",type=Path);g.add_argument("--data",type=Path)
    p.add_argument("--out",type=Path,default=Path(__file__).resolve().parent)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    if a.archive:
        rows=derive(a.archive)
    else:
        with a.data.open(newline="",encoding="utf-8") as f:rows=list(csv.DictReader(f))
    plot(rows,a.out)
    if a.archive:
        with (a.out/"Figure_4_Repair_Quality_Data.csv").open("w",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader();writer.writerows(rows)
if __name__=="__main__":main()
