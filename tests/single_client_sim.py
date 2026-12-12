"""Quido-like loopback endpoint that serves ONE TCP client at a time (as the real TCP-server mode does).

A second connection while a client is attached is closed immediately (refused). Subclass of the shared simulator;
the shared simulator itself is unchanged.
"""

from __future__ import annotations

from tests.tcp_simulator import QuidoSim


class SingleClientSim(QuidoSim):
    def __init__(self, state=None):
        super().__init__(state)
        self.refused = 0

    async def _client(self, reader, writer):
        if self.writers:
            self.refused += 1
            writer.close()
            return
        await super()._client(reader, writer)
