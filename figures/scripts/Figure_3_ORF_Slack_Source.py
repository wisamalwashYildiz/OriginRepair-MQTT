"""Reproduce Fig. 3 from the frozen v1.0.0 evidence, or its derived CSV.

Python 3.10+; matplotlib (tested with 3.10.8).
  python Figure_3_ORF_Slack_Source.py --archive OriginRepair-MQTT-FREEZE_v100.zip
  python Figure_3_ORF_Slack_Source.py --data Figure_3_ORF_Slack_Pairs.csv
No solver, timing measurement, or synthetic observations are used.
"""
import argparse
import csv
import hashlib
import json
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

ARCHIVE_SHA = "9f4f28bd9448009f17baa966e4d7fc51c8dc85e1b3442e912a9210f41eefdc88"
TIERS = ("C2", "C3", "C5B")
FIELDS = ("tier", "scenario", "scenario_hash", "required_origin", "required_topic", "required_subscriber",
          "forbidden_origin", "forbidden_topic", "forbidden_subscriber",
          "first_aligned_distinguishable", "first_collapse_index", "orf_status", "slack")
STEM = "figure_orf_repairability_slack"

def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def derive(archive):
    if sha(archive.read_bytes()) != ARCHIVE_SHA:
        raise ValueError("Archive SHA-256 mismatch")
    prefix = "FREEZE_v100/"
    rows = []
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory() as tmp:
        manifest = dict((name, digest) for digest, name in
                        (line.split(maxsplit=1) for line in z.read(prefix+"checksums_sha256.txt").decode().splitlines() if line.strip()))
        def read(name):
            blob = z.read(prefix+name)
            if sha(blob) != manifest[name]:
                raise ValueError("Member SHA-256 mismatch: "+name)
            return blob
        pkg = Path(tmp)/"originrepair"
        pkg.mkdir()
        for filename in ("__init__.py", "model.py", "mqtt_semantics.py", "verify.py", "distinguish.py"):
            (pkg/filename).write_bytes(read("source_snapshot/originrepair/"+filename))
        sys.path.insert(0, tmp)
        from originrepair.model import scenario_from_dict
        from originrepair.distinguish import analyze_pair
        archived_c2 = {r["case_id"]:r for r in map(json.loads, read("evidence/c2/witnesses.jsonl").decode().splitlines())}
        for tier in TIERS:
            pathprefix = "evidence/"+tier.lower()+"/scenarios/"
            names = sorted(n[len(prefix):] for n in z.namelist()
                           if n.startswith(prefix+pathprefix) and n.endswith(".json"))
            for name in names:
                scenario = scenario_from_dict(json.loads(read(name)))
                case = Path(name).stem
                for r in scenario.required_flows:
                    for f in scenario.forbidden_flows:
                        # C2/C3 contain explicitly designed collision and separable controls.
                        # C5B includes only same-topic, same-subscriber collision pairs.
                        if tier == "C5B" and (r.subscriber != f.subscriber or r.logical_topic_class != f.logical_topic_class):
                            continue
                        w = analyze_pair(scenario,r,f)
                        if tier == "C2":
                            old = archived_c2[case]
                            # JSON round trip normalizes tuples to lists.
                            for key,value in json.loads(json.dumps(w.to_dict())).items():
                                if old[key] != value:
                                    raise ValueError(f"Frozen C2 witness mismatch: {case}, {key}")
                            if old["scenario_hash"] != scenario.stable_hash():
                                raise ValueError("Scenario hash mismatch: "+case)
                        if not w.comparisons:
                            raise ValueError("No aligned observations: "+case)
                        first = w.comparisons[0].distinguishable
                        collapse = next((b.index for a,b in zip(w.comparisons,w.comparisons[1:])
                                         if a.distinguishable and not b.distinguishable), None)
                        status = ("initially_indistinguishable" if not first else
                                  "frontier_detected" if collapse is not None else "no_observed_collapse")
                        slack = sum(a.classification=="separable" for a in w.site_assessments)
                        rows.append(dict(zip(FIELDS,(tier,case,scenario.stable_hash(),r.origin,r.logical_topic_class,r.subscriber,
                                                      f.origin,f.logical_topic_class,f.subscriber,int(first),
                                                      "" if collapse is None else collapse,status,slack))))
    return rows

def aggregate(rows):
    if len({tuple(str(r[k]) for k in FIELDS[:9]) for r in rows}) != len(rows):
        raise ValueError("Duplicate pairs")
    statuses = Counter((r["tier"],r["orf_status"]) for r in rows)
    slack = Counter(int(r["slack"]) for r in rows)
    print("ORF:", dict(statuses), "Slack:", dict(slack), "Total:",len(rows))
    return statuses, slack

