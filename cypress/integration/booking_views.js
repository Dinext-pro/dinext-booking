const API = "dinext_booking.api.v1.";
const LOCATION = '[data-cy="booking-location"]';
const START = '[data-cy="booking-start"]';
const END = '[data-cy="booking-end"]';
const SHAPES = 'svg.dn-map [role="button"]';
const LIST = ".dn-resource-list button";
let data;

const page = (route = "/booking", location = data.location) => cy.visit(route + "?location=" + encodeURIComponent(location));
const view = label => cy.contains(".dn-pills button", new RegExp("^" + label + "$")).click();
const type = () => cy.contains("label", "Resource Type").find("select");
const minimum = () => cy.contains("label", "Minimum capacity").find("input");
const feature = () => cy.contains("label", data.feature_label).find("input");
const freeOnly = () => cy.contains("label", "Free only").find("input");
const search = () => cy.get('input[type="search"]');
const interval = (hours = 0) => {
    const shift = hours * 3600000;
    const at = value => new Date(Date.parse(value) + shift).toISOString();
    return {starts_at: at(data.starts_at), ends_at: at(data.ends_at)};
};

function chooseSlot(hours = 0) {
    const {starts_at, ends_at} = interval(hours);
    cy.get(LOCATION).should("have.value", data.location);
    cy.get(START).clear().type(starts_at.slice(0, 16));
    cy.get(END).clear().type(ends_at.slice(0, 16));
    cy.contains("button", "Find resources").click();
}

function reserve(resource, hours, purpose, csrf) {
    return cy.call(API + "bookings.create", {
        data: {timezone: "UTC", ...interval(hours), items: [{resource}], purpose},
        request_id: crypto.randomUUID(),
    }, "POST", csrf).its("body.message.status").should("eq", "Confirmed");
}

function usage(label = "Show report") {
    cy.visit("/app/booking-operations");
    cy.get('[data-cy="operations-location"]').select(data.location);
    cy.get('[data-cy="operations-report"]').select("usage");
    cy.contains("button", label).click();
}

function deny(url) {
    return cy.request({url, failOnStatusCode: false, followRedirect: false})
        .its("status").should("be.oneOf", [403, 404]);
}

const period = () => ({from_date: data.start_local.slice(0, 10), to_date: data.start_local.slice(0, 10)});
const reportFilters = (location, resource_type) => ({location, ...period(), resource_type});

before(() => cy.task("seedBooking", "views", {log: false, timeout: 100000}).then(fixture => { data = fixture; }));
after(() => {
    if (!data) return;
    const {password, pdf, ...records} = data;
    cy.task("cleanupBooking", records, {log: false, timeout: 100000});
});

it("VIEW-01 retains the chosen location, interval and filters between map, list and schedule", () => {
    cy.login(data.portal, data.password);
    page();
    chooseSlot();
    cy.get('[data-cy="more-filters"]').click();
    type().select(data.resource_type);
    search().type("Lab");
    minimum().clear().type("6");
    feature().type("2.5");
    freeOnly().check();
    cy.get(SHAPES).should("have.length", 2);
    for (const label of ["List", "Schedule", "Map"]) {
        view(label);
        cy.get(LOCATION).should("have.value", data.location);
        cy.get(START).should("have.value", data.start_local);
        cy.get(END).should("have.value", data.end_local);
        type().should("have.value", data.resource_type);
        search().should("have.value", "Lab");
        minimum().should("have.value", "6");
        feature().should("have.value", "2.5");
        freeOnly().should("be.checked");
        if (label === "Map") {
            cy.get(SHAPES).should("have.length", 2);
        } else {
            cy.get(LIST).should("have.length", 2);
        }
        if (label === "Schedule") cy.get(LIST).first().find("time").should("contain", "10:00");
    }
});

