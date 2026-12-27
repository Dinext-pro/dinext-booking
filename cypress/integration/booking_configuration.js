const CONFIGURATION = "/app/booking-configuration";
const CARD = ".dinext-workspace-hub__card";
const TITLE = ".dinext-workspace-hub__card-title";
const DESCRIPTION = ".dinext-workspace-hub__card-description";
const ANALYTICS = '[data-widget-id="section-booking-analytics"]';
const REPORT_API = "/api/method/frappe.desk.query_report.run";
const fixtureOptions = {log: false, timeout: Math.max(100000, Cypress.config("taskTimeout"))};
let users;

before(() => cy.task("seedBooking", "configuration", fixtureOptions)
    .then(fixture => { users = fixture; }));

after(() => {
    if (!users) return;
    const {password, ...fixture} = users;
    cy.task("cleanupBooking", fixture, fixtureOptions);
});

function card(label) {
    return cy.contains(`${CARD} ${TITLE}`, label).closest(CARD);
}

function openDesk(user, path = CONFIGURATION) {
    cy.login(user, users.password);
    // Prime Frappe's session boot cache before the browser loads Desk.
    cy.request({url: path, timeout: 180000}).its("status").should("eq", 200);
    cy.visit(path);
}

it("DESK-03 keeps Booking Configuration under Settings for an administrator", () => {
    openDesk(users.editor);
    cy.window().should(win => {
        const workspaces = win.frappe.boot.allowed_workspaces;
        const settings = workspaces.find(row => row.name === "Booking Configuration");
        expect(settings?.parent_page).to.equal("Settings");
        expect(workspaces.map(row => row.name)).to.include("My Bookings")
            .and.not.include("Booking Management").and.not.include("Booking");
    });
    card("Booking Settings").should("be.visible");
});

