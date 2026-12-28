"""Offer the editable starting catalog once on pre-existing sites."""


def execute():
    from dinext_booking.install import install_defaults

    install_defaults()
