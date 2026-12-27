"""Localized Booking strings without replacing shared platform terminology."""

import frappe


CONTEXT = "Dinext Booking"


def _(source, lang=None, context=None):
    return frappe._(source, lang=lang, context=context or CONTEXT)


def client_dictionary():
    from frappe.translate import get_translations_from_csv, get_user_translations

    lang = frappe.local.lang
    shipped = get_translations_from_csv(lang, "dinext_booking")
    user = get_user_translations(lang)
    result = {}
    for key, value in shipped.items():
        contextual = key.endswith(":" + CONTEXT)
        source = key.removesuffix(":" + CONTEXT) if contextual else key
        result[source] = user.get(key) or user.get(source + ":" + CONTEXT) or user.get(source) or value
    return result
