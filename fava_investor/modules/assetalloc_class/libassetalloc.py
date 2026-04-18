#!/usr/bin/env python3
# Description: Beancount script for asset allocation reporting

from fava_investor.common.libinvestor import Node
import collections
import re

# from fava.core.conversion import convert_position
from beancount.core import convert
from beancount.core import inventory
from beancount.core import position
from beancount.core import realization
from beancount.core.amount import Amount
from beancount.core.number import Decimal

import os
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..', '..', 'common'))


class AssetClassNode(Node):
    def serialise(self, currency):
        """Serialise the node. Make it compatible enough with fava ledger's tree in order to pass this
        structure to fava charts """

        children = [child.serialise(currency) for child in self.children]
        return {
            "account": self.name,
            "balance_children": {currency: self.balance_children},
            "balance": {currency: self.balance},
            "children": children,
            "has_txns": False,
        }

    def pretty_print(self, indent=0):
        fmt = "{}{} {:4.2f} {:4.2f} {:4.2f} {:4.2f} {:4.2f}"
        print(fmt.format('-' * indent, self.name,
                         self.balance, self.balance_children,
                         self.percentage, self.percentage_children, self.percentage_parent))
        for c in self.children:
            c.pretty_print(indent + 1)


def compute_child_balances(node, total):
    node.balance_children = node.balance + sum(compute_child_balances(c, total) for c in node.children)
    node.percentage = (node.balance / total) * 100
    node.percentage_children = (node.balance_children / total) * 100
    return node.balance_children


def compute_parent_balances(node):
    if node.parent:
        node.percentage_parent = (node.balance_children / node.parent.balance_children) * 100
    else:
        node.percentage_parent = 100
    for c in node.children:
        compute_parent_balances(c)


def treeify(asset_buckets, accapi):
    def ancestors(s):
        c = s.count('_')
        for i in range(c, -1, -1):
            yield s.rsplit('_', i)[0]

    root = AssetClassNode('Total')
    root.balance = 0
    # The entire asset class tree has to be in a single currency (so they're all comparable). We store this
    # one currency in the root node.
    root.currency = accapi.get_operating_currencies()[0]
    for bucket, balance in asset_buckets.items():
        node = root
        for p in ancestors(bucket):
            new_node = node.find_child(p)
            if not new_node:
                new_node = AssetClassNode(p)
                new_node.balance = 0
                node.add_child(new_node)
            node = new_node
        node.balance = balance

    total = sum(balance for bucket, balance in asset_buckets.items())
    compute_child_balances(root, total)
    compute_parent_balances(root)
    return root


def bucketize(vbalance, accapi):
    f_price_map = accapi.build_price_map()
    b_price_map = accapi.build_beancount_price_map()
    commodities = accapi.get_commodity_directives()
    operating_currencies = accapi.get_operating_currencies()
    base_currency = operating_currencies[0]
    meta_prefix = 'asset_allocation_'
    meta_prefix_len = len(meta_prefix)
    end_date = accapi.end_date()

    # Main part: put each commodity's value into asset buckets
    asset_buckets = collections.defaultdict(int)

    # Aggregate positions to net units per commodity before conversion.
    # Allocation only cares about the market value of the real holding,
    # not the lot-level cost breakdown. Iterating lots directly causes
    # two distinct bugs: a full offset (+N @ a paired with -N @ b) skips
    # only the negative leg and keeps the positive leg at full market
    # value; a partial offset (+N @ a paired with -M @ b where M < N)
    # keeps +N at market value instead of +(N-M). Netting first fixes
    # both cases and preserves the existing short-position warning for
    # commodities whose net is genuinely negative.
    net_units_per_commodity = collections.defaultdict(Decimal)
    cost_per_commodity = {}
    for pos in vbalance.get_positions():
        commodity = pos.units.currency
        net_units_per_commodity[commodity] += pos.units.number
        # Keep a representative cost for downstream conversion. Any lot
        # works: convert_position uses it only for cost-basis fallback;
        # market-price conversion goes through pos.units.
        if commodity not in cost_per_commodity:
            cost_per_commodity[commodity] = pos.cost

    for commodity, net_units in net_units_per_commodity.items():
        if net_units == 0:
            # Offsetting lots; real holding is zero. Skip silently.
            continue
        net_pos = position.Position(
            Amount(net_units, commodity),
            cost_per_commodity[commodity],
        )
        if net_units < 0:
            print("Warning: skipping negative balance:", net_pos)
            continue

        # what we want is the conversion to be done on the end date, or on a date
        # closest to it, either earlier or later. convert_position does this via bisect
        amount = accapi.convert_position(net_pos, base_currency, f_price_map, date=end_date)
        if amount.currency == commodity and amount.currency != base_currency:
            # Ideally, we would automatically figure out the currency to hop via, based on the cost
            # currency of the position. However, with vbalance, cost currency info is not
            # available. Hence, we hop via any available operating currency specified by the user.
            # This is for supporting multi-currency portfolios
            amount = convert.convert_amount(net_pos.units, base_currency, b_price_map,
                                            via=operating_currencies, date=end_date)
            if amount.currency != base_currency:
                sys.stderr.write("Error: unable to convert {} to base currency {}"
                                 " (Missing price directive?)\n".format(net_pos, base_currency))
                sys.exit(1)

        metas = {} if commodities.get(commodity) is None else commodities[commodity].meta
        unallocated = Decimal('100')
        for meta_key, meta_value in metas.items():
            if meta_key.startswith(meta_prefix):
                bucket = meta_key[meta_prefix_len:]
                asset_buckets[bucket] += amount.number * (meta_value / 100)
                unallocated -= meta_value
        if unallocated:
            print("Warning: {} asset_allocation_* metadata does not add up to 100%. "
                  "Padding with 'unknown'.".format(commodity))
            asset_buckets['unknown'] += amount.number * (unallocated / 100)
    return asset_buckets


