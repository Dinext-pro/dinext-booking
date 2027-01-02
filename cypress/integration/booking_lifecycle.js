const API = "dinext_booking.api.v1.";
let data;
let searches = 0;

function seed(scenario) {
    return cy.task("seedBookingLifecycle", scenario, {log: false, timeout: 100000}).then(fixture => { data = fixture; });
}

afterEach(() => {
    if (!data) return;
    const {location, resource, portal, restricted, editor} = data;
    data = undefined;
    cy.task("cleanupBookingLifecycle", {location, resource, portal, restricted, editor}, {log: false, timeout: 100000});
});

function openResources(slot) {
    const starts_at = slot.starts_at.slice(0, 16);
    const ends_at = slot.ends_at.slice(0, 16);
    const request = `lifecycleAvailability${searches++}`;
    cy.intercept({method: "GET", pathname: `/api/method/${API}availability.get`,
                  query: {location: data.location, starts_at, ends_at}}).as(request);
    cy.visit("/booking?location=" + encodeURIComponent(data.location));
    cy.get('[data-cy="booking-location"]').should("have.value", data.location);
    cy.contains(".dn-pills button", /^List$/).click();
    cy.get('[data-cy="booking-start"]').clear().type(starts_at);
    cy.get('[data-cy="booking-end"]').clear().type(ends_at);
    cy.contains("button", /^Find resources$/).click();
    cy.wait(`@${request}`).its("response.statusCode").should("eq", 200);
}

function resourceCard() {
    return cy.get(`[data-cy="resource-${data.resource}"]`);
}

function openHandoverReport() {
    cy.login(data.editor, data.password);
    cy.visit("/app/booking-operations");
    cy.get('[data-cy="operations-report"]').select("equipment");
    cy.bookingLink('[data-cy="operations-location"]', data.location);
    cy.bookingReportDates(data.report.starts_at.slice(0, 10), data.report.ends_at.slice(0, 10));
    cy.contains("button", /^Show report$/).click();
}

function booking() {
    return cy.call(API + "bookings.get", {booking: data.booking}).its("body.message");
}

function assertPositions(states) {
    booking().its("items").should(items => {
        expect(Object.fromEntries(items.map(item => [item.resource, item.status]))).to.deep.equal(states);
    });
}

it("AT-14 lets a colleague reserve an assigned resource during its owner's released period", () => {
    seed("assignment").then(() => {
        cy.login(data.restricted, data.password);
        openResources(data.slot);
        resourceCard().find(".dn-state").should("have.text", "Assigned");

        cy.login(data.portal, data.password);
        cy.visit("/booking/assignments");
        cy.get(".dn-sections button").should("have.length", 2);
        cy.get('[data-cy="assigned-only"]').should("be.checked");
        resourceCard().should("contain", "My assignments").click();
        cy.contains(".dn-assignment", "Assigned to me").within(() => {
            cy.contains("label", /^Start$/).find("input").type(data.slot.starts_at.slice(0, 16));
            cy.contains("label", /^End$/).find("input").type(data.slot.ends_at.slice(0, 16));
            cy.contains("button", /^Open for booking$/).click();
            cy.contains("button", /^Withdraw release$/).should("be.visible");
        });
        cy.contains('[role="status"]', "The assigned resource is open for booking.").should("be.visible");

        cy.login(data.restricted, data.password);
        openResources(data.unreleased);
        resourceCard().find(".dn-state").should("have.text", "Assigned");
        openResources(data.slot);
        resourceCard().find(".dn-state").should("have.text", "Free");
        resourceCard().click();
        cy.get('[data-cy="booking-add"]').click();
        cy.get('[data-cy="booking-confirm"]').click();
        cy.contains('[role="status"]', "The booking is confirmed.").should("be.visible");
        cy.contains(".dn-record li", data.label).closest(".dn-record").should("contain", "Confirmed");
    });
});

