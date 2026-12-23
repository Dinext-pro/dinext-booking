const api = "dinext_booking.api.v1.bookings.";
let fixture;

before(() => {
    cy.task("seedActiveBooking", null, {log: false, timeout: 100000}).then(data => {
        fixture = data;
    });
});

after(() => {
    if (fixture) {
        const {location, resource, portal, restricted, editor} = fixture;
        cy.task("cleanupActiveBooking", {location, resource, portal, restricted, editor},
            {log: false, timeout: 100000});
    }
});

function submitExtension(row) {
    cy.login(fixture.portal, fixture.password);
    cy.visit("/booking/reservation/" + row.booking);
    cy.get(".dn-record").within(() => {
        cy.contains("li", "Checked In").should("be.visible");
        cy.contains("button", "Extend booking").click();
        cy.get('input[type="datetime-local"]').clear().type(fixture.extended_end.slice(0, 16));
        cy.get("form").contains("button", "Extend booking").click();
    });
}

function assertActivePosition(row, end) {
    cy.call(api + "get", {booking: row.booking}).its("body.message").should(booking => {
        expect(booking.ends_at).to.eq(end);
        expect(booking.items).to.have.length(1);
        expect(booking.items[0]).to.include({id: row.position, status: "Checked In"});
    });
}

it("VISIT-07 extends the same checked-in position from the reservation page", () => {
    submitExtension(fixture.free);
    cy.contains('[role="status"]', "The booking was extended.").should("be.visible");
    assertActivePosition(fixture.free, fixture.extended_end);
});

it("VISIT-07 leaves the checked-in position unchanged when the added time conflicts", () => {
    submitExtension(fixture.occupied);
    cy.contains('[role="alert"]', "no longer available").should("be.visible");
    assertActivePosition(fixture.occupied, fixture.end);
});

it("VISIT-07 keeps the original end time while an extension awaits approval", () => {
    submitExtension(fixture.approval);
    cy.contains('[role="status"]', "The extension is waiting for approval.").should("be.visible");
    assertActivePosition(fixture.approval, fixture.end);
    cy.contains("button", "Withdraw pending extension").click();
    cy.contains('[role="status"]', "The pending extension was withdrawn.").should("be.visible");
    assertActivePosition(fixture.approval, fixture.end);
});
