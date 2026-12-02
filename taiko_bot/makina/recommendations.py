"""Use the existing recommendation service automatically when no current slate exists."""
import subprocess
import logging


def actions(grant, batch):
    current = batch.makina_display(grant)
    if current or not (batch.path.parent / 'inputs/catalog.json').is_file():
        return current
    from taiko_bot.portfolio.publications import catch_up
    from taiko_bot.portfolio.service import query

    grant.verify()
    root = batch.path.parent
    try:
        catch_up(root, grant._view.store.root, grant._songs, grant.player_id, through=grant.sequence)
        observed = grant._view.manifest.get('fileMtimes', {}).get('current')
        if observed is None:
            observed = grant._view.file_times('current')['mtime']
        query(root, grant.player_id, dict(commitId=grant.publication_id, sequence=grant.sequence),
              grant.current, grant._songs, observed, verify=grant.verify)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # New recommendation material is optional for an already accepted
        # contract. Its native evidence must remain settleable during an
        # upstream calculation outage; no alternative goals are fabricated.
        grant.verify()
        logging.getLogger(__name__).warning('Makina recommendation generation unavailable (%s)', type(error).__name__)
        return ()
    grant.verify()
    return batch.makina_display(grant)
