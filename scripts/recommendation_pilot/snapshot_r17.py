"""Read-only Publication lineage and logical-chart score-observation differences.

No timestamp or source counter in this adapter is an observed play session.
The caller authorizes one store and keeps decoded payloads private/in memory.
"""
from copy import deepcopy
import fcntl
from hashlib import sha256
import json
import re


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _integer(value):
    if type(value) is int and value >= 0:
        return value
    if isinstance(value,str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def _chart(row):
    if not isinstance(row,dict):
        return None
    song=_integer(row.get('song_no',row.get('song_id')))
    course=_integer(row.get('level'))
    return f'song:{song}:course:{course}' if song and course in (1,2,3,4,5) else None


def _records(payload):
    rows=payload.get('songs',[]) if isinstance(payload,dict) else payload
    return rows if isinstance(rows,list) else []


def _index(payload):
    indexed,ambiguous,invalid,duplicates={},set(),0,0
    for row in _records(payload):
        chart=_chart(row)
        if chart is None:
            invalid+=1
        elif chart in indexed:
            duplicates+=1
            if indexed[chart]!=row:
                ambiguous.add(chart)
        else:
            indexed[chart]=row
    for chart in ambiguous:
        indexed.pop(chart,None)
    return indexed,dict(ambiguousCharts=sorted(ambiguous),invalidRows=invalid,duplicateRows=duplicates)


def _score_digest(payload):
    # Sort complete score records, including provided counters/judgements, so
    # an order-only or profile-only commit is not counted as a score update.
    return _digest(sorted(_records(payload),key=_digest))


def capture_lineage(store, previous_meta, *, max_commits=50):
    """Capture latest committed data back to the exact prior comparison anchor.

    Snapshots and links are chronological. Retention gaps or the bounded limit
    yield an explicitly incomplete chain, never invented intermediate updates.
    A found anchor must match its recorded sequence, bytes and observation times.
    """
    from taiko_store.reader import ScoreReadView
    if type(max_commits) is not int or not 1<=max_commits<=50:
        raise ValueError('max_commits must be between 1 and 50')
    publication=previous_meta.get('publication',{})
    anchor=publication.get('commitId')
    if (previous_meta.get('playerId')!=store.identity or not isinstance(anchor,str)
            or not re.fullmatch(r'[a-f0-9]{32}',anchor)):
        raise ValueError('Invalid authorized prior Publication anchor')
    snapshots,links,seen=[],[],set()
    anchored=False; reason=None
    with (store.base/'lock').open('rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        if (store.base/'pending.json').exists():
            raise ValueError('Publication pending; recovery is forbidden')
        store._mode,store._lease_token='shared',object()
        try:
            manifest=store.view()
            if manifest is None:
                raise ValueError('Existing committed Publication required')
            for _ in range(max_commits):
                commit=manifest['commitId']
                if commit in seen:
                    raise ValueError('Cyclic Publication lineage')
                seen.add(commit)
                view=ScoreReadView(store,manifest,store._lease_token)
                raw=view.current_raw(); current=view.decoded()
                info=(store.commits/(commit+'.json')).stat(follow_symlinks=False)
                meta=dict(playerId=store.identity,publication=view.publication,
                    scoreSha256=sha256(raw).hexdigest(),fileTimes=view.file_times('current'),
                    commitFileTimes=dict(mtime=info.st_mtime,ctime=info.st_ctime),
                    scoreContentSha256=_score_digest(current),
                    timeSemantics='fileTimes are source filesystem observations; commitFileTimes are commit-file metadata; neither is play time',
                    readMode='bounded-read-only-publication-lineage')
                snapshots.append(dict(current=current,meta=meta))
                links.append(dict(publication=deepcopy(meta['publication']),previousCommitId=manifest.get('previousCommitId'),
                    scoreSha256=meta['scoreSha256'],scoreContentSha256=meta['scoreContentSha256']))
                if commit==anchor:
                    if (view.publication!=publication or meta['scoreSha256']!=previous_meta.get('scoreSha256')
                            or meta['fileTimes']!=previous_meta.get('fileTimes')):
                        raise ValueError('Recorded prior Publication bytes, times or sequence changed')
                    anchored=True
                    break
                previous=manifest.get('previousCommitId')
                if previous is None:
                    reason='anchor_not_in_retained_lineage'
                    break
                try:
                    parent=store._read_json(store.commits/(previous+'.json'))
                except FileNotFoundError:
                    reason='ancestor_commit_not_retained'
                    break
                store._validate_manifest(parent)
                if parent['commitId']!=previous or parent['sequence']!=manifest['sequence']-1:
                    raise ValueError('Publication parent sequence or identity mismatch')
                manifest=parent
            if not anchored and reason is None:
                reason='bounded_commit_limit'
        finally:
            store._mode,store._lease_token=None,None
    snapshots.reverse();links.reverse()
    raw_changes=sum(a['meta']['scoreSha256']!=b['meta']['scoreSha256'] for a,b in zip(snapshots,snapshots[1:]))
    score_changes=sum(a['meta']['scoreContentSha256']!=b['meta']['scoreContentSha256'] for a,b in zip(snapshots,snapshots[1:]))
    transitions=max(0,len(snapshots)-1)
    return dict(snapshots=snapshots,chain=dict(status='anchored' if anchored else 'incomplete',reason=reason,
        anchorPublication=deepcopy(publication),latestPublication=deepcopy(snapshots[-1]['meta']['publication']),
        links=links,commitCount=len(snapshots),newCommitCount=transitions if anchored else None,
        observedTransitionCount=transitions,
        distinctScoreSnapshotCount=len({s['meta']['scoreContentSha256'] for s in snapshots}),
        scoreUpdateCount=score_changes,rawSnapshotChangeCount=raw_changes,
        sameContentCommitCount=transitions-raw_changes,scoreUnchangedCommitCount=transitions-score_changes,
        countScope='complete-anchor-to-current' if anchored else 'retained-observed-subchain-only',
        semantics='score updates are distinct source observations; commits and counters are not play sessions'))


CROWN_COUNTERS={'clear':'clear_cnt','full_combo':'full_combo_cnt','dondaful_combo':'dondaful_combo_cnt'}
SOURCE_COUNTERS=('play_cnt','clear_cnt','full_combo_cnt','dondaful_combo_cnt')


def diff_scores(previous,current,goals=()):
    """Compare logical chart PB/crown observations; do not infer missing as zero.

    Optional goals are original Bot rows (song_id/level/target_score/target_key).
    A first observed score above a goal is distinguished from a known crossing.
    """
    before,old_diag=_index(previous);after,new_diag=_index(current)
    ambiguous=set(old_diag['ambiguousCharts'])|set(new_diag['ambiguousCharts'])
    changes=[]
    for chart in sorted((set(before)|set(after))-ambiguous):
        old,new=before.get(chart),after.get(chart)
        if old==new:
            continue
        pb_old=_integer(old.get('high_score')) if old else None
        pb_new=_integer(new.get('high_score')) if new else None
        crowns={};counters={}
        for name,key in CROWN_COUNTERS.items():
            left=_integer(old.get(key)) if old else None
            right=_integer(new.get(key)) if new else None
            crowns[name]=dict(previous=None if left is None else left>0,current=None if right is None else right>0,
                newlyObservedComplete=right is not None and right>0 and left is None,
                transitionedToComplete=right is not None and right>0 and left==0)
        for key in SOURCE_COUNTERS:
            left=_integer(old.get(key)) if old else None
            right=_integer(new.get(key)) if new else None
            if left!=right:
                counters[key]=dict(previous=left,current=right,delta=right-left if left is not None and right is not None else None)
        changes.append(dict(canonicalChartId=chart,newlyObserved=old is None,recordRemoved=new is None,
            previousPB=pb_old,currentPB=pb_new,pbDelta=pb_new-pb_old if pb_old is not None and pb_new is not None else None,
            crownChanges=crowns,sourceCounterChanges=counters))
    completed=[];seen=set()
    for goal in goals:
        chart=_chart(goal)
        if chart is None or chart in ambiguous or chart not in after:
            continue
        target=_integer(goal.get('target_score'));kind=goal.get('target_key')
        key=(chart,kind,target)
        if key in seen:
            continue
        seen.add(key)
        old,new=before.get(chart,{}),after[chart]
        crown_key={'full_combo':'full_combo_cnt','fc':'full_combo_cnt','dondaful':'dondaful_combo_cnt',
                   'df':'dondaful_combo_cnt','clear':'clear_cnt'}.get(kind)
        left=_integer(old.get(crown_key or 'high_score'));right=_integer(new.get(crown_key or 'high_score'))
        threshold=1 if crown_key else target
        if threshold is not None and right is not None and right>=threshold:
            completed.append(dict(canonicalChartId=chart,targetKey=kind,targetScore=target,
                status='newly_met_observed' if left is not None and left<threshold else
                    'already_met' if left is not None else 'met_at_first_observation'))
    return dict(changes=changes,completedGoals=completed,
        summary=dict(changedCharts=len(changes),newCharts=sum(c['newlyObserved'] for c in changes),
            removedCharts=sum(c['recordRemoved'] for c in changes),
            pbImprovedCharts=sum(c['pbDelta'] is not None and c['pbDelta']>0 for c in changes),
            pbLowerObservedCharts=sum(c['pbDelta'] is not None and c['pbDelta']<0 for c in changes),
            completedGoalStatuses=dict((status,sum(c['status']==status for c in completed))
                for status in ('newly_met_observed','already_met','met_at_first_observation'))),
        identityDiagnostics=dict(previous=old_diag,current=new_diag),
        semantics='PB/crown snapshot changes and provided source-counter deltas; not reconstructed attempts or sessions')
