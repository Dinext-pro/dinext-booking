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
            function fixtures(method,args) {
                const url = run("frappe.utils.get_site_url",[site]);
                if (new URL(url).origin !== new URL(config.baseUrl).origin) {
                    throw new Error("Booking browser fixtures must use the configured test site.");
                }
                return run("dinext_booking.tests.ui_test_helpers." + method,args);
            }
            on("task",{seedBooking:()=>fixtures("seed",[1]),cleanupBooking:(data)=>fixtures("cleanup",[data])});
            return config;
        }
    }
};