it("VIEW-02 intersects availability, type, name, capacity and characteristic filters", () => {
    cy.login(data.analyst, data.password);
    page();
    reserve(data.report_denied_resource, 0);
    cy.login(data.portal, data.password);
    page();
    chooseSlot();
    view("List");
    cy.get('[data-cy="more-filters"]').click();
    type().select(data.resource_type);
    search().type("Lab");
    minimum().clear().type("6");
    feature().type("2.5");
    freeOnly().check();
    cy.get(LIST).should("have.length", 1).and("contain", data.label);
    freeOnly().uncheck();
    cy.contains(LIST, data.report_denied_label).should("contain", "Busy");
    freeOnly().check();
    minimum().clear().type("0");
    cy.get('[data-cy="resource-' + data.small + '"]').should("be.visible");
    minimum().clear().type("6");
    feature().clear();
    cy.get('[data-cy="resource-' + data.low_volume + '"]').should("be.visible");
    feature().type("2.5");
    search().clear();
    cy.get('[data-cy="resource-' + data.different_name + '"]').should("be.visible");
    search().type("Lab");
    type().select("");
    cy.contains(LIST, data.other_label).should("be.visible");
    view("Map");
    cy.get(SHAPES).should("have.length", 2);
});

it("VIEW-03 presents an empty allowed location and can switch back to a populated one", () => {
    cy.login(data.portal, data.password);
    page("/booking", data.empty);
    cy.get(LOCATION).should("have.value", data.empty);
    cy.contains(".dn-empty", "No resources are available in this location.").should("be.visible");
    cy.call(API + "resources.search", {location: data.empty}).its("body.message.resources").should("deep.eq", []);
    cy.get("svg.dn-map").should("not.exist");
    cy.get(LOCATION).select(data.location);
    cy.get(SHAPES).should("have.length", 6);
});

it("VIEW-04 rereads occupancy after a reconnect that missed the booking update", () => {
    cy.login(data.analyst, data.password);
    page("/app/resource-booking");
    const {starts_at, ends_at} = interval(4);
    cy.intercept({method: "GET", pathname: "/api/method/" + API + "availability.get",
        query: {starts_at: starts_at.slice(0, 16), ends_at: ends_at.slice(0, 16)}}).as("slot");
    chooseSlot(4);
    cy.wait("@slot").its("response.statusCode").should("eq", 200);
    cy.get(SHAPES).first().should("have.attr", "aria-label", data.label + " · Free");
    if (Cypress.env("desktopSmoke")) {
        cy.window().its("frappe.realtime.socket.connected").should("eq", true);
    }
    let liveSocket;
    cy.window().its("frappe.realtime.socket").then(socket => {
        liveSocket = socket.connected;
        socket.disconnect();
    });
    cy.window().then(win => reserve(data.resource, 4, "Realtime recovery", win.frappe.csrf_token));
    cy.get(SHAPES).first().should("have.attr", "aria-label", data.label + " · Free");
    cy.window().then(win => {
        const socket = win.frappe.realtime.socket;
        if (liveSocket) socket.connect();
        else socket.emitReserved("connect"); // The HTTP-only CI runner delivers the Socket.IO callback directly.
    });
    cy.get(SHAPES).first().should("have.attr", "aria-label", data.label + " · My booking");
});

it("VIEW-05 completes a booking on a 390-pixel viewport without horizontal overflow", () => {
    cy.viewport(390, 844);
    cy.login(data.portal, data.password);
    page();
    chooseSlot(2);
    view("List");
    cy.contains(LIST, data.label).click();
    cy.get(".dn-details h2").should("contain", data.label);
    cy.get('[data-cy="booking-add"]').click();
    cy.get(".dn-booking").should(element => {
        expect(element[0].scrollWidth).to.be.at.most(element[0].clientWidth + 1);
    });
    cy.get('[data-cy="booking-confirm"]').click();
    cy.contains('[role="status"]', "The booking is confirmed.").should("be.visible");
    cy.get(".dn-record").should("contain", data.label);
});

it("VIEW-06 exposes a keyboard target and readable state for each mapped resource", () => {
    cy.login(data.portal, data.password);
    page();
    chooseSlot(6);
    cy.get(SHAPES).first().should(shape => {
        expect(shape).to.have.attr("tabindex", "0");
        expect(shape).to.have.attr("aria-label", data.label + " · Free");
        expect(shape.find("title").text()).to.equal(data.label + " · Free");
    });
    cy.get(SHAPES).first().focus().trigger("keydown", {key: "Enter"});
    cy.get(".dn-details").should("contain", data.label).and("contain", "Free");
    cy.get('[data-cy="booking-add"]').should("be.visible");
    cy.get(SHAPES).then(shapes => {
        const labels = new Set([...shapes].map(shape => shape.getAttribute("aria-label").split(" · ").at(-1)));
        cy.get(".dn-legend .dn-state").should(states => {
            expect([...states].map(item => item.textContent)).to.include.members([...labels]);
        });
    });
});

