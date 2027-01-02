import {__, call, formatTime, loadMessages, post, requestId} from "./client";

const choices = "dinext_booking.api.v1.choices.";
const escape = value => frappe.utils.escape_html(String(value ?? ""));
const resourceReports = ["assignments", "closures", "queue", "incidents"];
const actions = () => ({
    issue: {label: __("Issue"), method: "equipment.issue"},
    return: {label: __("Return"), method: "equipment.return_items"},
    damage: {label: __("Return damaged"), method: "equipment.return_items"},
    transfer: {label: __("Transfer"), fieldname: "beneficiary", doctype: "User", query: "equipment_recipients"},
    move: {label: __("Move"), fieldname: "location", doctype: "DN Booking Location", query: "locations"},
});
const percent = value => value == null ? "—" : new Intl.NumberFormat(document.documentElement.lang || undefined,
    {style: "percent", maximumFractionDigits: 2}).format(value / 100);

function renderMap(host, plan, rows) {
    const namespace = "http://www.w3.org/2000/svg";
    const svg = (name, attrs, parent) => {
        const node = document.createElementNS(namespace, name);
        for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
        parent.append(node);
        return node;
    };
    const utilization = new Map(rows.map(row => [row.resource, row.planned_percent]));
    const map = svg("svg", {class: "dn-heatmap", viewBox: `0 0 ${plan.width} ${plan.height}`,
        role: "img", "aria-label": __("Utilization map")}, host);
    if (plan.background) svg("image", {href: plan.background, width: plan.width, height: plan.height}, map);
    for (const shape of plan.objects) {
        if (!utilization.has(shape.resource)) continue;
        const value = utilization.get(shape.resource);
        const group = svg("g", {opacity: value == null ? 0 : 0.15 + 0.8 * value / 100}, map);
        if (shape.shape === "rectangle") {
            svg("rect", {x: shape.x - shape.width / 2, y: shape.y - shape.height / 2, width: shape.width,
                height: shape.height, transform: `rotate(${shape.rotation} ${shape.x} ${shape.y})`}, group);
        } else if (shape.shape === "polygon") {
            svg("polygon", {points: shape.points.map(point => point.join(",")).join(" ")}, group);
        } else {
            svg("circle", {cx: shape.x, cy: shape.y, r: 12}, group);
        }
        svg("title", {}, group).textContent = shape.label + " · " + percent(value);
    }
}

class BookingOperations {
    constructor(page) {
        this.page = page;
        this.generation = 0;
        this.locationQuery = 0;
        this.rows = [];
        this.reports = [
            {value: "all", label: __("Bookings")}, {value: "arrivals", label: __("Expected arrivals")},
            {value: "no-show", label: __("No shows")}, {value: "approvals", label: __("Pending approvals")},
            {value: "equipment", label: __("Equipment handover")},
            {value: "assignments", label: __("Assigned resources")}, {value: "closures", label: __("Closures")},
            {value: "queue", label: __("Waiting list")}, {value: "incidents", label: __("Resource issues")},
            {value: "usage", label: __("Resource Utilization")},
        ];
        this.body = $('<div class="frappe-card dn-operations p-3"></div>').appendTo(page.body);
        this.status = $('<div class="text-muted" role="status" aria-live="polite"></div>').appendTo(this.body);
        this.map = $("<div></div>").appendTo(this.body);
        this.tableHost = $('<div class="dn-operating"></div>').appendTo(this.body);
        page.page_form.addClass("align-items-end");
        this.tableHost.on("click", "[data-booking-actions]", event => {
            const row = this.rows[Number(event.currentTarget.dataset.row)];
            if (row?.actions.length) this.equipment(row);
        });

        this.report = this.addField({
            label: __("Report"), fieldname: "report", fieldtype: "Select", options: this.reports, default: "all",
            change: () => this.reportChanged(),
        });
        this.location = this.addField({
            label: __("Location"), fieldname: "location", fieldtype: "Link", options: "DN Booking Location",
            reqd: 1, only_select: 1, ignore_link_validation: 1, change: () => this.locationChanged(),
            get_query: () => ({query: choices + "locations", filters: {kind: this.report.get_value()}}),
        });
        this.type = this.addField({
            label: __("Resource Type"), fieldname: "type", fieldtype: "Link", options: "DN Resource Type",
            only_select: 1, ignore_link_validation: 1, change: () => this.clearResults(),
            get_query: () => ({query: choices + "resource_types", filters: {location: this.location.get_value()}}),
        });
        for (const [fieldname, label] of [["from_date", __("From Date")], ["to_date", __("To Date")]]) {
            this.addField({label, fieldname, fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today(),
                change: () => this.clearResults()});
        }
        this.showReport = page.set_primary_action(__("Show report"), () => this.refresh(), "refresh");
        this.setRoute();
    }

