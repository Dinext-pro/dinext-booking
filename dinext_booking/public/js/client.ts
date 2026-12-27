type RequestData = Record<string, unknown>;

let portalCsrf = "";
let messages: Record<string, string> = {};
const technicalRoute = "/api/method/";

export function usePortalToken(token: string) {
    portalCsrf = token;
}

export function __(source: string, replacements: Array<string | number> = [], context?: string): string {
    const native = (window as any).__;
    const key = context ? source + ":" + context : source;
    const translated = messages[key] || messages[source] ||
        (typeof native === "function" ? native(source, null, context) : source);
    return translated.replace(/\{(\d+)\}/g, (match: string, n: string) => String(replacements[Number(n)] ?? match));
}

export async function call(method: string, args: RequestData = {}, verb: "GET" | "POST" = "GET") {
    const path = method.startsWith("dinext_booking.") ? method : "dinext_booking.api.v1." + method;
    const url = new URL(technicalRoute + path, window.location.origin);
    const csrf = portalCsrf || (window as any).frappe?.csrf_token;
    const headers: Record<string, string> = {"Accept": "application/json"};
    let body: BodyInit | undefined;
    if (verb === "GET") {
        for (const [key, value] of Object.entries(args)) {
            if (value !== undefined && value !== null && value !== "") {
                url.searchParams.set(key, typeof value === "object" ? JSON.stringify(value) : String(value));
            }
        }
    } else {
        if (csrf) headers["X-Frappe-CSRF-Token"] = csrf;
        if (args instanceof FormData) {
            body = args;
        } else {
            headers["Content-Type"] = "application/json";
            body = JSON.stringify(args);
        }
    }
    const send = () => fetch(url, {method: verb, credentials: "same-origin", headers, body});
    let response: Response;
    try {
        // A dropped connection may be retried once for a read. Never repeat a booking command.
        response = await send().catch((error) => {
            if (verb === "GET" && error instanceof TypeError) return send();
            throw error;
        });
    } catch {
        throw new Error(__("The booking request could not be completed."));
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.exc) {
        let hint = data.booking_error?.message || "";
        try {
            const nativeMessage = JSON.parse(JSON.parse(data._server_messages || "[]")[0] || "{}").message ?? "";
            hint ||= new DOMParser().parseFromString(nativeMessage, "text/html").body.textContent || "";
        } catch { /* framework responses without a user message */ }
        if (response.status >= 500 && !data.booking_error) hint = "";
        const error = new Error(hint || __(
            response.status === 403 ? "You do not have access to this operation or location." : "The booking request could not be completed."
        ));
        Object.assign(error, {code: data.booking_error?.code, detail: data.booking_error, status: response.status});
        throw error;
    }
    return data.message;
}

export async function loadMessages() {
    useClientMessages(await call("configuration.get_client_messages"));
}

export function useClientMessages(dictionary: Record<string, string>) {
    messages = dictionary;
}

export function post(method: string, args: RequestData = {}) {
    return call(method, args, "POST");
}

export function requestId() {
    return crypto.randomUUID();
}

export function datetimeParts(value: string | Date, zone: string) {
    const formatter = new Intl.DateTimeFormat("en-CA", {timeZone: zone, year:"numeric", month:"2-digit",
        day:"2-digit", hour:"2-digit", minute:"2-digit", hourCycle:"h23"});
    const data = Object.fromEntries(formatter.formatToParts(new Date(value)).map(({type, value}) => [type,value]));
    return data.year + "-" + data.month + "-" + data.day + "T" + data.hour + ":" + data.minute;
}

export function formatPeriod(start: string, end: string, zone: string) {
    if (!start || !end) return formatTime(start || end, zone);
    const sameDay = datetimeParts(start, zone).slice(0,10) === datetimeParts(end, zone).slice(0,10);
    const finish = sameDay ? new Intl.DateTimeFormat(document.documentElement.lang || undefined,
        {timeZone: zone, timeStyle: "short"}).format(new Date(end)) : formatTime(end, zone);
    return formatTime(start, zone) + " – " + finish;
}

export function formatTime(value: string | null, zone: string) {
    if (!value) return "";
    return new Intl.DateTimeFormat(document.documentElement.lang || undefined, {
        timeZone: zone, dateStyle:"short", timeStyle:"short",
    }).format(new Date(value));
}

export function futureDefault(zone: string) {
    const hour = 3600000;
    const start = Math.ceil(Date.now() / hour) * hour;
    return [datetimeParts(new Date(start), zone), datetimeParts(new Date(start + hour), zone)];
}
