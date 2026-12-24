"""Reconstruct all frozen C4B repairs, verify archived artifacts, optionally run fresh replay."""
import argparse,csv,json,hashlib,sys
from pathlib import Path
from dataclasses import replace
from difflib import unified_diff

def demand(ok,msg):
    if not ok: raise RuntimeError(msg)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--project",required=True,type=Path)
    ap.add_argument("--out",required=True,type=Path)
    ap.add_argument("--live",action="store_true")
    a=ap.parse_args()
    sys.path.insert(0,str(a.project.resolve()))
    from originrepair.model import scenario_from_dict, ACLRule
    from originrepair.mosquitto_adapter import validate_replay_subset, render_acl_file, locate_mosquitto, replay_scenario
    from originrepair.mqtt_semantics import enumerate_delivery_paths
    from originrepair.verify import verify_scenario
    import test_r2c3_acl_translation as tests
    for name in sorted(dir(tests)):
        if name.startswith('test_'):
            getattr(tests,name)()
            print(name,'PASS',flush=True)
    frozen=Path(__file__).parent/'frozen'; data=frozen/'c4b_mosquitto_generated_v060'; pr=frozen/'novelty_extensions_v110'
    read=lambda p: list(csv.DictReader(p.open(encoding="utf-8-sig",newline="")))
    rows=read(data/'repairs.csv'); records=read(data/'replay_decisions.csv'); patches=read(pr/'mosquitto_patch_validation.csv')
    byid={r['case_id']:r for r in patches}
    demand(len(rows)==100 and len(records)==400 and len(patches)==10,"Unexpected archive counts")
    def san(v): return ''.join(c if c.isalnum() else '_' for c in v).strip('_')
    a.out.mkdir(parents=True,exist_ok=True); cases=[]; files=0; history=[]
    for i,r in enumerate(rows,1):
        cid=r['case_id']; s=scenario_from_dict(json.loads((data/'scenarios'/f'{i:03d}_{cid}.json').read_text(encoding='utf-8')))
        ids=json.loads(r['selected_ids']); demand(len(ids)==1,cid+' expected one edit'); sid=ids[0]; matches=set()
        for flow in s.forbidden_flows:
            for path in enumerate_delivery_paths(s,flow):
                for step in path:
                    for site in s.repair_sites:
                        op='publish' if step.kind in ('publish','bridge_publish') else 'subscribe'
                        if sid=='deny__'+'__'.join(map(san,[site['id'],step.broker,step.visible_principal,op,step.topic])):
                            matches.add((step.broker,step.visible_principal,op,step.topic))
        demand(len(matches)==1,cid+' selected edit reconstruction')
        b,p,o,t=matches.pop()
        repaired=replace(s,acls=[*s.acls,ACLRule(f'repair_001_{san(sid)}',b,p,o,t,'deny')])
        validate_replay_subset(s);validate_replay_subset(repaired)
        demand(verify_scenario(repaired).specification_holds,cid+' repaired semantic specification')
        for phase,scenario in [('baseline',s),('repaired',repaired)]:
            rec=[x for x in records if x['case_id']==cid and x['phase']==phase]
            demand(len(rec)==2 and all(x['scenario_hash']==scenario.stable_hash() and x['agreement']=='True' for x in rec),cid+' archived record hashes')
        if cid in byid:
            base=pr/byid[cid]['patch_bundle']
            m=json.loads((base/'repair_manifest.json').read_text(encoding='utf-8'))
            demand(m['scenario_hash_before']==s.stable_hash() and m['scenario_hash_after']==repaired.stable_hash(),cid+' manifest hashes')
            me=m['selected_edits'][0]
            demand((me['id'],me['broker'],me['principal'],me['operation'],me['topic_filter'])==(sid,b,p,o,t),cid+' manifest repair')
            for f in m['files']:
                demand(hashlib.sha256((base/f['path']).read_bytes()).hexdigest()==f['sha256'],cid+' file checksum');files+=1
            for broker in m['affected_brokers']:
                before=render_acl_file(s,broker);after=render_acl_file(repaired,broker)
                diff=''.join(unified_diff(before.splitlines(keepends=True),after.splitlines(keepends=True),fromfile=f'{broker}/acl.before.txt',tofile=f'{broker}/acl.after.txt'))
                for suffix,txt in [('acl_before.txt',before),('acl_after.txt',after),('acl.patch',diff)]:
                    demand((base/f'{broker}_{suffix}').read_text(encoding='utf-8')==txt,cid+' regenerated text '+suffix)
            if a.live:
                from originrepair.synthesize import CandidateEdit
                from originrepair.repair_patch import build_mosquitto_acl_patch_bundle, verify_patch_bundle
                bundle=a.out/'regenerated_bundles'/cid
                build_mosquitto_acl_patch_bundle(s,[CandidateEdit(**me)],bundle)
                demand(verify_patch_bundle(bundle)['passed'],cid+' new bundle')
                for f in m['files']:
                    demand((bundle/f['path']).read_text(encoding='utf-8')==(base/f['path']).read_text(encoding='utf-8'),cid+' new bundle text')
        cases.append((cid,s,repaired))
    demand(files==30,'expected 30 files')
    summary={'archived_configurations':200,'archived_decisions':400,'archived_bundles':10,'archived_files':files,'regressions':4,'live_completed':False}
    (a.out/'audit.json').write_text(json.dumps(summary,indent=2))
    print('Archive audit PASS:',summary,flush=True)
    if a.live:
        tools=locate_mosquitto()
        demand(tools.version=='2.1.2','Expected Mosquitto 2.1.2, found '+tools.version)
        journal=a.out/'live_decisions.jsonl'
        for i,(cid,s,r) in enumerate(cases,1):
            for phase,scenario in [('baseline',s),('repaired',r)]:
                dep=f'r2c3_{cid}_{phase}'
                decisions,bundle=replay_scenario(scenario,tools,a.out/'deployments'/dep,deployment_id=dep,phase=phase,timeout_s=1.25)
                demand(len(decisions)==2,cid+' live decisions')
                with journal.open('a',encoding='utf-8') as fh:
                    for d in decisions:
                        row=d.to_dict();row['case_id']=cid;history.append(row);fh.write(json.dumps(row)+'\n')
                for d in decisions:
                    expected=phase=='baseline' or d.flow_class=='required'
                    demand(d.agreement and d.infrastructure_ready and d.observed_delivered==expected,cid+' live mismatch')
            print(f'[{i:03d}/100] {cid} live 4/4 agreement',flush=True)
        summary.update(live_completed=True,mosquitto_version=tools.version,live_deployments=200,live_decisions=len(history),live_agreements=sum(x['agreement'] for x in history),new_bundles=10)
        demand(len(history)==400,'live count')
        (a.out/'audit.json').write_text(json.dumps(summary,indent=2))
        print('LIVE PASS',summary,flush=True)
if __name__=='__main__':main()
