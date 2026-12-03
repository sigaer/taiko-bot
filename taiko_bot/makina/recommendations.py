"""Makina consumes only the owner's existing, current display assignments."""


def actions(grant, batch):
    return batch.makina_display(grant)
