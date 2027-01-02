frappe.query_reports["Resource Utilization"] = {
    filters: [
        {
            fieldname: "location", label: __("Location"), fieldtype: "Link", options: "DN Booking Location",
            reqd: 1, only_select: 1, ignore_link_validation: 1,
            get_query: () => ({
                query: "dinext_booking.api.v1.choices.locations", filters: {kind: "usage"}
            }),
            on_change(report) {
                const type = report.get_filter("resource_type");
                type.$input.cache = {};
                type.awesomplete.close();
                if (report._no_refresh) return;
                if (type.get_value()) report.set_filter_value("resource_type", "");
                else report.refresh(true);
            },
        },
        {
            fieldname: "resource_type", label: __("Resource Type"), fieldtype: "Link", options: "DN Resource Type",
            only_select: 1, ignore_link_validation: 1,
            get_query: () => ({
                query: "dinext_booking.api.v1.choices.resource_types",
                filters: {location: frappe.query_report.get_filter_value("location")}
            }),
        },
        {fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today()},
        {fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today()}
    ]
};
