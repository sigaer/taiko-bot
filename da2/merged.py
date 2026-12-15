"""Refresh a Bot u0 publication under the existing binding and score leases."""


def begin(repo):
    principal, members, profile = repo.merged_owner
    repo._check_access(True)
    repo.cursor.execute("SELECT score.admit_merged(%s,%s,%s,%s)",
                        (principal, repo.identity, list(members), profile))
    kind, = repo.cursor.fetchone()
    repo.activate(kind)
