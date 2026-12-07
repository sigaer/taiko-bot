"""Course admission for public exploration, using normalized Publication facts only."""
from statistics import median

VERSION = 'foundation-course-r3.2'


def reference(charts, index, ambiguous):
    from .r3_special_inputs import bound
    # Identity/source conflicts were removed by r3_facts and catalog binding.
    # Deduplicate again here so repeated observations never weight the medians.
    observed = {c.chart_id: c for c in charts.values()
                if c.chart_id not in ambiguous and c.record
                and type(c.current_pb) is int and c.current_pb > 0
                and bound(index[c.chart_id])}
    if not observed:
        return None
    course = max(c.course for c in observed.values())
    samples = [c for c in observed.values() if c.course == course]
    return dict(course=course, stars=median(c.stars for c in samples),
                peak=median(index[c.chart_id]['timing']['whole']['peak4sHz'] for c in samples))


def admits(chart, whole, proven):
    if proven is None:
        return chart.course == 1 and chart.stars in (1, 2) and whole['peak4sHz'] <= 4
    # This public path has no independently certified higher-course reference.
    # Single-axis personal recommendations retain their own admission rules.
    return (chart.course == proven['course']
            and proven['stars'] - 1 <= chart.stars <= proven['stars']
            and whole['peak4sHz'] <= proven['peak'])
