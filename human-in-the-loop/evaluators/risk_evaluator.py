from enum import IntEnum

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError


class RiskLevel(IntEnum):
    SAFE = 1
    REVIEW = 2
    BLOCKED = 3


WRITE_STATEMENTS = (exp.Insert, exp.Update, exp.Delete)
ALLOWED_TABLES   = {"customers", "orders"}

class RiskEvaluator:
    def __init__(self, dialect: str = "sqlite") -> None:
        self.dialect = dialect

    def evaluate(self, query: str) -> RiskLevel:
        try:
            statements = [s for s in sqlglot.parse(query, read=self.dialect) if s is not None]
        except ParseError:
            return RiskLevel.BLOCKED

        if not statements:
            return RiskLevel.BLOCKED

        return max(self._evaluate_statement(statement) for statement in statements)

    def _evaluate_statement(self, statement: exp.Expression) -> RiskLevel:
        cte_names = {cte.alias_or_name for cte in statement.find_all(exp.CTE)}
        tables = {t.name for t in statement.find_all(exp.Table)} - cte_names
        if tables - ALLOWED_TABLES:
            return RiskLevel.BLOCKED
        if isinstance(statement, exp.Query):
            # A SELECT can still hide a write, e.g. in a CTE.
            if statement.find(*WRITE_STATEMENTS):
                return RiskLevel.REVIEW
            return RiskLevel.SAFE

        if isinstance(statement, (exp.Update, exp.Delete)):
            if statement.args.get("where") is None:
                return RiskLevel.BLOCKED
            return RiskLevel.REVIEW

        if isinstance(statement, exp.Insert):
            return RiskLevel.REVIEW

        # DROP, TRUNCATE, ALTER, CREATE, PRAGMA, ATTACH and everything else.
        return RiskLevel.BLOCKED