it("VIEW-07 changes Desk theme in place and renders the same controls in English and Russian", () => {
    // Changing the Desk theme can defer a Chromium layout notification to the next frame.
    cy.on("uncaught:exception", error => {
        if (error.message === "ResizeObserver loop completed with undelivered notifications.") return false;
    });
    cy.login(data.analyst, data.password);
    page("/app/resource-booking");
    cy.contains(".page-head .title-text", "My Bookings").should("be.visible");
    let lightBackground;
    cy.get(".dn-filters").first().invoke("css", "background-color").then(color => { lightBackground = color; });
    cy.window().then(win => {
        const switcher = new win.frappe.ui.ThemeSwitcher();
        switcher.show();
    });
    cy.get('.modal.show .theme-grid > div > [data-theme="dark"]').click();
    cy.get('.modal.show .btn-modal-close').click();
    cy.get("html").should("have.attr", "data-theme", "dark");
    cy.get(".dn-filters").first().invoke("css", "background-color").should(color => {
        expect(color).not.to.equal(lightBackground);
    });
    cy.get(SHAPES).should("have.length", 6);
    cy.login(data.russian, data.password);
    page("/app/resource-booking");
    cy.contains(".page-head .title-text", "Мои бронирования").should("be.visible");
    cy.contains(".dn-pills button", /^Расписание$/).should("be.visible");
});

it("ACL-03 inherits the building grant when the child floor is opened directly", () => {
    cy.login(data.analyst, data.password);
    page();
    cy.get(LOCATION).should("have.value", data.location).find("option").should(options => {
        expect([...options].map(option => option.value)).to.include(data.building);
    });
    cy.get(SHAPES).should("have.length", 6);
    cy.call(API + "maps.get_published", {location: data.location})
        .its("body.message.id").should("eq", data.published_plan);
});

it("ACL-04 gives the child-floor denial priority over the inherited building grant", () => {
    cy.login(data.analyst, data.password);
    page("/booking", data.building);
    cy.get(LOCATION).find("option").should(options => {
        const locations = [...options].map(option => option.value);
        expect(locations).to.include(data.building).and.to.include(data.location);
        expect(locations).not.to.include(data.closed);
    });
    cy.call(API + "resources.search", {location: data.building}).its("body.message.resources").should(resources => {
        expect(resources.map(resource => resource.id)).to.include(data.resource).and.not.to.include(data.hidden_resource);
    });
    cy.call(API + "maps.get_published", {location: data.closed}).its("status").should("eq", 403);
});

it("ACL-08 shows Busy without exposing the organizer or private reservation fields", () => {
    const purpose = "Internal acceptance planning";
    cy.login(data.analyst, data.password);
    page();
    reserve(data.resource, 8, purpose);
    cy.login(data.portal, data.password);
    page();
    chooseSlot(8);
    cy.get(SHAPES).first().should("have.attr", "aria-label", data.label + " · Busy");
    cy.get(SHAPES).first().click();
    cy.get(".dn-details").should("contain", "Busy").and("not.contain", purpose).and("not.contain", data.analyst);
    cy.call(API + "availability.get", {location: data.location, ...interval(8)})
        .its("body.message.resources").should(resources => {
            const occupied = resources.find(resource => resource.id === data.resource);
            expect(occupied.state).to.equal("busy");
            for (const field of ["occupants", "avatars", "organizer", "beneficiary", "purpose", "project", "email"]) {
                expect(occupied).not.to.have.property(field);
            }
            expect(JSON.stringify(resources)).not.to.include(data.analyst).and.not.to.include(purpose);
        });
});