it("AT-15 presents a time-limited waiting-list offer after an unattended reservation", () => {
    seed("no_show").then(() => {
        const queue = () => cy.contains('[data-cy="booking-queue"] .dn-record', data.label);
        const offset = minutes => new Date(Date.parse(data.slot.starts_at) + minutes * 60000)
            .toISOString().replace(".000Z", "Z");
        cy.login(data.restricted, data.password);
        openResources(data.slot);
        resourceCard().find(".dn-state").should("have.text", "Busy");
        resourceCard().click();
        cy.contains("button", /^Join waiting list$/).click();
        cy.contains('[role="status"]', "Added to the waiting list.").should("be.visible");
        cy.visit("/booking/waitlist");
        queue().should("contain", "Waiting").find("button").should("not.contain", "Accept offer");
        cy.call(API + "waitlist.list_my").its("body.message.0").then(entry => {
            expect(entry).to.include({resource: data.resource, status: "Waiting"});
            cy.task("offerBookingLifecycleAfterNoShow", {
                location: data.location, position: data.position, entry: entry.id,
            }, {log: false, timeout: 100000}).should("eq", true);
        });

        cy.reload();
        queue().should("contain", "Offered");
        cy.call(API + "waitlist.list_my").its("body.message.0").should("include", {
            resource: data.resource, status: "Offered", offer_until: offset(20), starts_at: offset(30),
        });
        queue().contains("button", /^Accept offer$/).click();
        queue().should("contain", "Accepted");
        cy.call(API + "waitlist.list_my").its("body.message.0.booking").should("be.a", "string").then(accepted => {
            cy.call(API + "bookings.get", {booking: accepted}).its("body.message").should(booking => {
                expect(booking.starts_at).to.equal(offset(30));
                expect(booking.items[0]).to.include({resource: data.resource, status: "Confirmed"});
            });
        });

        cy.login(data.portal, data.password);
        cy.visit("/booking/reservation/" + encodeURIComponent(data.booking));
        cy.contains(".dn-record li", data.label).closest(".dn-record").should("contain", "No Show");
    });
});

it("AT-16 shows overdue custody and refuses the next issue of the same equipment", () => {
    seed("overdue").then(() => {
        openHandoverReport();
        cy.contains(".dn-operating .dt-row", "Overdue").should("contain", data.label);
        cy.contains(".dn-operating .dt-row", "Confirmed").should("contain", data.label).contains("button", /^Issue$/).click();
        cy.contains(".modal:visible", "This item is not available for issue.").should("be.visible");
        cy.contains(".dn-operating .dt-row", "Overdue").should("contain", data.label);
        cy.contains(".dn-operating .dt-row", "Confirmed").should("contain", data.label);

        cy.login(data.portal, data.password);
        cy.visit("/booking/equipment");
        cy.contains(".dn-record", data.label).should("contain", "Overdue");
        assertPositions({[data.resource]: "Overdue"});

        cy.login(data.restricted, data.password);
        cy.visit("/booking/reservation/" + encodeURIComponent(data.next_booking));
        cy.contains(".dn-record li", data.label).closest(".dn-record").should("contain", "Confirmed");
    });
});

it("AT-17 returns one part of a bundle and preserves custody of the other equipment", () => {
    seed("partial_return").then(() => {
        openHandoverReport();
        cy.contains(".dn-operating .dt-row", data.other_label).should("contain", "Issued");
        cy.contains(".dn-operating .dt-row", data.label).should("contain", "Issued").contains("button", /^Actions$/).click();
        cy.get('.modal:visible select[data-fieldname="action"]').select("return");
        cy.get(".modal:visible .btn-modal-primary").click();
        cy.contains(".desk-alert", "Equipment operation recorded.").should("be.visible");
        cy.contains(".dn-operating .dt-row", data.label).should("not.exist");
        cy.contains(".dn-operating .dt-row", data.other_label).should("contain", "Issued");

        cy.login(data.portal, data.password);
        cy.visit("/booking/equipment");
        cy.contains(".dn-record", data.other_label).should("contain", "Issued");
        cy.contains(".dn-record", data.label).should("not.exist");
        assertPositions({[data.resource]: "Returned", [data.other]: "Issued"});
    });
});

it("AT-24 requires explicit QR confirmation and logs the matching arrival only once", () => {
    seed("qr").then(() => {
        const url = "/booking/resource/" + encodeURIComponent(data.qr);
        const audit = {location: data.location, position: data.positions[data.resource]};
        const count = () => cy.task("countBookingLifecycleArrivals", audit, {log: false, timeout: 100000}).its("count");
        cy.intercept("POST", `**/api/method/${API}bookings.check_in`).as("confirmArrival");
        cy.login(data.portal, data.password);
        cy.visit(url);
        cy.contains("h2", data.label).should("be.visible");
        cy.contains("button", /^Confirm arrival$/).should("be.visible");
        assertPositions({[data.resource]: "Confirmed", [data.other]: "Confirmed"});
        count().should("eq", 0);

        cy.contains("button", /^Confirm arrival$/).click();
        cy.wait("@confirmArrival").its("response.body.message").should("include", {
            item: data.positions[data.resource], status: "Checked In",
        }).then(first => {
            cy.contains('[role="status"]', "Arrival recorded.").should("be.visible");
            assertPositions({[data.resource]: "Checked In", [data.other]: "Confirmed"});
            cy.visit(url);
            cy.contains(".dn-record", "Checked In").should("be.visible");
            cy.contains("button", /^Confirm arrival$/).should("not.exist");
            cy.call(API + "bookings.check_in", {
                item: data.positions[data.resource], qr_token: data.qr, request_id: crypto.randomUUID(),
            }, "POST").its("body.message").should("deep.equal", first);
        });
        assertPositions({[data.resource]: "Checked In", [data.other]: "Confirmed"});
        count().should("eq", 1);
    });
});
