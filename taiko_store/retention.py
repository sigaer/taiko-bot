"""Retention the score writers ask of ``PublicationStore.collect``.

The center Python writer and the bridge started by the Viewer both collect one
Source before they publish to it. They must ask for the same number: either
one asking for less reclaims what the other meant to keep. This is a constant
shared by those two callers; the store itself never reads it.
"""

# The longest ancestor walk a reader accepts (publication.MAX_GENERATIONS), so
# retention is never what cuts a chain short. A larger value is clamped.
SCORE_EVIDENCE_GENERATIONS = 32