it("ACL-09 enforces one location boundary across projections, native documents, File, reports and CSV", () => {
    cy.login(data.analyst, data.password);
    cy.call(API + "resources.search", {location: data.closed}).its("body.message.resources").should("deep.eq", []);
    cy.call(API + "maps.get_published", {location: data.closed}).its("status").should("eq", 403);
    cy.call(API + "maps.get_background", {plan: data.closed_plan}).its("status").should("eq", 403);
    deny("/api/resource/DN%20Resource/" + encodeURIComponent(data.hidden_resource));
    deny("/api/resource/DN%20Floor%20Plan/" + encodeURIComponent(data.closed_plan));
    deny("/api/resource/File/" + encodeURIComponent(data.hidden_file_id));
    deny(data.hidden_file_path);
    cy.call(API + "reports.summary", reportFilters(data.closed)).its("status").should("eq", 403);
    const params = {report_name: "Resource Utilization", filters: JSON.stringify(reportFilters(data.closed))};
    cy.call("frappe.desk.query_report.run", params).its("status").should("eq", 403);
    cy.call("frappe.desk.query_report.export_query", {...params, file_format_type: "CSV"})
        .its("status").should("eq", 403);
    cy.call("frappe.desk.query_report.run", {...params, filters: JSON.stringify(reportFilters(data.location))})
        .its("body.message.result").should(rows => {
            expect(rows.map(row => row.label)).to.include(data.label).and.not.to.include(data.report_denied_label);
        });
});

it("VIEW-10 limits plotted shapes and exported CSV to report-authorized resources", () => {
    cy.login(data.analyst, data.password);
    usage();
    cy.get(".dn-heatmap").find("title").should(titles => {
        const text = [...titles].map(title => title.textContent);
        expect(text.some(label => label.includes(data.label))).to.equal(true);
        expect(text.some(label => label.includes(data.report_denied_label))).to.equal(false);
        expect(text).to.have.length(5);
    });
    cy.get(".dn-operating tbody").should("not.contain", data.report_denied_label);
    cy.window().then(win => {
        cy.spy(win.URL, "createObjectURL").as("csv");
        cy.stub(win.HTMLAnchorElement.prototype, "click").as("download");
    });
    cy.contains("button", "Download CSV").click();
    cy.get("@download").should("have.been.calledOnce");
    cy.get("@csv").its("firstCall.args.0").then(blob => blob.text()).should(content => {
        expect(content).to.include("Planned Utilization").and.to.include(data.label);
        expect(content).not.to.include(data.report_denied_label).and.not.to.include(data.hidden_label);
    });
    cy.get('[data-cy="operations-location"]').select(data.building);
    cy.contains("button", "Show report").click();
    cy.get('[role="alert"]').should("be.visible");
    cy.contains("button", "Download CSV").should("not.exist");
    cy.get(".dn-heatmap").should("not.exist");
});

it("CFG-02 exposes an administrator-configured lab resource in catalog, map, filters and reports", () => {
    cy.login(data.analyst, data.password);
    page();
    cy.call(API + "resources.search", {location: data.location, resource_type: data.other_type})
        .its("body.message.resources").should(resources => {
            expect(resources.map(resource => resource.id)).to.deep.equal([data.other_resource]);
            expect(resources[0].capabilities).to.include("Handover");
        });
    type().select(data.other_type);
    cy.get(SHAPES).should("have.length", 1).first().should("have.attr", "aria-label").and("include", data.other_label);
    usage();
    cy.get('[data-cy="operations-type"]').select(data.other_type);
    cy.contains("button", "Show report").click();
    cy.get(".dn-operating tbody tr").should("have.length", 1).and("contain", data.other_label);
});

it("CFG-04 filters the map and utilization report by a second custom resource type", () => {
    cy.login(data.analyst, data.password);
    page();
    cy.get('[data-cy="more-filters"]').click();
    type().select(data.resource_type);
    cy.get(SHAPES).should("have.length", 5);
    cy.get(SHAPES).first().should("have.attr", "aria-label").and("include", data.label);
    usage();
    cy.get('[data-cy="operations-type"]').select(data.resource_type);
    cy.contains("button", "Show report").click();
    cy.get(".dn-operating tbody tr").should("have.length", 4).and("not.contain", data.other_label);
    cy.get(".dn-heatmap title").should("have.length", 4);
});

