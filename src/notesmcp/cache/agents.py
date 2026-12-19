"""Agent messaging, chats, groups and managed sessions: the cache's agent tables.

The agent tables are global to the server (an agent chat has no project, so no key fence applies)
and no other part of the cache reads them, so they are their own repository, ``cache.agents``,
over the same database and blocks as the rest of the cache.
"""

from __future__ import annotations

from notesmcp.cache._agent_chat_posts import AgentChatPostsMixin
from notesmcp.cache._agent_groups import AgentGroupsMixin
from notesmcp.cache._agent_rules import AgentRulesMixin
from notesmcp.cache._agent_sessions import AgentSessionsMixin
from notesmcp.cache._host import CacheRepository


class AgentStore(
    AgentGroupsMixin,
    AgentChatPostsMixin,
    AgentSessionsMixin,
    AgentRulesMixin,
    CacheRepository,
):
    """Every agent query; reached as ``cache.agents``."""


__all__ = ["AgentStore"]
