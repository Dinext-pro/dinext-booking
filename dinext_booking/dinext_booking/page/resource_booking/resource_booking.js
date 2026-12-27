frappe.pages["resource-booking"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({parent: wrapper, title: __("My Bookings"), single_column: true});
    const element = document.createElement("div");
    page.body.get(0).appendChild(element);

    const assets = frappe.require(["dinext_booking.bundle.css", "dinext_booking.bundle.js"]);
    let instance;
    let revision = 0;
    wrapper.open_booking = async () => {
        const current = ++revision;
        await assets;
        if (current !== revision || frappe.get_route()[0] !== "resource-booking") return;
        frappe.breadcrumbs.add({workspace: "My Bookings"});
        instance?.unmount();
        page.clear_menu();
        instance = null;
        const mounted = await window.dinextBooking.mount(element, "booking", page, () => current === revision);
        if (current === revision) instance = mounted;
        else mounted?.unmount();
    };
    $(wrapper).on("hide", () => {
        revision++;
        instance?.unmount();
        instance = null;
    });
};

frappe.pages["resource-booking"].on_page_show = function (wrapper) {
    wrapper.open_booking();
};