it("CFG-06 shows a configurable characteristic with its unit and matches its typed value", () => {
    cy.login(data.portal, data.password);
    page();
    cy.get('[data-cy="more-filters"]').click();
    feature().type("2.5");
    cy.get(SHAPES).should("have.length", 5).first().click();
    cy.get(".dn-features").should("contain", data.feature_label).and("contain", "2.5 " + data.feature_uom);
    const features = JSON.stringify({[data.feature]: 2.5});
    cy.call(API + "resources.search", {location: data.location, features}).then(({status, body}) => {
        expect(status).to.eq(200);
        const resources = body.message.resources;
        expect(resources).to.have.length(5);
        const first = resources.find(resource => resource.id === data.resource);
        expect(first.features[0]).to.include({id: data.feature, value: 2.5, uom: data.feature_uom});
    });
});

it("CFG-08 displays the effective values and the sources of building and resource overrides", () => {
    cy.login(data.editor, data.password);
    page();
    cy.get(SHAPES).first().click();
    cy.contains("button", "Effective policy").click();
    cy.contains(".dn-policy dt", /^Buffer before$/).next("dd").within(() => {
        cy.get("span").should("have.text", "0");
        cy.get("small").should("contain", data.resource_policy);
    });
    cy.contains(".dn-policy dt", /^Buffer after$/).next("dd").within(() => {
        cy.get("span").should("have.text", "15");
        cy.get("small").should("contain", data.building_policy);
    });
});

it("AT-23 shows 50% planned and 37.5% recorded utilization across ten configured resources", () => {
    cy.login(data.analyst, data.password);
    cy.visit("/app/booking-operations");
    cy.get('[data-cy="operations-location"]').select(data.report_place);
    cy.get('[data-cy="operations-report"]').select("usage");
    cy.contains("label", "From Date").find("input").clear().type(data.report_day);
    cy.contains("label", "To Date").find("input").clear().type(data.report_day);
    cy.contains("button", "Show report").click();
    cy.get(".dn-operating tbody tr").should(rows => {
        expect(rows).to.have.length(10);
        const entries = [...rows].map(row => [...row.querySelectorAll("td")].map(cell => cell.textContent.trim()));
        expect(entries.filter(entry => entry.join(",") === "480,50%,37.5%")).to.have.length(8);
        expect(entries.filter(entry => entry.join(",") === "0,—,—")).to.have.length(2);
    });
    cy.call(API + "reports.summary", {
        location: data.report_place, from_date: data.report_day, to_date: data.report_day,
    }).its("body.message").should(rows => {
        const sum = field => rows.reduce((total, row) => total + row[field], 0);
        expect(sum("capacity")).to.eq(3840);
        expect(sum("planned")).to.eq(1920);
        expect(sum("recorded")).to.eq(1440);
    });
});

it("I18N-06 keeps concurrent English and Russian sessions localized in portal, Desk and reports", () => {
    function useLocale(user, heading, show, capacity, error) {
        cy.login(user, data.password);
        page();
        cy.contains(".page-head .title-text", heading).should("be.visible");
        cy.call(API + "maps.get_published", {location: data.closed}).then(response => {
            expect(response.status).to.eq(403);
            const messages = JSON.parse(response.body._server_messages).map(message => JSON.parse(message).message);
            expect(messages.join(" ")).to.include(error);
        });
        page("/app/resource-booking");
        cy.contains(".page-head .title-text", heading).should("be.visible");
        usage(show);
        cy.contains(".dn-operating th", capacity).should("be.visible");
    }
    useLocale(data.analyst, "My Bookings", "Show report", "Capacity in Minutes", "You do not have access");
    cy.getCookie("sid", {log: false}).then(cookie => { expect(cookie).to.exist; cy.wrap(cookie.value, {log: false}).as("englishSid"); });
    useLocale(data.russian, "Мои бронирования", "Показать отчёт", "Доступно минут", "У вас нет доступа");
    cy.get("@englishSid").then(english => {
        cy.getCookie("sid", {log: false}).then(cookie => { expect(cookie.value === english).to.eq(false); });
        cy.login(data.analyst, data.password);
        cy.getCookie("sid", {log: false}).then(cookie => { expect(cookie.value === english).to.eq(true); });
    });
    page();
    cy.contains(".page-head .title-text", "My Bookings").should("be.visible");
});