def compute_percent(asset_buckets, asset, total_assets):
    return (asset_buckets[asset] / total_assets) * 100


def compute_percent_subtotal(asset_buckets, asset, total_assets):
    return (compute_balance_subtotal(asset_buckets, asset) / total_assets) * 100


def compute_balance_subtotal(asset_buckets, asset):
    children = [k for k in asset_buckets.keys() if k.startswith(asset) and k != asset]
    subtotal = asset_buckets[asset]
    for c in children:
        subtotal += compute_balance_subtotal(asset_buckets, c)
    return subtotal


def build_interesting_realacc(accapi, accounts):
    def is_included_account(realacc):
        for pattern in accounts:
            if re.match(pattern, realacc.account):
                if realacc.balance == inventory.Inventory():
                    return False  # Remove empty accounts to "clean up" the tree
                return True
        return False

    realroot = accapi.realize()

    # first, filter out accounts that are not specified:
    realacc = realization.filter(realroot, is_included_account)

    if not realacc:
        sys.stderr.write("No included accounts found. (Your --accounts <regex> failed to match any account)\n")
        sys.exit(1)

    # However, realacc includes all ancestor accounts of specified accounts, and their balances. For example,
    # if we specified 'Accounts:Investments:Brokerage', balances due to transactions on 'Accounts:Investments'
    # will also be included. We need to filter these out:
    for acc in realization.iter_children(realacc):
        if not is_included_account(acc):
            acc.balance = inventory.Inventory()
    return realacc


def tax_adjust(realacc, accapi):
    def scale_inventory(balance, tax_adj):
        """Scale inventory by tax adjustment"""
        scaled_balance = inventory.Inventory()
        for pos in balance.get_positions():
            # One important assumption is that tax adjustment only ever encounters costs after realization, as
            # having a cost spec for the total cost would change the cost per unit.
            assert pos.cost is None or isinstance(pos.cost, position.Cost)

            scaled_pos = pos * Decimal(tax_adj / 100)
            scaled_balance.add_position(scaled_pos)
        return scaled_balance

    account_open_close = accapi.get_account_open_close()
    for acc in realization.iter_children(realacc):
        if acc.account in account_open_close:
            tax_adj = account_open_close[acc.account][0].meta.get('asset_allocation_tax_adjustment', 100)
            acc.balance = scale_inventory(acc.balance, tax_adj)
    return realacc


def assetalloc(accapi, config={}):
    realacc = build_interesting_realacc(accapi, config.get('accounts_patterns', ['.*']))
    # print(realization.compute_balance(realacc).reduce(convert.get_units))

    if config.get('skip_tax_adjustment', False) is False:
        tax_adjust(realacc, accapi)
    # print(realization.compute_balance(realacc).reduce(convert.get_units))

    balance = realization.compute_balance(realacc)
    asset_buckets = bucketize(balance, accapi)

    return treeify(asset_buckets, accapi), realacc
