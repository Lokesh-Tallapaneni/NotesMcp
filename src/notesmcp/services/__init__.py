"""Domain services: the logic behind the routes, free of HTTP concerns.

Agent services take one of two stores first, by what they need: agent messaging and chats
(``agent_chat*``, ``agent_conversation*``, ``agents.broadcast``) take the ``cache``, since they
need only the database and are tested on a bare one; agent processes and keys
(``agent_sessions``, ``agents.connected_keys``) take ``agg`` for its credentials, live events and
clock. A function that wakes receivers takes ``wake`` next, and one that drives running agents
takes ``sup`` after that (``tests/services/test_service_layer.py``).
"""
