"""Fava Investor: Investing related reports and tools for Beancount/Fava"""

from fava.core.query import COLUMNS, ObjectColumn, QueryResultTable, StrColumn
from fava.ext import FavaExtensionBase

from .modules.tlh import libtlh
from .modules.assetalloc_class import libassetalloc
from .modules.assetalloc_account import libaaacc
from .modules.cashdrag import libcashdrag
from .modules.summarizer import libsummarizer
from .modules.minimizegains import libminimizegains
from .common.favainvestorapi import FavaInvestorAPI


COLUMNS_BY_TYPE_NAME = {str(t): c for t, c in COLUMNS.items()}


def query_table(types, rows, filter_empty=None, footer=None):
    """Convert a (types, rows[, filter_empty, footer]) table for Fava's query-table, footer as last row."""

    columns = [COLUMNS_BY_TYPE_NAME.get(str(t), ObjectColumn)(name) for name, t in types]

    def cell(column, value):
        if isinstance(value, str) and value == '' and not isinstance(column, StrColumn):
            return None
        return column.serialise(value)

    def values(row):
        return [row.get(name, '') if isinstance(row, dict) else getattr(row, name) for name, _ in types]

    table_rows = [tuple(cell(c, v) for c, v in zip(columns, values(row))) for row in rows]
    if footer and any(v != '' for _, v in footer):
        table_rows.append(tuple(cell(c, v) for c, (_, v) in zip(columns, footer)))
    return QueryResultTable(columns, table_rows)


class Investor(FavaExtensionBase):  # pragma: no cover
    report_title = "Investor"

    def query_table(self, *table):
        return query_table(*table)

    # AssetAllocClass
    # -----------------------------------------------------------------------------------------------------------
    def build_assetalloc_by_class(self):
        accapi = FavaInvestorAPI()
        return libassetalloc.assetalloc(accapi, self.config.get('asset_alloc_by_class', {}))

    # AssetAllocAccount
    # -----------------------------------------------------------------------------------------------------------
    def build_aa_by_account(self):
        accapi = FavaInvestorAPI()
        return libaaacc.portfolio_accounts(accapi, self.config.get('asset_alloc_by_account', []))

    # Cash Drag
    # -----------------------------------------------------------------------------------------------------------
    def build_cashdrag(self):
        accapi = FavaInvestorAPI()
        return libcashdrag.find_loose_cash(accapi, self.config.get('cashdrag', {}))

    # Summarizer (metadata info)
    # -----------------------------------------------------------------------------------------------------------
    def build_summarizer(self):
        accapi = FavaInvestorAPI()
        return libsummarizer.build_tables(accapi, self.config.get('summarizer', {}))

    # TaxLossHarvester
    # -----------------------------------------------------------------------------------------------------------
    def build_tlh_tables(self):
        accapi = FavaInvestorAPI()
        return libtlh.get_tables(accapi, self.config.get('tlh', {}))

    # Gains Minimizer
    # -----------------------------------------------------------------------------------------------------------
    def build_minimizegains(self):
        accapi = FavaInvestorAPI()
        return libminimizegains.find_minimized_gains(accapi, self.config.get('minimizegains', {}))

    def recently_sold_at_loss(self):
        accapi = FavaInvestorAPI()
        return libtlh.recently_sold_at_loss(accapi, self.config.get('tlh', {}))
