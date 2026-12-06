"""The provider SDK: the contract a source implements and the kit it builds on.

A provider imports from here, ``adapters`` (the HTTP and blob-store bases), ``registry`` and
``core``; the aggregator meets providers here, so neither imports the other.
"""
