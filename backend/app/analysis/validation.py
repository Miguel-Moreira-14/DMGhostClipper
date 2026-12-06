"""Independent evaluation; never imported by the detector pipeline."""
import hashlib
import json
from threading import Lock
from pathlib import Path
from scripts.evaluate_reference import evaluate

REFERENCE = Path(__file__).resolve().parents[3]/'validation/VOD_teste/reference.v2.json'
REVIEW_LOCK = Lock()


def review_path(engine, analysis_id):
    # Separate evaluation artefacts; never change historical detection results.
    return engine.store.root/'validation_reviews'/f'{analysis_id}.jsonl'


def load_reviews(engine, analysis_id):
    path=review_path(engine,analysis_id)
    latest={}
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            item=json.loads(line)
            latest[item['candidate_id']]=item
    return [r for r in latest.values() if r['verdict']!='pending']


def append_review(engine,analysis,review,tolerance):
    from .repository import now
    with REVIEW_LOCK:
        old=load_reviews(engine,analysis['id'])
        proposed=[r for r in old if r['candidate_id']!=review['candidate_id']]
        if review['verdict']!='pending': proposed.append(review)
        report=evaluate_analysis(engine,analysis,tolerance,proposed)
        if review['verdict']=='confirmed':
            row=next((r for r in report['events'] if r['id']==review.get('reference_id')),None)
            if not row or review['candidate_id'] not in row['compatible_evidence_candidate_ids']:
                raise ValueError('Sem evidência compatível, categoria ou tempo para esta referência.')
            if row['confirmed_candidate_id']!=review['candidate_id']:
                raise ValueError('A referência já está atribuída a outro candidato.')
        path=review_path(engine,analysis['id']); path.parent.mkdir(exist_ok=True)
        with path.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(dict(review,recorded_at=now(),tolerance_seconds=tolerance),ensure_ascii=False)+'\n')
    return report


def evaluate_analysis(engine, analysis, tolerance=5, reviews=None):
    job=engine.store.get(analysis['job_id'])
    # Hash verification also applies to historical runs without an input manifest.
    source=engine.store.uploads/job['stored_name']
    with source.open('rb') as stream: digest=hashlib.file_digest(stream,'sha256').hexdigest()
    reference_path=REFERENCE
    reference=json.loads(reference_path.read_text(encoding='utf-8'))
    if digest!=reference['video']['sha256']:
        for path in sorted(REFERENCE.parents[1].glob('*/reference.v2.json')):
            value=json.loads(path.read_text(encoding='utf-8'))
            if value['video']['sha256']==digest:
                reference,reference_path=value,path;break
        else: raise ValueError('Este vídeo não tem uma referência humana associada. Resultados disponíveis para revisão, sem métricas de precisão/recall.')
    import copy
    analysis=copy.deepcopy(analysis)
    for candidate in analysis['candidates']:
        if candidate['category'] in {'double_kill','triple_kill'}:
            candidate['subtype']=candidate['category'];candidate['category']='multi_kill'
    reviews=load_reviews(engine,analysis['id']) if reviews is None else reviews
    report=evaluate(reference,analysis['candidates'],analysis['summary'].get('vision_windows',[]),tolerance,reviews)
    for row in report['events']:
        compatible=[]
        for candidate in analysis['candidates']:
            if candidate['id'] not in row['category_candidate_ids']: continue
            evidence=candidate.get('evidence',[])
            combat=candidate.get('combat_event',{})
            if combat.get('confidence',{}).get('components',{}).get('attribution_conflict'): continue
            if row.get('subtype') and combat.get('category') in {'double_kill','triple_kill'} and combat['category']!=row['subtype']:continue
            for e in evidence:
                # Relevant evidence must itself be temporally near, not just a long clip.
                if abs(e.get('time',candidate['start'])-row['time_seconds'])>tolerance: continue
                if e.get('kind') not in {'ocr','vision_model','transcript'}: continue
                if not (e.get('hud_text') or e.get('detail')): continue
                if row.get('subtype')=='double_kill':
                    import re
                    text=e.get('hud_text','')+' '+e.get('detail','')
                    computed=(combat.get('origin')=='computed_group' and len(combat.get('child_ids',[]))==2)
                    if not computed and not re.search(r'double\s*kill|dupla|matei dois',text,re.I): continue
                if row.get('subtype')=='triple_kill':
                    import re
                    text=e.get('hud_text','')+' '+e.get('detail','')
                    computed=(combat.get('origin')=='computed_group' and len(combat.get('child_ids',[]))==3)
                    if not computed and not re.search(r'triple\s*kill|tripla|matei tr[eê]s',text,re.I):continue
                compatible.append(candidate['id']); break
        row['compatible_evidence_candidate_ids']=compatible
    compatible_pairs={(c,r['id']) for r in report['events'] for c in r['compatible_evidence_candidate_ids']}
    eligible=[r for r in reviews if r['verdict']!='confirmed' or (r['candidate_id'],r.get('reference_id')) in compatible_pairs]
    occupied=set(); nonoverlapping=[]
    for review in eligible:
        c=next((c for c in analysis['candidates'] if c['id']==review['candidate_id']),{})
        event=c.get('combat_event',{})
        footprint=set(event.get('child_ids') or [event.get('id',review['candidate_id'])])
        if review['verdict']=='confirmed':
            if occupied & footprint:continue
            occupied.update(footprint)
        nonoverlapping.append(review)
    eligible=nonoverlapping
    if eligible != reviews:
        corrected=evaluate(reference,analysis['candidates'],analysis['summary'].get('vision_windows',[]),tolerance,eligible)
        evidence_rows={r['id']:r['compatible_evidence_candidate_ids'] for r in report['events']}
        report=corrected
        for r in report['events']: r['compatible_evidence_candidate_ids']=evidence_rows[r['id']]
    confirmed=[r for r in report['events'] if r['confirmed_candidate_id']]
    report.update(reference_version=2,analysis_id=analysis['id'],video_sha256=digest,
        reference_sha256=hashlib.sha256(reference_path.read_bytes()).hexdigest(),
        evaluator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        references_with_compatible_evidence=sum(bool(r['compatible_evidence_candidate_ids']) for r in report['events']),
        individual_eliminations_reference=sum(r.get('individual_eliminations',0) for r in reference['events']),
        individual_eliminations_confirmed=sum(r['individual_eliminations'] for r in confirmed),
        elimination_moments_reference=sum(r.get('individual_eliminations',0)>0 for r in reference['events']),
        unmatched_candidate_ids=[c['id'] for c in analysis['candidates'] if not any(c['id'] in r['temporal_candidate_ids'] for r in report['events'])],
        warning='Validação separada da deteção. Evidência compatível não equivale a confirmação humana. Aprovação de clip não adjudica automaticamente a referência.')
    # Recall is only final when no unresolved compatible matches remain.
    unresolved=any(r['compatible_evidence_candidate_ids'] and not r['confirmed_candidate_id'] for r in report['events'])
    report['recall_final']=None if unresolved else report['confirmed_recall']
    report['review_candidates']=[{'id':c['id'],'category':c['category'],'start':c['start']} for c in analysis['candidates']]
    return report
