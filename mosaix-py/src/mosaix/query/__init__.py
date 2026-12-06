"""Query a Mosaix vault as a database (RFC 0002).

    from mosaix import Vault
    v = Vault("path/to/vault")
    v.query({"types": ["decision"], "entities": ["Northline Foods"], "where": {"status": "sourced"}})
    v.query("type:decision entity:'Northline Foods' status:sourced")
"""
from .filter import QueryError, canonical, matches, run
from .model import Entity, Record, Relation, VaultData
from .syntax import parse
from .index import Index
from .vault import Vault

__all__ = ["Vault", "Index", "VaultData", "Record", "Entity", "Relation", "QueryError",
           "canonical", "matches", "run", "parse"]
