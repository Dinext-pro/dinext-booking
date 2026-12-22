import { createApp } from "vue";
import Booking from "./Booking.vue";
import Operations from "./Operations.vue";
import {loadMessages,usePortalToken} from "./client";

async function mount(element: HTMLElement, mode = "booking") {
    if (element.dataset.mounted) return;
    element.dataset.mounted = "1";
    if (element.dataset.csrf) usePortalToken(element.dataset.csrf);
    try { await loadMessages(); } catch { /* use the platform dictionary until the session is active */ }
    createApp(mode === "operations" ? Operations : Booking).mount(element);
}

(window as any).dinextBooking = {mount};

function portal() {
    const node = document.getElementById("dinext-booking-portal");
    if (node) mount(node);
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", portal);
else portal();
