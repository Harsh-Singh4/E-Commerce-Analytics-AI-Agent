"""Validate the PostgreSQL SELECT subset supported by the analytics runner."""

from pglast import ast, parse_sql
from pglast.parser import ParseError
from pglast.stream import RawStream
from pglast.visitors import Skip, Visitor


APPROVED_VIEWS = frozenset({"paid_orders", "paid_order_lines"})
MAX_SQL_LENGTH = 16_000

_EXPRESSION_NODES = {
    ast.A_Const, ast.A_Star, ast.Alias, ast.Boolean, ast.BooleanTest, ast.BoolExpr,
    ast.CaseExpr, ast.CaseWhen, ast.CoalesceExpr, ast.ColumnRef, ast.Float,
    ast.Integer, ast.JoinExpr, ast.NullTest, ast.RangeSubselect, ast.ResTarget,
    ast.String, ast.TypeCast,
}
_BUILTIN_FUNCTIONS = {
    "abs", "avg", "count", "date_part", "date_trunc", "extract", "lower",
    "max", "min", "round", "sum", "timezone", "to_char", "upper",
}
_BUILTIN_TYPES = {
    "bool", "date", "float4", "float8", "int2", "int4", "int8", "interval",
    "numeric", "text", "timestamp", "timestamptz", "varchar",
}
_OPERATORS = {
    "=", "<>", "<", ">", "<=", ">=", "+", "-", "*", "/", "%", "~~", "!~~",
    "~~*", "!~~*", "BETWEEN", "NOT BETWEEN", "BETWEEN SYMMETRIC",
    "NOT BETWEEN SYMMETRIC",
}


class QueryRejected(ValueError):
    """The submitted SQL is outside the supported query policy."""


def _builtin_name(parts, allowed):
    names = tuple(part.sval for part in parts or ())
    return (len(names) == 1 and names[0] in allowed) or (
        len(names) == 2 and names[0] == "pg_catalog" and names[1] in allowed
    )


class _SelectPolicy(Visitor):
    def __init__(self, statement, cte_sources):
        self.root_with = statement.withClause
        self.cte_sources = cte_sources
        self.reads_view = False

    def visit(self, ancestors, node):
        if type(node) not in _EXPRESSION_NODES:
            raise QueryRejected("The query uses an unsupported SQL construct.")

    def visit_SelectStmt(self, ancestors, node):
        if node.intoClause or node.lockingClause or node.valuesLists:
            raise QueryRejected("SELECT INTO, row locking, and VALUES are unsupported.")

    def visit_WithClause(self, ancestors, node):
        if node is not self.root_with:
            raise QueryRejected("Use WITH only at the top level.")
        return Skip

    def visit_RangeVar(self, ancestors, node):
        if not node.catalogname and node.schemaname == "analytics" and node.relname in APPROVED_VIEWS:
            self.reads_view = True
        elif not node.catalogname and node.schemaname is None and node.relname in self.cte_sources:
            self.reads_view |= self.cte_sources[node.relname]
        else:
            raise QueryRejected("Use analytics.paid_orders or analytics.paid_order_lines as your data source.")

    def visit_FuncCall(self, ancestors, node):
        if node.over or node.agg_within_group or not _builtin_name(node.funcname, _BUILTIN_FUNCTIONS):
            raise QueryRejected("The query uses an unsupported function or window expression.")

    def visit_TypeName(self, ancestors, node):
        if node.arrayBounds or node.setof or node.pct_type or not _builtin_name(node.names, _BUILTIN_TYPES):
            raise QueryRejected("The query uses an unsupported type.")

    def visit_A_Expr(self, ancestors, node):
        if not _builtin_name(node.name, _OPERATORS):
            raise QueryRejected("The query uses an unsupported operator.")

    def visit_SortBy(self, ancestors, node):
        if node.useOp:
            raise QueryRejected("Use ASC or DESC to sort results.")


def validate_query(sql: str) -> str:
    """Return normalized SQL after checking a single SELECT and its data sources."""
    if not isinstance(sql, str) or not sql.strip() or len(sql) > MAX_SQL_LENGTH or "\0" in sql:
        raise QueryRejected(f"Provide a SQL query of at most {MAX_SQL_LENGTH:,} characters.")
    try:
        statements = parse_sql(sql)
    except ParseError:
        raise QueryRejected("PostgreSQL could not parse the query.") from None
    if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
        raise QueryRejected("Submit exactly one SELECT statement.")

    statement = statements[0].stmt
    cte_sources = {}
    if statement.withClause:
        if statement.withClause.recursive:
            raise QueryRejected("Recursive WITH queries are unsupported.")
        for cte in statement.withClause.ctes:
            query = cte.ctequery
            if not isinstance(query, ast.SelectStmt) or query.withClause or cte.ctename in cte_sources:
                raise QueryRejected("Each WITH entry must be a separate SELECT with a unique name.")
            policy = _SelectPolicy(query, cte_sources)
            policy(query)
            cte_sources[cte.ctename] = policy.reads_view

    policy = _SelectPolicy(statement, cte_sources)
    policy(statement)
    if not policy.reads_view:
        raise QueryRejected("The SELECT must read from an approved analytics view.")
    return RawStream()(statement)
