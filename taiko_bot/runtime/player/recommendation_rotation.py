"""Two acknowledged images per rotation, without finishing after the settlement."""

class ContinueDelivery:
    """Use the existing authorized image transport, sending before the final finish."""
    def __init__(self, transport):
        self.transport = transport

    def __getattr__(self, name):
        return getattr(self.transport, name)

    async def send(self, *args, **kwargs):
        return await self.transport.send(*args, **kwargs)

    async def finish(self, *args, **kwargs):
        if args or kwargs:
            return await self.transport.send(*args, **kwargs)
