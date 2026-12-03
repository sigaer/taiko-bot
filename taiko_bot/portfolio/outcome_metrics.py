"""Denominators and observability for exposed actions in a scoped event ledger."""


def _ratio(numerator, denominator):
    return {'numerator': numerator, 'denominator': denominator,
            'value': numerator / denominator if denominator else None}


def metrics(events):
    """Report batch-action rates; count shared-chart source increments only once."""
    delivered, closed, improved = set(), {}, set()
    chart_windows = {}
    observed, increments, improvements = set(), {}, set()
    for event in events:
        key = (event['playerId'], event['batchId'], event['actionId'], event['module'])
        chart_update = (event['playerId'], event['sourceId'], event['chartId'])
        payload = event['payload']
        kind = event['eventType']
        if kind == 'RecommendationDelivered':
            delivered.add(key)
        elif kind == 'ScoreImproved':
            improved.add(key)
            improvements.add(chart_update)
        elif kind in ('GoalAchieved', 'GoalSuperseded'):
            # A catalog-only supersession may carry no score observation.
            closed[key] = (kind, payload)
            chart_windows[key] = chart_update
            if payload.get('observedScoreUpdate'):
                observed.add(chart_update)
            delta = payload.get('sourceIntervalAttempts')
            if delta is not None:
                increments[chart_update] = delta

    attempted, unattempted, exact = set(), set(), {}
    achieved = set()
    for key in delivered & closed.keys():
        kind, payload = closed[key]
        if kind == 'GoalAchieved':
            achieved.add(key)
        if payload.get('attempted') is True:
            attempted.add(key)
        elif payload.get('attempted') is False:
            unattempted.add(key)
        if payload.get('postDeliveryAttempts') is not None:
            exact[key] = payload['postDeliveryAttempts']
    unknown = len(delivered - attempted - unattempted)

    def module_rate(name, success):
        relevant = {key for key in attempted if key[-1] == name}
        return _ratio(len(success & relevant), len(relevant))

    exposure = _ratio(len(attempted), len(delivered))
    exposure['confirmedLowerBound'] = exposure['value']
    if unknown:
        exposure['value'] = None
    attempts = _ratio(sum(exact.values()), len(exact))
    attempts['coveredActions'] = len(exact)
    attempts['unknownActions'] = len(delivered) - len(exact)
    # Several goals can be exposed for a chart at different times. Post-delivery
    # windows for a single source interval are nested. The earliest exposure
    # covers their union, so one play on a shared card stays one actual play.
    exact_charts = {}
    for key, count in exact.items():
        window = chart_windows[key]
        exact_charts[window] = max(exact_charts.get(window, 0), count)
    return dict(deliveredActions=len(delivered), attemptedActions=len(attempted),
                unattemptedActions=len(unattempted), attemptUnknownActions=unknown,
                openActions=len(delivered - closed.keys()), completedActions=len(achieved),
                completedWithUnknownAttempt=len(achieved - attempted - unattempted),
                observedScoreUpdates=len(observed), pbImprovements=len(improvements),
                sourceIntervalAttempts=sum(increments.values()) if increments else None,
                sourceIntervalsWithCount=len(increments),
                sourceIntervalsWithoutCount=len(set(chart_windows.values()) - increments.keys()),
                exactAttemptCount=sum(exact_charts.values()) if delivered and delivered == exact.keys() else None,
                exactAttemptCountAvailability=('available' if delivered and delivered == exact.keys()
                                               else 'partial' if exact else 'unavailable'),
                exposureToAttemptRate=exposure, attemptsPerAction=attempts,
                goalCompletionRate=_ratio(len(achieved & attempted), len(attempted)),
                perAttemptSuccessRate=dict(value=None, numerator=None, denominator=None,
                                           reason='per_play_scores_unavailable'),
                pbImprovementRate=module_rate('pb', improved),
                crownUpgradeRate=module_rate('crown', achieved),
                flagCompletionRate=module_rate('flag', achieved))
