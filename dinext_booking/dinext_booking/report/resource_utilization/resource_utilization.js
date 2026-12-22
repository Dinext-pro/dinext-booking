frappe.query_reports["Resource Utilization"] = {
    filters: [
        {fieldname: "location", label: __("Location"), fieldtype: "Data", reqd: 1},
        {fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today()},
        {fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today()}
    ]
};