it("ACL-10 stops serving the map in the same session after group membership is revoked", () => {
    cy.login(data.restricted, data.password);
    page();
    cy.get(SHAPES).should("have.length", 6);
    cy.call(API + "maps.get_published", {location: data.location})
        .its("body.message.id").should("eq", data.published_plan);
    cy.task("revokeBookingMembership", {group: data.group, restricted: data.restricted}, {log: false});
    cy.call(API + "maps.get_published", {location: data.location}).its("status").should("eq", 403);
    cy.call(API + "maps.get_background", {plan: data.published_plan}).its("status").should("eq", 403);
    cy.reload();
    cy.get(LOCATION).find("option").should("have.length", 1);
    cy.get("svg.dn-map").should("not.exist");
});

it("DESK-01 opens My Bookings from the workspace without a shortcut screen", () => {
    cy.login(data.analyst, data.password);
    cy.visit("/app/my-bookings");
    cy.location("pathname").should("eq", "/app/resource-booking");
    cy.get(LOCATION).should("be.visible");
    cy.get(".dn-booking h1").should("not.exist");
    cy.window().should(({frappe}) => {
        const trail = frappe.breadcrumbs;
        expect(trail.all[trail.current_page()].workspace).to.equal("My Bookings");
    });
    cy.window().then(win => win.frappe.set_route("booking-operations"));
    cy.get('[data-cy="operations-location"]').should("be.visible");
    cy.window().then(win => win.frappe.set_route("my-bookings"));
    cy.get(".dn-personal:visible").should("have.length", 1);
});

it("DESK-02 carries a portal deep link and its location into Desk", () => {
    cy.login(data.analyst, data.password);
    page("/booking/favorites");
    cy.location("pathname").should("eq", "/app/resource-booking");
    cy.get(LOCATION).should("have.value", data.location);
    cy.contains("label", "Favorites").find("input").should("be.checked");
    cy.contains(".dn-empty", "No resources match these filters.").should("be.visible");
    cy.contains("button", "Reset filters").click();
    cy.get(SHAPES).should("have.length", 6);
    page("/booking/equipment");
    cy.contains(".dn-records h2", "Equipment in my custody").should("be.visible");
    cy.location("pathname").should("eq", "/app/resource-booking");
});

it("DESK-03 exposes the configuration workspace in Settings for an administrator", () => {
    cy.login(data.editor, data.password);
    cy.visit("/app/booking-configuration");
    cy.window().should(win => {
        const workspaces = win.frappe.boot.allowed_workspaces;
        const settings = workspaces.find(row => row.name === "Booking Configuration");
        expect(settings?.parent_page).to.equal("Settings");
        expect(workspaces.map(row => row.name)).to.include("My Bookings")
            .and.not.include("Booking Management").and.not.include("Booking");
    });
    for (const label of ["Booking Settings", "Booking Plan Editor", "Resource Types", "Location Access", "Policies"]) {
        cy.contains(".shortcut-widget-box", label).should("be.visible");
    }
});

it("PERSONAL-01 keeps a website user's chosen slot and refreshes the favorite on confirmation", () => {
    cy.login(data.portal, data.password);
    page();
    // Leave a full gap after the ACL scenario's cleanup buffer.
    chooseSlot(11);
    cy.location("pathname").should("eq", "/booking");
    cy.get(SHAPES).first().click();
    cy.intercept("POST", "**/dinext_booking.api.v1.configuration.save_preferences").as("favorite");
    cy.contains("button", "Add to favorites").click();
    cy.wait("@favorite").its("response.statusCode").should("eq", 200);
    cy.contains("label", "Favorites").find("input").check();
    cy.get(SHAPES).should("have.length", 1);
    cy.get('[data-cy="booking-add"]').click();
    cy.get('[data-cy="booking-confirm"]').click();
    cy.get(SHAPES).first().should("have.attr", "aria-label", data.label + " · My booking");
    cy.get(".dn-record").should("contain", data.label);
    cy.get(LOCATION).should("have.value", data.location);
    cy.get(START).should("have.value", interval(11).starts_at.slice(0,16));
});

