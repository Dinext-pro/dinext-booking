const {execFileSync} = require("node:child_process");
const path = require("node:path");
const os = require("node:os");

module.exports = {
    includeShadowDom: true,
    screenshotOnRunFailure: true,
    screenshotsFolder: process.env.DINEXT_BOOKING_SCREENSHOTS || path.join(os.tmpdir(),"dinext-booking-cypress"),
    video: false,
    viewportWidth: 1280,
    viewportHeight: 850,
    defaultCommandTimeout: 20000,
    pageLoadTimeout: 90000,
    responseTimeout: 45000,
    e2e: {
        specPattern: "cypress/integration/**/*.js",
        setupNodeEvents(on, config) {
            const site = process.env.FRAPPE_SITE || "localhost";
            const bench = process.env.FRAPPE_BENCH || path.resolve(__dirname,"../..");
            const run = (name, args) => {
                const res = execFileSync("bench", ["--site",site,"execute",name,
                    ...(args ? ["--args", JSON.stringify(args)] : [])],
                    {encoding:"utf8",timeout:90000,cwd:bench});
                return JSON.parse(res.trim().split("\n").at(-1));
            };
            function fixtures(method, args, module = "ui_test_helpers") {
                const url = run("frappe.utils.get_site_url",[site]);
                if (new URL(url).origin !== new URL(config.baseUrl).origin) {
                    throw new Error("Booking browser fixtures must use the configured test site.");
                }
                return run("dinext_booking.tests." + module + "." + method, args);
            }
            on("task", {
                seedBooking: mode => fixtures("seed", [mode ?? 1]),
                cleanupBooking: data => fixtures("cleanup", [data]),
                revokeBookingMembership: data => fixtures("revoke_membership", [data]),
                seedActiveBooking: () => fixtures("seed", undefined, "extension_test_helpers"),
                cleanupActiveBooking: data => fixtures("cleanup", [data], "extension_test_helpers"),
                seedBookingIntegrations: () => fixtures("seed", undefined, "ui_integration_helpers"),
                cleanupBookingIntegrations: data => fixtures("cleanup", [data], "ui_integration_helpers"),
            });
            return config;
        }
    }
};
