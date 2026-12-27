"""Groups refer to distinct persisted kills, never invented children."""
from .combat_events import CombatEvent, Confidence, identifier


def group_kills(kills, boundaries=(), max_gap=5, max_duration=10, activity_times=()):
    ordered=sorted({e.id:e for e in kills if e.category=='kill' and e.confidence.level!='weak'}.values(),key=lambda e:e.notification_time)
    groups=[];chain=[]
    def emit():
        if len(chain)<2: return
        # Preserve a single lineage as the group grows; four+ is not labelled triple.
        if len(chain)>3: return
        cat='double_kill' if len(chain)==2 else 'triple_kill'
        groups.append(CombatEvent(id=identifier('group',chain[0].id),category=cat,
            notification_time=chain[-1].notification_time,
            uncertainty_interval=(chain[0].uncertainty_interval[0],chain[-1].uncertainty_interval[1]),
            child_ids=[e.id for e in chain],origin='computed_group',combat_id=chain[0].combat_id,
            observation_ids=list(dict.fromkeys(i for e in chain for i in e.observation_ids)),
            evidence=[x for e in chain for x in e.evidence],
            conflicts=list(dict.fromkeys(c for e in chain for c in e.conflicts)),
            confidence=Confidence(level='moderate',score=.55,reasons=['Eliminações distintas com continuidade de atividade.']),
            lineage=[{'category':'double_kill' if n==2 else 'triple_kill','child_ids':[e.id for e in chain[:n]]} for n in range(2,len(chain)+1)]))
    for event in ordered:
        if len(chain)==3:emit();chain=[]
        if chain:
            a,b=chain[-1].notification_time,event.notification_time
            interrupted=any(a<=end and start<=b for start,end in boundaries)
            activity=any(a<=t<=b for t in activity_times)
            distinct=all(event.victim != e.victim for e in chain if event.victim and e.victim)
            compatible=(b-a<=max_gap and b-chain[0].notification_time<=max_duration and
                        event.combat_id==chain[-1].combat_id and not interrupted and activity and distinct)
            if not compatible: emit();chain=[]
        chain.append(event)
    emit()
    return groups
