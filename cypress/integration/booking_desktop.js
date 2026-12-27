let data;
const fixtureOptions = {log: false, timeout: Math.max(100000, Cypress.config("taskTimeout"))};

before(() => cy.task("seedBooking", 0, fixtureOptions).then(fixture => { data = fixture; }));
after(() => {
    if (!data) return;
    const {password, pdf, ...records} = data;
    cy.task("cleanupBooking", records, fixtureOptions);
});

if (Cypress.env("desktopSmoke")) {
    it("SYS-10 loads the Dinext Desk, theme, app grid, Raven icon and Inter", () => {
        cy.clearAllCookies({log: false});
        cy.request({method: "POST", url: "/api/method/login", body: {usr: data.editor, pwd: data.password}, log: false});
        cy.visit("/app/dinext");
        cy.location("pathname").should("eq", "/app/dinext");
        cy.get(".desk-page").should("be.visible");
        cy.document().then(doc => {
            const sheets = [...doc.styleSheets].map(sheet => sheet.href).filter(href => href?.includes("/assets/"));
            expect(sheets.length).to.be.greaterThan(0);
            cy.wrap(sheets).each(href => cy.request(href).its("status").should("eq", 200));
        });
        cy.visit("/apps");
        cy.get(".apps-container > .apps").should("have.css", "display", "grid").and("be.visible");
        cy.get('.app-logo[app-name="raven_cloud"] img').should("be.visible").and(image => {
            expect(new URL(image[0].src).pathname).to.match(/\.png$/);
            expect(image[0].naturalWidth).to.be.greaterThan(0);
        });
        cy.get(".app-title").first().invoke("css", "font-family").should("include", "Inter");
        cy.document().then(doc => doc.fonts.ready).should(fonts => {
            expect([...fonts].some(font => font.family.includes("Inter") && font.status === "loaded")).to.equal(true);
        });
        cy.get('link[rel="stylesheet"][href*="/website_theme/"]').first().invoke("attr", "href").then(href =>
            cy.request(href).its("status").should("eq", 200));
        cy.request("/assets/frappe/css/fonts/inter/inter.css").its("status").should("eq", 200);
        cy.request("/assets/frappe/css/fonts/inter/InterVariable.woff2").its("status").should("eq", 200);
    });
}
