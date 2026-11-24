"""The only definitions of the five eligibility policies.

All adapters, including the TypeScript reader, only look up these outputs.
"""
POLICY_VERSION = 'wahlap-cn-1'
FEATURES = ('basicNoteSequence','bigNotes','bpm','delay','measure','offset','scroll',
    'roll','balloon','branch','localDensity','rhythmFeatures','patternFeatures')

def decision(eligible, *reasons):
    return {'eligible': bool(eligible), 'reasons': list(reasons)}

def evaluate(*, known, official_song, offered_difficulty, has_model, feature_coverage, identity_conflict=False):
    cn = official_song and offered_difficulty and not identity_conflict
    # Features are independent: raw or parser failures cannot remove a song.
    analysis = {name: decision(known and not identity_conflict and status == 'AVAILABLE', status if known else 'CHART_IDENTITY_UNVERIFIED')
        for name, status in feature_coverage.items()}
    return {'catalog_display':decision(known,'KNOWN_IDENTITY' if known else 'UNKNOWN_IDENTITY'),
        'historical_score':decision(True,'PRESERVE_OR_UNRESOLVED_ASSOCIATION'),
        'cn_current_playable':decision(cn,'OFFICIAL_OFFERED_DIFFICULTY' if cn else
            'IDENTITY_CONFLICT' if identity_conflict else 'OFFICIAL_DIFFICULTY_NOT_OFFERED' if official_song else 'NOT_IN_COMPLETE_OFFICIAL_LIST'),
        'recommendation_eligible':{profile:decision(cn and available, 'ELIGIBLE' if cn and available else
            'CN_POLICY_REJECTED' if not cn else 'MODEL_INPUT_UNAVAILABLE') for profile, available in has_model.items()},
        'chart_analysis_eligible':analysis}
