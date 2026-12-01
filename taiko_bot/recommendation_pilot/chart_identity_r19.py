"""Transitive family/duplicate graph, before any train/test split."""
def merge_family_ids(default_ids, duplicate_charts):
    parent={}
    def find(value):
        parent.setdefault(value,value)
        if parent[value]!=value:parent[value]=find(parent[value])
        return parent[value]
    def union(a,b):
        a,b=find(a),find(b)
        if a!=b:parent[max(a,b)]=min(a,b)
    for song,default in default_ids.items():union(int(song),int(default))
    for group in duplicate_charts:
        songs=[int(c.split(':')[1]) for c in group]
        for song in songs[1:]:union(songs[0],song)
    return {song:find(song) for song in parent}
