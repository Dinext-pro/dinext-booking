const CONFIGURATION = "/app/booking-configuration";
const CARD = ".dinext-workspace-hub__card";
const TITLE = ".dinext-workspace-hub__card-title";
const DESCRIPTION = ".dinext-workspace-hub__card-description";
const ANALYTICS = '[data-widget-id="section-booking-analytics"]';
const GROUP = `[data-settings-name="Booking Configuration"] [data-kind="section"]:not(${ANALYTICS})`;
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
    card("Booking Settings").scrollIntoView().should("be.visible");
});

it("DESK-04 describes all available configuration links in English", () => {
    cy.viewport(1440, 1600);
    openDesk(users.editor);
    const groups = [
        [
            ["Booking Operations", "booking-operations"],
            ["Resource Utilization", "query-report/Resource Utilization"],
            ["Assignments", "booking-operations?report=assignments"],
            ["Closures", "booking-operations?report=closures"],
            ["Resource Incidents", "booking-operations?report=incidents"],
        ],
        [
            ["Locations", "dn-booking-location"],
            ["Resources", "dn-resource"],
            ["Booking Plan Editor", "booking-plan-editor"],
            ["Floor Plans", "dn-floor-plan"],
            ["Location Types", "dn-booking-location-type"],
            ["Resource Types", "dn-resource-type"],
            ["Characteristics", "dn-resource-feature"],
        ],
        [
            ["Booking Settings", "dn-booking-settings"],
            ["Location Access", "dn-booking-grant"],
            ["Booking Policies", "dn-booking-policy"],
            ["Policy Bindings", "dn-policy-binding"],
            ["Booking Notifications", "dn-booking-notification-rule"],
        ],
    ];
    cy.get(GROUP).should(sections => {
        expect(sections).to.have.length(groups.length);
        const columns = [...sections].map(section => section.getBoundingClientRect());
        for (const [i, section] of [...sections].entries()) {
            const column = columns[i];
            expect(column.top).to.be.closeTo(columns[0].top, 1);
            expect(column.width).to.be.closeTo(columns[0].width, 2);
            if (i) expect(column.left).to.be.at.least(columns[i - 1].right - 1);
            const links = [...section.querySelectorAll(CARD)];
            expect(links).to.have.length(groups[i].length);
            for (const [j, link] of links.entries()) {
                const [title, path] = groups[i][j];
                expect(link.querySelector(TITLE).textContent.trim()).to.equal(title);
                expect(decodeURI(link.getAttribute("href"))).to.equal("/app/" + path);
                expect(link.querySelector("svg use").getBBox().width, title).to.be.greaterThan(0);
                const description = link.querySelector(DESCRIPTION);
                expect(description.textContent.trim()).not.to.be.empty;
                expect(Cypress.dom.isVisible(description), title).to.be.true;
                if (j) expect(link.getBoundingClientRect().top, title)
                    .to.be.at.least(links[j - 1].getBoundingClientRect().bottom - 1);
            }
        }
    });
    card("Resource Incidents").find(DESCRIPTION).should("be.visible");
    card("Resource Incidents").click();
    cy.location("pathname").should("eq", "/app/booking-operations");
    cy.get('[data-cy="operations-report"]').should("have.value", "incidents");
});

