"""Company trade and Fleet control for one private in-game menu admission."""

from dataclasses import dataclass

from .client_seat_overlay import (
    COMPANY_FLEET_MD, COMPANY_FLEET_UI, COMPANY_PURCHASE_UI, COMPANY_TRADE_VIEW_UI,
    COMPANY_UNDOCK_MD, COMPANY_UNDOCK_UI,
)
from .company_fleet_source import CompanyFleetSource
from .company_purchase_source import CompanyPurchaseSource


class CompanyControlsUnconfirmed(RuntimeError):
    """The control connection did not confirm the requested Company features."""


@dataclass(frozen=True)
class MenuCompanyOptions:
    """A menu purchase always uses the server's current market view."""

    sales: bool
    fleet_orders: bool
    undock_test: bool = False

    @classmethod
    def from_flags(cls, *, purchases=False, trade_view=False, sales=False, fleet_orders=False, undock_test=False):
        if any(type(value) is not bool for value in (purchases, trade_view, sales, fleet_orders, undock_test)):
            raise ValueError('invalid Company menu option')
        if not any((purchases, trade_view, sales, fleet_orders, undock_test)):
            return None
        if not (purchases and trade_view):
            raise ValueError('Company menu actions require --company-purchases and --company-trade-view')
        return cls(sales, fleet_orders, undock_test)

    @property
    def ui(self):
        trade = COMPANY_PURCHASE_UI | COMPANY_TRADE_VIEW_UI
        if self.undock_test:
            trade.update(COMPANY_UNDOCK_UI)
        if self.fleet_orders:
            trade.update(COMPANY_FLEET_UI)
        return trade

    @property
    def md(self):
        return ((COMPANY_UNDOCK_MD if self.undock_test else {})
                | (COMPANY_FLEET_MD if self.fleet_orders else {}))

    def negotiate(self, owner, fingerprint, resources):
        """Fix capabilities to the reserved seat before downloading the world."""
        capabilities = {}
        if self.fleet_orders:
            capabilities.update(fleet_orders=True, fleet_order_version=2)
        if self.undock_test:
            capabilities['undock'] = True
        try:
            epoch = owner.enable_company_purchases(trade_view=True, sales=self.sales, **capabilities)
        except (OSError, ValueError) as error:
            # A provider can close the control connection instead of replying
            # when a requested feature is unavailable. The exact cause is unknown.
            raise CompanyControlsUnconfirmed('unconfirmed Company controls') from error
        purchases = CompanyPurchaseSource(expected_epoch=epoch, server_fingerprint=fingerprint,
                                           trade_view=True, sales=self.sales, undock=self.undock_test)
        resources.callback(purchases.close)
        orders = None
        if self.fleet_orders:
            orders = CompanyFleetSource(version=2)
            resources.callback(orders.close)
        return MenuCompanyActions(self, purchases, orders)


@dataclass(frozen=True)
class MenuCompanyActions:
    """These sockets and their leases belong to one selected ship in one save."""

    options: MenuCompanyOptions
    purchases: CompanyPurchaseSource
    fleet: CompanyFleetSource | None

    def configure(self, extension, epoch, index):
        for directory, assets in (('ui', self.options.ui), ('md', self.options.md)):
            for name in assets:
                path = extension / directory / name
                if path.is_symlink() or not path.is_file():
                    raise ValueError('private Company menu requires its prepared overlay')
        fields = {'purchase': self.purchases.configure(epoch, index)}
        if self.fleet is not None:
            fields['fleet'] = self.fleet.configure(epoch)
        return fields

    def bind(self, owner, validator_for):
        """Verify each datagram against the X4 process that loaded this save."""
        self.purchases.bind_validator(validator_for(self.purchases.socket))
        callbacks = self.purchases.control_callbacks(owner)
        if self.fleet is not None:
            self.fleet.bind_validator(validator_for(self.fleet.socket))
            callbacks['company_fleet_exchange'] = self.fleet.exchange
        return callbacks
