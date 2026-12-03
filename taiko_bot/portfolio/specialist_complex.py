"""Rank complex breakthroughs and rehearsals independently on the full catalog."""

BREAKTHROUGH = '突破'
CONSOLIDATION = '巩固'


def preferred_mode(profile):
    # Reuse the native profile's one-percentage-point relative deficit band.
    if profile['coverage'] >= 20 and profile['relativeDeficit'] <= -.01:
        return CONSOLIDATION
    return BREAKTHROUGH


def rank_complex(candidates, rows, ratings, index, observed, profile):
    """Keep breakthrough fit order; require achieved, chart-specific evidence for rehearsal."""
    breakthrough = []
    consolidation = []
    for cid in candidates:
        row = rows[cid]['complex']
        model = ratings.get(cid)
        counts = observed.get(cid)
        target = model['demand']['complex'] if model else None
        actual = model['actual'].get('complex') if model and counts else None
        reached = actual is not None and actual >= target
        stimulus = index[cid]['stimulus']['dimensions']['complex']
        sections = stimulus['metrics']['longestSections']
        durations = [s['endSeconds'] - s['startSeconds'] for s in sections]
        repeated_seconds = durations[1] if len(durations) > 1 else 0.
        row.update(trainingMode=CONSOLIDATION if reached else BREAKTHROUGH,
                   actual=actual, demand=target, judgements=counts,
                   mixedCoverage=stimulus['coverage'], mixedSections=sections,
                   secondLongestSeconds=repeated_seconds)
        if actual is not None:
            row['evidence'] += (f" 本谱 {counts['ok']} 可、{counts['ng']} 不可，"
                                f"复合实绩 {actual:.2f}，练习参照 {target:.2f}。")
        if reached:
            # Favour repeatable, controlled work. The second-longest observed
            # phrase measures how much sustained practice occurs at least twice.
            other_load = max(v for d, v in model['ratios'].items() if d != 'complex')
            row['maxOtherLoad'] = other_load
            if len(sections) >= 2:
                phrases = '、'.join(f"第{s['startMeasure']}–{s['endMeasure']}小节" for s in sections[:2])
                row['evidence'] += f" {phrases}两段均可连续练习至少 {repeated_seconds:.1f} 秒。"

            key = (row['stage'] == '挑战', other_load > 1, -repeated_seconds,
                   -stimulus['coverage'], counts['ng'] / index[cid]['notes'], cid)
            consolidation.append((key, cid))
        else:
            breakthrough.append(cid)

    tracks = {BREAKTHROUGH: breakthrough, CONSOLIDATION: [cid for _, cid in sorted(consolidation)]}
    for track in tracks.values():
        for position, cid in enumerate(track, 1):
            rows[cid]['complex']['modeRank'] = position
    first = preferred_mode(profile)
    other = BREAKTHROUGH if first == CONSOLIDATION else CONSOLIDATION
    priority = tracks[first] + tracks[other]
    for position, cid in enumerate(priority, 1):
        rows[cid]['complex']['rank'] = position
    return priority
