"""Long work that runs in the background while the conversation goes on.

    engine        starts, runs, parks and ends tasks          store     keeps them on disk
    agents        the profiles in agents/*.md                 brain     one turn of a tool-using model
    tools, data   what an agent may do in its own folder      web       reading public web pages
    research      the researcher's way of working             orchestrator, plan   the team's
    desktop       connects all of it to the running app
"""
from core.tasks.engine import ACTIVE, TaskEngine  # noqa: F401
