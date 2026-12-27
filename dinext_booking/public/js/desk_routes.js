// Resolve workspace and legacy bookmarks before Desk renders a shortcut page.
// The page itself loads the booking bundles only on demand.
Object.assign(frappe.re_route, {
    "my-bookings": "resource-booking",
    "booking": "resource-booking",
    "booking-management": "booking-configuration",
});
if (["/app/my-bookings", "/app/booking"].includes(location.pathname) && location.search) {
    history.replaceState(history.state, "", "/app/resource-booking" + location.search + location.hash);
}