def plot(rows, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    statuses, slack = aggregate(rows)
    navy, teal, amber, gray, grid = "#20374A","#007D76","#B06D25","#526473","#E2E8EB"
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":10.5,
                         "text.color":navy,"axes.labelcolor":navy,
                         "xtick.color":gray,"ytick.color":navy,
                         "pdf.fonttype":42,"ps.fonttype":42,"svg.fonttype":"none"})
    fig, (a,b) = plt.subplots(1,2,figsize=(10.8,4.35),gridspec_kw={"width_ratios":[1.08,1]})
    fig.subplots_adjust(left=.115,right=.966,top=.79,bottom=.24,wspace=.37)
    total=len(rows)
    detected=sum(statuses[t,"frontier_detected"] for t in TIERS)
    a.set_title("(a) ORF detection by tier",loc="left",fontweight="bold",pad=25,fontsize=13)
    a.text(0,1.018,f"{detected}/{total} pairs ({detected/total:.1%}) with ORF",transform=a.transAxes,fontsize=10,color=gray)
    ys=range(3)
    for y,t in zip(ys,TIERS):
        d=statuses[t,"frontier_detected"]; n=statuses[t,"no_observed_collapse"]; ini=statuses[t,"initially_indistinguishable"]
        size=d+n+ini
        if ini: raise ValueError("Figure layout expects no initially indistinguishable cases")
        a.barh(y,d/size,height=.48,color=teal)
        if n:
            a.barh(y,n/size,left=d/size,height=.48,color="#EBD5B8",edgecolor=amber,linewidth=.8,hatch="//")
        a.text(d/size/2,y,f"{d} ({d/size:.1%})",ha="center",va="center",color="white",fontweight="bold",fontsize=10)
        # Put both small and zero control counts in aligned annotation line.
        a.text(1.008,y,f"{n}",ha="left",va="center",color=amber,fontweight="bold",fontsize=10)
    a.set_yticks(list(ys),[f"{t}\n(n={sum(statuses[t,s] for s in ('frontier_detected','no_observed_collapse','initially_indistinguishable'))})" for t in TIERS])
    a.invert_yaxis();a.set_xlim(0,1.07)
    a.set_xticks([0,.25,.5,.75,1]);a.xaxis.set_major_formatter(PercentFormatter(1,decimals=0))
    a.set_xlabel("Share of analyzed pairs")
    from matplotlib.patches import Patch
    a.legend(handles=[Patch(facecolor=teal,label="Frontier detected"),Patch(facecolor="#EBD5B8",edgecolor=amber,hatch="//",label="No observed collapse")],
             loc="upper left",bbox_to_anchor=(-.02,-.25),ncol=2,frameon=False,fontsize=8.8,borderaxespad=0)
    a.text(1.008,1.018,"No collapse\n(count)",transform=a.get_xaxis_transform(),ha="center",fontsize=8.3,color=amber)
    b.set_title("(b) Repairability-slack distribution",loc="left",fontweight="bold",pad=25,fontsize=13)
    b.text(0,1.018,f"Same {total} aligned canonical witness pairs",transform=b.transAxes,fontsize=10,color=gray)
    for y,k in enumerate(sorted(slack)):
        v=slack[k]
        b.barh(y,v,height=.48,color=teal if k==1 else "#718B9B")
        b.text(v+10,y,f"{v} ({v/total:.1%})",va="center",ha="left",fontweight="bold",fontsize=10)
    b.set_yticks(range(len(slack)),[f"Slack {k}" for k in sorted(slack)])
    b.invert_yaxis();b.set_xlim(0,900);b.set_xticks([0,200,400,600,800]);b.set_xlabel("Number of pairs")
    for ax in [a,b]:
        ax.set_axisbelow(True);ax.grid(axis="x",color=grid,linewidth=.8)
        for side in ("top","right","left"):ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#AAB7BE")
        ax.tick_params(axis="both",length=0,pad=7)
        ax.margins(y=.19)

    for ext in ("pdf","png","svg"):
        fig.savefig(out/f"{STEM}.{ext}",dpi=600,facecolor="white",metadata={"Creator":"OriginRepair-MQTT Figure 3 source"} if ext=="pdf" else None)
    plt.close(fig)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--archive",type=Path);g.add_argument("--data",type=Path)
    p.add_argument("--out",type=Path,default=Path(__file__).resolve().parent)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    if a.archive:
        rows=derive(a.archive)
        with (a.out/"Figure_3_ORF_Slack_Pairs.csv").open("w",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader();writer.writerows(rows)
    else:
        with a.data.open(newline="",encoding="utf-8") as f:rows=list(csv.DictReader(f))
    plot(rows,a.out)
if __name__=="__main__":main()
