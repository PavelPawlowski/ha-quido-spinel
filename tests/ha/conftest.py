import pytest

from tests.ha.harness import make_hass
from tests.tcp_simulator import QuidoSim, SimState


@pytest.fixture
async def hass(tmp_path):
    h = await make_hass(str(tmp_path))
    yield h
    await h.async_stop(force=True)


def make_state(n_in=8, n_out=8, therm=0, **kw):
    return SimState(
        inputs=[False] * n_in,
        outputs=[False] * n_out,
        counters=[0] * n_in,
        counter_modes=[3] * n_in,
        thermometers=therm,
        string=f"Quido ETH {n_in}/{n_out}; v0254.02.07; f66 97; t{therm}",
        **kw,
    )


@pytest.fixture
async def sim():
    s = await QuidoSim(make_state()).start()
    yield s
    await s.stop()
