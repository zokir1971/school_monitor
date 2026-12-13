"""Insert a support audit in the same transaction as committed business writes."""
import re
from sqlalchemy import event
from sqlalchemy.sql.elements import TextClause
from app.modules.users.models_school_support import school_support_audit


def observe_support(session, scope):
    transactions = set()
    writing = False
    def transaction(db):return db.get_nested_transaction() or db.get_transaction()
    def flushed(db, context):
        if db.new or db.deleted or any(db.is_modified(o, include_collections=True) for o in db.dirty):
            transactions.add(transaction(db))
    def executed(state):
        statement = state.statement
        is_write = state.is_insert or state.is_update or state.is_delete
        if isinstance(statement, TextClause):
            sql = re.sub(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*.*?\*/", " ", statement.text, flags=re.S).strip()
            is_write = bool(re.match(r"(?:INSERT|UPDATE|DELETE)\b", sql, re.I) or
                            re.match(r"WITH\b", sql, re.I) and re.search(r"\b(?:INSERT|UPDATE|DELETE)\b", sql, re.I))
        if writing or not is_write:return None
        result = state.invoke_statement()
        if getattr(result, "rowcount", -1) != 0:transactions.add(transaction(state.session))
        return result
    def before_commit(db):
        nonlocal writing
        actor = scope.get("_school_support_audit477")
        if not actor or db.in_nested_transaction():return
        db.flush()
        if transaction(db) not in transactions:return
        writing = True
        try:db.execute(school_support_audit.insert().values(**actor, action="change"))
        finally:writing = False
    def committed(db):
        tx = transaction(db)
        if db.in_nested_transaction():
            if tx in transactions:transactions.add(tx.parent)
            transactions.discard(tx)
        else:transactions.clear()
    def rollback(db):
        if db.in_nested_transaction():transactions.discard(transaction(db))
        else:transactions.clear()
    callbacks = [("after_flush", flushed), ("do_orm_execute", executed), ("before_commit", before_commit),
                 ("after_commit", committed), ("after_rollback", rollback)]
    for name, callback in callbacks:event.listen(session, name, callback, **({"retval": True} if name == "do_orm_execute" else {}))
    def cleanup():
        for name, callback in callbacks:event.remove(session, name, callback)
    return cleanup
