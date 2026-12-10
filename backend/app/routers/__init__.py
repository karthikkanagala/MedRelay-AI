from backend.app.routers import (
    administration,
    auth,
    copilot,
    forecasting,
    health,
    inventory,
    network,
    procurement,
    redistribution,
    simulation,
)

ALL_ROUTERS = [
    health.router,
    auth.router,
    inventory.router,
    forecasting.router,
    redistribution.router,
    procurement.router,
    simulation.router,
    network.router,
    copilot.router,
    administration.router,
]

__all__ = ["ALL_ROUTERS"]