it("DESK-05 displays Russian descriptions beside the links", () => {
    cy.viewport(390, 844);
    openDesk(users.portal);
    cy.contains(".dinext-dashboard", "Правила и доступ").should("be.visible");
    cy.contains(".dinext-dashboard", "Ресурсы и планы").should("be.visible");
    cy.contains(".dinext-dashboard", "Операции и отчёты").should("be.visible");
    cy.get(CARD).should("have.length", 17).each(link => {
        expect(link.find(TITLE).text()).to.match(/[А-Яа-яЁё]/);
        expect(link.find(DESCRIPTION).text()).to.match(/[А-Яа-яЁё]/);
    });
    cy.get(ANALYTICS).find('[data-kind="chart"]').should("have.length", 4);
    cy.get(`${ANALYTICS} [data-kind="chart"], ${GROUP}`).should(blocks => {
        expect(blocks).to.have.length(7);
        const boxes = [...blocks].map(block => block.getBoundingClientRect()).sort((a, b) => a.top - b.top);
        for (const [i, box] of boxes.entries()) {
            expect(box.left).to.be.at.least(0);
            expect(box.right).to.be.at.most(390);
            if (i) expect(box.top).to.be.at.least(boxes[i - 1].bottom - 1);
        }
        expect(blocks.filter(GROUP)[0].getBoundingClientRect().top).to.be.closeTo(boxes[4].top, 1);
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
    cy.get(GROUP).should("have.length", 1);
    card("Booking Plan Editor").click();
    cy.location("pathname").should("eq", "/app/booking-plan-editor");
});

it("DESK-07 shows role actions and translated help in Booking Settings", () => {
    cy.viewport(1440, 1000);
    cy.intercept({
        method: "GET",
        pathname: "/api/method/dinext_booking.install.location_defaults",
    }).as("bookingLocationDefaults");
    openDesk(users.portal, "/app/dn-booking-settings");
    const settingsPage = '[id="page-DN Booking Settings"]:visible';
    const form = `${settingsPage} .form-layout`;
    const grid = `${form} [data-fieldname="role_actions"]`;

    cy.window().should(win => {
        expect(win.cur_frm?.doctype).to.equal("DN Booking Settings");
        expect(win.cur_frm.doc.default_policy).to.be.a("string").and.not.be.empty;
    });
    // Open the dialog before editing the grid. Closing a row can refresh the page toolbar.
    cy.contains(`${settingsPage} .custom-actions button`, /^\s*Настроить локацию\s*$/)
        .should("be.visible").click({scrollBehavior: false});
    cy.wait("@bookingLocationDefaults").then(({response}) => {
        expect(response?.statusCode).to.equal(200);
        const defaults = response.body.message;
        expect(defaults.location_type).to.be.a("string").and.not.be.empty;
        expect(defaults.resource_type).to.be.a("string").and.not.be.empty;
        cy.get(".modal:visible").should("contain.text", "Первый ресурс").within(() => {
            cy.get('[data-fieldname="location_type"] input').first().should("be.visible");
            cy.get('[data-fieldname="resource_type"] input').first().should("be.visible");
            cy.get('[data-fieldname="allow_booking_users"] input').should("not.be.checked");
            cy.get(".modal-footer .btn-primary").should("contain.text", "Создать и открыть ресурс");
        });
        cy.window().should(win => {
            expect(win.cur_dialog?.get_value("location_type")).to.equal(defaults.location_type);
            expect(win.cur_dialog?.get_value("resource_type")).to.equal(defaults.resource_type);
        });
    });
    cy.window().then(win => win.cur_dialog.hide());
    cy.get(".modal:visible").should("not.exist");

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

    cy.get(`${grid} .grid-body [data-fieldname="role"]`).should("contain.text", "Пользователь бронирования");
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
    cy.viewport(390, 844);
    cy.get(`${grid} .grid-body .grid-row`).first().should(row => {
        const role = row.find('[data-fieldname="role"]')[0].getBoundingClientRect();
        const operation = row.find('[data-fieldname="operation"]')[0].getBoundingClientRect();
        const edit = row.find(".btn-open-row")[0].getBoundingClientRect();
        expect(role.width).to.be.greaterThan(0);
        expect(operation.left).to.be.at.least(role.right - 1);
        expect(operation.width).to.be.greaterThan(0);
        expect(edit.right).to.be.at.most(390);
    });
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
        cy.wrap(chart).scrollIntoView().find("svg.frappe-chart", {timeout: 60000}).should("be.visible");
    });
    cy.get(ANALYTICS).should(section => {
        const [day, status, location, type] = [...section[0].querySelectorAll('[data-kind="chart"]')]
            .map(chart => chart.getBoundingClientRect());
        expect(day.top).to.be.closeTo(status.top, 1);
        expect(location.top).to.be.closeTo(type.top, 1);
        expect(status.left).to.be.at.least(day.right - 1);
        expect(type.left).to.be.at.least(location.right - 1);
        expect(location.top).to.be.at.least(day.bottom - 1);
        const groups = section[0].ownerDocument.querySelectorAll(GROUP);
        expect(groups).to.have.length(3);
        for (const group of groups)
            expect(group.getBoundingClientRect().top).to.be.at.least(type.bottom - 1);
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