    addField(df) {
        const field = this.page.add_field(df);
        field.$input.attr({"data-cy": "operations-" + df.fieldname, "aria-label": df.label});
        if (df.fieldtype === "Date") {
            const id = "booking-operations-" + df.fieldname;
            field.$input.attr("id", id);
            $('<label class="control-label small text-muted"></label>')
                .attr("for", id).text(df.label).prependTo(field.$wrapper);
        }
        return field;
    }

    setRoute() {
        const requested = new URLSearchParams(window.location.search).get("report");
        const next = this.reports.some(report => report.value === requested) ? requested : "all";
        if (this.report.get_value() !== next) this.report.set_value(next);
        else if (!this.loaded) this.reportChanged();
    }

    async reportChanged() {
        if (!this.location || !this.type) return;
        this.loaded = true;
        this.kind = this.report.get_value();
        const kind = this.kind;
        const query = ++this.locationQuery;
        this.location.$input.cache = {};
        this.location.awesomplete.close();
        this.type.toggle(kind === "usage");
        this.clearResults();
        try {
            const locations = await call("choices.location_options", {context: "reports", kind});
            if (query !== this.locationQuery || this.location.$input.is(":focus")) return;
            if (!locations.some(option => option.id === this.location.get_value())) {
                await this.location.set_value(locations.length === 1 ? locations[0].id : "");
            }
        } catch (error) {
            if (query === this.locationQuery) this.showError(error);
        }
    }

    locationChanged() {
        if (!this.type) return;
        this.type.$input.cache = {};
        this.type.awesomplete.close();
        this.type.set_value("");
        this.clearResults();
    }

    clearResults() {
        this.generation += 1;
        this.rows = [];
        this.table?.destroy();
        this.table = null;
        this.map.empty();
        if (this.exportButton) {
            this.page.remove_inner_button(__("Download CSV"));
            this.exportButton = null;
        }
        const selected = Boolean(this.location?.get_value());
        this.status.text(selected ? "" : __("Select a location")).toggle(!selected);
        this.body.toggle(!selected);
        this.showReport?.prop("disabled", !selected);
    }

    async refresh() {
        this.clearResults();
        const {location, from_date, to_date} = this.page.get_form_values();
        if (!location || !from_date || !to_date) return false;
        const generation = this.generation;
        const usage = this.kind === "usage";
        this.body.show();
        this.status.text(__("Loading…")).show();
        try {
            const period = {location, from_date, to_date};
            const rows = usage ? await call("reports.summary", {...period, resource_type: this.type.get_value()}) :
                await call("reports.operating", {...period, kind: this.kind});
            const plan = usage && rows.length ? await call("maps.get_published", {location}).catch(error => {
                if (error.status === 403 || error.status === 404) return null;
                throw error;
            }) : null;
            if (generation !== this.generation) return false;
            this.rows = rows;
            if (plan) renderMap(this.map.get(0), plan, rows);
            if (rows.length) this.renderTable();
            else this.status.text(__("No records for the selected period."));
            return true;
        } catch (error) {
            if (generation === this.generation) this.showError(error);
            return false;
        }
    }

    columns() {
        if (this.kind === "usage") {
            return [
                {key: "label", name: __("Resource"), width: 260},
                {key: "capacity", name: __("Capacity in Minutes"), width: 175},
                {key: "planned_percent", name: __("Planned Utilization"), width: 185, display: percent},
                {key: "recorded_percent", name: __("Recorded Utilization"), width: 185, display: percent},
            ];
        }
        const localTime = (value, row) => formatTime(value, row.timezone || frappe.sys_defaults.time_zone);
        const columns = [
            {key: "label", name: __("Resource"), width: 235},
            {key: "starts_at", name: __("Start"), width: 155, display: localTime},
            {key: "ends_at", name: __("End"), width: 155, display: localTime},
            {key: "status", name: __("Status"), width: 115, display: value => __(value)},
        ];
        if (!resourceReports.includes(this.kind)) columns.push({key: "beneficiary", name: __("Recipient"), width: 160});
        return columns;
    }