it("PERSONAL-02 keeps all personal sections within the mobile viewport", () => {
    cy.viewport(360, 800);
    cy.login(data.portal, data.password);
    page();
    cy.get(SHAPES).should("have.length", 6);
    const fits = () => cy.get(".dn-personal").should(([root]) => {
        expect(root.scrollWidth).to.be.at.most(root.clientWidth + 1);
    });
    cy.get(".dn-sections button").should("have.length", 2);
    cy.get(".dn-sections button").each(button => {
        expect(button.find("span:visible")).to.have.length(1);
    });
    cy.get(".dn-personal button").each(button => {
        const icon = button.find("svg.dn-icon use")[0];
        expect(icon, button.text()).to.exist;
        expect(icon.ownerDocument.querySelector(icon.getAttribute("href"))).to.exist;
        expect(button.text().trim() || button.attr("aria-label")).to.be.a("string").and.not.be.empty;
    });
    cy.get('[data-cy="more-filters"]').click();
    fits();
    view("List");
    fits();
    cy.contains(".dn-sections button", "Equipment in my custody").click();
    cy.contains(".dn-records h2", "Equipment in my custody").should("be.visible");
    cy.get(".dn-records .dn-empty").should("be.visible");
    fits();
    cy.viewport(820, 844);
    cy.document().should(({documentElement: root}) => {
        expect(root.scrollWidth).to.be.at.most(root.clientWidth + 1);
    });
});

it("PERSONAL-03 displays the beneficiary on the plan only to an eligible viewer", () => {
    cy.login(data.portal, data.password);
    page();
    reserve(data.report_denied_resource, 6);
    chooseSlot(6);
    cy.get(SHAPES).eq(1).should("have.attr", "aria-label", data.report_denied_label + " · My booking");
    cy.get(".dn-map .dn-avatars").should("not.exist");
    cy.login(data.editor, data.password);
    page();
    chooseSlot(6);
    cy.get(".dn-map .dn-avatars img").should("be.visible").and("have.attr", "src", "/assets/frappe/images/default-avatar.png");
    cy.get(".dn-map .dn-avatars").closest(".dn-shape").should("have.attr", "aria-label").and("include", data.report_denied_label);
    view("List");
    cy.viewport(375, 812);
    view("Map");
    cy.get(".dn-map .dn-avatars .dn-face").should(([face]) => {
        const avatar = face.getBoundingClientRect();
        const label = face.closest(".dn-shape").querySelector("text").getBoundingClientRect();
        expect(avatar.width).to.be.within(18, 29);
        expect(avatar.bottom).to.be.at.most(label.top + 1);
    });
    chooseSlot(10);
    cy.get(".dn-map .dn-avatars").should("not.exist");
});

it("Retries a dropped availability read once without replaying booking commands", () => {
    cy.login(data.portal, data.password);
    let reads = 0;
    let writes = 0;
    // Count application attempts. A destroyed socket can trigger several transport retries.
    cy.visit("/booking?location=" + encodeURIComponent(data.location), {
        onBeforeLoad(win) {
            const fetch = win.fetch.bind(win);
            win.fetch = (input, init) => {
                const url = String(input);
                if (url.includes(API + "availability.get") && ++reads === 1) {
                    return win.Promise.reject(new win.TypeError("Connection lost"));
                }
                if (url.includes(API + "configuration.save_preferences") && init?.method === "POST") {
                    ++writes;
                    return win.Promise.reject(new win.TypeError("Connection lost"));
                }
                return fetch(input, init);
            };
        },
    });
    cy.get(SHAPES).should("have.length", 6).then(() => expect(reads).to.equal(2));
    cy.get(".dn-map-pane .dn-error").should("not.exist");
    cy.get(SHAPES).first().click();
    cy.get(".dn-tools button").first().click();
    cy.contains(".dn-error", "The booking request could not be completed.").should("be.visible")
        .then(() => expect(writes).to.equal(1));
});