it("DESK-04 describes all available configuration links in English", () => {
    cy.viewport(1440, 1600);
    openDesk(users.editor);
    const labels = [
        "Booking Settings", "Location Access", "Policies", "Policy Bindings", "Booking Notification Rule",
        "Location Types", "Locations", "Resource Types", "Characteristics", "Resources", "Booking Plan Editor",
        "Floor Plans", "Assignments", "Closures", "Resource Incidents", "Booking Operations", "Resource Utilization",
    ];
    cy.get(CARD).should(cards => {
        expect([...cards].map(link => link.querySelector(TITLE)?.textContent.trim()))
            .to.have.members(labels);
        for (const link of cards) {
            const description = link.querySelector(DESCRIPTION);
            expect(link.getAttribute("href")).to.match(/^\/app\//);
            expect(description?.textContent.trim()).to.be.a("string").and.not.be.empty;
            const {height, width} = description.getBoundingClientRect();
            expect(height, link.textContent.trim()).to.be.greaterThan(0);
            expect(width).to.be.greaterThan(0);
            expect(description.ownerDocument.defaultView.getComputedStyle(description).visibility).to.equal("visible");
        }
    });
    card("Booking Plan Editor").should("have.attr", "href", "/app/booking-plan-editor");
    card("Assignments").should("have.attr", "href", "/app/booking-operations?report=assignments");
    card("Closures").should("have.attr", "href", "/app/booking-operations?report=closures");
    card("Resource Incidents").should("have.attr", "href", "/app/booking-operations?report=incidents");
    card("Resource Incidents").find(DESCRIPTION).should("be.visible");
    card("Resource Incidents").click();
    cy.location("pathname").should("eq", "/app/booking-operations");
    cy.get('[data-cy="operations-report"]').should("have.value", "incidents");
});

it("DESK-05 displays Russian descriptions beside the links", () => {
    openDesk(users.portal);
    cy.contains(".dinext-dashboard", "Правила и доступ").should("be.visible");
    cy.contains(".dinext-dashboard", "Ресурсы и планы").should("be.visible");
    cy.contains(".dinext-dashboard", "Операции и отчёты").should("be.visible");
    cy.get(CARD).should("have.length", 17).each(link => {
        expect(link.find(TITLE).text()).to.match(/[А-Яа-яЁё]/);
        expect(link.find(DESCRIPTION).text()).to.match(/[А-Яа-яЁё]/);
    });
    card("Локации").find(DESCRIPTION).should("contain.text", "видимость имён и аватаров");
    card("Редактор планов").find(DESCRIPTION).should("contain.text", "опубликуйте карту");
    cy.get(ANALYTICS).should("contain.text", "Аналитика бронирований")
        .and("contain.text", "Брони по дням")
        .and("contain.text", "Брони по статусам")
        .and("contain.text", "Брони по локациям")
        .and("contain.text", "Ресурсы по типам");
});

it("DESK-06 only describes destinations available to a map editor", () => {
    openDesk(users.restricted);
    card("Booking Plan Editor").find(DESCRIPTION).should("be.visible");
    cy.get(CARD).should(cards => {
        const routes = [...cards].map(link => link.getAttribute("href"));
        expect(routes).not.to.include("/app/dn-booking-settings");
        expect(routes).not.to.include("/app/dn-booking-grant");
        expect(routes.some(route => route.startsWith("/app/booking-operations"))).to.equal(false);
    });
    card("Booking Plan Editor").click();
    cy.location("pathname").should("eq", "/app/booking-plan-editor");
});

it("DESK-07 shows role actions and translated help in Booking Settings", () => {
    openDesk(users.portal, "/app/dn-booking-settings");
    const form = ".page-container:visible .form-layout";
    const grid = `${form} [data-fieldname="role_actions"]`;
    cy.get(`${grid} .grid-heading-row`).within(() => {
        cy.get('[data-fieldname="role"]').should("be.visible");
        cy.get('[data-fieldname="operation"]').should("be.visible");
    });
    cy.get(`${grid} .grid-body .rows .grid-row`).should(rows => {
        expect(rows.length).to.be.greaterThan(0);
        for (const row of rows) {
            expect(row.querySelector('[data-fieldname="role"]')?.textContent.trim()).to.be.a("string").and.not.be.empty;
            expect(row.querySelector('[data-fieldname="operation"]')?.textContent.trim())
                .to.be.a("string").and.not.be.empty;
        }
    });
    cy.get(`${form} .frappe-control .help-box, ${grid} .grid-description`)
        .should(elements => {
            const help = [...elements].filter(element => element.textContent.trim());
            expect(help).to.have.length(16);
            for (const element of help) {
                expect(element.textContent).to.match(/[А-Яа-яЁё]/);
                expect(element.getBoundingClientRect().height).to.be.greaterThan(0);
            }
        });
    cy.get(`${grid} .grid-description`).should("contain.text", "какие действия доступны каждой роли");

    const actions = `${grid} .grid-body [data-fieldname="operation"]`;
    cy.contains(actions, /^\s*Просматривать\s*$/).should("be.visible");
    cy.contains(actions, /^\s*Бронировать\s*$/).closest(".grid-row").find(".btn-open-row").click();
    cy.window().should(win => {
        const editor = win.frappe.ui.form.get_open_grid_form()?.grid_form;
        const select = editor?.fields_dict.operation?.$input;
        expect(select?.val()).to.equal("Book");
        expect(select.find("option:selected").text()).to.equal("Бронировать");
    });
    cy.window().then(win => win.frappe.ui.form.close_grid_form());
});

function analytics(groupBy, failOnStatusCode = true) {
    return cy.request({
        url: REPORT_API,
        qs: {
            report_name: "Booking Analytics",
            filters: JSON.stringify({group_by: groupBy}),
            ignore_prepared_report: 1,
        },
        failOnStatusCode,
    });
}

it("DESK-08 renders four native charts with booking and resource counts", () => {
    cy.viewport(1440, 1360);
    openDesk(users.editor);
    cy.get(`${ANALYTICS} [data-kind="chart"]`, {timeout: 60000}).should("have.length", 4).each(chart => {
        cy.wrap(chart).scrollIntoView().find(".frappe-chart svg", {timeout: 60000}).should("be.visible");
    });
    analytics("Booking Location").its("body.message.result").should(rows => {
        expect(rows.find(row => row.group === users.location)?.count).to.equal(1);
    });
    analytics("Resource Type").its("body.message.result").should(rows => {
        expect(rows.find(row => row.group === users.category)?.count).to.equal(1);
    });
});

it("DESK-09 keeps the analytics and its report unavailable to a map-only user", () => {
    openDesk(users.restricted);
    card("Booking Plan Editor").should("be.visible");
    cy.get(ANALYTICS).should("not.exist");
    cy.get('.dinext-dashboard [data-kind="chart"]').should("not.exist");
    analytics("Booking Location", false).its("status").should("eq", 403);
});
