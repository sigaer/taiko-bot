"""Retention the score writers ask of ``PublicationStore.collect``.

The center Python writer and the bridge started by the Viewer both collect one
Source before they publish to it. They must ask for the same number: either
one asking for less reclaims what the other meant to keep. This is a constant
shared by those two callers; the store itself never reads it.
"""

# A play stays provable for this many score updates plus one before the player
# next opens the recommendation sheet or Makina. Disk grows by one ``current``
# object and one receipt per generation beyond the default pair, so this is a
# capacity choice; the store clamps it to publication.MAX_GENERATIONS (32),
# the longest ancestor walk a reader accepts.
SCORE_EVIDENCE_GENERATIONS = 8
