#!/usr/bin/env python3

import collections
import datetime
from decimal import Decimal

from beancount.core.inventory import Inventory

from fava_investor import query_table
from fava_investor.common.libinvestor import val


def test_columns_and_cells_by_type():
    Row = collections.namedtuple('Row', ['account', 'units', 'acquisition_date', 'value'])
    types = [('account', str), ('units', Decimal), ('acquisition_date', datetime.date), ('value', Inventory)]
    rows = [Row('Assets:Brokerage', Decimal('3'), datetime.date(2026, 2, 6), Inventory.from_string('1669.41 EUR'))]

    table = query_table(types, rows)

    assert [(c.name, c.dtype) for c in table.types] == [
        ('account', 'str'), ('units', 'Decimal'), ('acquisition_date', 'date'), ('value', 'Inventory')]
    assert table.rows == [('Assets:Brokerage', Decimal('3'), datetime.date(2026, 2, 6), {'EUR': Decimal('1669.41')})]


def test_dict_rows_with_type_names():
    types = [('account', str(str)), ('balance', str(Decimal))]
    rows = [{'account': 'Assets:Brokerage', 'balance': Decimal('100')}]

    table = query_table(types, rows)

    assert [c.dtype for c in table.types] == ['str', 'Decimal']
    assert table.rows == [('Assets:Brokerage', Decimal('100'))]


def test_footer_becomes_last_row_with_blank_cells_empty():
    Row = collections.namedtuple('Row', ['account', 'acquisition_date', 'value'])
    types = [('account', str), ('acquisition_date', datetime.date), ('value', Decimal)]
    rows = [Row('Assets:A', datetime.date(2026, 1, 2), Decimal('1')),
            Row('Assets:B', datetime.date(2026, 1, 3), Decimal('2'))]
    footer = [(str, ''), (datetime.date, ''), (Decimal, Decimal('3'))]

    table = query_table(types, rows, None, footer)

    assert table.rows[-1] == ('', None, Decimal('3'))
    assert len(table.rows) == 3


def test_unknown_type_is_rendered_as_text():
    types = [('note', list)]
    rows = [{'note': ['a', 'b']}]

    table = query_table(types, rows)

    assert table.types[0].dtype == 'object'
    assert table.rows == [("['a', 'b']",)]


def test_blank_footer_is_skipped():
    table = query_table([('name', str)], [{'name': 'VTI'}], None, [(str, '')])

    assert table.rows == [('VTI',)]


def test_empty_inventory_value_is_decimal():
    zero = val(Inventory())

    assert zero == 0 and isinstance(zero, Decimal)
