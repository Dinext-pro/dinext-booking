const CONFIGURATION = "/app/booking-configuration";
const CARD = ".dinext-workspace-hub__card";
const TITLE = ".dinext-workspace-hub__card-title";
const DESCRIPTION = ".dinext-workspace-hub__card-description";
let users;

before(() => cy.task("seedBooking", "configuration", {log: false, timeout: 100000})
    .then(fixture => { users = fixture; }));

after(() => {
    if (!users) return;
    const {password, ...fixture} = users;
    cy.task("cleanupBooking", fixture, {log: false, timeout: Math.max(100000, Cypress.config("taskTimeout"))});
});

function card(label) {
    return cy.contains(`${CARD} ${TITLE}`, label).closest(CARD);
}

it("DESK-03 keeps Booking Configuration under Settings for an administrator", () => {
    cy.login(users.editor, users.password);
    cy.visit(CONFIGURATION);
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
    cy.login(users.editor, users.password);
    cy.visit(CONFIGURATION);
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
    card("Resource Incidents").scrollIntoView();
    card("Resource Incidents").find(DESCRIPTION).should("be.visible");
    card("Resource Incidents").click();
    cy.location("pathname").should("eq", "/app/booking-operations");
    cy.get('[data-cy="operations-report"]').should("have.value", "incidents");
});

it("DESK-05 displays Russian descriptions beside the links", () => {
    cy.login(users.portal, users.password);
    cy.visit(CONFIGURATION);
    cy.contains(".dinext-dashboard", "Правила и доступ").should("be.visible");
    cy.contains(".dinext-dashboard", "Ресурсы и планы").should("be.visible");
    cy.contains(".dinext-dashboard", "Операции и отчёты").should("be.visible");
    cy.get(CARD).should("have.length", 17).each(link => {
        expect(link.find(TITLE).text()).to.match(/[А-Яа-яЁё]/);
        expect(link.find(DESCRIPTION).text()).to.match(/[А-Яа-яЁё]/);
    });
    card("Локации").find(DESCRIPTION).should("contain.text", "видимость имён и аватаров");
    card("Редактор планов").find(DESCRIPTION).should("contain.text", "опубликуйте карту");
});

it("DESK-06 only describes destinations available to a map editor", () => {
    cy.login(users.restricted, users.password);
    cy.visit(CONFIGURATION);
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