    renderTable() {
        this.status.hide();
        const columns = this.columns();
        const data = this.rows.map(row => columns.map(column =>
            column.display ? column.display(row[column.key], row) : row[column.key] ?? ""));
        const definitions = columns.map(column => ({name: column.name, width: column.width, format: escape}));
        if (this.kind === "equipment" && this.rows.some(row => row.actions.length)) {
            const available = actions();
            definitions.push({name: __("Actions"), width: 125, sortable: false, focusable: false, format: index => {
                const permitted = this.rows[index].actions;
                if (!permitted.length) return "";
                const label = permitted.length === 1 ? available[permitted[0]].label : __("Actions");
                return `<button type="button" class="btn btn-default btn-xs" data-booking-actions data-row="${index}">${escape(label)}</button>`;
            }});
            data.forEach((row, index) => row.push(index));
        }
        this.table = new window.DataTable(this.tableHost.get(0), {
            columns: definitions, data, layout: "fixed", serialNoColumn: false, cellHeight: 38,
        });
        this.exportButton = this.page.add_inner_button(__("Download CSV"), () => this.exportReport());
    }

    async exportReport() {
        if (!(await this.refresh()) || !this.rows.length) return;
        const columns = this.columns();
        const csvCell = value => {
            const text = String(value ?? "");
            return escape(/^[=+@\-\t\r]/.test(text) ? "'" + text : text);
        };
        const content = frappe.tools.to_csv([columns.map(column => csvCell(column.name)), ...this.rows.map(row => columns.map(
            ({key}) => csvCell(key === "status" ? __(row[key]) : row[key])
        ))]);
        const url = URL.createObjectURL(new Blob(["\uFEFF", content], {type: "text/csv;charset=utf-8"}));
        const link = document.createElement("a");
        link.href = url;
        link.download = "bookings.csv";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    equipment(row) {
        const available = actions();
        const [first] = row.actions;
        const chooseAction = row.actions.length > 1;
        const fields = chooseAction ? [{
            fieldname: "action", label: __("Action"), fieldtype: "Select", default: first, reqd: 1,
            options: row.actions.map(value => ({value, label: available[value].label})),
        }] : [];
        for (const action of row.actions) {
            const option = available[action];
            if (!option.fieldname) continue;
            const condition = chooseAction ? `eval:doc.action === "${action}"` : undefined;
            fields.push({
                fieldname: option.fieldname, label: action === "transfer" ? __("Recipient") : __("Destination location"),
                fieldtype: "Link", options: option.doctype, only_select: 1, ignore_link_validation: 1,
                reqd: Number(!chooseAction), depends_on: condition, mandatory_depends_on: condition,
                get_query: () => ({query: choices + option.query, filters: {item: row.item, context: "move"}}),
            });
        }
        if (!fields.length) return this.submitEquipment(first, row.item, available[first], {});
        frappe.prompt(fields, values => {
            const action = values.action || first;
            return this.submitEquipment(action, row.item, available[action], values);
        }, chooseAction ? __("Equipment handover") : available[first].label);
    }

    submitEquipment(action, item, option, values) {
        if (option.fieldname) {
            return this.performEquipment("equipment.transfer", {item, [option.fieldname]: values[option.fieldname]});
        }
        const args = action === "issue" ? {item} : {items: [item], condition: action === "damage" ? "Damage" : "Return"};
        return this.performEquipment(option.method, args);
    }

    async performEquipment(method, args) {
        try {
            await post(method, {...args, request_id: requestId()});
            await this.refresh();
            frappe.show_alert({message: __("Equipment operation recorded."), indicator: "green"});
        } catch (error) {
            this.showError(error);
        }
    }

    showError(error) {
        this.body.show();
        this.status.text(__("The booking request could not be completed.")).show();
        frappe.msgprint({message: escape(error.message), indicator: "red"});
    }
}

window.dinextBookingOperations = async page => {
    if (page.bookingOperations || page.bookingOperationsLoading) return;
    page.bookingOperationsLoading = true;
    try {
        await loadMessages().catch(() => {});
        page.bookingOperations = new BookingOperations(page);
    } finally {
        page.bookingOperationsLoading = false;
    }
};
